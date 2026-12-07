from __future__ import annotations

import json
import logging

from django.conf import settings

from carepath.models import AuditEvent
from carepath.security.redaction import redact_sensitive

audit_log = logging.getLogger("carepath.audit")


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
    event = AuditEvent.objects.create(
        event_type=event_type,
        actor_id=actor_id,
        roles=sorted(roles),
        patient_id=patient_id,
        outcome=outcome,
        reason=reason,
        trace_id=trace_id,
        metadata=redact_sensitive(metadata or {}),
    )
    if settings.AUDIT_LOG_EXPORT:
        # Cloud Run turns a JSON line on stdout into a structured log entry; a log sink keeps
        # these in a retention bucket, so the audit trail outlives the instance's database.
        audit_log.info(
            json.dumps(
                {
                    "severity": "NOTICE",
                    "message": f"audit {event_type} {outcome}",
                    "carepath_audit": {
                        "event_type": event_type,
                        "actor_id": actor_id,
                        "roles": sorted(roles),
                        "patient_id": patient_id,
                        "outcome": outcome,
                        "reason": reason,
                        "trace_id": trace_id,
                        "metadata": event.metadata,
                    },
                },
                default=str,
            )
        )
    return event
