from __future__ import annotations

import json
import operator
import os
import re
import sqlite3
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, TypedDict

from django.conf import settings
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from carepath.costs.budget import WorkflowBudget, estimate_tokens
from carepath.costs.cache import get_prompt_cache
from carepath.costs.optimization import (
    compact_tool_results,
    deduplicate_evidence,
    get_embedding_cache,
)
from carepath.costs.policy import ROLE_TASKS, RoutingPolicy
from carepath.mcp.client import CarePathMCPClient, get_mcp_client
from carepath.observability import current_correlation_id, span
from carepath.tools import (
    ToolContext,
    save_draft_plan,
    search_policies,
)
from carepath.workflows.model import (
    RoleModelClient,
    WorkflowModelError,
    configured_role_client,
)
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
from packages.retrieval.service import retrieval_cache_is_warm


class WorkflowState(TypedDict, total=False):
    workflow_id: str
    actor_id: str
    actor_roles: list[str]
    patient_id: str
    request: str
    coordinator_plan: dict
    evidence_research: dict
    operations_plan: dict
    clinical_tool_results: dict
    mcp_discovery: dict
    mcp_call_history: Annotated[list[dict], operator.add]
    tool_trace: Annotated[list[dict], operator.add]
    retrieved_sources: list[str]
    retrieved_passages: list[str]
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
                "mcp_discovery": state.get("mcp_discovery"),
                "mcp_call_history": state.get("mcp_call_history", []),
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


def confirmed_patient_context(tool_results: dict) -> dict:
    """Project successful typed tool results into the facts later roles may rely on."""
    summary_result = tool_results.get("patient_summary", {})
    allergy_result = tool_results.get("medication_allergies", {})
    followup_result = tool_results.get("required_followups", {})
    summary = summary_result.get("data") if summary_result.get("ok") else None
    allergies = allergy_result.get("data") if allergy_result.get("ok") else None
    followups = followup_result.get("data") if followup_result.get("ok") else None
    return {
        "patient_summary": summary,
        "medication_allergy_check": allergies,
        "scheduled_followups": [
            item for item in (followups or {}).get("followups", []) if item["status"] == "scheduled"
        ],
        "missing_followups": [
            item for item in (followups or {}).get("followups", []) if item["status"] == "missing"
        ],
        "appointment_availability": tool_results.get("appointment_availability", []),
        "tool_failures": {
            name: result.get("error")
            for name, result in tool_results.items()
            if isinstance(result, dict) and result.get("ok") is False
        },
    }


def final_grounding_errors(final_plan: dict, confirmed_context: dict) -> list[str]:
    """Reject a final draft that contradicts successful local tool results."""
    text = " ".join(
        [final_plan.get("summary", "")]
        + [
            f"{item.get('action', '')} {item.get('reason', '')}"
            for item in final_plan.get("recommended_actions", [])
        ]
        + final_plan.get("uncertainties", [])
    ).casefold()
    errors: list[str] = []

    scheduled = confirmed_context.get("scheduled_followups") or []
    if scheduled:
        for item in scheduled:
            specialty = item["specialty"].casefold()
            if specialty not in text:
                errors.append(
                    f"The verified scheduled {item['specialty']} appointment was omitted."
                )
        appointment_missing_claims = (
            "scheduled appointments are missing",
            "scheduled appointments are unknown",
            "scheduled appointments were not provided",
            "current appointment schedule is missing",
            "current appointment schedule is unknown",
            "retrieve current scheduled appointments",
            "retrieve the current appointment schedule",
        )
        if any(claim in text for claim in appointment_missing_claims):
            errors.append("The draft says appointments are unavailable despite verified bookings.")

    allergy_check = confirmed_context.get("medication_allergy_check")
    if allergy_check is not None:
        allergy_missing_claims = (
            "recorded allergies are missing",
            "allergy list is missing",
            "allergy records are missing",
            "recorded allergies were not provided",
            "retrieve patient allergy list",
            "retrieve patient allergy records",
        )
        if any(claim in text for claim in allergy_missing_claims):
            errors.append("The draft says allergy data is unavailable despite a successful check.")

    patient_summary = confirmed_context.get("patient_summary")
    if patient_summary and patient_summary.get("medications"):
        medication_missing_claims = (
            "medication list is missing",
            "medication list was not provided",
            "current medication list is unknown",
            "retrieve current medication list",
            "retrieve the current medication list",
        )
        if any(claim in text for claim in medication_missing_claims):
            errors.append(
                "The draft says medications are unavailable despite a successful summary."
            )
    return errors


def build_workflow(
    checkpointer,
    model_client: RoleModelClient,
    mcp_client: CarePathMCPClient | None = None,
):
    mcp_client = mcp_client or get_mcp_client()
    routing_policy = RoutingPolicy(
        flash_lite_model=settings.COST_FLASH_LITE_MODEL,
        stronger_model=settings.COST_STRONGER_MODEL,
    )
    workflow_budget = WorkflowBudget(
        max_model_calls=settings.COST_WORKFLOW_MAX_MODEL_CALLS,
        max_total_tokens=settings.COST_WORKFLOW_MAX_TOTAL_TOKENS,
        max_estimated_cost_usd=settings.COST_WORKFLOW_MAX_USD,
    )
    prompt_cache = get_prompt_cache()

    def model_call(*, state: WorkflowState, role: str, **kwargs):
        output_model = kwargs["output_model"]
        cache_key = prompt_cache.key(
            role=f"{type(model_client).__name__}:{id(model_client)}:{role}",
            system_prompt=kwargs["system_prompt"],
            user_prompt=kwargs["user_prompt"],
            schema=output_model.model_json_schema(),
        )
        cached = prompt_cache.get(cache_key)
        decision = routing_policy.route(ROLE_TASKS[role], identical_cache_hit=cached is not None)
        usages = state.get("token_usage_history", [])
        estimated_input = estimate_tokens(kwargs["system_prompt"], kwargs["user_prompt"])
        budget_estimate = workflow_budget.check(
            prior_calls=sum(not item.get("cache_hit", False) for item in usages),
            prior_tokens=sum(item.get("total_tokens", 0) for item in usages),
            prior_cost_usd=sum(
                max(
                    item.get("estimated_cost_usd", 0),
                    item.get("budget_estimate_usd", 0),
                )
                for item in usages
            ),
            estimated_input_tokens=estimated_input,
            decision=decision,
            flash_input_per_million=settings.COST_FLASH_INPUT_PER_MILLION,
            strong_input_per_million=settings.COST_STRONG_INPUT_PER_MILLION,
        )
        with span(
            "model call",
            run_type="llm",
            metadata={"role": role, **decision.as_dict()},
        ) as model_span:
            if cached is not None:
                usage = cached.usage.model_copy(
                    update={
                        "model": "cache/identical-result",
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "total_tokens": 0,
                        "estimated_cost_usd": 0,
                        "route_target": decision.target.value,
                        "cache_hit": True,
                        "budget_estimate_usd": 0,
                    }
                )
                result = cached.model_copy(update={"model": usage.model, "usage": usage})
            else:
                result = model_client.generate(role=role, **kwargs)
                usage = result.usage.model_copy(
                    update={
                        "route_target": decision.target.value,
                        "cache_hit": False,
                        "reasoning_enabled": False,
                        "budget_estimate_usd": budget_estimate,
                    }
                )
                result = result.model_copy(update={"usage": usage})
                prompt_cache.put(cache_key, result)
            model_span.set(
                role=role,
                model=result.model,
                input_tokens=result.usage.prompt_tokens,
                output_tokens=result.usage.completion_tokens,
                total_tokens=result.usage.total_tokens,
                estimated_cost_usd=result.usage.estimated_cost_usd,
                time_to_first_token_ms=result.usage.time_to_first_token_ms,
                route_target=decision.target.value,
                cache_hit=result.usage.cache_hit,
                budget_estimate_usd=result.usage.budget_estimate_usd,
                reasoning_enabled=False,
            )
            return result

    def coordinator_node(state: WorkflowState) -> dict:
        result = model_call(
            state=state,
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
            roles=frozenset(state["actor_roles"]),
            request_id=state["workflow_id"],
            authorized_patient_ids=frozenset({state["patient_id"]}),
            correlation_id=str(current_correlation_id()),
        )
        query = state["coordinator_plan"]["retrieval_query"]
        cache_hit = retrieval_cache_is_warm()
        embedding_cache = get_embedding_cache()
        prior_embedding_hits = embedding_cache.hits
        embedding_cache.embed(query)
        with span(
            "retrieve", run_type="retriever", metadata={"cache_hit": cache_hit}
        ) as retrieval_span:
            tool_result = search_policies(
                {"query": query, "top_k": settings.COST_MAX_RETRIEVED_CHUNKS}, context
            )
            matches = deduplicate_evidence(
                tool_result.data["matches"] if tool_result.ok else [],
                limit=settings.COST_MAX_RETRIEVED_CHUNKS,
            )
            document_versions = []
            for match in matches:
                version_match = re.search(r"\d{4}\.\d+", match["citation_key"])
                document_versions.append(
                    {
                        "document_id": match["document_id"],
                        "version": version_match.group(0) if version_match else "unknown",
                        "score": match["score"],
                    }
                )
            retrieval_span.set(
                ok=tool_result.ok,
                result_count=len(matches),
                document_versions=document_versions,
                top_score=max((item["score"] for item in matches), default=0),
                embedding_cache_hit=embedding_cache.hits > prior_embedding_hits,
                retrieved_chunk_limit=settings.COST_MAX_RETRIEVED_CHUNKS,
                deduplicated=True,
            )
        allowed = {match["citation_key"] for match in matches}
        result = model_call(
            state=state,
            role="evidence_researcher",
            system_prompt=ROLE_PROMPTS["evidence_researcher"],
            user_prompt=json.dumps(
                {
                    "approved_request": state["request"],
                    "coordinator_plan": state["coordinator_plan"],
                    "policy_tool_result": {
                        "ok": tool_result.ok,
                        "matches": matches,
                        "error": (
                            tool_result.error.model_dump(mode="json") if tool_result.error else None
                        ),
                    },
                    "allowed_citations": sorted(allowed),
                },
                indent=2,
            ),
            output_model=EvidenceResearch,
            allowed_citations=allowed,
        )
        output = {**result.output, "allowed_citations": sorted(allowed)}
        return {
            "evidence_research": output,
            "tool_trace": [
                {
                    "name": "search_policies",
                    "arguments": {"query": query, "top_k": settings.COST_MAX_RETRIEVED_CHUNKS},
                    "ok": tool_result.ok,
                }
            ],
            "retrieved_sources": sorted({match["document_id"] for match in matches}),
            "retrieved_passages": [match["content"] for match in matches],
            **_model_update(result),
        }

    def operations_node(state: WorkflowState) -> dict:
        context = ToolContext(
            actor_id=state["actor_id"],
            roles=frozenset(state["actor_roles"]),
            request_id=state["workflow_id"],
            authorized_patient_ids=frozenset({state["patient_id"]}),
            correlation_id=str(current_correlation_id()),
        )
        discovery = mcp_client.discover(context)
        mcp_history: list[dict] = []
        tool_trace: list[dict] = []

        def mcp_call(tool_name: str, arguments: dict) -> object:
            span_name = {
                "check_medication_allergies": "medication tool",
                "list_required_followups": "scheduling tool",
                "find_available_appointments": "scheduling tool",
            }.get(tool_name, "patient tool")
            with span(span_name, run_type="tool", metadata={"tool_name": tool_name}) as tool_span:
                outcome = mcp_client.call(tool_name, arguments, context)
                tool_span.set(
                    ok=outcome.result.ok,
                    retry_count=max(outcome.result.attempts - 1, 0),
                    transport=outcome.telemetry.transport,
                )
            mcp_history.append(outcome.telemetry.model_dump(mode="json"))
            tool_trace.append({"name": tool_name, "arguments": arguments, "ok": outcome.result.ok})
            return outcome.result

        followup_result = mcp_call("list_required_followups", {"patient_id": state["patient_id"]})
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
                    mcp_call(
                        "find_available_appointments",
                        {
                            "specialty": specialty,
                            "date_range": {
                                "start_date": today.isoformat(),
                                "end_date": (today + timedelta(days=timeframe_days)).isoformat(),
                            },
                            "max_results": 5,
                        },
                    ).model_dump(mode="json")
                )

        tool_results = {
            "patient_summary": mcp_call(
                "get_patient_summary", {"patient_id": state["patient_id"]}
            ).model_dump(mode="json"),
            "medication_allergies": mcp_call(
                "check_medication_allergies", {"patient_id": state["patient_id"]}
            ).model_dump(mode="json"),
            "required_followups": followup_result.model_dump(mode="json"),
            "appointment_availability": availability_results,
        }
        allowed = set(state["evidence_research"]["allowed_citations"])
        result = model_call(
            state=state,
            role="care_operations",
            system_prompt=ROLE_PROMPTS["care_operations"],
            user_prompt=json.dumps(
                {
                    "approved_request": state["request"],
                    "approved_evidence": state["evidence_research"],
                    "typed_tool_results": compact_tool_results(tool_results),
                    "allowed_citations": sorted(allowed),
                },
                indent=2,
            ),
            output_model=OperationsPlan,
            allowed_citations=allowed,
        )
        return {
            "operations_plan": result.output,
            "clinical_tool_results": tool_results,
            "mcp_discovery": discovery.model_dump(mode="json"),
            "mcp_call_history": mcp_history,
            "tool_trace": tool_trace,
            **_model_update(result),
        }

    def safety_node(state: WorkflowState) -> dict:
        confirmed_context = confirmed_patient_context(state["clinical_tool_results"])
        with span("safety review", metadata={"role": "safety_reviewer"}):
            result = model_call(
                state=state,
                role="safety_reviewer",
                system_prompt=ROLE_PROMPTS["safety_reviewer"],
                user_prompt=json.dumps(
                    {
                        "approved_request": state["request"],
                        "approved_evidence": state["evidence_research"],
                        "approved_operations_plan": state["operations_plan"],
                        "confirmed_patient_context": confirmed_context,
                        "instruction": (
                            "Identify issues and required corrections only. Successful typed "
                            "tool results in confirmed_patient_context are authoritative patient "
                            "facts and override patient-data gaps claimed by policy-only evidence "
                            "research."
                        ),
                    },
                    indent=2,
                ),
                output_model=SafetyReview,
            )
        return {"safety_review": result.output, **_model_update(result)}

    def final_node(state: WorkflowState) -> dict:
        allowed = set(state["evidence_research"]["allowed_citations"])
        confirmed_context = confirmed_patient_context(state["clinical_tool_results"])
        result = None
        total_prompt_tokens = 0
        total_completion_tokens = 0
        correction_errors: list[str] = []
        for _attempt in range(2):
            result = model_call(
                state=state,
                role="final_coordinator",
                system_prompt=ROLE_PROMPTS["final_coordinator"],
                user_prompt=json.dumps(
                    {
                        "approved_request": state["request"],
                        "approved_evidence": state["evidence_research"],
                        "approved_operations_plan": state["operations_plan"],
                        "approved_safety_review": state["safety_review"],
                        "confirmed_patient_context": confirmed_context,
                        "correction_errors_from_prior_attempt": correction_errors,
                        "instruction": (
                            "Treat confirmed_patient_context as authoritative. Preserve every "
                            "verified scheduled appointment and never describe successful tool "
                            "data as missing."
                        ),
                        "allowed_citations": sorted(allowed),
                    },
                    indent=2,
                ),
                output_model=FinalPlan,
                allowed_citations=allowed,
            )
            total_prompt_tokens += result.usage.prompt_tokens
            total_completion_tokens += result.usage.completion_tokens
            correction_errors = final_grounding_errors(result.output, confirmed_context)
            if not correction_errors:
                break
        if result is None:
            raise WorkflowModelError("Final coordinator returned no result.")
        if correction_errors:
            raise WorkflowModelError(
                "Final draft contradicted confirmed tool results after one controlled retry: "
                + "; ".join(correction_errors)
            )
        if _attempt:
            result = result.model_copy(
                update={
                    "usage": result.usage.model_copy(
                        update={
                            "prompt_tokens": total_prompt_tokens,
                            "completion_tokens": total_completion_tokens,
                            "total_tokens": total_prompt_tokens + total_completion_tokens,
                        }
                    )
                }
            )
        return {"final_plan": result.output, **_model_update(result)}

    def save_node(state: WorkflowState) -> dict:
        context = ToolContext(
            actor_id=state["actor_id"],
            roles=frozenset(state["actor_roles"]),
            request_id=state["workflow_id"],
            confirmed_actions=frozenset({"save_draft_plan"}),
            authorized_patient_ids=frozenset({state["patient_id"]}),
            correlation_id=str(current_correlation_id()),
        )
        with span("persistence", metadata={"operation": "save_draft_plan"}) as persistence_span:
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
            persistence_span.set(ok=result.ok)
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
    checkpoint_path = Path(settings.CAREPATH_RUNTIME_DIR) / "workflow_checkpoints.sqlite"
    connection = sqlite3.connect(checkpoint_path, check_same_thread=False)
    saver = SqliteSaver(connection)
    saver.setup()
    return build_workflow(saver, configured_role_client(), get_mcp_client())


def initial_workflow_state(
    *,
    workflow_id: str,
    actor_id: str,
    patient_id: str,
    request: str,
    actor_roles: frozenset[str] = frozenset({"clinician"}),
) -> WorkflowState:
    return WorkflowState(
        workflow_id=workflow_id,
        actor_id=actor_id,
        actor_roles=sorted(actor_roles),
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
        mcp_call_history=[],
        tool_trace=[],
        retrieved_sources=[],
        retrieved_passages=[],
        errors=[],
    )
