from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from carepath.tools.schemas import ToolCallResult


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MCPRequestMetadata(StrictModel):
    internal_secret: str = Field(min_length=16)
    actor_id: str = Field(min_length=2, max_length=150)
    roles: list[str] = Field(min_length=1)
    request_id: str = Field(min_length=8, max_length=128)
    trace_id: str = Field(min_length=8, max_length=128)
    authorized_patient_ids: list[str] = Field(default_factory=list)
    correlation_id: str | None = Field(default=None, max_length=64)


class MCPToolEnvelope[ResultT: BaseModel](BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str
    tool_name: str
    data: ResultT


class MCPCallTelemetry(StrictModel):
    tool_name: str
    trace_id: str
    server_trace_id: str | None = None
    trace_verified: bool = False
    transport: str
    duration_ms: float = Field(ge=0)
    connection_attempts: int = Field(ge=1)
    reconnects: int = Field(ge=0)
    timeout_seconds: float = Field(gt=0)
    server_name: str | None = None
    protocol_version: str | None = None
    error_code: str | None = None


class MCPCallOutcome(StrictModel):
    result: ToolCallResult
    telemetry: MCPCallTelemetry


class MCPDiscoveryResult(StrictModel):
    server_name: str | None = None
    server_version: str | None = None
    protocol_version: str | None = None
    transport: str
    connection_attempts: int = Field(ge=1)
    reconnects: int = Field(ge=0)
    tools: list[dict[str, Any]]
