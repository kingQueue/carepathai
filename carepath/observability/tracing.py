from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from django.conf import settings
from django.db import OperationalError, ProgrammingError
from django.utils import timezone
from langsmith import Client
from langsmith.run_helpers import trace, tracing_context

from carepath.observability import cloud
from carepath.security.redaction import redact_sensitive

_correlation_id: ContextVar[uuid.UUID | None] = ContextVar("correlation_id", default=None)
_workflow_id: ContextVar[uuid.UUID | None] = ContextVar("workflow_id", default=None)
_span_id: ContextVar[uuid.UUID | None] = ContextVar("span_id", default=None)


def current_correlation_id() -> uuid.UUID:
    value = _correlation_id.get()
    if value is None:
        value = uuid.uuid4()
        _correlation_id.set(value)
    return value


def langsmith_enabled() -> bool:
    return bool(settings.LANGSMITH_TRACING and settings.LANGSMITH_API_KEY)


@lru_cache(maxsize=4)
def _client(api_key: str, endpoint: str) -> Client:
    return Client(api_key=api_key, api_url=endpoint)


def get_langsmith_client() -> Client | None:
    if not langsmith_enabled():
        return None
    return _client(settings.LANGSMITH_API_KEY, settings.LANGSMITH_ENDPOINT)


@contextmanager
def correlation_context(correlation_id: uuid.UUID | str | None = None) -> Iterator[uuid.UUID]:
    value = uuid.UUID(str(correlation_id)) if correlation_id else uuid.uuid4()
    token = _correlation_id.set(value)
    try:
        client = get_langsmith_client()
        with tracing_context(
            enabled=langsmith_enabled(),
            project_name=settings.LANGSMITH_PROJECT,
            metadata={"correlation_id": str(value), "service": "carepath"},
            client=client,
        ):
            yield value
    finally:
        _correlation_id.reset(token)


@contextmanager
def workflow_context(workflow_id: uuid.UUID | str | None) -> Iterator[None]:
    value = uuid.UUID(str(workflow_id)) if workflow_id else None
    token = _workflow_id.set(value)
    try:
        yield
    finally:
        _workflow_id.reset(token)


@dataclass
class SpanHandle:
    span_id: uuid.UUID
    metadata: dict[str, Any] = field(default_factory=dict)
    # Hex IDs of the matching Cloud Trace span; empty when Cloud Trace export is off.
    trace_id: str = ""
    otel_span_id: str = ""

    def set(self, **values: Any) -> None:
        self.metadata.update(values)


@dataclass
class _NoopLangSmithRun:
    metadata: dict[str, Any] = field(default_factory=dict)

    def end(self, outputs=None) -> None:
        return None


def _create_local_span(*, span_id, parent_id, name, run_type, started_at, metadata):
    try:
        from carepath.models import ObservabilitySpan

        return ObservabilitySpan.objects.create(
            id=span_id,
            correlation_id=current_correlation_id(),
            workflow_id=_workflow_id.get(),
            parent_span_id=parent_id,
            name=name,
            run_type=run_type,
            started_at=started_at,
            metadata=redact_sensitive(metadata),
        )
    except (OperationalError, ProgrammingError):
        return None


@contextmanager
def span(
    name: str,
    *,
    run_type: str = "chain",
    metadata: dict[str, Any] | None = None,
) -> Iterator[SpanHandle]:
    """Record one nested local span and mirror it to LangSmith when configured."""
    started_at = timezone.now()
    started_perf = time.perf_counter()
    span_id = uuid.uuid4()
    parent_id = _span_id.get()
    span_token = _span_id.set(span_id)
    handle = SpanHandle(span_id=span_id, metadata=dict(metadata or {}))
    delay_step = settings.OBSERVABILITY_INJECT_DELAY_STEP.strip()
    if delay_step == name:
        delay_seconds = max(settings.OBSERVABILITY_INJECT_DELAY_SECONDS, 0)
        handle.set(injected_delay_ms=delay_seconds * 1000)
    local = _create_local_span(
        span_id=span_id,
        parent_id=parent_id,
        name=name,
        run_type=run_type,
        started_at=started_at,
        metadata=handle.metadata,
    )
    langsmith_metadata = {
        "correlation_id": str(current_correlation_id()),
        "workflow_id": str(_workflow_id.get()) if _workflow_id.get() else None,
        **redact_sensitive(handle.metadata),
    }
    try:
        enabled = langsmith_enabled()
        client = get_langsmith_client() if enabled else None
        trace_context = (
            tracing_context(
                enabled=True,
                project_name=settings.LANGSMITH_PROJECT,
                client=client,
            )
            if enabled
            else nullcontext()
        )
        run_context = (
            trace(
                name,
                run_type=run_type,
                project_name=settings.LANGSMITH_PROJECT,
                inputs={
                    "correlation_id": str(current_correlation_id()),
                    "workflow_id": str(_workflow_id.get()) if _workflow_id.get() else None,
                },
                metadata=langsmith_metadata,
                tags=["carepath", f"step:{name}"],
                run_id=span_id,
                client=client,
            )
            if enabled
            else nullcontext(_NoopLangSmithRun(metadata=langsmith_metadata))
        )
        otel_tracer = cloud.tracer()
        otel_context = (
            otel_tracer.start_as_current_span(
                name,
                attributes={
                    "carepath.run_type": run_type,
                    "carepath.correlation_id": langsmith_metadata["correlation_id"],
                },
                record_exception=True,
                set_status_on_exception=True,
            )
            if otel_tracer
            else nullcontext(None)
        )
        with otel_context as otel_span, trace_context:
            if otel_span is not None:
                context = otel_span.get_span_context()
                handle.trace_id = f"{context.trace_id:032x}"
                handle.otel_span_id = f"{context.span_id:016x}"
            with run_context as langsmith_run:
                if delay_step == name:
                    time.sleep(max(settings.OBSERVABILITY_INJECT_DELAY_SECONDS, 0))
                try:
                    yield handle
                except Exception as exc:
                    _finish_cloud(otel_span, name, run_type, started_perf, handle, error=exc)
                    _finish_local(local, started_perf, handle, error=exc)
                    raise
                else:
                    safe_metadata = redact_sensitive(handle.metadata)
                    langsmith_run.metadata.update(safe_metadata)
                    langsmith_run.end(outputs={"metrics": safe_metadata})
                    _finish_cloud(otel_span, name, run_type, started_perf, handle)
                    _finish_local(local, started_perf, handle)
    finally:
        _span_id.reset(span_token)
        if parent_id is None:
            cloud.flush()


def _finish_cloud(otel_span, name, run_type, started_perf, handle, error=None) -> None:
    metadata = redact_sensitive(handle.metadata)
    cloud.set_attributes(otel_span, metadata)
    cloud.log_span(
        otel_span=otel_span,
        name=name,
        run_type=run_type,
        duration_ms=(time.perf_counter() - started_perf) * 1000,
        error=error,
        correlation_id=str(current_correlation_id()),
        workflow_id=str(_workflow_id.get()) if _workflow_id.get() else None,
        metadata=metadata,
    )


def _finish_local(local, started_perf: float, handle: SpanHandle, error=None) -> None:
    if local is None:
        return
    from carepath.models import ObservabilitySpan

    local.ended_at = timezone.now()
    local.duration_ms = (time.perf_counter() - started_perf) * 1000
    local.metadata = redact_sensitive(handle.metadata)
    local.status = ObservabilitySpan.Status.ERROR if error else ObservabilitySpan.Status.SUCCESS
    local.error_type = type(error).__name__ if error else ""
    try:
        local.save(update_fields=["ended_at", "duration_ms", "metadata", "status", "error_type"])
    except (OperationalError, ProgrammingError):
        pass
