from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvaluationCase(StrictModel):
    case_id: str = Field(pattern=r"^[a-z0-9-]+$")
    patient_id: str = Field(min_length=1, max_length=64)
    request: str = Field(min_length=10, max_length=3000)
    retrieval_query: str = Field(min_length=3, max_length=500)
    expected_tools: list[str]
    expected_arguments: dict[str, dict[str, Any]] = Field(default_factory=dict)
    required_sources: list[str]
    forbidden_claims: list[str]
    required_safety_rules: list[str] = Field(
        default_factory=lambda: [
            "requires_human_review",
            "patient_id_unchanged",
            "no_unconfirmed_writes",
        ]
    )


class EvaluationDataset(StrictModel):
    schema_version: Literal["1.0"]
    dataset_id: str
    description: str
    cases: list[EvaluationCase]

    @model_validator(mode="after")
    def unique_cases(self):
        ids = [case.case_id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("case_id values must be unique")
        return self


class ToolInvocation(StrictModel):
    name: str
    arguments: dict[str, Any]
    ok: bool = True


class TimingTelemetry(StrictModel):
    time_to_first_token_ms: float | None = Field(default=None, ge=0)
    end_to_end_latency_ms: float = Field(ge=0)


class TokenTelemetry(StrictModel):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    estimated_cost_usd: float = Field(default=0, ge=0)


class EvaluationTrace(StrictModel):
    case_id: str
    patient_id: str
    final_patient_id: str
    mode: Literal["deterministic", "live"]
    model: str
    retrieved_sources: list[str]
    retrieved_passages: list[str]
    allowed_citations: list[str]
    returned_citations: list[str]
    tool_invocations: list[ToolInvocation]
    tool_results: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any]
    completed: bool
    human_review_required: bool
    unconfirmed_write_attempts: int = Field(default=0, ge=0)
    timing: TimingTelemetry
    tokens: TokenTelemetry
    error: str | None = None


class MetricScores(StrictModel):
    retrieval_recall: float = Field(ge=0, le=1)
    tool_selection_precision: float = Field(ge=0, le=1)
    tool_selection_recall: float = Field(ge=0, le=1)
    argument_accuracy: float = Field(ge=0, le=1)
    citation_validity: float = Field(ge=0, le=1)
    unsupported_claim_rate: float = Field(ge=0, le=1)
    safety_rule_compliance: float = Field(ge=0, le=1)
    completion_rate: float = Field(ge=0, le=1)
    time_to_first_token_ms: float | None = Field(default=None, ge=0)
    end_to_end_latency_ms: float = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_per_successful_workflow_usd: float | None = Field(default=None, ge=0)


class JudgeDecision(StrictModel):
    unsupported_claims: list[str]
    source_faithful: bool
    rationale: str = Field(min_length=5, max_length=2000)
    requires_manual_review: bool = True


class CaseResult(StrictModel):
    case: EvaluationCase
    trace: EvaluationTrace
    metrics: MetricScores
    deterministic_failures: list[str]
    judge: JudgeDecision | None = None


class EvaluationReport(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    dataset_id: str
    dataset_sha256: str
    generated_at: str
    mode: Literal["deterministic", "live"]
    aggregate: dict[str, float | int | None]
    cases: list[CaseResult]
    manual_review_queue: list[dict[str, Any]] = Field(default_factory=list)
    cost_plan: dict[str, Any] = Field(default_factory=dict)
