"""Cloud-only security controls. Each is off by default so local development is unchanged."""

import base64
import json
import os
import sqlite3

import pytest
from django.core.cache import cache
from django.test import RequestFactory
from langgraph.checkpoint.sqlite import SqliteSaver

from carepath import views
from carepath.checks import carepath_secret_checks
from carepath.mcp.client import CarePathMCPClient
from carepath.security import authorization, dlp
from carepath.security.authorization import AuthenticationError, authenticate_request
from carepath.tools.schemas import ToolContext
from carepath.workflows.checkpoint_crypto import checkpoint_serializer

PRINCIPALS = {
    "nurse@example.com": {"roles": ["clinician"], "patient_ids": ["synthetic-001"]},
}


@pytest.fixture
def iap(settings, monkeypatch):
    settings.CAREPATH_AUTH_MODE = "iap"
    settings.IAP_AUDIENCE = "/projects/1/locations/us-central1/services/carepath-demo"
    settings.CAREPATH_IAP_PRINCIPALS = PRINCIPALS
    claims = {"iss": authorization.IAP_ISSUER, "email": "nurse@example.com"}
    monkeypatch.setattr(authorization, "_verify_iap_assertion", lambda token: dict(claims))
    return claims


def _request(**headers):
    return RequestFactory().get("/api/v1/workflows/x", headers=headers)


def test_iap_mode_maps_a_verified_google_account_to_its_enrolled_principal(iap):
    principal = authenticate_request(_request(**{"X-Goog-IAP-JWT-Assertion": "signed"}))
    assert principal.actor_id == "nurse@example.com"
    assert principal.roles == frozenset({"clinician"})
    assert principal.patient_ids == frozenset({"synthetic-001"})


def test_iap_mode_refuses_demo_tokens_unknown_accounts_and_foreign_issuers(iap):
    with pytest.raises(AuthenticationError):  # demo bearer tokens no longer work
        authenticate_request(_request(Authorization="Bearer test-only-administrator-token"))
    iap["email"] = "stranger@example.com"
    with pytest.raises(AuthenticationError):
        authenticate_request(_request(**{"X-Goog-IAP-JWT-Assertion": "signed"}))
    iap.update(email="nurse@example.com", iss="https://evil.example")
    with pytest.raises(AuthenticationError):
        authenticate_request(_request(**{"X-Goog-IAP-JWT-Assertion": "signed"}))


def test_iap_mode_rejects_an_unverifiable_assertion(settings, monkeypatch):
    settings.CAREPATH_AUTH_MODE = "iap"
    settings.CAREPATH_IAP_PRINCIPALS = PRINCIPALS

    def bad(token):
        raise ValueError("bad signature")

    monkeypatch.setattr(authorization, "_verify_iap_assertion", bad)
    with pytest.raises(AuthenticationError):
        authenticate_request(_request(**{"X-Goog-IAP-JWT-Assertion": "forged"}))


def test_demo_mode_is_still_the_local_default(settings):
    assert settings.CAREPATH_AUTH_MODE == "demo"
    principal = authenticate_request(_request(Authorization="Bearer test-only-clinician-token"))
    assert principal.actor_id == "test-clinician"


@pytest.mark.django_db
def test_iap_mode_refuses_cross_site_writes(client, iap):
    response = client.post(
        "/api/v1/workflows",
        data="{}",
        content_type="application/json",
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "cross_site_request"


def test_daily_workflow_ceiling_per_principal(settings):
    cache.clear()
    settings.CAREPATH_DAILY_WORKFLOWS_PER_PRINCIPAL = 2
    assert views._within_daily_workflow_cap("a@example.com")
    assert views._within_daily_workflow_cap("a@example.com")
    assert not views._within_daily_workflow_cap("a@example.com")
    assert views._within_daily_workflow_cap("b@example.com")
    settings.CAREPATH_DAILY_WORKFLOWS_PER_PRINCIPAL = 0
    assert views._within_daily_workflow_cap("a@example.com")


def test_production_checks_cover_iap_configuration(settings):
    settings.DEBUG = False
    settings.SECRET_KEY = "x" * 50
    settings.MCP_INTERNAL_SECRET = "y" * 40
    settings.DISCHARGE_DOCUMENT_KEK_B64 = base64.b64encode(os.urandom(32)).decode()
    settings.CAREPATH_AUTH_MODE = "iap"
    settings.IAP_AUDIENCE = ""
    settings.CAREPATH_IAP_PRINCIPALS = {}
    ids = {e.id for e in carepath_secret_checks(None)}
    assert "carepath.E005" in ids
    assert "carepath.E001" not in ids  # demo tokens are not used in IAP mode
    settings.IAP_AUDIENCE = "/projects/1/locations/us-central1/services/carepath-demo"
    settings.CAREPATH_IAP_PRINCIPALS = PRINCIPALS
    settings.CHECKPOINT_ENCRYPTION_KEY_B64 = "short"
    ids = {e.id for e in carepath_secret_checks(None)}
    assert ids == {"carepath.E008"}


def test_checkpoints_are_encrypted_when_a_key_is_configured(tmp_path):
    key = base64.b64encode(os.urandom(32)).decode()
    serde = checkpoint_serializer(key)
    secret = {"patient_summary": "Allergic to penicillin", "request": "discharge plan"}
    kind, blob = serde.dumps_typed(secret)
    assert kind.endswith("+aesgcm")
    assert b"penicillin" not in blob
    assert serde.loads_typed((kind, blob)) == secret
    assert checkpoint_serializer("") is None

    connection = sqlite3.connect(tmp_path / "c.sqlite", check_same_thread=False)
    saver = SqliteSaver(connection, serde=serde)
    saver.setup()
    config = {"configurable": {"thread_id": "t1", "checkpoint_ns": ""}}
    checkpoint = {
        "v": 1,
        "id": "1ef00000-0000-6000-8000-000000000001",
        "ts": "2026-12-07T00:00:00+00:00",
        "channel_values": {"patient_summary": "Allergic to penicillin"},
        "channel_versions": {},
        "versions_seen": {},
        "pending_sends": [],
    }
    saver.put(config, checkpoint, {}, {})
    raw = (tmp_path / "c.sqlite").read_bytes()
    assert b"penicillin" not in raw
    stored = saver.get_tuple(config)
    assert stored.checkpoint["channel_values"]["patient_summary"] == "Allergic to penicillin"


class FakeSession:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def post(self, url, json, timeout):
        self.calls.append((url, json))
        if self.error:
            raise self.error
        result = self.result

        class Response:
            def raise_for_status(self):
                pass

            def json(self):
                return result

        return Response()


def test_dlp_is_off_locally_and_fails_closed_in_cloud(settings):
    session = FakeSession(result={"result": {}})
    dlp.require_no_sensitive_data("Jane Doe, 555-0100", session=session)
    assert session.calls == []  # off by default

    settings.BEST_PRACTICE_DLP = "gcp"
    settings.GCP_PROJECT_ID = "carepath-test"
    dlp.require_no_sensitive_data("Confirm the next dose with pharmacy.", session=session)
    assert "carepath-test" in session.calls[0][0]

    found = FakeSession(result={"result": {"findings": [{"infoType": {"name": "PERSON_NAME"}}]}})
    with pytest.raises(dlp.SensitiveDataFound, match="PERSON_NAME"):
        dlp.require_no_sensitive_data("Jane Doe prefers mornings.", session=found)
    with pytest.raises(dlp.SensitiveDataFound):
        dlp.require_no_sensitive_data("text", session=FakeSession(error=RuntimeError("down")))


def test_mcp_calls_carry_a_signed_actor_assertion_in_cloud():
    signed = []

    def provider(signer, claims):
        signed.append((signer, claims))
        return "jwt-" + str(len(signed))

    context = ToolContext(
        actor_id="nurse@example.com",
        roles=frozenset({"clinician"}),
        request_id="workflow-1234",
        authorized_patient_ids=frozenset({"synthetic-001"}),
    )
    mcp = CarePathMCPClient(
        "http://127.0.0.1:8001/mcp",
        assertion_signer="app@carepath.iam.gserviceaccount.com",
        assertion_provider=provider,
    )
    meta = mcp._meta(context, "trace-1234")
    assert meta["carepath.actor_assertion"] == "jwt-1"
    signer, claims = signed[0]
    assert signer == "app@carepath.iam.gserviceaccount.com"
    assert claims["sub"] == "nurse@example.com"
    assert claims["roles"] == ["clinician"]
    assert claims["patient_ids"] == ["synthetic-001"]
    assert claims["aud"] == "healthcare-ops-mcp"
    assert claims["exp"] - claims["iat"] == 300
    assert mcp._meta(context, "trace-5678")["carepath.actor_assertion"] == "jwt-1"  # cached

    local = CarePathMCPClient("http://127.0.0.1:8001/mcp", assertion_signer="")
    assert local._meta(context, "trace-1234")["carepath.actor_assertion"] == ""
    assert json.dumps(local._meta(context, "t"))  # metadata stays JSON-serializable
