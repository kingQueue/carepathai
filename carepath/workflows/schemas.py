from __future__ import annotations

import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartWorkflowRequest(StrictModel):
    patient_id: str = Field(min_length=1, max_length=64)
    request: str = Field(min_length=10, max_length=3000)


class CustomPromptRequest(StrictModel):
    """Administrators only: free-form prompt, free-form answer, no output schema."""

    prompt: str = Field(min_length=3, max_length=8000)
    include_workflow_context: bool = True


class InferenceFeedbackRequest(StrictModel):
    step_id: UUID
    correct: StrictBool
    # What was wrong, in the reviewer's words. Steers the second answer.
    correction: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def correction_needs_a_no(self):
        if self.correct and self.correction.strip():
            raise ValueError("Only an incorrect answer can have a correction.")
        return self


class ResumeWorkflowRequest(StrictModel):
    action: Literal["continue"] = "continue"
    edited_value: str = Field(min_length=1, max_length=30000)
    confirm_write: bool = False


class ReviewDecision(StrictModel):
    action: Literal["continue"]
    edited_value: str
    # No person saw this step.
    automatic: bool = False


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
    purpose: Literal["workflow", "self_check", "retry"] = "workflow"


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
    # The fixed rule this came from; blank when the model or a person added it.
    rule_id: str = Field(default="", max_length=100)
    action: str = Field(min_length=5)
    reason: str = Field(min_length=5)
    source_tool: Literal[
        "get_patient_summary",
        "check_medication_allergies",
        "list_required_followups",
        "search_policies",
    ]
    citations: list[str]


class MedicationSafetyFlag(StrictModel):
    # The deterministic check this came from; blank when the model or a person added it.
    check_id: str = Field(default="", max_length=64)
    medications: list[str] = Field(min_length=1)
    concern: str = Field(min_length=5)
    recommended_review: str = Field(min_length=5)
    citations: list[str] = Field(default_factory=list)


class OperationsPlan(StrictModel):
    operations_summary: str = Field(min_length=10)
    actions: list[OperationsAction]
    medication_safety_flags: list[MedicationSafetyFlag] = Field(default_factory=list)
    tool_failures: list[str]
    requires_human_review: Literal[True]


class SafetyReview(StrictModel):
    # Models answer in this order: findings first and the verdict last, so the verdict follows from
    # the findings. already_in_plan comes before required_changes for the same reason. It has a
    # default for reviews saved before it existed, but a model must always answer it.
    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(required=list(schema["properties"]))
    )

    concerns: list[str]
    unsupported_claims: list[str]
    already_in_plan: list[str] = Field(default_factory=list)
    required_changes: list[str]
    safe_to_draft: bool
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


class ClarificationQuestion(StrictModel):
    question_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]+$")
    label: str = Field(min_length=3, max_length=100)
    question: str = Field(min_length=10, max_length=500)
    why_needed: str = Field(min_length=5, max_length=500)
    answer_hint: str = Field(default="", max_length=300)

    @field_validator("question_id", mode="before")
    @classmethod
    def normalize_question_id(cls, value):
        normalized = "".join(
            character if character.isalnum() or character == "_" else "-"
            for character in str(value).strip().casefold()
        )
        return re.sub(r"-+", "-", normalized).strip("-")


class DischargeQuestionnaire(StrictModel):
    introduction: str = Field(min_length=10, max_length=500)
    questions: list[ClarificationQuestion] = Field(max_length=12)


class ClarificationResponse(StrictModel):
    question_id: str = Field(min_length=3, max_length=64)
    answer: str = Field(default="", max_length=2000)
    omit: bool = False

    @model_validator(mode="after")
    def answered_or_omitted(self):
        if self.omit and self.answer.strip():
            raise ValueError("An omitted item cannot also contain an answer.")
        if not self.omit and not self.answer.strip():
            raise ValueError("Provide an answer or explicitly omit the item.")
        return self


class ClarificationSubmission(StrictModel):
    responses: list[ClarificationResponse] = Field(max_length=12)


class PolicyConflictResolution(StrictModel):
    conflict_id: str = Field(min_length=8, max_length=64)
    selection_type: Literal["policy", "best_practice", "custom"]
    selected_citation: str = Field(default="", max_length=300)
    selected_best_practice_id: str = Field(default="", max_length=64)
    custom_response: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def one_resolution(self):
        if self.selection_type == "policy" and not self.selected_citation.strip():
            raise ValueError("Select one of the listed policies.")
        if self.selection_type == "custom" and not self.custom_response.strip():
            raise ValueError("Enter the approved custom direction.")
        if self.selection_type == "best_practice" and not self.selected_best_practice_id.strip():
            raise ValueError("Select one of the displayed best practices.")
        populated = sum(
            bool(value.strip())
            for value in (
                self.selected_citation,
                self.selected_best_practice_id,
                self.custom_response,
            )
        )
        if populated != 1:
            raise ValueError("Choose exactly one policy, best practice, or custom direction.")
        return self


class PolicyConflictSubmission(StrictModel):
    resolutions: list[PolicyConflictResolution] = Field(min_length=1, max_length=12)


class BestPracticeDraft(StrictModel):
    conflict_id: str = Field(min_length=8, max_length=64)
    topic: str = Field(min_length=3, max_length=100)
    title: str = Field(min_length=5, max_length=160)
    summary: str = Field(min_length=10, max_length=2000)
    recommendation: str = Field(min_length=10, max_length=3000)
    rationale: str = Field(min_length=10, max_length=3000)
    applicability_conditions: list[str] = Field(max_length=30)
    citations: list[str] = Field(min_length=2, max_length=20)
    requires_admin_review: Literal[True]


class BestPracticeProposalSet(StrictModel):
    proposals: list[BestPracticeDraft] = Field(min_length=1, max_length=12)


class DocumentSection(StrictModel):
    heading: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=3, max_length=5000)


class DischargeDocumentDraft(StrictModel):
    title: str = Field(min_length=5, max_length=160)
    summary: str = Field(min_length=10, max_length=5000)
    sections: list[DocumentSection] = Field(min_length=1, max_length=20)
    citations: list[str] = Field(default_factory=list, max_length=50)
    decision_support_notes: list[str] = Field(default_factory=list, max_length=20)
    requires_clinical_review: Literal[True]


class RoleCallResult(StrictModel):
    role: str
    model: str
    output: dict
    usage: ModelUsage
    # Self-check and first-attempt calls behind this answer, kept so their cost is counted.
    other_usages: list[ModelUsage] = Field(default_factory=list)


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
    document: dict | None = None


class ReviewedJson(StrictModel):
    checkpoint: str
    value: dict

    @model_validator(mode="after")
    def nonempty_value(self):
        if not self.value:
            raise ValueError("Reviewed JSON cannot be empty.")
        return self
