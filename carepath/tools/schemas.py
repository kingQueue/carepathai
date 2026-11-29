from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolContext(StrictModel):
    """Trusted context supplied by the application, never by the model."""

    actor_id: str = Field(min_length=2, max_length=150)
    roles: frozenset[str] = Field(min_length=1)
    request_id: str = Field(min_length=8, max_length=128)


class ToolFailure(StrictModel):
    code: str
    message: str
    retryable: bool
    details: dict = Field(default_factory=dict)


class ToolCallResult(StrictModel):
    tool_name: str
    call_id: str
    ok: bool
    attempts: int = Field(ge=0)
    duration_ms: float = Field(ge=0)
    data: dict | None = None
    error: ToolFailure | None = None
    idempotent: bool


class GetPatientSummaryInput(StrictModel):
    patient_id: str = Field(min_length=1, max_length=64)


class MedicationSummary(StrictModel):
    name: str
    dosage: str
    status: str


class ObservationSummary(StrictModel):
    display_name: str
    value: str
    unit: str


class PatientSummaryResult(StrictModel):
    patient_id: str
    full_name: str
    birth_date: date | None
    conditions: list[str]
    allergies: list[str]
    medications: list[MedicationSummary]
    recent_observations: list[ObservationSummary]
    is_synthetic: bool


class CheckMedicationAllergiesInput(StrictModel):
    patient_id: str = Field(min_length=1, max_length=64)


class MedicationAllergyConflict(StrictModel):
    medication: str
    allergy: str
    rule: str
    severity: Literal["potential_conflict"] = "potential_conflict"


class MedicationAllergyResult(StrictModel):
    patient_id: str
    checked_medications: int = Field(ge=0)
    documented_allergies: list[str]
    conflicts: list[MedicationAllergyConflict]
    has_conflicts: bool
    disclaimer: str


class SearchPoliciesInput(StrictModel):
    query: str = Field(min_length=3, max_length=500)
    top_k: int = Field(default=5, ge=1, le=10)


class PolicyMatch(StrictModel):
    citation_key: str
    document_id: str
    document_title: str
    section_title: str
    content: str
    score: float = Field(gt=0)


class PolicySearchResult(StrictModel):
    query: str
    count: int = Field(ge=0)
    matches: list[PolicyMatch]


class ListRequiredFollowupsInput(StrictModel):
    patient_id: str = Field(min_length=1, max_length=64)


class RequiredFollowup(StrictModel):
    specialty: str
    timeframe_days: int | None = Field(default=None, ge=1)
    status: str
    source: str
    reason: str


class RequiredFollowupsResult(StrictModel):
    patient_id: str
    followups: list[RequiredFollowup]
    missing_count: int = Field(ge=0)


class DraftAction(StrictModel):
    action: str = Field(min_length=5, max_length=1000)
    reason: str = Field(min_length=5, max_length=2000)
    citations: list[str]


class DraftPlanPayload(StrictModel):
    request_text: str = Field(min_length=10, max_length=2000)
    summary: str = Field(min_length=10, max_length=5000)
    recommended_actions: list[DraftAction]
    uncertainties: list[str]
    requires_human_review: Literal[True]


class SaveDraftPlanInput(StrictModel):
    patient_id: str = Field(min_length=1, max_length=64)
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    plan: DraftPlanPayload


class SaveDraftPlanResult(StrictModel):
    patient_id: str
    plan_id: str
    status: Literal["draft"]
    created: bool
    idempotent_replay: bool
    created_by: str
    created_at: datetime
