"""One record per model inference: encrypted locally; approved ones de-identified in Cloud Storage.

- Every inference gets an InferenceLog row. The prompt and answer are AES-GCM encrypted, because
  they carry patient context and human answers that the rest of the database never stores in clear.
- With INFERENCE_LOG_BUCKET set, an answer goes to Cloud Storage only when an administrator has
  approved it and the training run would use it (carepath/training/dataset.py):
    records/...   one JSON line per answer, read by BigQuery and by the training run
    messages/...  the same text in the OpenTelemetry GenAI message format that Cloud Trace opens
                  from the feedback span
  Taking the approval back deletes the copy. Trace spans carry only gen_ai.* metadata and the
  gs:// references, never the text.
- Logging must never break a workflow: every failure here is logged and swallowed. Changes that
  did not reach the bucket are repeated by `manage.py sync_inference_logs`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from functools import lru_cache

from django.conf import settings
from django.db import DatabaseError
from django.db.models import Max

from carepath.documents.crypto import decrypt_payload, encrypt_payload
from carepath.security.redaction import redact_sensitive
from carepath.training.dataset import exclusion_reason, release_gate_requests
from carepath.workflows.model import MAX_OUTPUT_TOKENS

logger = logging.getLogger("carepath.inference")

OPERATION_LOG = "gen_ai.client.inference.operation.details"
UPLOAD_TIMEOUT_SECONDS = 5
_EMAIL = re.compile(r"\b[^\s@\"]+@[^\s@\"]+\.[^\s@\"]+\b")
_PHONE = re.compile(r"(?<![\w-])(?:\+?1[-.\s])?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?![\w-])")


# ---------------------------------------------------------------- de-identification


def patient_identifiers(patient_id: str, tool_results: dict | None = None) -> dict[str, str]:
    """Known identifying values for one patient, mapped to the placeholder that replaces them."""
    from carepath.models import Patient

    found = {patient_id: "[PATIENT_ID]"}
    summary = ((tool_results or {}).get("patient_summary") or {}).get("data") or {}
    names, births = [summary.get("full_name")], [summary.get("birth_date")]
    local = Patient.objects.filter(pk=patient_id).first()
    if local:
        names.append(f"{local.given_name} {local.family_name}")
        births.append(local.birth_date)
    for name in filter(None, names):
        found[name] = "[PATIENT_NAME]"
        found.update({part: "[PATIENT_NAME]" for part in name.split() if len(part) >= 3})
    found.update({str(birth): "[BIRTH_DATE]" for birth in births if birth})
    return {value: placeholder for value, placeholder in found.items() if value.strip()}


def deidentify(text: str, identifiers: dict[str, str]) -> str:
    for value in sorted(identifiers, key=len, reverse=True):
        # A single name can also be an ordinary word ("Grace"), so match its capitals exactly.
        single_name = identifiers[value] == "[PATIENT_NAME]" and " " not in value
        flags = 0 if single_name else re.IGNORECASE
        text = re.sub(rf"(?<!\w){re.escape(value)}(?!\w)", identifiers[value], text, flags=flags)
    text = _EMAIL.sub("[EMAIL]", text)
    return redact_sensitive(_PHONE.sub("[PHONE]", text))


# ---------------------------------------------------------------- local encrypted record


def _aad(log) -> bytes:
    return f"carepath:inference:{log.workflow_id}:{log.id}".encode()


def load_payload(log) -> dict:
    return decrypt_payload(nonce=bytes(log.nonce), ciphertext=bytes(log.ciphertext), aad=_aad(log))


def record_inference(
    *,
    workflow_id: str,
    role: str,
    kind: str,
    system_prompt: str,
    user_prompt: str,
    result,
    patient_id: str,
    tool_results: dict | None = None,
    allowed_citations=None,
    parent=None,
):
    """Store one inference, encrypted. Returns the InferenceLog, or None when it was not stored."""
    from django.core.exceptions import ValidationError

    from carepath.models import InferenceLog, WorkflowRun

    try:
        run = WorkflowRun.objects.filter(pk=workflow_id).first()
        if run is None:
            return None
        last = InferenceLog.objects.filter(workflow=run).aggregate(last=Max("sequence"))["last"]
        log = InferenceLog(
            workflow=run,
            sequence=(last or 0) + 1,
            role=role,
            kind=kind,
            parent=parent,
            model=result.model,
            system_prompt_sha256=hashlib.sha256(system_prompt.encode()).hexdigest(),
            input_tokens=result.usage.prompt_tokens,
            output_tokens=result.usage.completion_tokens,
            estimated_cost_usd=result.usage.estimated_cost_usd,
            cache_hit=result.usage.cache_hit,
        )
        log.nonce, log.ciphertext = encrypt_payload(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "output": result.output,
                "allowed_citations": (
                    sorted(allowed_citations) if allowed_citations is not None else None
                ),
                "identifiers": patient_identifiers(patient_id, tool_results),
                "self_check_issues": [],
            },
            aad=_aad(log),
        )
        log.save()
    except (DatabaseError, ValidationError, TypeError, ValueError) as exc:
        logger.warning("Inference not recorded: %s", type(exc).__name__)
        return None
    return log


def set_self_check(log, *, correct: bool, issues: list[str]) -> None:
    payload = {**load_payload(log), "self_check_issues": issues}
    log.self_check_correct = correct
    log.nonce, log.ciphertext = encrypt_payload(payload, aad=_aad(log))
    log.save(update_fields=["self_check_correct", "nonce", "ciphertext"])


# ---------------------------------------------------------------- Cloud Storage


@lru_cache(maxsize=2)
def _bucket(name: str):
    from google.cloud import storage

    return storage.Client(project=settings.GCP_PROJECT_ID or None).bucket(name)


def _path(log) -> str:
    return f"date={log.created_at:%Y-%m-%d}/{log.workflow_id}/{log.id}"


def message_refs(log) -> dict[str, str]:
    base = f"gs://{settings.INFERENCE_LOG_BUCKET}/messages/{_path(log)}"
    return {
        "gen_ai.system_instructions_ref": f"{base}_system_instructions.jsonl",
        "gen_ai.input.messages_ref": f"{base}_input.jsonl",
        "gen_ai.output.messages_ref": f"{base}_output.jsonl",
    }


def output_text(output: dict) -> str:
    """The answer as the model wrote it: free text for custom prompts, JSON for workflow roles."""
    if set(output) == {"text"}:
        return output["text"]
    return json.dumps(output, ensure_ascii=False)


def build_record(log) -> dict:
    """The de-identified record for one inference."""
    payload = load_payload(log)
    run = log.workflow
    identifiers = {
        **payload["identifiers"],
        # The patient summary may have been fetched after this step ran.
        **patient_identifiers(run.patient_id, run.state_json.get("clinical_tool_results")),
    }

    def clean(text: str) -> str:
        return deidentify(text, identifiers)

    return {
        "schema_version": "1.1",
        "inference_id": str(log.id),
        "workflow_id": str(log.workflow_id),
        "parent_inference_id": str(log.parent_id) if log.parent_id else None,
        "created_at": log.created_at.isoformat(),
        "source": settings.INFERENCE_LOG_SOURCE,
        "release": settings.RELEASE_ID,
        "sequence": log.sequence,
        "role": log.role,
        "kind": log.kind,
        "model": log.model,
        "system_prompt_sha256": log.system_prompt_sha256,
        # Role instructions are source code, never patient text: keep them exact.
        "system_prompt": payload["system_prompt"],
        "user_prompt": clean(payload["user_prompt"]),
        "output": clean(output_text(payload["output"])),
        "input_tokens": log.input_tokens,
        "output_tokens": log.output_tokens,
        "estimated_cost_usd": log.estimated_cost_usd,
        "cache_hit": log.cache_hit,
        "self_check_correct": log.self_check_correct,
        "self_check_issues": [clean(issue) for issue in payload["self_check_issues"]],
        "human_correct": log.human_correct,
        "approved_by_admin": bool(log.human_correct and log.reviewed_by_admin),
        "reviewed_at": log.reviewed_at.isoformat() if log.reviewed_at else None,
    }


def _message(role: str, text: str) -> str:
    return json.dumps(
        {"role": role, "parts": [{"type": "text", "content": text}], "index": 0},
        ensure_ascii=False,
    )


def training_status(log) -> str:
    """Whether this answer is training data, and if not, why."""
    if log.human_correct is None:
        return "not_reviewed"
    if not log.human_correct:
        return "incorrect"
    if not log.reviewed_by_admin:
        return "needs_administrator"
    reason = exclusion_reason(build_record(log), release_gate_requests())
    if reason:
        return reason.replace(" ", "_").replace("-", "_")
    if log.payload_uri:
        return "in_bucket"
    return "upload_pending" if settings.INFERENCE_LOG_BUCKET else "local_only"


def sync_cloud_copy(log, span=None) -> bool:
    """Make the bucket match the review: an approved answer is there, any other is not.

    Returns False when the bucket could not be changed. Never raises."""
    if not settings.INFERENCE_LOG_BUCKET:
        return True
    try:
        status = training_status(log)
        if status not in {"upload_pending", "in_bucket"}:
            return _remove(log) if log.payload_uri else True
        if not _upload(log):
            return False
    except Exception as exc:  # never let training data break the review
        logger.warning("Inference %s not synced: %s", log.id, type(exc).__name__)
        return False
    refs = message_refs(log)
    if span is not None:
        span.set(**refs)
    _write_operation_log(log, refs, span)
    return True


def _upload(log) -> bool:
    try:
        record = build_record(log)
        path = _path(log)
        objects = {
            f"messages/{path}_system_instructions.jsonl": _message(
                "system", record["system_prompt"]
            ),
            f"messages/{path}_input.jsonl": _message("user", record["user_prompt"]),
            f"messages/{path}_output.jsonl": _message("assistant", record["output"]),
            f"records/{path}.json": json.dumps(record, ensure_ascii=False),
        }
        bucket = _bucket(settings.INFERENCE_LOG_BUCKET)
        for name, body in objects.items():
            bucket.blob(name).upload_from_string(
                body + "\n",
                content_type="application/x-ndjson",
                timeout=UPLOAD_TIMEOUT_SECONDS,
                retry=None,
            )
        log.payload_uri = f"gs://{settings.INFERENCE_LOG_BUCKET}/records/{path}.json"
        log.save(update_fields=["payload_uri"])
        return True
    except Exception as exc:  # storage, credentials or network: the workflow matters more
        logger.warning("Inference %s not uploaded: %s", log.id, type(exc).__name__)
        return False


def _remove(log) -> bool:
    from google.api_core.exceptions import NotFound

    path = _path(log)
    names = [f"records/{path}.json"] + [
        f"messages/{path}_{part}.jsonl" for part in ("system_instructions", "input", "output")
    ]
    try:
        bucket = _bucket(settings.INFERENCE_LOG_BUCKET)
        for name in names:
            try:
                bucket.blob(name).delete(timeout=UPLOAD_TIMEOUT_SECONDS, retry=None)
            except NotFound:
                pass  # already expired or deleted
        log.payload_uri = ""
        log.save(update_fields=["payload_uri"])
        return True
    except Exception as exc:
        logger.warning("Inference %s not removed: %s", log.id, type(exc).__name__)
        return False


# ---------------------------------------------------------------- Cloud Logging reference entry


@lru_cache(maxsize=1)
def _logging_session():
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    credentials, _project = google.auth.default(
        scopes=["https://www.googleapis.com/auth/logging.write"]
    )
    return AuthorizedSession(credentials)


def _write_operation_log(log, refs: dict[str, str], span) -> None:
    """Cloud Trace finds a span's prompt and answer through this log entry, which must be in the
    log named OPERATION_LOG; stdout lines cannot choose their log name, so call the API."""
    trace_id = getattr(span, "trace_id", "")
    if not (settings.CLOUD_TRACE_ENABLED and settings.GCP_PROJECT_ID and trace_id):
        return
    project = settings.GCP_PROJECT_ID
    entry = {
        "logName": f"projects/{project}/logs/{OPERATION_LOG}",
        "resource": {"type": "global", "labels": {"project_id": project}},
        "severity": "INFO",
        "trace": f"projects/{project}/traces/{trace_id}",
        "spanId": span.otel_span_id,
        "traceSampled": True,
        "labels": {
            "event.name": OPERATION_LOG,
            "gen_ai.system": provider_name(),
            **refs,
        },
        "jsonPayload": {
            "inference_id": str(log.id),
            "workflow_id": str(log.workflow_id),
            "role": log.role,
            "kind": log.kind,
            "model": log.model,
            "source": settings.INFERENCE_LOG_SOURCE,
            "record_uri": log.payload_uri,
        },
    }
    try:
        response = _logging_session().post(
            "https://logging.googleapis.com/v2/entries:write",
            json={"entries": [entry]},
            timeout=UPLOAD_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except Exception as exc:
        logger.warning("Inference %s log entry not written: %s", log.id, type(exc).__name__)


# ---------------------------------------------------------------- OpenTelemetry GenAI attributes

_PROVIDERS = {"vertex": "gcp.vertex_ai", "gemini": "gcp.gemini", "ollama": "ollama"}


def provider_name() -> str:
    provider = os.environ.get("MODEL_PROVIDER", "ollama").strip().lower()
    return _PROVIDERS.get(provider, provider)


def genai_attributes(*, role: str, requested_model: str, workflow_id: str, result=None) -> dict:
    """Metadata-only span attributes from the OpenTelemetry GenAI semantic conventions."""
    provider = provider_name()
    attributes = {
        "gen_ai.operation.name": "text_completion" if provider == "ollama" else "generate_content",
        "gen_ai.provider.name": provider,
        "gen_ai.request.model": requested_model,
        "gen_ai.request.temperature": 0.0,
        "gen_ai.request.max_tokens": MAX_OUTPUT_TOKENS,
        "gen_ai.agent.name": role,
        "gen_ai.conversation.id": str(workflow_id),
    }
    if result is not None:
        attributes |= {
            "gen_ai.response.model": result.model,
            "gen_ai.usage.input_tokens": result.usage.prompt_tokens,
            "gen_ai.usage.output_tokens": result.usage.completion_tokens,
            "gen_ai.output.type": "text" if set(result.output) == {"text"} else "json",
        }
    return attributes
