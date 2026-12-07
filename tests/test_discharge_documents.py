from __future__ import annotations

import json

import pytest
from cryptography.exceptions import InvalidTag
from rest_framework.test import APIClient

from carepath.documents.service import load_document_payload, save_document
from carepath.models import AuditEvent, DischargeDocument, Patient, WorkflowRun
from carepath.workflows.graph import validate_clarification_submission

pytestmark = pytest.mark.django_db(transaction=True)


QUESTIONNAIRE = {
    "introduction": "Complete each remaining item or explicitly omit it.",
    "questions": [
        {
            "question_id": "transport_home",
            "label": "Transportation home",
            "question": "How will the patient travel home after discharge?",
            "why_needed": "Transportation is not confirmed in the approved context.",
            "answer_hint": "For example: family pickup",
        },
        {
            "question_id": "preferred_pharmacy",
            "label": "Preferred pharmacy",
            "question": "Which pharmacy should receive the discharge prescriptions?",
            "why_needed": "No preferred pharmacy is present in the approved context.",
            "answer_hint": "Pharmacy name and location",
        },
    ],
}


def _run() -> WorkflowRun:
    Patient.objects.create(id="synthetic-001", given_name="Synthetic", is_synthetic=True)
    return WorkflowRun.objects.create(
        thread_id="document-test",
        actor_id="test-clinician",
        patient_id="synthetic-001",
        request_text="Prepare a synthetic discharge document for clinical review.",
        status=WorkflowRun.Status.COMPLETED,
    )


def _document(run: WorkflowRun) -> DischargeDocument:
    save_document(
        workflow=run,
        actor_id=run.actor_id,
        questionnaire=QUESTIONNAIRE,
        responses=[
            {"question_id": "transport_home", "answer": "Family pickup", "omit": False},
            {"question_id": "preferred_pharmacy", "answer": "", "omit": True},
        ],
        draft={
            "title": "Synthetic discharge instructions",
            "summary": "Synthetic discharge guidance requiring clinical review.",
            "sections": [{"heading": "Follow-up", "body": "Keep the confirmed visit."}],
            "citations": [],
            "requires_clinical_review": True,
        },
    )
    return DischargeDocument.objects.get(workflow=run)


def test_question_submission_requires_every_exact_issued_question():
    valid = json.dumps(
        {
            "responses": [
                {"question_id": "transport_home", "answer": "Family pickup", "omit": False},
                {"question_id": "preferred_pharmacy", "answer": "", "omit": True},
            ]
        }
    )
    assert len(validate_clarification_submission(QUESTIONNAIRE, valid)) == 2

    missing = json.dumps(
        {
            "responses": [
                {"question_id": "transport_home", "answer": "Family pickup", "omit": False}
            ]
        }
    )
    with pytest.raises(ValueError, match="Missing: Preferred pharmacy"):
        validate_clarification_submission(QUESTIONNAIRE, missing)

    unanswered = json.dumps(
        {
            "responses": [
                {"question_id": "transport_home", "answer": "", "omit": False},
                {"question_id": "preferred_pharmacy", "answer": "", "omit": True},
            ]
        }
    )
    with pytest.raises(ValueError, match="Needs attention: Transportation home"):
        validate_clarification_submission(QUESTIONNAIRE, unanswered)


def test_document_json_is_encrypted_and_records_explicit_omissions():
    document = _document(_run())
    ciphertext = bytes(document.ciphertext)
    assert b"Family pickup" not in ciphertext
    assert b"preferred_pharmacy" not in ciphertext

    payload = load_document_payload(document)
    assert payload["answered_items"][0]["answer"] == "Family pickup"
    assert payload["omitted_items"][0]["disposition"] == "omitted_by_human"
    assert document.omitted_item_count == 1


def test_ciphertext_tampering_is_detected():
    document = _document(_run())
    ciphertext = bytearray(document.ciphertext)
    ciphertext[-1] ^= 1
    document.ciphertext = bytes(ciphertext)
    document.save(update_fields=["ciphertext"])
    with pytest.raises(InvalidTag):
        load_document_payload(document)


def test_authorized_download_returns_pdf_without_caching():
    run = _run()
    _document(run)
    client = APIClient()
    response = client.get(
        f"/api/v1/workflows/{run.id}/document",
        HTTP_AUTHORIZATION="Bearer test-only-clinician-token",
    )
    assert response.status_code == 200
    assert response["Content-Type"] == "application/pdf"
    assert "no-store" in response["Cache-Control"]
    assert b"".join(response.streaming_content).startswith(b"%PDF")
    assert AuditEvent.objects.filter(event_type="discharge_document.downloaded").exists()


def test_document_download_requires_authentication():
    run = _run()
    _document(run)
    response = APIClient().get(f"/api/v1/workflows/{run.id}/document")
    assert response.status_code == 401
