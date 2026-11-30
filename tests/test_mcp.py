from __future__ import annotations

import asyncio
from datetime import date
from types import SimpleNamespace

import pytest
from mcp.server import MCPServer
from rest_framework.test import APIClient

from carepath.mcp.catalog import FUTURE_TOOL_CANDIDATES
from carepath.mcp.client import CarePathMCPClient
from carepath.models import Patient
from carepath.tools.schemas import ToolContext

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def patient() -> Patient:
    return Patient.objects.create(
        id="mcp-patient",
        given_name="Morgan",
        family_name="Trace",
        birth_date=date(1970, 1, 1),
        conditions=["hypertension"],
        allergies=[],
        is_synthetic=True,
    )


@pytest.fixture
def context() -> ToolContext:
    return ToolContext(
        actor_id="mcp-test-clinician",
        roles=frozenset({"clinician"}),
        request_id="mcp-test-request-001",
        authorized_patient_ids=frozenset({"*"}),
    )


def test_tool_discovery_exposes_typed_schemas_and_auth_metadata(context):
    discovery = CarePathMCPClient().discover(context)
    assert discovery.server_name == "carepath-enterprise-tools"
    assert discovery.protocol_version
    assert discovery.transport == "in-process"
    assert {tool["name"] for tool in discovery.tools} == {
        "get_patient_summary",
        "check_medication_allergies",
        "list_required_followups",
        "find_available_appointments",
    }
    summary = next(tool for tool in discovery.tools if tool["name"] == "get_patient_summary")
    assert summary["input_schema"]["properties"]["patient_id"]["type"] == "string"
    assert summary["input_schema"]["properties"]["patient_id"]["maxLength"] == 64
    assert "auth_token" not in summary["input_schema"]["properties"]
    assert summary["authentication"]["required"] is True
    assert "clinician" in summary["authentication"]["allowed_roles"]


def test_successful_call_propagates_and_verifies_trace(patient, context):
    outcome = CarePathMCPClient().call("get_patient_summary", {"patient_id": patient.id}, context)
    assert outcome.result.ok is True
    assert outcome.result.data["full_name"] == "Morgan Trace"
    assert outcome.telemetry.server_trace_id == outcome.telemetry.trace_id
    assert outcome.telemetry.trace_verified is True
    assert outcome.telemetry.server_name == "carepath-enterprise-tools"


def test_authentication_failure_is_translated(patient, context):
    outcome = CarePathMCPClient(auth_token="incorrect-demo-token").call(
        "get_patient_summary", {"patient_id": patient.id}, context
    )
    assert outcome.result.ok is False
    assert outcome.result.error.code == "mcp_unauthorized"
    assert outcome.result.error.retryable is False
    assert "incorrect-demo-token" not in outcome.result.error.message


def test_domain_error_is_translated_without_internal_exception(context):
    outcome = CarePathMCPClient().call(
        "get_patient_summary", {"patient_id": "does-not-exist"}, context
    )
    assert outcome.result.ok is False
    assert outcome.result.error.code == "resource_not_found"
    assert outcome.telemetry.error_code == "resource_not_found"


def test_timeout_becomes_structured_retryable_failure(context):
    slow_server = MCPServer("slow-carepath-test")

    @slow_server.tool()
    async def get_patient_summary(patient_id: str) -> dict:
        await asyncio.sleep(0.1)
        return {"patient_id": patient_id}

    outcome = CarePathMCPClient(endpoint=slow_server, timeout_seconds=0.01).call(
        "get_patient_summary", {"patient_id": "slow-patient"}, context
    )
    assert outcome.result.ok is False
    assert outcome.result.error.code == "mcp_timeout"
    assert outcome.result.error.retryable is True
    assert outcome.telemetry.timeout_seconds == 0.01


def test_client_reconnects_after_initial_connection_failure(context, monkeypatch):
    import carepath.mcp.client as client_module

    enters = 0

    class FlakyClient:
        def __init__(self, *args, **kwargs):
            self.server_info = SimpleNamespace(name="reconnected", version="1")
            self.protocol_version = "test-protocol"

        async def __aenter__(self):
            nonlocal enters
            enters += 1
            if enters == 1:
                raise ConnectionError("simulated dropped connection")
            return self

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(client_module, "Client", FlakyClient)
    client = CarePathMCPClient(endpoint="http://127.0.0.1:65534/mcp")

    async def operation(_client):
        return "reconnected-result"

    result, connection, attempts = asyncio.run(client._with_reconnect(operation))
    assert result == "reconnected-result"
    assert connection["server_name"] == "reconnected"
    assert attempts == 2
    assert enters == 2


def test_discovery_api_returns_safe_metadata(context):
    response = APIClient().get("/api/v1/mcp/discovery")
    assert response.status_code == 200
    payload = response.json()
    assert payload["server_name"] == "carepath-enterprise-tools"
    serialized = response.content.decode()
    assert "carepath-local-demo-secret" not in serialized
    assert payload["tools"][0]["authentication"]["required"] is True


def test_human_readable_catalog_lists_live_and_disabled_future_tools(context):
    response = APIClient().get("/mcp/tools")
    assert response.status_code == 200
    content = response.content.decode()
    assert "CarePath MCP Tool Catalog" in content
    assert "get_patient_summary" in content
    assert "Potential tools to add in future" in content
    assert "Not implemented" in content
    assert "check_formulary_coverage" in content
    assert "send_discharge_packet" in content

    discovered_names = {tool["name"] for tool in CarePathMCPClient().discover(context).tools}
    future_names = {tool["name"] for tool in FUTURE_TOOL_CANDIDATES}
    assert discovered_names.isdisjoint(future_names)
