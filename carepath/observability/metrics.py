from __future__ import annotations

from collections import defaultdict
from statistics import mean

from django.conf import settings

from carepath.models import ObservabilitySpan, WorkflowRun


def percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * percent
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = index - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def dashboard_summary() -> dict:
    spans = list(ObservabilitySpan.objects.all())
    completed = list(WorkflowRun.objects.filter(status=WorkflowRun.Status.COMPLETED))
    completed_correlations = {str(item.correlation_id) for item in completed}
    by_step: dict[str, list[ObservabilitySpan]] = defaultdict(list)
    for item in spans:
        by_step[item.name].append(item)

    failures = []
    latencies = []
    for name, items in sorted(by_step.items()):
        finished = [item for item in items if item.status != ObservabilitySpan.Status.RUNNING]
        errors = sum(
            item.status == ObservabilitySpan.Status.ERROR or item.metadata.get("ok") is False
            for item in finished
        )
        durations = [item.duration_ms for item in finished]
        failures.append(
            {
                "step": name,
                "runs": len(finished),
                "failures": errors,
                "failure_rate": errors / len(finished) if finished else 0,
            }
        )
        latencies.append(
            {
                "step": name,
                "p50_ms": percentile(durations, 0.50),
                "p95_ms": percentile(durations, 0.95),
            }
        )

    model_spans = by_step.get("model call", [])
    tokens_by_correlation: dict[str, int] = defaultdict(int)
    total_cost = 0.0
    for item in model_spans:
        correlation = str(item.correlation_id)
        tokens_by_correlation[correlation] += int(item.metadata.get("total_tokens", 0))
        total_cost += float(item.metadata.get("estimated_cost_usd", 0))

    retrieve_spans = by_step.get("retrieve", [])
    cache_values = [bool(item.metadata.get("cache_hit")) for item in retrieve_spans]
    document_scores: dict[tuple[str, str], list[float]] = defaultdict(list)
    for item in retrieve_spans:
        for document in item.metadata.get("document_versions", []):
            key = (document.get("document_id", "unknown"), document.get("version", "unknown"))
            document_scores[key].append(float(document.get("score", 0)))

    tool_spans = by_step.get("medication tool", []) + by_step.get("scheduling tool", [])
    retries = sum(int(item.metadata.get("retry_count", 0)) for item in tool_spans)
    recent = []
    seen = set()
    for item in spans:
        correlation = str(item.correlation_id)
        if correlation in seen:
            continue
        seen.add(correlation)
        trace_spans = [span for span in spans if span.correlation_id == item.correlation_id]
        recent.append(
            {
                "correlation_id": correlation,
                "started_at": max(span.started_at for span in trace_spans).isoformat(),
                "span_count": len(trace_spans),
                "status": (
                    "error"
                    if any(span.status == ObservabilitySpan.Status.ERROR for span in trace_spans)
                    else "success"
                ),
                "slowest_step": max(trace_spans, key=lambda span: span.duration_ms).name,
                "slowest_ms": max(span.duration_ms for span in trace_spans),
            }
        )
        if len(recent) >= 20:
            break

    return {
        "successful_workflows": len(completed),
        "failure_rate_by_step": failures,
        "latency_by_step": latencies,
        "tokens_per_workflow": {
            "average": mean(tokens_by_correlation.values()) if tokens_by_correlation else 0,
            "by_correlation_id": dict(tokens_by_correlation),
        },
        "cost_per_successful_workflow_usd": (
            total_cost / len(completed_correlations) if completed_correlations else 0
        ),
        "cache_hit_rate": (
            sum(cache_values) / len(cache_values) if cache_values else 0
        ),
        "tool_retries": retries,
        "retrieval_quality_by_document_version": [
            {
                "document_id": document_id,
                "version": version,
                "retrievals": len(scores),
                "average_score": mean(scores),
            }
            for (document_id, version), scores in sorted(document_scores.items())
        ],
        "recent_traces": recent,
        "langsmith": {
            "enabled": bool(settings.LANGSMITH_TRACING and settings.LANGSMITH_API_KEY),
            "project": settings.LANGSMITH_PROJECT,
            "url": "https://smith.langchain.com/",
        },
    }


def trace_detail(correlation_id: str) -> dict:
    spans = ObservabilitySpan.objects.filter(correlation_id=correlation_id).order_by("started_at")
    return {
        "correlation_id": correlation_id,
        "spans": [
            {
                "id": str(item.id),
                "parent_span_id": str(item.parent_span_id) if item.parent_span_id else None,
                "name": item.name,
                "run_type": item.run_type,
                "status": item.status,
                "started_at": item.started_at.isoformat(),
                "duration_ms": item.duration_ms,
                "metadata": item.metadata,
                "error_type": item.error_type,
            }
            for item in spans
        ],
    }
