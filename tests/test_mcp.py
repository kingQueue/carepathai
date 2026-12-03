import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from carepath.mcp.client import CarePathMCPClient
from carepath.tools.schemas import ToolContext


@pytest.fixture
def context():
    return ToolContext(
        actor_id="mcp-test-clinician",
        roles=frozenset({"clinician"}),
        request_id="mcp-test-request-001",
        authorized_patient_ids=frozenset({"synthetic-001"}),
    )


def test_mcp_client_rejects_remote_cleartext_url():
    with pytest.raises(ValueError, match="HTTPS"):
        CarePathMCPClient(endpoint="http://example.com/mcp")


def test_google_oidc_mode_requires_audience():
    with pytest.raises(ValueError, match="MCP_AUDIENCE"):
        CarePathMCPClient(
            endpoint="https://healthcare-ops.example/mcp",
            auth_mode="google_oidc",
            audience="",
        )


def test_google_oidc_header_is_fetched_for_the_exact_audience():
    audiences = []
    client = CarePathMCPClient(
        endpoint="https://healthcare-ops.example/mcp",
        auth_mode="google_oidc",
        audience="https://healthcare-ops.example",
        id_token_provider=lambda audience: audiences.append(audience) or "signed-test-token",
    )
    headers = asyncio.run(client._authorization_headers())
    assert headers == {"Authorization": "Bearer signed-test-token"}
    assert audiences == ["https://healthcare-ops.example"]


def test_internal_secret_is_metadata_not_an_http_bearer(context):
    client = CarePathMCPClient(
        endpoint="http://127.0.0.1:8001/mcp",
        internal_secret="local-test-secret-1234",
        auth_mode="internal",
    )
    metadata = client._meta(context, "trace-test-001")
    assert metadata["carepath.internal_secret"] == "local-test-secret-1234"
    assert "carepath.auth_token" not in metadata
    assert asyncio.run(client._authorization_headers()) == {}


def test_client_reconnects_once_after_connection_failure(context):
    client = CarePathMCPClient(endpoint="http://127.0.0.1:8001/mcp")
    enters = 0

    @asynccontextmanager
    async def connection():
        nonlocal enters
        enters += 1
        if enters == 1:
            raise ConnectionError("simulated dropped connection")
        yield SimpleNamespace(
            server_info=SimpleNamespace(name="healthcare-ops-mcp", version="1"),
            protocol_version="test-protocol",
        )

    client._connected_client = connection

    async def operation(_client):
        return "reconnected"

    result, connection_info, attempts = asyncio.run(client._with_reconnect(operation))
    assert result == "reconnected"
    assert connection_info["server_name"] == "healthcare-ops-mcp"
    assert attempts == 2
