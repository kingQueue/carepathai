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
from carepath.costs.policy import ROLE_TASKS, CostLimitExceeded, RoutingPolicy
from carepath.documents.service import save_document
from carepath.mcp.client import (
    CarePathMCPClient,
    MCPClientConnectionError,
    get_mcp_client,
)
from carepath.mcp.schemas import MCPDiscoveryResult
from carepath.models import WorkflowRun
from carepath.observability import current_correlation_id, span
from carepath.observability.inference_log import genai_attributes, record_inference, set_self_check
from carepath.observability.inference_log import logger as inference_logger
from carepath.security.audit import record_audit
from carepath.security.dlp import require_no_sensitive_data
from carepath.security.prompt_injection import scan_untrusted_document
from carepath.tools import (
    ToolContext,
    search_policies,
)
from carepath.workflows.activity import logged
from carepath.workflows.checkpoint_crypto import checkpoint_serializer
from carepath.workflows.governance import (
    build_evidence_sufficiency,
    decision_support_notes,
    detect_policy_conflicts,
    evidence_gap_questions,
    store_policy_feedback,
    validate_policy_resolutions,
)
from carepath.workflows.medication_safety import (
    ADULT_DISCHARGE,
    check_medications,
    current_record,
    describe_age,
    discharge_facts,
    excluded_policies,
    medication_flag_notes,
    merge_medication_flags,
    out_of_scope,
    policy_topics,
    record_discrepancies,
)
from carepath.workflows.model import (
    RoleModelClient,
    WorkflowModelError,
    configured_role_client,
)
from carepath.workflows.prompts import ROLE_PROMPTS
from carepath.workflows.schemas import (
    BestPracticeProposalSet,
    ClarificationSubmission,
    CoordinatorPlan,
    DischargeDocumentDraft,
    DischargeQuestionnaire,
    EvidenceResearch,
    ModelUsage,
    OperationsPlan,
    ReviewDecision,
    SafetyReview,
)
from carepath.workflows.self_check import (
    SELF_CHECK_ROLE,
    retry_prompt,
    run_check,
)
from carepath.workflows.standard_actions import (
    approved_standard_actions,
    document_sections,
    merge_document_sections,
    merge_standard_actions,
    standard_actions,
)
from packages.retrieval.service import find_section, retrieval_cache_is_warm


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
    retrieved_evidence: list[dict]
    evidence_sufficiency: dict
    policy_conflicts: list[dict]
    policy_conflict_resolutions: list[dict]
    best_practice_proposals: dict
    best_practice_save_results: list[dict]
    safety_review: dict
    plan_revisions: int
    discharge_questionnaire: dict
    clarification_responses: list[dict]
    discharge_document: dict
    status: str
    current_role: str
    current_model: str
    last_model_usage: dict
    token_usage_history: Annotated[list[dict], operator.add]
    errors: Annotated[list[str], operator.add]


# Worked out by medication_safety.discharge_facts.
FACT_KEYS = ("patient_circumstances", "fall_risk_medications", "rule_applicability")
# Every answer is self-checked except the safety review, which already is an independent check.
# In 60 measured reviews, checking it again turned 16 approvals into rejections, mostly for
# wording or for actions that the plan already had.
NOT_SELF_CHECKED = frozenset({"safety_reviewer"})

REVIEW_FIELDS = {
    "patient_id": ("patient_id", None),
    "request": ("request", None),
    "coordinator_plan": ("coordinator_plan", CoordinatorPlan),
    "evidence_research": ("evidence_research", EvidenceResearch),
    "operations_plan": ("operations_plan", OperationsPlan),
    "safety_review": ("safety_review", SafetyReview),
    "best_practice_proposal": ("best_practice_proposals", BestPracticeProposalSet),
}

CHECKPOINT_QUESTIONS = {
    "patient_id": "Is this the correct synthetic patient ID?",
    "request": "Is this the correct workflow request?",
    "coordinator_plan": "Review or edit the coordinator's scoped execution plan.",
    "evidence_research": "Review or edit the evidence research before continuing.",
    "operations_plan": "Review or edit the care-operations plan before continuing.",
    "safety_review": "Review or edit the independent safety assessment.",
    "revised_operations_plan": (
        "Review or edit the care-operations plan revised from your approved safety review."
    ),
    "best_practice_proposal": (
        "Review and edit the generated best practice before storing it in FHIR."
    ),
}

_EMAIL_PATTERN = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b", re.IGNORECASE)
_PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\d)")


def assert_best_practice_deidentified(
    proposals: list[dict], *, forbidden_values: list[str]
) -> None:
    """Fail closed before reusable guidance crosses the FHIR write boundary."""
    serialized = json.dumps(proposals, sort_keys=True).casefold()
    identifiers = {
        value.strip().casefold()
        for value in forbidden_values
        if value and len(value.strip()) >= 4
    }
    if any(value in serialized for value in identifiers):
        raise ValueError("Generated best practice contains patient-identifying data.")
    if _EMAIL_PATTERN.search(serialized) or _PHONE_PATTERN.search(serialized):
        raise ValueError("Generated best practice contains contact information.")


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
                "question": CHECKPOINT_QUESTIONS[
                    "revised_operations_plan"
                    if checkpoint == "operations_plan" and state.get("plan_revisions")
                    else checkpoint
                ],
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


def validate_clarification_submission(questionnaire: dict, edited_value: str) -> list[dict]:
    labels = {
        item["question_id"]: item.get("label", item["question_id"])
        for item in questionnaire.get("questions", [])
    }
    try:
        raw = json.loads(edited_value)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError("The clarification response must be valid JSON.") from exc
    responses = raw.get("responses", []) if isinstance(raw, dict) else []
    if isinstance(responses, list):
        unanswered = []
        answered_and_omitted = []
        for item in responses:
            if not isinstance(item, dict):
                continue
            answer = item.get("answer", "")
            omit = item.get("omit") is True
            question_id = str(item.get("question_id", ""))
            if isinstance(answer, str) and not answer.strip() and not omit:
                unanswered.append(labels.get(question_id, question_id or "Unknown item"))
            if isinstance(answer, str) and answer.strip() and omit:
                answered_and_omitted.append(labels.get(question_id, question_id or "Unknown item"))
        if unanswered:
            raise ValueError(
                "Answer or explicitly omit every remaining item before generating the discharge "
                f"document. Needs attention: {', '.join(unanswered)}."
            )
        if answered_and_omitted:
            raise ValueError(
                "An item cannot be answered and omitted at the same time. Review: "
                f"{', '.join(answered_and_omitted)}."
            )
    try:
        parsed = ClarificationSubmission.model_validate(raw)
    except (ValueError, TypeError) as exc:
        raise ValueError(
            "Review each remaining item and either answer it or explicitly omit it."
        ) from exc
    expected = [item["question_id"] for item in questionnaire.get("questions", [])]
    received = [item.question_id for item in parsed.responses]
    if len(received) != len(set(received)):
        raise ValueError("Each clarification question may be submitted only once.")
    if set(received) != set(expected):
        missing = sorted(set(expected) - set(received))
        unknown = sorted(set(received) - set(expected))
        missing_labels = [labels.get(item, item) for item in missing]
        raise ValueError(
            "Complete every remaining item before generating the discharge document. "
            f"Missing: {', '.join(missing_labels) or 'none'}. "
            f"Unknown question IDs: {', '.join(unknown) or 'none'}."
        )
    return [item.model_dump(mode="json") for item in parsed.responses]


def validate_policy_conflict_submission(conflicts: list[dict], edited_value: str) -> list[dict]:
    try:
        raw = json.loads(edited_value)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError("The policy-conflict response must be valid JSON.") from exc
    try:
        return validate_policy_resolutions(conflicts, raw)
    except (ValueError, TypeError) as exc:
        raise ValueError(
            "Select one displayed policy or enter approved custom direction for every conflict."
        ) from exc


def default_policy_resolution(conflict: dict) -> dict:
    """Return a visible, valid resolution for explicit human confirmation."""
    prior = conflict.get("prior_case_recommendation") or {}
    allowed_citations = {
        option.get("citation_key", "") for option in conflict.get("options", [])
    }
    if (
        prior.get("selection_type") == "policy"
        and prior.get("selected_citation") in allowed_citations
    ):
        return {
            "conflict_id": conflict["conflict_id"],
            "selection_type": "policy",
            "selected_citation": prior["selected_citation"],
            "selected_best_practice_id": "",
            "custom_response": "",
        }
    if (
        prior.get("selection_type") == "custom"
        and str(prior.get("custom_response", "")).strip()
    ):
        return {
            "conflict_id": conflict["conflict_id"],
            "selection_type": "custom",
            "selected_citation": "",
            "selected_best_practice_id": "",
            "custom_response": prior["custom_response"].strip(),
        }
    best_practices = conflict.get("best_practices", [])
    if best_practices:
        return {
            "conflict_id": conflict["conflict_id"],
            "selection_type": "best_practice",
            "selected_citation": "",
            "selected_best_practice_id": best_practices[0]["best_practice_id"],
            "custom_response": "",
        }
    options = conflict.get("options", [])
    if not options:
        raise ValueError("A policy conflict must contain at least one displayed option.")
    return {
        "conflict_id": conflict["conflict_id"],
        "selection_type": "policy",
        "selected_citation": options[0]["citation_key"],
        "selected_best_practice_id": "",
        "custom_response": "",
    }


def _review_policy_conflicts_node():
    def review(state: WorkflowState) -> dict:
        conflicts = state["policy_conflicts"]
        default_resolutions = [default_policy_resolution(item) for item in conflicts]
        defaults_by_conflict = {
            item["conflict_id"]: item for item in default_resolutions
        }
        displayed_conflicts = [
            {**item, "default_resolution": defaults_by_conflict[item["conflict_id"]]}
            for item in conflicts
        ]
        usage = {
            "role": "deterministic_policy_review",
            "model": "deterministic-code",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "context_window": 1,
        }
        decision = interrupt(
            {
                "checkpoint": "policy_conflicts",
                "question": (
                    "Potentially conflicting policies require a human decision. Select a "
                    "displayed policy or enter approved custom direction."
                ),
                "editable_value": json.dumps({"resolutions": default_resolutions}, indent=2),
                "value_type": "policy_conflicts",
                "conflicts": displayed_conflicts,
                "evidence_sufficiency": state["evidence_sufficiency"],
                "role": usage["role"],
                "model": usage["model"],
                "usage": usage,
                "token_usage_history": state.get("token_usage_history", []),
                "mcp_discovery": state.get("mcp_discovery"),
                "mcp_call_history": state.get("mcp_call_history", []),
            },
            response_schema=ReviewDecision,
        )
        resolutions = validate_policy_conflict_submission(conflicts, decision.edited_value)
        if decision.automatic:
            # Nobody decided this, so it is never stored as a precedent for another case.
            resolutions = [{**item, "automatic": True} for item in resolutions]
            record_audit(
                event_type="workflow.policy_conflict_defaulted",
                actor_id=state["actor_id"],
                roles=state["actor_roles"],
                patient_id=state["patient_id"],
                outcome="allowed",
                trace_id=state["workflow_id"],
                reason="An automatic run used a listed policy. A clinician must confirm it.",
                metadata={"conflict_ids": [item["conflict_id"] for item in resolutions]},
            )
            return {"policy_conflict_resolutions": resolutions, "status": "running"}
        patient_context = confirmed_patient_context(state["clinical_tool_results"])
        store_policy_feedback(
            workflow=WorkflowRun.objects.get(pk=state["workflow_id"]),
            actor_roles=state["actor_roles"],
            conflicts=conflicts,
            resolutions=resolutions,
            patient_context=patient_context,
        )
        reusable = "administrator" in state["actor_roles"] or "admin" in state["actor_roles"]
        record_audit(
            event_type="workflow.policy_conflict_resolved",
            actor_id=state["actor_id"],
            roles=state["actor_roles"],
            patient_id=state["patient_id"],
            outcome="allowed",
            trace_id=state["workflow_id"],
            reason=(
                "Human resolved the displayed policy conflict; reusable precedent "
                + ("approved." if reusable else "not approved for this role.")
            ),
            metadata={
                "conflict_ids": [item["conflict_id"] for item in resolutions],
                "approved_for_reuse": reusable,
            },
        )
        return {"policy_conflict_resolutions": resolutions, "status": "running"}

    return review


def _review_questions_node():
    def review(state: WorkflowState) -> dict:
        questionnaire = state["discharge_questionnaire"]
        default = {
            "responses": [
                {"question_id": item["question_id"], "answer": "", "omit": True}
                for item in questionnaire.get("questions", [])
            ]
        }
        usage = state["last_model_usage"]
        decision = interrupt(
            {
                "checkpoint": "discharge_questions",
                "question": questionnaire["introduction"],
                "editable_value": json.dumps(default, indent=2),
                "value_type": "questions",
                "questions": questionnaire.get("questions", []),
                "role": usage["role"],
                "model": usage["model"],
                "usage": usage,
                "token_usage_history": state.get("token_usage_history", []),
                "mcp_discovery": state.get("mcp_discovery"),
                "mcp_call_history": state.get("mcp_call_history", []),
            },
            response_schema=ReviewDecision,
        )
        responses = validate_clarification_submission(questionnaire, decision.edited_value)
        return {"clarification_responses": responses, "status": "running"}

    return review


def _model_update(result) -> dict:
    usage = result.usage.model_dump(mode="json")
    return {
        "current_role": result.role,
        "current_model": result.model,
        "last_model_usage": usage,
        "token_usage_history": [
            *(item.model_dump(mode="json") for item in result.other_usages),
            usage,
        ],
        "status": "running",
    }


def open_slot_counts(tool_results: dict) -> list[dict]:
    """Say how many slots are open, not when: a person books, and models kept choosing one."""
    return [
        {
            "specialty": result["data"].get("specialty"),
            "open_slots": len(result["data"].get("slots", [])),
        }
        for result in tool_results.get("appointment_availability", [])
        if result.get("ok") and result.get("data")
    ]


def confirmed_patient_context(tool_results: dict) -> dict:
    """Project successful typed tool results into the facts later roles may rely on."""
    summary_result = tool_results.get("patient_summary", {})
    allergy_result = tool_results.get("medication_allergies", {})
    followup_result = tool_results.get("required_followups", {})
    summary = summary_result.get("data") if summary_result.get("ok") else None
    allergies = allergy_result.get("data") if allergy_result.get("ok") else None
    medication_check = tool_results.get("medication_safety", {})
    followups = followup_result.get("data") if followup_result.get("ok") else None
    return {
        "patient_summary": current_record(summary),
        "patient_age": (tool_results.get("record_check", {}).get("data") or {}).get("patient_age"),
        "medication_allergy_check": allergies,
        "medication_safety_check": medication_check.get("data"),
        "record_discrepancies": (tool_results.get("record_check", {}).get("data") or {}).get(
            "discrepancies", []
        ),
        **{
            key: (tool_results.get("record_check", {}).get("data") or {}).get(key, [])
            for key in FACT_KEYS
        },
        "scheduled_followups": [
            item for item in (followups or {}).get("followups", []) if item["status"] == "scheduled"
        ],
        "missing_followups": [
            item for item in (followups or {}).get("followups", []) if item["status"] == "missing"
        ],
        "appointment_availability": open_slot_counts(tool_results),
        "tool_failures": {
            name: result.get("error")
            for name, result in tool_results.items()
            if isinstance(result, dict) and result.get("ok") is False
        },
    }


def policy_passages(state: WorkflowState) -> list[dict]:
    """The policy text behind the approved evidence. A summary alone loses exact conditions."""
    return [
        {key: item[key] for key in ("citation_key", "section_title", "content")}
        for item in state.get("retrieved_evidence", [])
    ]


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
    if patient_summary and (
        patient_summary.get("active_medications") or patient_summary.get("medications")
    ):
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
    self_check_budget = WorkflowBudget(
        max_model_calls=settings.COST_SELF_CHECK_MAX_MODEL_CALLS,
        max_total_tokens=settings.COST_SELF_CHECK_MAX_TOTAL_TOKENS,
        max_estimated_cost_usd=settings.COST_SELF_CHECK_MAX_USD,
    )
    prompt_cache = get_prompt_cache()

    def check_budget(budget: WorkflowBudget, usages: list[dict], decision, *prompts) -> float:
        return budget.check(
            prior_calls=sum(not item.get("cache_hit", False) for item in usages),
            prior_tokens=sum(item.get("total_tokens", 0) for item in usages),
            prior_cost_usd=sum(
                max(
                    item.get("estimated_cost_usd", 0),
                    item.get("budget_estimate_usd", 0),
                )
                for item in usages
            ),
            estimated_input_tokens=estimate_tokens(*prompts),
            decision=decision,
            flash_input_per_million=settings.COST_FLASH_INPUT_PER_MILLION,
            strong_input_per_million=settings.COST_STRONG_INPUT_PER_MILLION,
        )

    def describe(model_span, state: WorkflowState, role: str, result, decision) -> None:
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
            purpose=result.usage.purpose,
            **genai_attributes(
                role=role,
                requested_model=getattr(model_client, "model", decision.model),
                workflow_id=state["workflow_id"],
                result=result,
            ),
        )

    def log_inference(state: WorkflowState, role: str, result, kwargs: dict, **extra):
        return record_inference(
            workflow_id=state["workflow_id"],
            role=role,
            system_prompt=kwargs["system_prompt"],
            user_prompt=kwargs["user_prompt"],
            allowed_citations=kwargs.get("allowed_citations"),
            result=result,
            patient_id=state["patient_id"],
            tool_results=state.get("clinical_tool_results"),
            **extra,
        )

    def extra_call(
        state, role: str, purpose: str, extra_usages: list[dict], prompts, invoke, record=None
    ):
        """One self-check or retry call, counted against the self-check budget."""
        decision = routing_policy.route(ROLE_TASKS[role])
        estimate = check_budget(self_check_budget, extra_usages, decision, *prompts)
        with span("model call", run_type="llm", metadata={"role": role}) as model_span:
            value, result = invoke()
            usage = result.usage.model_copy(
                update={
                    "route_target": decision.target.value,
                    "budget_estimate_usd": estimate,
                    "purpose": purpose,
                }
            )
            result = result.model_copy(update={"usage": usage})
            extra_usages.append(usage.model_dump(mode="json"))
            describe(model_span, state, role, result, decision)
            if value is not None:
                model_span.set(
                    **{
                        "gen_ai.evaluation.name": "self_check",
                        "gen_ai.evaluation.score.label": (
                            "correct" if value.correct else "incorrect"
                        ),
                    }
                )
            if record is not None:
                record(result)
        return value, result

    def self_check_and_retry(state: WorkflowState, role: str, result, log, kwargs: dict):
        """Let the model judge its answer and answer once more when it finds a problem.

        The first answer already passed the schema and citation checks, so any failure or
        exhausted budget here keeps it."""
        extra_usages = [
            item
            for item in state.get("token_usage_history", [])
            if item.get("purpose", "workflow") != "workflow"
        ]
        system_prompt, user_prompt = kwargs["system_prompt"], kwargs["user_prompt"]
        spent = []
        try:
            verdict, checked = extra_call(
                state,
                SELF_CHECK_ROLE,
                "self_check",
                extra_usages,
                # The check resends the instructions, the input and the answer.
                (system_prompt, user_prompt, json.dumps(result.output)),
                lambda: run_check(
                    model_client,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    output=result.output,
                ),
            )
            spent.append(checked.usage)
            if log is not None:
                set_self_check(log, correct=verdict.correct, issues=verdict.issues)
            if verdict.correct:
                return result.model_copy(update={"other_usages": spent})
            second_prompt = retry_prompt(
                user_prompt=user_prompt, output=result.output, issues=verdict.issues
            )
            _, retried = extra_call(
                state,
                role,
                "retry",
                extra_usages,
                (system_prompt, second_prompt),
                lambda: (
                    None,
                    model_client.generate(role=role, **{**kwargs, "user_prompt": second_prompt}),
                ),
                # Logged against the original prompt: the input this answer should be learnt for.
                record=lambda answer: log_inference(
                    state,
                    role,
                    answer,
                    kwargs,
                    kind="self_check_retry",
                    parent=log,
                ),
            )
        except (CostLimitExceeded, WorkflowModelError) as exc:
            inference_logger.warning("Self-check for %s stopped: %s", role, type(exc).__name__)
            return result.model_copy(update={"other_usages": spent})
        # The first answer keeps its place in the workflow budget; the retry has its own.
        return retried.model_copy(update={"other_usages": [result.usage, *spent]})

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
        budget_estimate = check_budget(
            workflow_budget,
            [
                item
                for item in state.get("token_usage_history", [])
                if item.get("purpose", "workflow") == "workflow"
            ],
            decision,
            kwargs["system_prompt"],
            kwargs["user_prompt"],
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
                        "purpose": "workflow",
                    }
                )
                result = cached.model_copy(update={"model": usage.model, "usage": usage})
            else:
                # The client sets the timeout and retries (model.with_retries). There is no fallback
                # model on purpose: a failed step stops the workflow instead of answering from a
                # model the release gate has not evaluated.
                # redredoak: ignore[AI009]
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
            describe(model_span, state, role, result, decision)
            log = log_inference(state, role, result, kwargs, kind="workflow")
        if cached is None:
            if settings.INFERENCE_SELF_CHECK and role not in NOT_SELF_CHECKED:
                result = self_check_and_retry(state, role, result, log, kwargs)
            prompt_cache.put(cache_key, result.model_copy(update={"other_usages": []}))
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
        # Only fixed rules read the patient here, to choose policies. The model in this step still
        # sees policies alone, and no patient detail enters a search query.
        profile = mcp_client.call(
            "get_patient_summary", {"patient_id": state["patient_id"]}, context
        )
        summary = (profile.result.data or {}) if profile.result.ok else {}
        today = date.today()
        excluded = excluded_policies(summary, today)
        topics = policy_topics(summary, state["request"], today)
        explicit_policy_ids = list(
            dict.fromkeys(
                re.findall(
                    r"\b[A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+\b",
                    state["request"],
                )
            )
        )[: settings.COST_MAX_RETRIEVED_CHUNKS]
        cache_hit = retrieval_cache_is_warm()
        embedding_cache = get_embedding_cache()
        prior_embedding_hits = embedding_cache.hits
        embedding_cache.embed(query)
        with span(
            "retrieve", run_type="retriever", metadata={"cache_hit": cache_hit}
        ) as retrieval_span:
            tool_result = search_policies(
                {
                    "query": query,
                    # Room to replace passages that do not apply at this patient's age
                    # and title pages, which hold no rule.
                    "top_k": min(settings.COST_MAX_RETRIEVED_CHUNKS + 6, 10),
                },
                context,
            )
            base_matches = [
                item
                for item in (tool_result.data["matches"] if tool_result.ok else [])
                if item["document_id"] not in excluded
                and "**Document ID:**" not in item["content"]
                and not out_of_scope(item, summary, state["request"])
            ]
            targeted_matches = []
            targeted_results = []
            for document_id in explicit_policy_ids:
                targeted_result = search_policies(
                    {
                        "query": f"{document_id} {state['request']}",
                        "top_k": settings.COST_MAX_RETRIEVED_CHUNKS,
                    },
                    context,
                )
                targeted_results.append(targeted_result)
                candidates = [
                    item
                    for item in (
                        targeted_result.data["matches"] if targeted_result.ok else []
                    )
                    if item["document_id"].casefold() == document_id.casefold()
                ]
                preferred = next(
                    (
                        item
                        for item in candidates
                        if item["content"].lstrip().startswith("## ")
                    ),
                    candidates[0] if candidates else None,
                )
                if preferred:
                    targeted_matches.append(preferred)

            matches = list(targeted_matches)
            seen = {
                (item["citation_key"], item["content"].strip()) for item in matches
            }
            for item in deduplicate_evidence(
                base_matches,
                limit=settings.COST_MAX_RETRIEVED_CHUNKS,
            ):
                key = (item["citation_key"], item["content"].strip())
                if key in seen:
                    continue
                matches.append(item)
                seen.add(key)
                if len(matches) >= settings.COST_MAX_RETRIEVED_CHUNKS:
                    break
            matches = matches[: settings.COST_MAX_RETRIEVED_CHUNKS]
            patient_policy_ids = []
            # The search above also checked that this user may read policies.
            for topic in topics if tool_result.ok else ():
                if len(patient_policy_ids) >= settings.COST_MAX_PATIENT_POLICY_CHUNKS:
                    break
                section = find_section(topic.document_id, topic.section)
                if section is None:
                    continue
                key = (section.citation_key, section.content.strip())
                if key not in {(item["citation_key"], item["content"].strip()) for item in matches}:
                    matches.append(
                        {
                            "citation_key": section.citation_key,
                            "document_id": section.document_id,
                            "document_title": section.document_title,
                            "section_title": section.section_title,
                            "content": section.content,
                            "score": 0.0,
                            "added_by_rule": True,
                        }
                    )
                    patient_policy_ids.append(topic.document_id)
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
                explicit_policy_ids=explicit_policy_ids,
                patient_policy_ids=patient_policy_ids,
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
                        "ok": tool_result.ok or any(item.ok for item in targeted_results),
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
                    "arguments": {
                        "query": query,
                        "explicit_policy_ids": explicit_policy_ids,
                        "patient_policy_ids": patient_policy_ids,
                        "top_k": settings.COST_MAX_RETRIEVED_CHUNKS,
                    },
                    "ok": tool_result.ok,
                }
            ],
            "retrieved_sources": sorted({match["document_id"] for match in matches}),
            "retrieved_passages": [match["content"] for match in matches],
            "retrieved_evidence": matches,
            **_model_update(result),
        }

    def plan_call(state: WorkflowState, tool_results: dict, **revision) -> tuple[dict, object]:
        allowed = set(state["evidence_research"]["allowed_citations"])
        medication_check = tool_results.get("medication_safety", {}).get("data")
        record_check = tool_results.get("record_check", {}).get("data") or {}
        fixed = tool_results.get("standard_actions", {}).get("data") or []
        if revision:
            fixed = approved_standard_actions(
                revision["current_operations_plan"],
                visits=not revision.get("human_policy_resolutions"),
            )
        result = model_call(
            state=state,
            role="care_operations",
            system_prompt=ROLE_PROMPTS["care_operations"],
            user_prompt=json.dumps(
                {
                    "approved_request": state["request"],
                    "approved_evidence": state["evidence_research"],
                    "policy_passages": policy_passages(state),
                    "patient_age": record_check.get("patient_age"),
                    "typed_tool_results": compact_tool_results(
                        {
                            key: (
                                {**value, "data": current_record(value.get("data"))}
                                if key == "patient_summary"
                                else value
                            )
                            for key, value in tool_results.items()
                            if key
                            not in {
                                "medication_safety",
                                "record_check",
                                "appointment_availability",
                                "standard_actions",
                            }
                        }
                    ),
                    "appointment_availability": open_slot_counts(tool_results),
                    "medication_safety_check": medication_check,
                    "record_discrepancies": record_check.get("discrepancies", []),
                    **{key: record_check.get(key, []) for key in FACT_KEYS},
                    "standard_actions": [
                        {key: item[key] for key in ("rule_id", "action")} for item in fixed
                    ],
                    **revision,
                    "allowed_citations": sorted(allowed),
                },
                indent=2,
            ),
            output_model=OperationsPlan,
            allowed_citations=allowed,
        )
        plan = merge_medication_flags(
            result.output, medication_check, state.get("retrieved_evidence", [])
        )
        summary = tool_results.get("patient_summary", {}).get("data") or {}
        return merge_standard_actions(plan, fixed, summary, state["request"]), result

    def revise_plan_node(state: WorkflowState) -> dict:
        """Apply the human-approved safety corrections once, using the same tool results."""
        review = state["safety_review"]
        plan, result = plan_call(
            state,
            state["clinical_tool_results"],
            current_operations_plan=state["operations_plan"],
            safety_corrections={
                key: review[key] for key in ("concerns", "unsupported_claims", "required_changes")
            },
            human_policy_resolutions=state.get("policy_conflict_resolutions", []),
        )
        return {
            "operations_plan": plan,
            "plan_revisions": state.get("plan_revisions", 0) + 1,
            **_model_update(result),
        }

    def route_after_plan_review(state: WorkflowState) -> str:
        # A revised plan keeps the policy decisions already made and goes straight to safety.
        return "safety_reviewer" if state.get("plan_revisions") else "governance_gate"

    def route_after_safety_review(state: WorkflowState) -> str:
        review = state["safety_review"]
        needs_revision = not review["safe_to_draft"] and review["required_changes"]
        # One revision only: what is still open then goes to the clinician as questions.
        if needs_revision and not state.get("plan_revisions"):
            return "revise_operations_plan"
        return "clarification_coordinator"

    def operations_node(state: WorkflowState) -> dict:
        context = ToolContext(
            actor_id=state["actor_id"],
            roles=frozenset(state["actor_roles"]),
            request_id=state["workflow_id"],
            authorized_patient_ids=frozenset({state["patient_id"]}),
            correlation_id=str(current_correlation_id()),
        )
        discovery_error = None
        try:
            discovery = mcp_client.discover(context)
        except (MCPClientConnectionError, TimeoutError):
            discovery_error = (
                "The healthcare operations MCP server is unavailable. Start the separate MCP "
                "service and retry this workflow if patient-specific tool data is required."
            )
            discovery = MCPDiscoveryResult(
                server_name=None,
                server_version=None,
                protocol_version=None,
                transport=getattr(mcp_client, "transport", "streamable-http"),
                connection_attempts=max(
                    int(getattr(mcp_client, "max_connection_attempts", 1)), 1
                ),
                reconnects=max(
                    int(getattr(mcp_client, "max_connection_attempts", 1)) - 1, 0
                ),
                tools=[],
            )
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
        summary_result = tool_results["patient_summary"]
        if summary_result.get("ok"):
            tool_results["medication_safety"] = {
                "ok": True,
                "data": check_medications(summary_result["data"]),
            }
            tool_results["record_check"] = {
                "ok": True,
                "data": {
                    "discrepancies": record_discrepancies(summary_result["data"], date.today()),
                    "patient_age": describe_age(summary_result["data"], date.today()),
                    **discharge_facts(summary_result["data"], state["request"], date.today()),
                },
            }
            tool_results["standard_actions"] = {
                "ok": True,
                "data": standard_actions(
                    summary_result["data"],
                    state["request"],
                    (followup_result.data or {}).get("followups", []) if followup_result.ok else [],
                    set(state["evidence_research"]["allowed_citations"]),
                    date.today(),
                ),
            }
        plan, result = plan_call(state, tool_results)
        return {
            "operations_plan": plan,
            "clinical_tool_results": tool_results,
            "mcp_discovery": discovery.model_dump(mode="json"),
            "mcp_call_history": mcp_history,
            "tool_trace": tool_trace,
            "errors": [discovery_error] if discovery_error else [],
            **_model_update(result),
        }

    def governance_node(state: WorkflowState) -> dict:
        matches = state.get("retrieved_evidence", [])
        tool_results = state["clinical_tool_results"]
        report = build_evidence_sufficiency(matches=matches, tool_results=tool_results)
        patient_context = confirmed_patient_context(tool_results)
        patient_summary = patient_context.get("patient_summary") or {}
        conflicts = detect_policy_conflicts(
            # The adult discharge policy says itself that condition-specific guidance comes first,
            # so its general follow-up rule never conflicts with a specialist policy.
            matches=[
                item
                for item in matches
                if not (item.get("added_by_rule") and item["document_id"] == ADULT_DISCHARGE)
            ],
            conditions=patient_summary.get("conditions", []),
        )
        best_practice_history = []
        best_practice_trace = []
        if conflicts:
            context = ToolContext(
                actor_id=state["actor_id"],
                roles=frozenset(state["actor_roles"]),
                request_id=state["workflow_id"],
                authorized_patient_ids=frozenset({state["patient_id"]}),
                correlation_id=str(current_correlation_id()),
            )
            for conflict in conflicts:
                with span(
                    "best practice retrieval",
                    run_type="tool",
                    metadata={"topic": conflict["topic"]},
                ) as retrieval_span:
                    outcome = mcp_client.call(
                        "search_best_practices",
                        {"topic": conflict["topic"]},
                        context,
                    )
                    retrieval_span.set(ok=outcome.result.ok)
                best_practice_history.append(outcome.telemetry.model_dump(mode="json"))
                best_practice_trace.append(
                    {
                        "name": "search_best_practices",
                        "arguments": {"topic": conflict["topic"]},
                        "ok": outcome.result.ok,
                    }
                )
                candidates = outcome.result.data.get("matches", []) if outcome.result.ok else []
                # The FHIR store can be written outside this app; re-screen what comes back.
                candidates = [
                    candidate
                    for candidate in candidates
                    if scan_untrusted_document(json.dumps(candidate, sort_keys=True)).safe
                ]
                conflict_citations = {
                    option["citation_key"] for option in conflict["options"]
                }
                conflict["best_practices"] = [
                    {
                        **candidate,
                        "match_reason": (
                            "Same policy-conflict signature"
                            if candidate["conflict_signature"] == conflict["conflict_id"]
                            else "Same conflict topic with overlapping source policies"
                        ),
                    }
                    for candidate in candidates
                    if candidate["conflict_signature"] == conflict["conflict_id"]
                    or conflict_citations.intersection(candidate["source_policy_citations"])
                ][:5]
        return {
            "evidence_sufficiency": report,
            "policy_conflicts": conflicts,
            "policy_conflict_resolutions": [],
            "best_practice_proposals": {},
            "best_practice_save_results": [],
            "mcp_call_history": best_practice_history,
            "tool_trace": best_practice_trace,
            "status": "running",
        }

    def route_policy_review(state: WorkflowState) -> str:
        return "review_policy_conflicts" if state.get("policy_conflicts") else "safety_reviewer"

    def route_after_policy_resolution(state: WorkflowState) -> str:
        is_admin = "administrator" in state["actor_roles"] or "admin" in state["actor_roles"]
        has_custom_resolution = any(
            item["selection_type"] == "custom"
            for item in state.get("policy_conflict_resolutions", [])
        )
        return "best_practice_writer" if is_admin and has_custom_resolution else "safety_reviewer"

    def best_practice_node(state: WorkflowState) -> dict:
        custom_resolutions = [
            item
            for item in state["policy_conflict_resolutions"]
            if item["selection_type"] == "custom"
        ]
        custom_ids = {item["conflict_id"] for item in custom_resolutions}
        conflicts = [
            item for item in state["policy_conflicts"] if item["conflict_id"] in custom_ids
        ]
        allowed = {
            option["citation_key"]
            for conflict in conflicts
            for option in conflict["options"]
        }
        patient_context = confirmed_patient_context(state["clinical_tool_results"])
        patient_summary = patient_context.get("patient_summary") or {}
        conditions = patient_summary.get("conditions", [])
        result = model_call(
            state=state,
            role="best_practice_writer",
            system_prompt=ROLE_PROMPTS["best_practice_writer"],
            user_prompt=json.dumps(
                {
                    "policy_conflicts": conflicts,
                    "administrator_custom_resolutions": custom_resolutions,
                    "generalized_applicability_conditions": conditions,
                    "allowed_citations": sorted(allowed),
                    "instruction": (
                        "Draft one generalized best practice per custom resolution. Exclude "
                        "patient identity and preserve the exact conflict_id and citations."
                    ),
                },
                indent=2,
            ),
            output_model=BestPracticeProposalSet,
            allowed_citations=allowed,
        )
        proposals = result.output["proposals"]
        if {item["conflict_id"] for item in proposals} != custom_ids:
            raise ValueError("Gemini must return exactly one proposal per custom resolution.")
        assert_best_practice_deidentified(
            proposals,
            forbidden_values=[
                state["patient_id"],
                str(patient_summary.get("full_name", "")),
                str(patient_summary.get("birth_date", "")),
            ],
        )
        return {"best_practice_proposals": result.output, **_model_update(result)}

    def persist_best_practices_node(state: WorkflowState) -> dict:
        context = ToolContext(
            actor_id=state["actor_id"],
            roles=frozenset(state["actor_roles"]),
            request_id=state["workflow_id"],
            confirmed_actions=frozenset({"save_best_practice"}),
            authorized_patient_ids=frozenset({state["patient_id"]}),
            correlation_id=str(current_correlation_id()),
        )
        results = []
        history = []
        traces = []
        errors = []
        for proposal in state["best_practice_proposals"]["proposals"]:
            # Stored guidance is reused in later workflows: screen the final, human-edited text.
            text = json.dumps(proposal, sort_keys=True)
            scan = scan_untrusted_document(text)
            if not scan.safe:
                raise ValueError(
                    "Best practice withheld: it contains prompt-injection indicators ("
                    + ", ".join(scan.matches)
                    + ")."
                )
            require_no_sensitive_data(text)
        for proposal in state["best_practice_proposals"]["proposals"]:
            arguments = {
                "best_practice": {
                    "idempotency_key": (
                        f"workflow:{state['workflow_id']}:best-practice:"
                        f"{proposal['conflict_id']}"
                    ),
                    "topic": proposal["topic"],
                    "conflict_signature": proposal["conflict_id"],
                    "title": proposal["title"],
                    "summary": proposal["summary"],
                    "recommendation": proposal["recommendation"],
                    "rationale": proposal["rationale"],
                    "applicability_conditions": proposal["applicability_conditions"],
                    "source_policy_citations": proposal["citations"],
                    "generated_by_model": state["current_model"],
                }
            }
            with span(
                "best practice persistence",
                run_type="tool",
                metadata={"conflict_id": proposal["conflict_id"]},
            ) as persistence_span:
                outcome = mcp_client.call("save_best_practice", arguments, context)
                persistence_span.set(ok=outcome.result.ok)
            history.append(outcome.telemetry.model_dump(mode="json"))
            traces.append(
                {
                    "name": "save_best_practice",
                    "arguments": {
                        "conflict_id": proposal["conflict_id"],
                        "idempotency_key": arguments["best_practice"]["idempotency_key"],
                    },
                    "ok": outcome.result.ok,
                }
            )
            if outcome.result.ok:
                results.append(outcome.result.data)
                record_audit(
                    event_type="workflow.best_practice_stored",
                    actor_id=state["actor_id"],
                    roles=state["actor_roles"],
                    patient_id=state["patient_id"],
                    outcome="allowed",
                    trace_id=state["workflow_id"],
                    reason="Administrator approved a generalized FHIR best practice.",
                    metadata={
                        "best_practice_id": outcome.result.data["best_practice"][
                            "best_practice_id"
                        ],
                        "conflict_id": proposal["conflict_id"],
                    },
                )
            else:
                errors.append(
                    "save_best_practice: "
                    + (outcome.result.error.message if outcome.result.error else "unknown error")
                )
        return {
            "best_practice_save_results": results,
            "mcp_call_history": history,
            "tool_trace": traces,
            "errors": errors,
            "status": "running",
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
                        "policy_passages": policy_passages(state),
                        "approved_operations_plan": {
                            **state["operations_plan"],
                            "actions": [
                                {"number": number, **action}
                                for number, action in enumerate(
                                    state["operations_plan"]["actions"], start=1
                                )
                            ],
                        },
                        "evidence_sufficiency": state["evidence_sufficiency"],
                        "policy_conflicts": state.get("policy_conflicts", []),
                        "human_policy_resolutions": state.get(
                            "policy_conflict_resolutions", []
                        ),
                        "approved_best_practice_proposals": state.get(
                            "best_practice_proposals", {}
                        ),
                        "best_practice_storage_results": state.get(
                            "best_practice_save_results", []
                        ),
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
        review = dict(result.output)
        # An open correction always counts, whatever the model concluded from it.
        if review["unsupported_claims"] or review["required_changes"]:
            review["safe_to_draft"] = False
        return {"safety_review": review, **_model_update(result)}

    def clarification_node(state: WorkflowState) -> dict:
        allowed = set(state["evidence_research"]["allowed_citations"])
        confirmed_context = confirmed_patient_context(state["clinical_tool_results"])
        result = model_call(
            state=state,
            role="clarification_coordinator",
            system_prompt=ROLE_PROMPTS["clarification_coordinator"],
            user_prompt=json.dumps(
                {
                    "approved_request": state["request"],
                    "approved_evidence": state["evidence_research"],
                    "approved_operations_plan": state["operations_plan"],
                    "approved_safety_review": state["safety_review"],
                    "evidence_sufficiency": state["evidence_sufficiency"],
                    "human_policy_resolutions": state.get(
                        "policy_conflict_resolutions", []
                    ),
                    "approved_best_practice_proposals": state.get(
                        "best_practice_proposals", {}
                    ),
                    "confirmed_patient_context": confirmed_context,
                    "instruction": "Ask only for material facts that remain unresolved.",
                    "allowed_citations": sorted(allowed),
                },
                indent=2,
            ),
            output_model=DischargeQuestionnaire,
        )
        questionnaire = dict(result.output)
        existing_ids = {item["question_id"] for item in questionnaire["questions"]}
        deterministic_questions = [
            item
            for item in evidence_gap_questions(state["evidence_sufficiency"])
            if item["question_id"] not in existing_ids
        ]
        questionnaire["questions"] = (
            questionnaire["questions"] + deterministic_questions
        )[:12]
        return {"discharge_questionnaire": questionnaire, **_model_update(result)}

    def document_writer_node(state: WorkflowState) -> dict:
        allowed = set(state["evidence_research"]["allowed_citations"])
        confirmed_context = confirmed_patient_context(state["clinical_tool_results"])
        run = WorkflowRun.objects.get(pk=state["workflow_id"])
        fixed_sections = document_sections(
            state["operations_plan"],
            confirmed_context,
            state["request"],
            human_decision=bool(state.get("policy_conflict_resolutions")),
        )
        result = model_call(
            state=state,
            role="discharge_document_writer",
            system_prompt=ROLE_PROMPTS["discharge_document_writer"],
            user_prompt=json.dumps(
                {
                    "approved_request": state["request"],
                    "approved_evidence": state["evidence_research"],
                    "policy_passages": policy_passages(state),
                    "approved_operations_plan": state["operations_plan"],
                    "approved_safety_review": state["safety_review"],
                    "evidence_sufficiency": state["evidence_sufficiency"],
                    "policy_conflicts": state.get("policy_conflicts", []),
                    "human_policy_resolutions": state.get(
                        "policy_conflict_resolutions", []
                    ),
                    "approved_best_practice_proposals": state.get(
                        "best_practice_proposals", {}
                    ),
                    "best_practice_storage_results": state.get(
                        "best_practice_save_results", []
                    ),
                    "confirmed_patient_context": confirmed_context,
                    "clarification_questions": state["discharge_questionnaire"]["questions"],
                    "human_responses": state["clarification_responses"],
                    "sections_already_written_do_not_write": [
                        item["heading"] for item in fixed_sections
                    ],
                    "allowed_citations": sorted(allowed),
                },
                indent=2,
            ),
            output_model=DischargeDocumentDraft,
            allowed_citations=allowed,
        )
        resolutions = state.get("policy_conflict_resolutions", [])
        notes = decision_support_notes(
            state.get("policy_conflicts", []),
            [item for item in resolutions if not item.get("automatic")],
        )
        notes += [
            f"Two policies conflict. {item['selected_citation']} was used automatically because "
            "it has the shortest follow-up window. A clinician must confirm it."
            for item in resolutions
            if item.get("automatic")
        ]
        for stored in state.get("best_practice_save_results", []):
            best_practice = stored["best_practice"]
            notes.append(
                "Gemini generated FHIR best practice "
                f"{best_practice['best_practice_id']} from an administrator's corrected policy "
                "conflict; the administrator reviewed and approved it before storage."
            )
        review = state["safety_review"]
        if not review["safe_to_draft"]:
            still_open = [*review["unsupported_claims"], *review["required_changes"]]
            notes.append(
                "The safety review did not approve the plan. A clinician must settle: "
                + (" ".join(still_open) or "the concerns of the safety review.")
            )
        if run.automatic:
            notes.append(
                "This document was made automatically. No person reviewed the plan, the evidence "
                "or the open questions before it was written."
            )
        draft = dict(result.output)
        draft["sections"] = merge_document_sections(
            draft["sections"], fixed_sections, state["request"]
        )
        draft["decision_support_notes"] = [
            *medication_flag_notes(state["operations_plan"]),
            *(f"Record check: {item}" for item in confirmed_context["record_discrepancies"]),
            # The care-team section, which is removed for the patient, already has the planned ones.
            *(
                f"Record check: {item}"
                for item in confirmed_context["patient_circumstances"]
                if item not in {action["action"] for action in state["operations_plan"]["actions"]}
            ),
            *notes,
        ]
        with span("persistence", metadata={"operation": "save_encrypted_discharge_document"}):
            stored = save_document(
                workflow=run,
                actor_id=state["actor_id"],
                draft=draft,
                questionnaire=state["discharge_questionnaire"],
                responses=state["clarification_responses"],
                policy_conflicts=state.get("policy_conflicts", []),
                policy_resolutions=state.get("policy_conflict_resolutions", []),
            )
        return {
            "discharge_document": stored.as_dict(),
            **_model_update(result),
            "status": "completed",
        }

    builder = StateGraph(WorkflowState)

    def add_stage(name: str, node) -> None:
        builder.add_node(name, logged(name, node))

    builder.add_node("review_patient_id", _review_node("patient_id"))
    builder.add_node("review_request", _review_node("request"))
    add_stage("coordinator", coordinator_node)
    builder.add_node("review_coordinator_plan", _review_node("coordinator_plan"))
    add_stage("evidence_researcher", evidence_node)
    builder.add_node("review_evidence_research", _review_node("evidence_research"))
    add_stage("care_operations", operations_node)
    builder.add_node("review_operations_plan", _review_node("operations_plan"))
    add_stage("revise_operations_plan", revise_plan_node)
    add_stage("governance_gate", governance_node)
    builder.add_node("review_policy_conflicts", _review_policy_conflicts_node())
    add_stage("best_practice_writer", best_practice_node)
    builder.add_node(
        "review_best_practice_proposal", _review_node("best_practice_proposal")
    )
    add_stage("persist_best_practices", persist_best_practices_node)
    add_stage("safety_reviewer", safety_node)
    builder.add_node("review_safety_review", _review_node("safety_review"))
    add_stage("clarification_coordinator", clarification_node)
    builder.add_node("review_discharge_questions", _review_questions_node())
    add_stage("discharge_document_writer", document_writer_node)

    builder.add_edge(START, "review_patient_id")
    builder.add_edge("review_patient_id", "review_request")
    builder.add_edge("review_request", "coordinator")
    builder.add_edge("coordinator", "review_coordinator_plan")
    builder.add_edge("review_coordinator_plan", "evidence_researcher")
    builder.add_edge("evidence_researcher", "review_evidence_research")
    builder.add_edge("review_evidence_research", "care_operations")
    builder.add_edge("care_operations", "review_operations_plan")
    builder.add_conditional_edges(
        "review_operations_plan",
        route_after_plan_review,
        {"governance_gate": "governance_gate", "safety_reviewer": "safety_reviewer"},
    )
    builder.add_edge("revise_operations_plan", "review_operations_plan")
    builder.add_conditional_edges(
        "governance_gate",
        route_policy_review,
        {
            "review_policy_conflicts": "review_policy_conflicts",
            "safety_reviewer": "safety_reviewer",
        },
    )
    builder.add_conditional_edges(
        "review_policy_conflicts",
        route_after_policy_resolution,
        {
            "best_practice_writer": "best_practice_writer",
            "safety_reviewer": "safety_reviewer",
        },
    )
    builder.add_edge("best_practice_writer", "review_best_practice_proposal")
    builder.add_edge("review_best_practice_proposal", "persist_best_practices")
    builder.add_edge("persist_best_practices", "safety_reviewer")
    builder.add_edge("safety_reviewer", "review_safety_review")
    builder.add_conditional_edges(
        "review_safety_review",
        route_after_safety_review,
        {
            "revise_operations_plan": "revise_operations_plan",
            "clarification_coordinator": "clarification_coordinator",
        },
    )
    builder.add_edge("clarification_coordinator", "review_discharge_questions")
    builder.add_edge("review_discharge_questions", "discharge_document_writer")
    builder.add_edge("discharge_document_writer", END)
    return builder.compile(checkpointer=checkpointer)


@lru_cache(maxsize=1)
def get_workflow_graph():
    checkpoint_path = Path(settings.CAREPATH_RUNTIME_DIR) / "workflow_checkpoints.sqlite"
    connection = sqlite3.connect(checkpoint_path, check_same_thread=False)
    serde = checkpoint_serializer(settings.CHECKPOINT_ENCRYPTION_KEY_B64)
    saver = SqliteSaver(connection, serde=serde) if serde else SqliteSaver(connection)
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
        retrieved_evidence=[],
        evidence_sufficiency={},
        policy_conflicts=[],
        policy_conflict_resolutions=[],
        best_practice_proposals={},
        best_practice_save_results=[],
        errors=[],
    )
