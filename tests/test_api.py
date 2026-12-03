import pytest
from django.urls import reverse
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


@pytest.fixture
def client():
    return APIClient()


def test_health_is_minimal(client):
    response = client.get(reverse("health"))
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/admin/"),
        ("post", "/search"),
        ("post", "/api/v1/search"),
        ("get", "/api/v1/mcp/discovery"),
        ("get", "/mcp/tools"),
        ("get", "/observability"),
        ("get", "/cost-engineering"),
        ("get", "/deployment"),
        ("get", "/api/v1/patients/synthetic-001"),
        ("post", "/api/v1/fhir/validate"),
        ("post", "/api/v1/fhir/ingest"),
        ("post", "/api/v1/generate"),
        ("post", "/api/v1/security/documents/inspect"),
        ("post", "/api/v1/ingestion/jobs"),
        ("get", "/api/v1/plans"),
    ],
)
def test_non_core_and_osint_routes_are_not_exposed(client, method, path):
    response = getattr(client, method)(path, {}, format="json")
    assert response.status_code == 404


def test_workflow_page_has_strict_first_party_security_headers(client):
    response = client.get("/workflow")
    assert response.status_code == 200
    assert "default-src 'self'" in response["Content-Security-Policy"]
    assert "script-src 'self'" in response["Content-Security-Policy"]
    assert "unsafe-inline" not in response["Content-Security-Policy"]
    assert response["X-Frame-Options"] == "DENY"
    assert response["Cache-Control"] == "no-store"
    assert b"clinician-demo-token" not in response.content
