from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartWorkflowRequest(StrictModel):
    patient_id: str = Field(min_length=1, max_length=64)
    request: str = Field(min_length=10, max_length=3000)


class ResumeWorkflowRequest(StrictModel):
    action: Literal["continue"] = "continue"
    edited_value: str = Field(min_length=1, max_length=30000)
    confirm_write: bool = False


class ReviewDecision(StrictModel):
    action: Literal["continue"]
    edited_value: str


class ModelUsage(StrictModel):
    role: str
    model: str
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    context_window: int = Field(gt=0)
    time_to_first_token_ms: float | None = Field(default=None, ge=0)
    latency_ms: float | None = Field(default=None, ge=0)
    estimated_cost_usd: float = Field(default=0, ge=0)
    route_target: str = "unrouted"
    cache_hit: bool = False
    reasoning_enabled: bool = False
    budget_estimate_usd: float = Field(default=0, ge=0)


class CoordinatorPlan(StrictModel):
    objective: str = Field(min_length=10)
    retrieval_query: str = Field(min_length=3, max_length=500)
    success_criteria: list[str]
    risks: list[str]


class EvidenceFinding(StrictModel):
    claim: str = Field(min_length=5)
    citations: list[str]


class EvidenceResearch(StrictModel):
    evidence_summary: str = Field(min_length=10)
    findings: list[EvidenceFinding]
    evidence_gaps: list[str]
    allowed_citations: list[str]


class OperationsAction(StrictModel):
    action: str = Field(min_length=5)
    reason: str = Field(min_length=5)
    source_tool: Literal[
        "get_patient_summary",
        "check_medication_allergies",
        "list_required_followups",
        "search_policies",
    ]
    citations: list[str]


class OperationsPlan(StrictModel):
    operations_summary: str = Field(min_length=10)
    actions: list[OperationsAction]
    tool_failures: list[str]
    requires_human_review: Literal[True]


class SafetyReview(StrictModel):
    safe_to_draft: bool
    concerns: list[str]
    unsupported_claims: list[str]
    required_changes: list[str]
    requires_human_review: Literal[True]


class FinalAction(StrictModel):
    action: str = Field(min_length=5)
    reason: str = Field(min_length=5)
    citations: list[str]


class FinalPlan(StrictModel):
    summary: str = Field(min_length=10)
    recommended_actions: list[FinalAction]
    uncertainties: list[str]
    requires_human_review: Literal[True]


class RoleCallResult(StrictModel):
    role: str
    model: str
    output: dict
    usage: ModelUsage


class WorkflowResponse(StrictModel):
    id: str
    correlation_id: str
    status: str
    patient_id: str
    request: str
    checkpoint: dict
    state: dict
    current_role: str
    current_model: str
    usage: ModelUsage | None
    token_usage_history: list[dict]
    security: dict
    audit_events: list[dict]


class ReviewedJson(StrictModel):
    checkpoint: str
    value: dict

    @model_validator(mode="after")
    def nonempty_value(self):
        if not self.value:
            raise ValueError("Reviewed JSON cannot be empty.")
        return self
