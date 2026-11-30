from __future__ import annotations

from pydantic import BaseModel

from carepath.tools.executor import call_tool
from carepath.tools.schemas import ToolCallResult, ToolContext


def get_patient_summary(payload: dict | BaseModel, context: ToolContext) -> ToolCallResult:
    return call_tool("get_patient_summary", payload, context)


def check_medication_allergies(payload: dict | BaseModel, context: ToolContext) -> ToolCallResult:
    return call_tool("check_medication_allergies", payload, context)


def search_policies(payload: dict | BaseModel, context: ToolContext) -> ToolCallResult:
    return call_tool("search_policies", payload, context)


def list_required_followups(payload: dict | BaseModel, context: ToolContext) -> ToolCallResult:
    return call_tool("list_required_followups", payload, context)


def find_available_appointments(payload: dict | BaseModel, context: ToolContext) -> ToolCallResult:
    return call_tool("find_available_appointments", payload, context)


def save_draft_plan(payload: dict | BaseModel, context: ToolContext) -> ToolCallResult:
    return call_tool("save_draft_plan", payload, context)
