from __future__ import annotations

from django.db import transaction
from langgraph.types import Command

from carepath.models import Patient, WorkflowRun
from carepath.workflows.graph import (
    get_workflow_graph,
    initial_workflow_state,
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
    run.state_json = state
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
    run.save()
    return run


def create_workflow(*, patient_id: str, request: str, actor_id: str) -> WorkflowRun:
    run = WorkflowRun.objects.create(
        thread_id="pending",
        actor_id=actor_id,
        patient_id=patient_id,
        request_text=request,
        status=WorkflowRun.Status.RUNNING,
    )
    run.thread_id = str(run.id)
    run.save(update_fields=["thread_id", "updated_at"])
    state = initial_workflow_state(
        workflow_id=str(run.id),
        actor_id=actor_id,
        patient_id=patient_id,
        request=request,
    )
    result = get_workflow_graph().invoke(state, config=_config(run))
    return _project_graph_result(run, result)


def resume_workflow(
    *, run: WorkflowRun, edited_value: str, action: str = "continue"
) -> WorkflowRun:
    if action != "continue":
        raise ValueError("Only the 'continue' action is supported.")

    with transaction.atomic():
        locked = WorkflowRun.objects.select_for_update().get(pk=run.pk)
        if locked.status == WorkflowRun.Status.RUNNING:
            raise WorkflowBusyError("This workflow is already processing a step.")
        if locked.status != WorkflowRun.Status.WAITING:
            raise ValueError(f"Workflow cannot resume from status '{locked.status}'.")
        checkpoint = locked.checkpoint_json.get("checkpoint", "")
        validated = validate_review_value(checkpoint, edited_value)
        if (
            checkpoint == "patient_id"
            and not Patient.objects.filter(pk=validated, is_synthetic=True).exists()
        ):
            raise ValueError("The reviewed synthetic patient ID does not exist.")
        locked.status = WorkflowRun.Status.RUNNING
        locked.save(update_fields=["status", "updated_at"])

    try:
        result = get_workflow_graph().invoke(
            Command(resume={"action": action, "edited_value": edited_value}),
            config=_config(locked),
        )
    except Exception as exc:
        locked.status = WorkflowRun.Status.ERROR
        locked.error_message = str(exc)
        locked.save(update_fields=["status", "error_message", "updated_at"])
        raise
    return _project_graph_result(locked, result)


def serialize_workflow(run: WorkflowRun) -> dict:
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
    return WorkflowResponse(
        id=str(run.id),
        status=run.status,
        patient_id=run.patient_id,
        request=run.request_text,
        checkpoint=run.checkpoint_json,
        state=run.state_json,
        current_role=run.current_role,
        current_model=run.current_model,
        usage=usage,
        token_usage_history=run.state_json.get("token_usage_history", []),
    ).model_dump(mode="json")
