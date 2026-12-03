from __future__ import annotations

from carepath.models import AuditEvent
from carepath.security.redaction import redact_sensitive


def record_audit(
    *,
    event_type: str,
    actor_id: str,
    roles=(),
    patient_id="",
    outcome="allowed",
    reason="",
    trace_id="",
    metadata=None,
):
    return AuditEvent.objects.create(
        event_type=event_type,
        actor_id=actor_id,
        roles=sorted(roles),
        patient_id=patient_id,
        outcome=outcome,
        reason=reason,
        trace_id=trace_id,
        metadata=redact_sensitive(metadata or {}),
    )
