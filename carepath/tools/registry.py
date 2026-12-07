from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel

from carepath.tools.handlers import (
    handle_check_medication_allergies,
    handle_find_available_appointments,
    handle_get_patient_summary,
    handle_list_required_followups,
    handle_save_draft_plan,
    handle_search_policies,
)
from carepath.tools.schemas import (
    AvailableAppointmentsResult,
    CheckMedicationAllergiesInput,
    FindAvailableAppointmentsInput,
    GetPatientSummaryInput,
    ListRequiredFollowupsInput,
    MedicationAllergyResult,
    PatientSummaryResult,
    PolicySearchResult,
    RequiredFollowupsResult,
    SaveDraftPlanInput,
    SaveDraftPlanResult,
    SearchPoliciesInput,
    ToolContext,
)

ToolHandler = Callable[[BaseModel, ToolContext], BaseModel]


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 2
    backoff_seconds: float = 0.05
    retry_on_timeout: bool = False


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    input_model: type[BaseModel]
    result_model: type[BaseModel]
    handler: ToolHandler
    allowed_roles: frozenset[str]
    timeout_seconds: float
    retry_policy: RetryPolicy
    idempotency: str
    read_only: bool = True
    requires_confirmation: bool = False


CLINICAL_READ = frozenset(
    {"clinician", "coordinator", "administrator", "care_coordinator", "admin"}
)
MEDICATION_READ = frozenset({"clinician", "administrator", "pharmacist", "admin"})
POLICY_READ = frozenset(
    {"clinician", "coordinator", "administrator", "pharmacist", "care_coordinator", "admin"}
)

TOOL_REGISTRY = {
    "get_patient_summary": ToolDefinition(
        name="get_patient_summary",
        description="Read a compact summary for one synthetic patient.",
        input_model=GetPatientSummaryInput,
        result_model=PatientSummaryResult,
        handler=handle_get_patient_summary,
        allowed_roles=CLINICAL_READ,
        timeout_seconds=2.0,
        retry_policy=RetryPolicy(),
        idempotency="read-only and naturally idempotent",
    ),
    "check_medication_allergies": ToolDefinition(
        name="check_medication_allergies",
        description="Run a deterministic training-only medication/allergy cross-check.",
        input_model=CheckMedicationAllergiesInput,
        result_model=MedicationAllergyResult,
        handler=handle_check_medication_allergies,
        allowed_roles=MEDICATION_READ,
        timeout_seconds=2.0,
        retry_policy=RetryPolicy(),
        idempotency="read-only and naturally idempotent",
    ),
    "search_policies": ToolDefinition(
        name="search_policies",
        description="Search only the configured indexed synthetic hospital policy corpus.",
        input_model=SearchPoliciesInput,
        result_model=PolicySearchResult,
        handler=handle_search_policies,
        allowed_roles=POLICY_READ,
        timeout_seconds=10.0,
        retry_policy=RetryPolicy(max_attempts=2, backoff_seconds=0.05),
        idempotency="read-only and naturally idempotent",
    ),
    "list_required_followups": ToolDefinition(
        name="list_required_followups",
        description="List deterministic synthetic follow-up requirements and missing visits.",
        input_model=ListRequiredFollowupsInput,
        result_model=RequiredFollowupsResult,
        handler=handle_list_required_followups,
        allowed_roles=CLINICAL_READ,
        timeout_seconds=2.0,
        retry_policy=RetryPolicy(),
        idempotency="read-only and naturally idempotent",
    ),
    "find_available_appointments": ToolDefinition(
        name="find_available_appointments",
        description=(
            "Find bounded synthetic local appointment slots for one specialty and date range."
        ),
        input_model=FindAvailableAppointmentsInput,
        result_model=AvailableAppointmentsResult,
        handler=handle_find_available_appointments,
        allowed_roles=CLINICAL_READ,
        timeout_seconds=2.0,
        retry_policy=RetryPolicy(),
        idempotency="read-only and naturally idempotent",
    ),
    "save_draft_plan": ToolDefinition(
        name="save_draft_plan",
        description="Create a review-required draft plan; never approves or executes it.",
        input_model=SaveDraftPlanInput,
        result_model=SaveDraftPlanResult,
        handler=handle_save_draft_plan,
        allowed_roles=CLINICAL_READ,
        timeout_seconds=5.0,
        retry_policy=RetryPolicy(max_attempts=2, backoff_seconds=0.05),
        idempotency="required key; exact replay returns the original draft",
        read_only=False,
        requires_confirmation=True,
    ),
}


def get_tool_catalog() -> list[dict]:
    """Return model-facing schemas without exposing handlers, SQL, or URLs."""
    return [
        {
            "name": definition.name,
            "description": definition.description,
            "input_schema": definition.input_model.model_json_schema(),
            "result_schema": definition.result_model.model_json_schema(),
            "timeout_seconds": definition.timeout_seconds,
            "retry_policy": {
                "max_attempts": definition.retry_policy.max_attempts,
                "backoff_seconds": definition.retry_policy.backoff_seconds,
                "retry_on_timeout": definition.retry_policy.retry_on_timeout,
            },
            "idempotency": definition.idempotency,
            "read_only": definition.read_only,
            "requires_confirmation": definition.requires_confirmation,
        }
        for definition in TOOL_REGISTRY.values()
    ]
