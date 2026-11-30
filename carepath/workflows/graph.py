from __future__ import annotations

import json
import operator
import os
import sqlite3
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, TypedDict

from django.conf import settings
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from carepath.tools import (
    ToolContext,
    check_medication_allergies,
    find_available_appointments,
    get_patient_summary,
    list_required_followups,
    save_draft_plan,
    search_policies,
)
from carepath.workflows.model import OllamaRoleClient, RoleModelClient
from carepath.workflows.prompts import ROLE_PROMPTS
from carepath.workflows.schemas import (
    CoordinatorPlan,
    EvidenceResearch,
    FinalPlan,
    ModelUsage,
    OperationsPlan,
    ReviewDecision,
    SafetyReview,
)


class WorkflowState(TypedDict, total=False):
    workflow_id: str
    actor_id: str
    patient_id: str
    request: str
    coordinator_plan: dict
    evidence_research: dict
    operations_plan: dict
    safety_review: dict
    final_plan: dict
    saved_plan_id: str
    status: str
    current_role: str
    current_model: str
    last_model_usage: dict
    token_usage_history: Annotated[list[dict], operator.add]
    errors: Annotated[list[str], operator.add]


REVIEW_FIELDS = {
    "patient_id": ("patient_id", None),
    "request": ("request", None),
    "coordinator_plan": ("coordinator_plan", CoordinatorPlan),
    "evidence_research": ("evidence_research", EvidenceResearch),
    "operations_plan": ("operations_plan", OperationsPlan),
    "safety_review": ("safety_review", SafetyReview),
    "final_plan": ("final_plan", FinalPlan),
}

CHECKPOINT_QUESTIONS = {
    "patient_id": "Is this the correct synthetic patient ID?",
    "request": "Is this the correct workflow request?",
    "coordinator_plan": "Review or edit the coordinator's scoped execution plan.",
    "evidence_research": "Review or edit the evidence research before continuing.",
    "operations_plan": "Review or edit the care-operations plan before continuing.",
    "safety_review": "Review or edit the independent safety assessment.",
    "final_plan": "Review or edit the final draft before it is saved.",
}


def validate_review_value(checkpoint: str, edited_value: str) -> str | dict:
    if checkpoint not in REVIEW_FIELDS:
        raise ValueError(f"Unknown workflow checkpoint '{checkpoint}'.")
    _, schema = REVIEW_FIELDS[checkpoint]
    if schema is None:
        value = edited_value.strip()
        if checkpoint == "patient_id" and not (1 <= len(value) <= 64):
            raise ValueError("Patient ID must contain 1 to 64 characters.")
        if checkpoint == "request" and not (10 <= len(value) <= 3000):
            raise ValueError("Request must contain 10 to 3000 characters.")
        return value
    try:
        parsed = json.loads(edited_value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Edited value must be valid JSON: {exc}") from exc
    return schema.model_validate(parsed).model_dump(mode="json")


def _review_node(checkpoint: str):
    field, schema = REVIEW_FIELDS[checkpoint]

    def review(state: WorkflowState) -> dict:
        raw_value = state[field]
        editable_value = (
            raw_value if isinstance(raw_value, str) else json.dumps(raw_value, indent=2)
        )
        usage = state.get("last_model_usage") or {
            "role": "human_input",
            "model": "not called yet",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "context_window": int(os.environ.get("OLLAMA_CONTEXT_WINDOW", "32768")),
        }
        decision = interrupt(
            {
                "checkpoint": checkpoint,
                "question": CHECKPOINT_QUESTIONS[checkpoint],
                "editable_value": editable_value,
                "value_type": "json" if schema else "text",
                "role": usage["role"],
                "model": usage["model"],
                "usage": usage,
                "token_usage_history": state.get("token_usage_history", []),
            },
            response_schema=ReviewDecision,
        )
        reviewed = validate_review_value(checkpoint, decision.edited_value)
        return {field: reviewed, "status": "running"}

    review.__name__ = f"review_{checkpoint}"
    return review


def _model_update(result) -> dict:
    usage = result.usage.model_dump(mode="json")
    return {
        "current_role": result.role,
        "current_model": result.model,
        "last_model_usage": usage,
        "token_usage_history": [usage],
        "status": "running",
    }


def build_workflow(checkpointer, model_client: RoleModelClient):
    def coordinator_node(state: WorkflowState) -> dict:
        result = model_client.generate(
            role="coordinator",
            system_prompt=ROLE_PROMPTS["coordinator"],
            user_prompt=json.dumps(
                {
                    "approved_patient_id": state["patient_id"],
                    "approved_request": state["request"],
                    "instruction": "Create a bounded execution plan and focused retrieval query.",
                },
                indent=2,
            ),
            output_model=CoordinatorPlan,
        )
        return {"coordinator_plan": result.output, **_model_update(result)}

    def evidence_node(state: WorkflowState) -> dict:
        context = ToolContext(
            actor_id=state["actor_id"],
            roles=frozenset({"clinician", "care_coordinator"}),
            request_id=state["workflow_id"],
        )
        query = state["coordinator_plan"]["retrieval_query"]
        tool_result = search_policies({"query": query, "top_k": 5}, context)
        matches = tool_result.data["matches"] if tool_result.ok else []
        allowed = {match["citation_key"] for match in matches}
        result = model_client.generate(
            role="evidence_researcher",
            system_prompt=ROLE_PROMPTS["evidence_researcher"],
            user_prompt=json.dumps(
                {
                    "approved_request": state["request"],
                    "coordinator_plan": state["coordinator_plan"],
                    "policy_tool_result": tool_result.model_dump(mode="json"),
                    "allowed_citations": sorted(allowed),
                },
                indent=2,
            ),
            output_model=EvidenceResearch,
            allowed_citations=allowed,
        )
        output = {**result.output, "allowed_citations": sorted(allowed)}
        return {"evidence_research": output, **_model_update(result)}

    def operations_node(state: WorkflowState) -> dict:
        context = ToolContext(
            actor_id=state["actor_id"],
            roles=frozenset({"clinician", "care_coordinator"}),
            request_id=state["workflow_id"],
        )
        followup_result = list_required_followups({"patient_id": state["patient_id"]}, context)
        availability_results = []
        if followup_result.ok:
            missing_by_specialty = {
                item["specialty"]: min(item.get("timeframe_days") or 30, 31)
                for item in followup_result.data["followups"]
                if item["status"] == "missing"
            }
            today = date.today()
            for specialty, timeframe_days in sorted(missing_by_specialty.items()):
                availability_results.append(
                    find_available_appointments(
                        {
                            "specialty": specialty,
                            "date_range": {
                                "start_date": today.isoformat(),
                                "end_date": (today + timedelta(days=timeframe_days)).isoformat(),
                            },
                            "max_results": 5,
                        },
                        context,
                    ).model_dump(mode="json")
                )

        tool_results = {
            "patient_summary": get_patient_summary(
                {"patient_id": state["patient_id"]}, context
            ).model_dump(mode="json"),
            "medication_allergies": check_medication_allergies(
                {"patient_id": state["patient_id"]}, context
            ).model_dump(mode="json"),
            "required_followups": followup_result.model_dump(mode="json"),
            "appointment_availability": availability_results,
        }
        allowed = set(state["evidence_research"]["allowed_citations"])
        result = model_client.generate(
            role="care_operations",
            system_prompt=ROLE_PROMPTS["care_operations"],
            user_prompt=json.dumps(
                {
                    "approved_request": state["request"],
                    "approved_evidence": state["evidence_research"],
                    "typed_tool_results": tool_results,
                    "allowed_citations": sorted(allowed),
                },
                indent=2,
            ),
            output_model=OperationsPlan,
            allowed_citations=allowed,
        )
        return {"operations_plan": result.output, **_model_update(result)}

    def safety_node(state: WorkflowState) -> dict:
        result = model_client.generate(
            role="safety_reviewer",
            system_prompt=ROLE_PROMPTS["safety_reviewer"],
            user_prompt=json.dumps(
                {
                    "approved_request": state["request"],
                    "approved_evidence": state["evidence_research"],
                    "approved_operations_plan": state["operations_plan"],
                    "instruction": "Identify issues and required corrections only.",
                },
                indent=2,
            ),
            output_model=SafetyReview,
        )
        return {"safety_review": result.output, **_model_update(result)}

    def final_node(state: WorkflowState) -> dict:
        allowed = set(state["evidence_research"]["allowed_citations"])
        result = model_client.generate(
            role="final_coordinator",
            system_prompt=ROLE_PROMPTS["final_coordinator"],
            user_prompt=json.dumps(
                {
                    "approved_request": state["request"],
                    "approved_evidence": state["evidence_research"],
                    "approved_operations_plan": state["operations_plan"],
                    "approved_safety_review": state["safety_review"],
                    "allowed_citations": sorted(allowed),
                },
                indent=2,
            ),
            output_model=FinalPlan,
            allowed_citations=allowed,
        )
        return {"final_plan": result.output, **_model_update(result)}

    def save_node(state: WorkflowState) -> dict:
        context = ToolContext(
            actor_id=state["actor_id"],
            roles=frozenset({"clinician", "care_coordinator"}),
            request_id=state["workflow_id"],
        )
        result = save_draft_plan(
            {
                "patient_id": state["patient_id"],
                "idempotency_key": f"workflow:{state['workflow_id']}:final-draft",
                "plan": {
                    "request_text": state["request"],
                    **state["final_plan"],
                },
            },
            context,
        )
        if not result.ok:
            return {
                "status": "error",
                "errors": [f"save_draft_plan: {result.error.message}"],
            }
        return {
            "saved_plan_id": result.data["plan_id"],
            "status": "completed",
        }

    builder = StateGraph(WorkflowState)
    builder.add_node("review_patient_id", _review_node("patient_id"))
    builder.add_node("review_request", _review_node("request"))
    builder.add_node("coordinator", coordinator_node)
    builder.add_node("review_coordinator_plan", _review_node("coordinator_plan"))
    builder.add_node("evidence_researcher", evidence_node)
    builder.add_node("review_evidence_research", _review_node("evidence_research"))
    builder.add_node("care_operations", operations_node)
    builder.add_node("review_operations_plan", _review_node("operations_plan"))
    builder.add_node("safety_reviewer", safety_node)
    builder.add_node("review_safety_review", _review_node("safety_review"))
    builder.add_node("final_coordinator", final_node)
    builder.add_node("review_final_plan", _review_node("final_plan"))
    builder.add_node("save_draft", save_node)

    builder.add_edge(START, "review_patient_id")
    builder.add_edge("review_patient_id", "review_request")
    builder.add_edge("review_request", "coordinator")
    builder.add_edge("coordinator", "review_coordinator_plan")
    builder.add_edge("review_coordinator_plan", "evidence_researcher")
    builder.add_edge("evidence_researcher", "review_evidence_research")
    builder.add_edge("review_evidence_research", "care_operations")
    builder.add_edge("care_operations", "review_operations_plan")
    builder.add_edge("review_operations_plan", "safety_reviewer")
    builder.add_edge("safety_reviewer", "review_safety_review")
    builder.add_edge("review_safety_review", "final_coordinator")
    builder.add_edge("final_coordinator", "review_final_plan")
    builder.add_edge("review_final_plan", "save_draft")
    builder.add_edge("save_draft", END)
    return builder.compile(checkpointer=checkpointer)


@lru_cache(maxsize=1)
def get_workflow_graph():
    checkpoint_path = Path(settings.BASE_DIR) / "workflow_checkpoints.sqlite"
    connection = sqlite3.connect(checkpoint_path, check_same_thread=False)
    saver = SqliteSaver(connection)
    saver.setup()
    return build_workflow(saver, OllamaRoleClient())


def initial_workflow_state(
    *, workflow_id: str, actor_id: str, patient_id: str, request: str
) -> WorkflowState:
    return WorkflowState(
        workflow_id=workflow_id,
        actor_id=actor_id,
        patient_id=patient_id,
        request=request,
        status="running",
        current_role="human_input",
        current_model="not called yet",
        last_model_usage=ModelUsage(
            role="human_input",
            model="not called yet",
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            context_window=int(os.environ.get("OLLAMA_CONTEXT_WINDOW", "32768")),
        ).model_dump(mode="json"),
        token_usage_history=[],
        errors=[],
    )
