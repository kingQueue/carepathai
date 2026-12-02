from __future__ import annotations

from carepath.models import ObservabilitySpan


def diagnose_correlation(correlation_id, *, slow_threshold_ms: float = 1000) -> dict:
    spans = list(
        ObservabilitySpan.objects.filter(correlation_id=correlation_id).order_by("started_at")
    )
    if not spans:
        return {"correlation_id": str(correlation_id), "diagnosis": "no_spans", "slow_spans": []}
    candidates = [
        item
        for item in spans
        if item.duration_ms >= slow_threshold_ms or item.metadata.get("injected_delay_ms")
    ]
    candidates.sort(key=lambda item: item.duration_ms, reverse=True)
    # Prefer the deepest slow leaf; parent spans naturally include child duration.
    child_parent_ids = {item.parent_span_id for item in candidates if item.parent_span_id}
    leaves = [item for item in candidates if item.id not in child_parent_ids] or candidates
    culprit = max(leaves, key=lambda item: item.duration_ms) if leaves else None
    return {
        "correlation_id": str(correlation_id),
        "diagnosis": "slow_span_identified" if culprit else "no_slow_span",
        "culprit": (
            {
                "span_id": str(culprit.id),
                "name": culprit.name,
                "duration_ms": culprit.duration_ms,
                "injected_delay_ms": culprit.metadata.get("injected_delay_ms", 0),
            }
            if culprit
            else None
        ),
        "slow_spans": [
            {"name": item.name, "duration_ms": item.duration_ms} for item in candidates
        ],
    }
