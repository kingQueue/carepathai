"""Google Cloud observability for spans: Cloud Trace export and structured span logs.

Both are off unless their settings are on (the cloud stack turns them on), so local runs keep
the existing behaviour: local database spans plus optional LangSmith.

- CLOUD_TRACE_ENABLED: every span() also becomes an OpenTelemetry span exported to Cloud Trace.
  Spans are batched and flushed when a root span (the HTTP request) ends, because Cloud Run
  throttles CPU between requests and would otherwise strand the batch.
- SPAN_LOG_EXPORT: every finished span is written to stdout as one JSON line. Cloud Run turns it
  into a structured log entry linked to its trace; log-based metrics, the dashboard and the SLOs
  in deploy/terraform/cheap read these entries.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any

from django.conf import settings

span_log = logging.getLogger("carepath.spans")

# Span metadata worth exporting. Everything else stays local: keeps attributes and log entries
# small and keeps free-text fields (which might carry clinical text) out of Google Cloud.
EXPORTED_KEYS = frozenset(
    {
        "role",
        "model",
        "route_target",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "estimated_cost_usd",
        "time_to_first_token_ms",
        "cache_hit",
        "tool_name",
        "ok",
        "retry_count",
        "transport",
        "status_code",
        "operation",
        "workflow_id",
        "workflow_status",
        "method",
        "path",
        "purpose",
        "verdict",
        # OpenTelemetry GenAI semantic conventions. Metadata and gs:// references only: the
        # gen_ai.*.messages attributes, which hold text, are deliberately not exported.
        "gen_ai.operation.name",
        "gen_ai.provider.name",
        "gen_ai.request.model",
        "gen_ai.request.temperature",
        "gen_ai.request.max_tokens",
        "gen_ai.response.model",
        "gen_ai.usage.input_tokens",
        "gen_ai.usage.output_tokens",
        "gen_ai.output.type",
        "gen_ai.agent.name",
        "gen_ai.conversation.id",
        "gen_ai.evaluation.name",
        "gen_ai.evaluation.score.label",
        "gen_ai.system_instructions_ref",
        "gen_ai.input.messages_ref",
        "gen_ai.output.messages_ref",
    }
)


def exported_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in metadata.items()
        if key in EXPORTED_KEYS and isinstance(value, str | int | float | bool)
    }


@lru_cache(maxsize=1)
def _provider():
    from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(
        resource=Resource.create({"service.name": settings.CLOUD_TRACE_SERVICE_NAME})
    )
    provider.add_span_processor(
        BatchSpanProcessor(CloudTraceSpanExporter(project_id=settings.GCP_PROJECT_ID or None))
    )
    return provider


def tracer():
    """The OpenTelemetry tracer, or None when Cloud Trace export is off."""
    if not settings.CLOUD_TRACE_ENABLED:
        return None
    return _provider().get_tracer("carepath")


def flush() -> None:
    if settings.CLOUD_TRACE_ENABLED:
        _provider().force_flush(timeout_millis=3000)


def set_attributes(otel_span, metadata: dict[str, Any]) -> None:
    if otel_span is None:
        return
    for key, value in exported_metadata(metadata).items():
        otel_span.set_attribute(key if key.startswith("gen_ai.") else f"carepath.{key}", value)


def log_span(
    *,
    otel_span,
    name: str,
    run_type: str,
    duration_ms: float,
    error: BaseException | None,
    correlation_id: str,
    workflow_id: str | None,
    metadata: dict[str, Any],
) -> None:
    if not settings.SPAN_LOG_EXPORT:
        return
    entry: dict[str, Any] = {
        "severity": "ERROR" if error else "INFO",
        "message": f"span {name} {'error' if error else 'ok'}",
        "carepath_span": {
            "name": name,
            "run_type": run_type,
            "status": "error" if error else "ok",
            "error_type": type(error).__name__ if error else "",
            "duration_ms": round(duration_ms, 3),
            "correlation_id": correlation_id,
            "workflow_id": workflow_id,
            **exported_metadata(metadata),
        },
    }
    if otel_span is not None and settings.GCP_PROJECT_ID:
        context = otel_span.get_span_context()
        entry["logging.googleapis.com/trace"] = (
            f"projects/{settings.GCP_PROJECT_ID}/traces/{context.trace_id:032x}"
        )
        entry["logging.googleapis.com/spanId"] = f"{context.span_id:016x}"
    span_log.info(json.dumps(entry, separators=(",", ":"), default=str))
