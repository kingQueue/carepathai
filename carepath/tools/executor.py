from __future__ import annotations

import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError

from django.db import close_old_connections
from pydantic import BaseModel, ValidationError

from carepath.tools.errors import ToolError, ToolTimeoutError
from carepath.tools.registry import TOOL_REGISTRY, ToolDefinition
from carepath.tools.schemas import ToolCallResult, ToolContext, ToolFailure

logger = logging.getLogger("carepath.tools")
_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="carepath-tool")


def _log_result(result: ToolCallResult, context: ToolContext) -> None:
    event = {
        "event": "tool_call_completed",
        "tool_name": result.tool_name,
        "call_id": result.call_id,
        "request_id": context.request_id,
        "actor_id": context.actor_id,
        "ok": result.ok,
        "attempts": result.attempts,
        "duration_ms": round(result.duration_ms, 3),
        "error_code": result.error.code if result.error else None,
    }
    logger.info(json.dumps(event, sort_keys=True, separators=(",", ":")))


def _run_handler(
    definition: ToolDefinition, tool_input: BaseModel, context: ToolContext
) -> BaseModel:
    close_old_connections()
    try:
        return definition.handler(tool_input, context)
    finally:
        close_old_connections()


def _failure_result(
    *,
    tool_name: str,
    call_id: str,
    attempts: int,
    started_at: float,
    error: ToolFailure,
    idempotent: bool,
    context: ToolContext,
) -> ToolCallResult:
    result = ToolCallResult(
        tool_name=tool_name,
        call_id=call_id,
        ok=False,
        attempts=attempts,
        duration_ms=(time.perf_counter() - started_at) * 1000,
        error=error,
        idempotent=idempotent,
    )
    _log_result(result, context)
    return result


def call_tool(
    tool_name: str,
    payload: dict | BaseModel,
    context: ToolContext,
) -> ToolCallResult:
    """Execute one allow-listed tool and always return a structured result."""
    started_at = time.perf_counter()
    call_id = str(uuid.uuid4())
    definition = TOOL_REGISTRY.get(tool_name)
    if definition is None:
        return _failure_result(
            tool_name=tool_name,
            call_id=call_id,
            attempts=0,
            started_at=started_at,
            error=ToolFailure(
                code="unknown_tool",
                message="The requested tool is not registered.",
                retryable=False,
            ),
            idempotent=False,
            context=context,
        )

    idempotent = definition.idempotency.startswith("read-only")
    if not context.roles.intersection(definition.allowed_roles):
        return _failure_result(
            tool_name=tool_name,
            call_id=call_id,
            attempts=0,
            started_at=started_at,
            error=ToolFailure(
                code="forbidden",
                message="The actor is not authorized to call this tool.",
                retryable=False,
                details={"required_roles": sorted(definition.allowed_roles)},
            ),
            idempotent=idempotent,
            context=context,
        )

    try:
        tool_input = definition.input_model.model_validate(payload)
    except ValidationError as exc:
        return _failure_result(
            tool_name=tool_name,
            call_id=call_id,
            attempts=0,
            started_at=started_at,
            error=ToolFailure(
                code="invalid_arguments",
                message="Tool arguments did not match the required schema.",
                retryable=False,
                details={"errors": exc.errors(include_url=False)},
            ),
            idempotent=idempotent,
            context=context,
        )

    patient_id = getattr(tool_input, "patient_id", None)
    if (
        patient_id
        and "*" not in context.authorized_patient_ids
        and patient_id not in context.authorized_patient_ids
    ):
        return _failure_result(
            tool_name=tool_name,
            call_id=call_id,
            attempts=0,
            started_at=started_at,
            error=ToolFailure(
                code="patient_scope_forbidden",
                message="The actor is not authorized for this patient.",
                retryable=False,
            ),
            idempotent=idempotent,
            context=context,
        )
    if not definition.read_only and (
        not definition.requires_confirmation or tool_name not in context.confirmed_actions
    ):
        return _failure_result(
            tool_name=tool_name,
            call_id=call_id,
            attempts=0,
            started_at=started_at,
            error=ToolFailure(
                code="confirmation_required",
                message=(
                    "A trusted application confirmation is required for this state-changing tool."
                ),
                retryable=False,
            ),
            idempotent=False,
            context=context,
        )

    last_error: ToolFailure | None = None
    policy = definition.retry_policy
    for attempt in range(1, policy.max_attempts + 1):
        future = _EXECUTOR.submit(_run_handler, definition, tool_input, context)
        try:
            raw_result = future.result(timeout=definition.timeout_seconds)
            typed_result = definition.result_model.model_validate(raw_result)
            result = ToolCallResult(
                tool_name=tool_name,
                call_id=call_id,
                ok=True,
                attempts=attempt,
                duration_ms=(time.perf_counter() - started_at) * 1000,
                data=typed_result.model_dump(mode="json"),
                idempotent=idempotent or bool(getattr(typed_result, "idempotent_replay", False)),
            )
            _log_result(result, context)
            return result
        except FutureTimeoutError:
            future.cancel()
            tool_error: ToolError = ToolTimeoutError(
                f"Tool exceeded its {definition.timeout_seconds:g}-second timeout."
            )
        except ToolError as exc:
            tool_error = exc
        except Exception:
            logger.exception("Unexpected error while executing tool %s", tool_name)
            return _failure_result(
                tool_name=tool_name,
                call_id=call_id,
                attempts=attempt,
                started_at=started_at,
                error=ToolFailure(
                    code="internal_tool_error",
                    message="The tool failed safely without exposing internal details.",
                    retryable=False,
                ),
                idempotent=idempotent,
                context=context,
            )

        last_error = ToolFailure(
            code=tool_error.code,
            message=tool_error.message,
            retryable=tool_error.retryable,
            details=tool_error.details,
        )
        can_retry = tool_error.retryable and attempt < policy.max_attempts
        if isinstance(tool_error, ToolTimeoutError) and not policy.retry_on_timeout:
            can_retry = False
        if not can_retry:
            break
        time.sleep(policy.backoff_seconds * attempt)

    if last_error is None:
        last_error = ToolFailure(
            code="internal_tool_error",
            message="The tool stopped without a classified result.",
            retryable=False,
        )
    return _failure_result(
        tool_name=tool_name,
        call_id=call_id,
        attempts=attempt,
        started_at=started_at,
        error=last_error,
        idempotent=idempotent,
        context=context,
    )
