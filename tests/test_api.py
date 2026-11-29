from datetime import date

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from carepath.fhir.synthetic_data import (
    generate_synthetic_cohort_fhir,
    get_malformed_patient_payload,
)
from carepath.models import DischargePlan, Observation, Patient


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture
def patient(db):
    return Patient.objects.create(
        id="synthetic-test",
        given_name="Casey",
        family_name="Test",
        birth_date=date(1985, 4, 2),
        conditions=["asthma"],
        allergies=[],
        is_synthetic=True,
    )


@pytest.mark.django_db
def test_health(client):
    response = client.get(reverse("health"))
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.django_db
def test_missing_patient_has_structured_404(client):
    response = client.get(reverse("patient-detail", args=["missing"]))
    assert response.status_code == 404
    assert response.json()["error"]["status"] == 404


@pytest.mark.django_db
def test_create_and_approve_plan(client, patient):
    created = client.post(
        reverse("plan-collection"),
        {"patient_id": patient.id, "request_text": "Prepare a safe discharge-plan draft."},
        format="json",
    )
    assert created.status_code == 201
    assert created.json()["status"] == "draft"
    assert created.json()["requires_human_review"] is True

    plan_id = created.json()["id"]
    approved = client.post(
        reverse("plan-approve", args=[plan_id]),
        {"approved_by": "Test Clinician"},
        format="json",
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert DischargePlan.objects.get(pk=plan_id).approved_by == "Test Clinician"


@pytest.mark.django_db
def test_short_plan_request_is_rejected(client, patient):
    response = client.post(
        reverse("plan-collection"),
        {"patient_id": patient.id, "request_text": "short"},
        format="json",
    )
    assert response.status_code == 400
    assert "request_text" in response.json()["error"]["detail"]


@pytest.mark.django_db
def test_patient_observations_endpoint(client, patient):
    Observation.objects.create(
        patient=patient,
        code="8867-4",
        display_name="Heart Rate",
        value="72",
        unit="bpm",
    )
    response = client.get(reverse("patient-observations", args=[patient.id]))
    assert response.status_code == 200
    data = response.json()
    assert data["patient_id"] == patient.id
    assert len(data["items"]) == 1
    assert data["items"][0]["display_name"] == "Heart Rate"
    assert data["items"][0]["value"] == "72"


@pytest.mark.django_db
def test_fhir_validate_endpoint_success(client):
    bundles = generate_synthetic_cohort_fhir()
    response = client.post(reverse("fhir-validate"), bundles[0], format="json")
    assert response.status_code == 200
    assert response.json()["is_valid"] is True
    assert len(response.json()["errors"]) == 0


@pytest.mark.django_db
def test_fhir_validate_endpoint_malformed(client):
    malformed = get_malformed_patient_payload()
    response = client.post(reverse("fhir-validate"), malformed, format="json")
    assert response.status_code == 400
    assert response.json()["is_valid"] is False
    assert len(response.json()["errors"]) >= 4


@pytest.mark.django_db
def test_fhir_ingest_endpoint_valid_bundle(client):
    bundles = generate_synthetic_cohort_fhir()
    bundle = bundles[0]
    patient_id = bundle["entry"][0]["resource"]["id"]
    response = client.post(reverse("fhir-ingest"), bundle, format="json")
    assert response.status_code == 201
    assert response.json()["status"] == "ingested"
    assert patient_id in response.json()["patient_ids"]
    assert Patient.objects.filter(pk=patient_id).exists()


@pytest.mark.django_db
def test_fhir_ingest_malformed_patient_challenge(client):
    """CHALLENGE TEST: Introducing a malformed patient record returns a useful

    validation error with field-level details without crashing the service (no 500).
    """
    malformed = get_malformed_patient_payload()
    response = client.post(reverse("fhir-ingest"), malformed, format="json")

    # Does not crash (not 500)
    assert response.status_code == 400

    error_data = response.json()["error"]
    assert error_data["status"] == 400
    assert error_data["code"] == "fhir_validation_error"

    # Detail contains actionable error list with paths
    detail = error_data["detail"]
    assert isinstance(detail, list)
    paths = [item["path"] for item in detail]
    codes = [item["code"] for item in detail]

    assert "$.id" in paths
    assert "$.birthDate" in paths
    assert "missing_id" in codes
    assert "invalid_date_format" in codes


@pytest.mark.django_db
def test_search_endpoint_cardiac_query(client):
    """Test the plain retrieval endpoint with the cardiac follow-up query."""
    payload = {
        "query": "When does a cardiac patient need follow-up?",
        "top_k": 5,
    }
    # Test root endpoint /search
    response = client.post("/search", payload, format="json")
    assert response.status_code == 200

    data = response.json()
    assert data["query"] == payload["query"]
    assert len(data["results"]) <= 5
    assert data["count"] == len(data["results"])

    # Ensure results have structured citations and content
    for item in data["results"]:
        assert "chunk_id" in item
        assert "document_id" in item
        assert "citation" in item
        assert "citation_key" in item
        assert "content" in item
        assert item["score"] > 0
        assert "HVHS-" in item["citation"]

    # Verify top result is relevant to cardiac / heart failure / discharge follow-up
    top_doc_ids = [r["document_id"] for r in data["results"]]
    assert any("CARD" in doc or "DISCH" in doc for doc in top_doc_ids)


@pytest.mark.django_db
def test_search_endpoint_apiv1(client):
    """Test the api/v1/search endpoint alias."""
    response = client.post(
        reverse("search"),
        {"query": "fall risk Morse scale", "top_k": 3},
        format="json",
    )
    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) > 0
    assert any("FALL" in r["document_id"] for r in results)


@pytest.mark.django_db
def test_search_endpoint_empty_query_rejected(client):
    response = client.post("/search", {"query": ""}, format="json")
    assert response.status_code == 400
    assert "query" in response.json()["error"]["detail"]
