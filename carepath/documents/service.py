from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings
from django.db import transaction

from carepath.documents.crypto import (
    associated_data,
    decrypt_payload,
    encrypt_payload,
    payload_digest,
)
from carepath.models import DischargeDocument, WorkflowRun


@dataclass(frozen=True)
class StoredDocument:
    document_id: str
    download_url: str
    omitted_item_count: int
    storage_backend: str
    key_version: str

    def as_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "download_url": self.download_url,
            "omitted_item_count": self.omitted_item_count,
            "storage_backend": self.storage_backend,
            "key_version": self.key_version,
        }


def _metadata(document: DischargeDocument) -> StoredDocument:
    return StoredDocument(
        document_id=str(document.id),
        download_url=f"/api/v1/workflows/{document.workflow_id}/document",
        omitted_item_count=document.omitted_item_count,
        storage_backend=document.storage_backend,
        key_version=document.key_version,
    )


@transaction.atomic
def save_document(
    *,
    workflow: WorkflowRun,
    actor_id: str,
    draft: dict,
    questionnaire: dict,
    responses: list[dict],
    policy_conflicts: list[dict] | None = None,
    policy_resolutions: list[dict] | None = None,
) -> StoredDocument:
    existing = DischargeDocument.objects.filter(workflow=workflow).first()
    if existing:
        return _metadata(existing)

    questions = {item["question_id"]: item for item in questionnaire.get("questions", [])}
    answered_items: list[dict] = []
    omitted_items: list[dict] = []
    omitted = "omitted_automatically" if workflow.automatic else "omitted_by_human"
    for response in responses:
        question = questions[response["question_id"]]
        item = {
            "question_id": response["question_id"],
            "label": question["label"],
            "question": question["question"],
        }
        if response["omit"]:
            omitted_items.append({**item, "disposition": omitted})
        else:
            answered_items.append({**item, "answer": response["answer"].strip()})

    payload = {
        "schema_version": "1.0",
        "patient_id": workflow.patient_id,
        "document": draft,
        "answered_items": answered_items,
        "omitted_items": omitted_items,
        "policy_conflict_review": {
            "conflicts": policy_conflicts or [],
            "resolutions": policy_resolutions or [],
        },
        "human_review": {
            # An automatic run passed the review steps without a person.
            "completed": not workflow.automatic,
            "reviewed_by": "" if workflow.automatic else actor_id,
            "requires_clinical_review": True,
        },
    }
    key_version = settings.DISCHARGE_DOCUMENT_KEY_VERSION
    aad = associated_data(
        workflow_id=str(workflow.id),
        patient_id=workflow.patient_id,
        key_version=key_version,
    )
    nonce, ciphertext = encrypt_payload(payload, aad=aad)
    document = DischargeDocument.objects.create(
        workflow=workflow,
        patient_id=workflow.patient_id,
        ciphertext=ciphertext,
        nonce=nonce,
        payload_sha256=payload_digest(payload),
        key_version=key_version,
        omitted_item_count=len(omitted_items),
        created_by=actor_id,
    )
    return _metadata(document)


def load_document_payload(document: DischargeDocument) -> dict:
    aad = associated_data(
        workflow_id=str(document.workflow_id),
        patient_id=document.patient_id,
        key_version=document.key_version,
    )
    payload = decrypt_payload(
        nonce=bytes(document.nonce), ciphertext=bytes(document.ciphertext), aad=aad
    )
    if payload_digest(payload) != document.payload_sha256:
        raise ValueError("The discharge document integrity check failed.")
    return payload
