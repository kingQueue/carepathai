from __future__ import annotations

import json
import logging
import os
import secrets
import time
from typing import Annotated, Any

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django
from asgiref.sync import sync_to_async
from django.conf import settings
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field, ValidationError

django.setup()

from carepath.mcp.schemas import MCPRequestMetadata, MCPToolEnvelope  # noqa: E402
from carepath.tools.executor import call_tool  # noqa: E402
from carepath.tools.schemas import (  # noqa: E402
    AppointmentDateRange,
    AvailableAppointmentsResult,
    MedicationAllergyResult,
    PatientSummaryResult,
    RequiredFollowupsResult,
    ToolContext,
)

logger = logging.getLogger("carepath.mcp.server")
AUTH_META = {
    "required": True,
    "scheme": "carepath-shared-token-demo",
    "production_replacement": "OAuth 2.1 bearer token verifier or workload identity",
    "metadata_keys": [
        "carepath.auth_token",
        "carepath.actor_id",
        "carepath.roles",
        "carepath.authorized_patient_ids",
        "carepath.correlation_id",
    ],
}
TRACE_META = {"request_key": "carepath.trace_id", "response_key": "trace_id"}

server = MCPServer(
    name="carepath-enterprise-tools",
    title="CarePath Patient, Formulary, and Scheduling Tools",
    description="Reusable synthetic healthcare integration boundary for authorized AI clients.",
    instructions=(
        "All records are synthetic. Tools require trusted authentication metadata, propagate "
        "trace IDs, and never authorize clinical care."
    ),
    version="1.0.0",
)


def _metadata(ctx: Context) -> MCPRequestMetadata:
    raw_meta = dict(ctx.request_context.meta or {})
    mapped = {
        "auth_token": raw_meta.get("carepath.auth_token", ""),
        "actor_id": raw_meta.get("carepath.actor_id", ""),
        "roles": raw_meta.get("carepath.roles", []),
        "request_id": raw_meta.get("carepath.request_id", ""),
        "trace_id": raw_meta.get("carepath.trace_id", ""),
        "authorized_patient_ids": raw_meta.get("carepath.authorized_patient_ids", []),
        "correlation_id": raw_meta.get("carepath.correlation_id"),
    }
    try:
        metadata = MCPRequestMetadata.model_validate(mapped)
    except ValidationError as exc:
        raise ToolError(
            json.dumps(
                {
                    "code": "mcp_invalid_auth_metadata",
                    "message": "Required MCP authentication or trace metadata is invalid.",
                    "retryable": False,
                }
            )
        ) from exc
    if not secrets.compare_digest(metadata.auth_token, settings.MCP_SHARED_SECRET):
        raise ToolError(
            json.dumps(
                {
                    "code": "mcp_unauthorized",
                    "message": "MCP authentication failed.",
                    "retryable": False,
                }
            )
        )
    return metadata


async def _execute[ResultT: BaseModel](
    tool_name: str,
    payload: dict[str, Any],
    ctx: Context,
    result_type: type[ResultT],
) -> MCPToolEnvelope[ResultT]:
    started = time.perf_counter()
    metadata = _metadata(ctx)
    trusted_context = ToolContext(
        actor_id=metadata.actor_id,
        roles=frozenset(metadata.roles),
        request_id=metadata.request_id,
        authorized_patient_ids=frozenset(metadata.authorized_patient_ids),
        correlation_id=metadata.correlation_id,
    )
    result = await sync_to_async(call_tool, thread_sensitive=True)(
        tool_name, payload, trusted_context
    )
    logger.info(
        json.dumps(
            {
                "event": "mcp_tool_call_completed",
                "tool_name": tool_name,
                "trace_id": metadata.trace_id,
                "request_id": metadata.request_id,
                "actor_id": metadata.actor_id,
                "correlation_id": metadata.correlation_id,
                "ok": result.ok,
                "duration_ms": round((time.perf_counter() - started) * 1000, 3),
                "error_code": result.error.code if result.error else None,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    if not result.ok:
        raise ToolError(json.dumps(result.error.model_dump(mode="json")))
    return MCPToolEnvelope[result_type](
        trace_id=metadata.trace_id,
        tool_name=tool_name,
        data=result_type.model_validate(result.data),
    )


def _tool_meta(domain: str, roles: list[str], timeout_seconds: float) -> dict:
    return {
        "carepath": {
            "domain": domain,
            "authentication": {**AUTH_META, "allowed_roles": roles},
            "timeout_seconds": timeout_seconds,
            "idempotency": "read-only",
            "trace_propagation": TRACE_META,
            "synthetic_data_only": True,
        }
    }


@server.tool(
    description="Read a compact summary for one synthetic patient.",
    meta=_tool_meta("patient", ["clinician", "coordinator", "administrator"], 2.0),
)
async def get_patient_summary(
    patient_id: Annotated[str, Field(min_length=1, max_length=64)],
    ctx: Context,
) -> MCPToolEnvelope[PatientSummaryResult]:
    return await _execute(
        "get_patient_summary", {"patient_id": patient_id}, ctx, PatientSummaryResult
    )


@server.tool(
    description="Run a deterministic synthetic medication/allergy cross-check.",
    meta=_tool_meta("formulary", ["clinician", "administrator"], 2.0),
)
async def check_medication_allergies(
    patient_id: Annotated[str, Field(min_length=1, max_length=64)],
    ctx: Context,
) -> MCPToolEnvelope[MedicationAllergyResult]:
    return await _execute(
        "check_medication_allergies", {"patient_id": patient_id}, ctx, MedicationAllergyResult
    )


@server.tool(
    description="List required and already-booked follow-ups for one synthetic patient.",
    meta=_tool_meta("scheduling", ["clinician", "coordinator", "administrator"], 2.0),
)
async def list_required_followups(
    patient_id: Annotated[str, Field(min_length=1, max_length=64)],
    ctx: Context,
) -> MCPToolEnvelope[RequiredFollowupsResult]:
    return await _execute(
        "list_required_followups", {"patient_id": patient_id}, ctx, RequiredFollowupsResult
    )


@server.tool(
    description="Find bounded synthetic appointment slots for a specialty and date range.",
    meta=_tool_meta("scheduling", ["clinician", "coordinator", "administrator"], 2.0),
)
async def find_available_appointments(
    specialty: Annotated[str, Field(min_length=2, max_length=100)],
    date_range: AppointmentDateRange,
    max_results: Annotated[int, Field(ge=1, le=10)] = 5,
    *,
    ctx: Context,
) -> MCPToolEnvelope[AvailableAppointmentsResult]:
    return await _execute(
        "find_available_appointments",
        {
            "specialty": specialty,
            "date_range": date_range.model_dump(mode="json"),
            "max_results": max_results,
        },
        ctx,
        AvailableAppointmentsResult,
    )


def main() -> None:
    server.run(
        transport="streamable-http",
        host=settings.MCP_SERVER_HOST,
        port=settings.MCP_SERVER_PORT,
        stateless_http=True,
        json_response=True,
    )


if __name__ == "__main__":
    main()
