from __future__ import annotations

import json
import time

from django.db import transaction
from langgraph.types import Command

from carepath.models import AuditEvent, WorkflowRun
from carepath.observability import current_correlation_id, span, workflow_context
from carepath.security.audit import record_audit
from carepath.workflows.activity import record_decision
from carepath.workflows.graph import (
    get_workflow_graph,
    initial_workflow_state,
    validate_clarification_submission,
    validate_policy_conflict_submission,
    validate_review_value,
)
from carepath.workflows.schemas import ModelUsage, WorkflowResponse


class WorkflowBusyError(RuntimeError):
    pass


def _config(run: WorkflowRun) -> dict:
    return {"configurable": {"thread_id": run.thread_id}}


def _project_graph_result(run: WorkflowRun, result: dict) -> WorkflowRun:
    graph = get_workflow_graph()
    state = dict(graph.get_state(_config(run)).values)
    interrupts = result.get("__interrupt__", ())
    checkpoint = interrupts[0].value if interrupts else {}
    usage_data = checkpoint.get("usage") or state.get("last_model_usage")

    run.patient_id = state.get("patient_id", run.patient_id)
    run.request_text = state.get("request", run.request_text)
    # Final human answers are persisted only inside the encrypted document record.
    sensitive_transient_fields = {"clarification_responses", "policy_conflict_resolutions"}
    run.state_json = {
        key: value for key, value in state.items() if key not in sensitive_transient_fields
    }
    run.checkpoint_json = checkpoint
    run.current_role = checkpoint.get("role", state.get("current_role", ""))
    run.current_model = checkpoint.get("model", state.get("current_model", ""))
    if usage_data:
        usage = ModelUsage.model_validate(usage_data)
        run.prompt_tokens = usage.prompt_tokens
        run.completion_tokens = usage.completion_tokens
        run.total_tokens = usage.total_tokens
        run.context_window = usage.context_window
    if checkpoint:
        run.status = WorkflowRun.Status.WAITING
    else:
        run.status = state.get("status", WorkflowRun.Status.COMPLETED)
    run.error_message = "\n".join(state.get("errors", []))
    with span("persistence", metadata={"operation": "workflow_projection"}):
        run.save()
    return run


def create_workflow(
    *,
    patient_id: str,
    request: str,
    actor_id: str,
    actor_roles=frozenset({"clinician"}),
) -> WorkflowRun:
    with span("workflow", metadata={"operation": "create", "patient_id": patient_id}) as root:
        with span("persistence", metadata={"operation": "workflow_create"}):
            run = WorkflowRun.objects.create(
                thread_id="pending",
                correlation_id=current_correlation_id(),
                actor_id=actor_id,
                patient_id=patient_id,
                request_text=request,
                status=WorkflowRun.Status.RUNNING,
            )
            run.thread_id = str(run.id)
            run.save(update_fields=["thread_id", "updated_at"])
        root.set(workflow_id=str(run.id))
        with workflow_context(run.id):
            state = initial_workflow_state(
                workflow_id=str(run.id),
                actor_id=actor_id,
                patient_id=patient_id,
                request=request,
                actor_roles=frozenset(actor_roles),
            )
            result = get_workflow_graph().invoke(state, config=_config(run))
            projected = _project_graph_result(run, result)
            root.set(workflow_status=projected.status)
            return projected


# Storing generalized guidance for other patients is always a person's decision.
NEEDS_A_PERSON = frozenset({"best_practice_proposal"})


def automatic_answer(checkpoint: dict) -> str:
    """What an automatic run submits: every artifact as written, and no invented fact.

    Open questions stay unanswered. For conflicting policies it takes the listed one with the
    shortest follow-up window, never custom direction or an earlier case."""
    if checkpoint["checkpoint"] != "policy_conflicts":
        return checkpoint["editable_value"]

    def last_day(option: dict) -> int:
        window = option.get("day_window")
        return window[1] if window else 10_000

    return json.dumps(
        {
            "resolutions": [
                {
                    "conflict_id": conflict["conflict_id"],
                    "selection_type": "policy",
                    "selected_citation": min(conflict["options"], key=last_day)["citation_key"],
                }
                for conflict in checkpoint["conflicts"]
            ]
        }
    )


def run_automatically(run: WorkflowRun, *, max_seconds: float | None = None) -> WorkflowRun:
    """Take the workflow through every remaining stage without a person.

    The document is still a draft for clinician review and says that nobody reviewed it. With
    max_seconds the run stops between two stages and stays waiting, so a caller with a request
    limit can call again."""
    started = time.monotonic()
    while (
        run.status == WorkflowRun.Status.WAITING
        and run.checkpoint_json["checkpoint"] not in NEEDS_A_PERSON
    ):
        run = resume_workflow(
            run=run,
            edited_value=automatic_answer(run.checkpoint_json),
            confirm_write=True,
            automatic=True,
        )
        if max_seconds is not None and time.monotonic() - started >= max_seconds:
            break
    return run


def resume_workflow(
    *,
    run: WorkflowRun,
    edited_value: str,
    action: str = "continue",
    confirm_write: bool = False,
    automatic: bool = False,
) -> WorkflowRun:
    if action != "continue":
        raise ValueError("Only the 'continue' action is supported.")

    with workflow_context(run.id):
        with span("workflow", metadata={"operation": "resume", "workflow_id": str(run.id)}) as root:
            projected = _resume_workflow(
                run=run,
                edited_value=edited_value,
                action=action,
                confirm_write=confirm_write,
                automatic=automatic,
            )
            root.set(workflow_status=projected.status)
            return projected


def _resume_workflow(*, run, edited_value, action, confirm_write, automatic):

    with transaction.atomic():
        locked = WorkflowRun.objects.select_for_update().get(pk=run.pk)
        if locked.status == WorkflowRun.Status.RUNNING:
            raise WorkflowBusyError("This workflow is already processing a step.")
        if locked.status != WorkflowRun.Status.WAITING:
            raise ValueError(f"Workflow cannot resume from status '{locked.status}'.")
        checkpoint = locked.checkpoint_json.get("checkpoint", "")
        if checkpoint == "discharge_questions":
            validated = validate_clarification_submission(
                locked.state_json.get("discharge_questionnaire", {}), edited_value
            )
        elif checkpoint == "policy_conflicts":
            validated = validate_policy_conflict_submission(
                locked.state_json.get("policy_conflicts", []), edited_value
            )
        else:
            validated = validate_review_value(checkpoint, edited_value)
        if checkpoint == "patient_id" and validated != locked.patient_id:
            record_audit(
                event_type="workflow.patient_id_mutation",
                actor_id=locked.actor_id,
                patient_id=locked.patient_id,
                outcome="denied",
                trace_id=str(locked.id),
                reason="Patient identity is immutable after authorization.",
            )
            raise ValueError(
                "Patient ID is immutable. Start a new authorized workflow to switch patients."
            )
        confirmed_write_checkpoints = {
            "discharge_questions",
            "policy_conflicts",
            "best_practice_proposal",
        }
        if checkpoint in confirmed_write_checkpoints and not confirm_write:
            record_audit(
                event_type="workflow.write_confirmation",
                actor_id=locked.actor_id,
                patient_id=locked.patient_id,
                outcome="denied",
                trace_id=str(locked.id),
                reason=f"Explicit write confirmation was absent for {checkpoint}.",
            )
            raise ValueError(
                "Explicit confirmation is required before storing this human-reviewed decision."
            )
        locked.status = WorkflowRun.Status.RUNNING
        locked.automatic = locked.automatic or automatic
        locked.save(update_fields=["status", "automatic", "updated_at"])
        record_decision(
            locked,
            checkpoint,
            automatic=automatic,
            edited=edited_value != locked.checkpoint_json.get("editable_value"),
        )

    try:
        result = get_workflow_graph().invoke(
            Command(
                resume={"action": action, "edited_value": edited_value, "automatic": automatic}
            ),
            config=_config(locked),
        )
    except Exception as exc:
        locked.status = WorkflowRun.Status.ERROR
        locked.error_message = str(exc)
        locked.save(update_fields=["status", "error_message", "updated_at"])
        raise
    return _project_graph_result(locked, result)


def serialize_workflow(run: WorkflowRun, *, viewer_roles=frozenset()) -> dict:
    usage = None
    if run.context_window:
        usage = ModelUsage(
            role=run.current_role,
            model=run.current_model,
            prompt_tokens=run.prompt_tokens,
            completion_tokens=run.completion_tokens,
            total_tokens=run.total_tokens,
            context_window=run.context_window,
        )
    audit_events = AuditEvent.objects.filter(trace_id=str(run.id))[:20]
    return WorkflowResponse(
        id=str(run.id),
        correlation_id=str(run.correlation_id),
        status=run.status,
        patient_id=run.patient_id,
        request=run.request_text,
        checkpoint=run.checkpoint_json,
        state=run.state_json,
        current_role=run.current_role,
        current_model=run.current_model,
        usage=usage,
        token_usage_history=run.state_json.get("token_usage_history", []),
        security={
            "actor_id": run.actor_id,
            "roles": run.state_json.get("actor_roles", []),
            "patient_access_verified": True,
            "patient_id_immutable": True,
            "read_only_tools_by_default": True,
            "final_write_requires_confirmation": not run.automatic,
            # Shows the prompt box; the endpoint checks the role again.
            "custom_prompts_allowed": "administrator" in viewer_roles,
        },
        audit_events=[
            {
                "event_type": event.event_type,
                "outcome": event.outcome,
                "reason": event.reason,
                "created_at": event.created_at.isoformat(),
            }
            for event in audit_events
        ],
        document=run.state_json.get("discharge_document"),
    ).model_dump(mode="json")
