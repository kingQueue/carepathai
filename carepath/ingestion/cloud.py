from __future__ import annotations

import base64
from collections.abc import Callable

from django.conf import settings
from pydantic import BaseModel, ConfigDict, Field

from carepath.security.prompt_injection import scan_untrusted_document


class PubSubMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")
    data: str
    message_id: str = Field(alias="messageId")


class PubSubEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore")
    message: PubSubMessage
    subscription: str = ""


class StorageEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")
    bucket: str
    name: str
    generation: str = ""


def decode_storage_event(payload: dict) -> tuple[PubSubEnvelope, StorageEvent]:
    envelope = PubSubEnvelope.model_validate(payload)
    decoded = base64.b64decode(envelope.message.data, validate=True)
    event = StorageEvent.model_validate_json(decoded)
    return envelope, event


def _download_text(bucket: str, name: str) -> str:
    from google.cloud import storage

    return storage.Client().bucket(bucket).blob(name).download_as_text(encoding="utf-8")


def process_storage_event(
    payload: dict,
    *,
    loader: Callable[[str, str], str] = _download_text,
) -> dict:
    envelope, event = decode_storage_event(payload)
    if settings.SOURCE_DOCUMENT_BUCKET and event.bucket != settings.SOURCE_DOCUMENT_BUCKET:
        raise ValueError("Pub/Sub event referenced an unauthorized source bucket.")
    if not event.name.casefold().endswith((".md", ".txt")):
        return {
            "accepted": True,
            "indexed": False,
            "reason": "unsupported document extension",
            "message_id": envelope.message.message_id,
        }
    content = loader(event.bucket, event.name)
    scan = scan_untrusted_document(content)
    if not scan.safe:
        return {
            "accepted": False,
            "indexed": False,
            "reason": "document quarantined by prompt-injection scan",
            "matches": list(scan.matches),
            "message_id": envelope.message.message_id,
        }
    return {
        "accepted": True,
        "indexed": False,
        "reason": "validated and ready for the pgvector indexing adapter",
        "content_hash": scan.content_hash,
        "message_id": envelope.message.message_id,
        "object": f"gs://{event.bucket}/{event.name}",
    }
