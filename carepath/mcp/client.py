from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import Any

from django.conf import settings
from mcp.client import Client
from mcp.server import MCPServer
from mcp.types import Implementation

from carepath.mcp.schemas import MCPCallOutcome, MCPCallTelemetry, MCPDiscoveryResult
from carepath.tools.registry import TOOL_REGISTRY
from carepath.tools.schemas import ToolCallResult, ToolContext, ToolFailure


def _run_sync(coro):
    return asyncio.run(coro)


class MCPClientConnectionError(RuntimeError):
    pass


def _contains_timeout(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    nested = getattr(exc, "exceptions", ())
    return any(_contains_timeout(item) for item in nested)


class CarePathMCPClient:
    """MCP adapter with typed result translation and one clean reconnection attempt."""

    def __init__(
        self,
        endpoint: MCPServer | str | None = None,
        *,
        auth_token: str | None = None,
        timeout_seconds: float | None = None,
        max_connection_attempts: int = 2,
    ):
        if endpoint is None:
            if settings.MCP_TRANSPORT == "http":
                endpoint = settings.MCP_SERVER_URL
            else:
                from carepath.mcp.server import server

                endpoint = server
        self.endpoint = endpoint
        self.auth_token = auth_token or settings.MCP_SHARED_SECRET
        self.timeout_seconds = timeout_seconds or settings.MCP_CLIENT_TIMEOUT_SECONDS
        self.max_connection_attempts = max_connection_attempts
        self.transport = "streamable-http" if isinstance(endpoint, str) else "in-process"

    def _meta(self, context: ToolContext, trace_id: str) -> dict[str, Any]:
        return {
            "carepath.auth_token": self.auth_token,
            "carepath.actor_id": context.actor_id,
            "carepath.roles": sorted(context.roles),
            "carepath.request_id": context.request_id,
            "carepath.trace_id": trace_id,
            "carepath.authorized_patient_ids": sorted(context.authorized_patient_ids),
            "carepath.correlation_id": context.correlation_id,
        }

    async def _with_reconnect(self, operation: Callable[[Client], Awaitable[Any]]):
        last_error: Exception | None = None
        for attempt in range(1, self.max_connection_attempts + 1):
            try:
                async with Client(
                    self.endpoint,
                    read_timeout_seconds=self.timeout_seconds,
                    client_info=Implementation(name="carepath-django", version="1.0.0"),
                ) as client:
                    result = await operation(client)
                    connection_info = {
                        "server_name": client.server_info.name if client.server_info else None,
                        "server_version": client.server_info.version
                        if client.server_info
                        else None,
                        "protocol_version": client.protocol_version,
                    }
                    return result, connection_info, attempt
            except TimeoutError:
                raise
            except Exception as exc:
                if _contains_timeout(exc):
                    raise TimeoutError from exc
                last_error = exc
                if attempt >= self.max_connection_attempts:
                    break
                await asyncio.sleep(0.05 * attempt)
        raise MCPClientConnectionError(
            "MCP server was unavailable after reconnect."
        ) from last_error

    async def adiscover(self, context: ToolContext) -> MCPDiscoveryResult:
        trace_id = str(uuid.uuid4())

        async def operation(client: Client):
            return await asyncio.wait_for(
                client.list_tools(meta=self._meta(context, trace_id)),
                timeout=self.timeout_seconds,
            )

        listed, connection, attempts = await self._with_reconnect(operation)
        return MCPDiscoveryResult(
            server_name=connection["server_name"],
            server_version=connection["server_version"],
            protocol_version=connection["protocol_version"],
            transport=self.transport,
            connection_attempts=attempts,
            reconnects=attempts - 1,
            tools=[
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                    "output_schema": tool.output_schema,
                    "authentication": (tool.meta or {}).get("carepath", {}).get("authentication"),
                    "timeout_seconds": (tool.meta or {}).get("carepath", {}).get("timeout_seconds"),
                    "domain": (tool.meta or {}).get("carepath", {}).get("domain"),
                }
                for tool in listed.tools
            ],
        )

    def discover(self, context: ToolContext) -> MCPDiscoveryResult:
        return _run_sync(self.adiscover(context))

    async def _call_once(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        context: ToolContext,
        trace_id: str,
    ):
        async def operation(client: Client):
            return await asyncio.wait_for(
                client.call_tool(
                    tool_name,
                    arguments,
                    read_timeout_seconds=self.timeout_seconds,
                    meta=self._meta(context, trace_id),
                ),
                timeout=self.timeout_seconds,
            )

        return await self._with_reconnect(operation)

    @staticmethod
    def _remote_error(result) -> ToolFailure:
        text = " ".join(
            item.text for item in result.content if getattr(item, "type", None) == "text"
        )
        try:
            start = text.index("{")
            payload = json.loads(text[start:])
            return ToolFailure.model_validate(payload)
        except (ValueError, json.JSONDecodeError):
            return ToolFailure(
                code="mcp_remote_error",
                message="The MCP server rejected the tool call.",
                retryable=False,
            )

    async def acall(
        self, tool_name: str, arguments: dict[str, Any], context: ToolContext
    ) -> MCPCallOutcome:
        started = time.perf_counter()
        trace_id = str(uuid.uuid4())
        definition = TOOL_REGISTRY.get(tool_name)
        idempotent = bool(definition and definition.idempotency.startswith("read-only"))
        try:
            response, connection, attempts = await self._call_once(
                tool_name, arguments, context, trace_id
            )
            server_name = connection["server_name"]
            protocol_version = connection["protocol_version"]
            if response.is_error:
                error = self._remote_error(response)
                result = ToolCallResult(
                    tool_name=tool_name,
                    call_id=trace_id,
                    ok=False,
                    attempts=attempts,
                    duration_ms=(time.perf_counter() - started) * 1000,
                    error=error,
                    idempotent=idempotent,
                )
                server_trace_id = None
            else:
                envelope = response.structured_content or {}
                server_trace_id = envelope.get("trace_id")
                result = ToolCallResult(
                    tool_name=tool_name,
                    call_id=trace_id,
                    ok=True,
                    attempts=attempts,
                    duration_ms=(time.perf_counter() - started) * 1000,
                    data=envelope.get("data"),
                    idempotent=idempotent,
                )
            error_code = result.error.code if result.error else None
        except TimeoutError:
            attempts = 1
            server_name = None
            protocol_version = None
            server_trace_id = None
            error_code = "mcp_timeout"
            result = ToolCallResult(
                tool_name=tool_name,
                call_id=trace_id,
                ok=False,
                attempts=attempts,
                duration_ms=(time.perf_counter() - started) * 1000,
                error=ToolFailure(
                    code=error_code,
                    message=f"MCP tool exceeded its {self.timeout_seconds:g}-second timeout.",
                    retryable=True,
                ),
                idempotent=idempotent,
            )
        except MCPClientConnectionError:
            attempts = self.max_connection_attempts
            server_name = None
            protocol_version = None
            server_trace_id = None
            error_code = "mcp_unavailable"
            result = ToolCallResult(
                tool_name=tool_name,
                call_id=trace_id,
                ok=False,
                attempts=attempts,
                duration_ms=(time.perf_counter() - started) * 1000,
                error=ToolFailure(
                    code=error_code,
                    message="MCP server remained unavailable after reconnect.",
                    retryable=True,
                ),
                idempotent=idempotent,
            )
        telemetry = MCPCallTelemetry(
            tool_name=tool_name,
            trace_id=trace_id,
            server_trace_id=server_trace_id,
            trace_verified=server_trace_id == trace_id,
            transport=self.transport,
            duration_ms=(time.perf_counter() - started) * 1000,
            connection_attempts=attempts,
            reconnects=max(attempts - 1, 0),
            timeout_seconds=self.timeout_seconds,
            server_name=server_name,
            protocol_version=protocol_version,
            error_code=error_code,
        )
        return MCPCallOutcome(result=result, telemetry=telemetry)

    def call(
        self, tool_name: str, arguments: dict[str, Any], context: ToolContext
    ) -> MCPCallOutcome:
        return _run_sync(self.acall(tool_name, arguments, context))


@lru_cache(maxsize=1)
def get_mcp_client() -> CarePathMCPClient:
    return CarePathMCPClient()
