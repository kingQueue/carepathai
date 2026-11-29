"""
Pydantic output schema for grounded generation (Stage 6).

The model MUST return JSON conforming to GenerationOutput.
Every citation in recommended_actions must reference a key
present in the retrieved context — validated by the service layer.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RecommendedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(
        ...,
        min_length=5,
        description="The clinical or administrative action to take.",
    )
    reason: str = Field(
        ...,
        min_length=5,
        description="Evidence-based rationale for the action.",
    )
    citations: list[str] = Field(
        ...,
        description=("Citation keys from retrieved policy passages, e.g. '[HVHS-CARD-007 §2.1]'."),
    )


class GenerationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(
        ...,
        min_length=10,
        description="Concise discharge summary grounded in retrieved policy.",
    )
    recommended_actions: list[RecommendedAction] = Field(
        ...,
        description="Ordered list of recommended actions with evidence citations.",
    )
    uncertainties: list[str] = Field(
        ...,
        description=("Gaps in evidence, unresolved clinical questions, or missing data."),
    )
    requires_human_review: bool = Field(
        ...,
        description="Always True for clinical output — human clinician must approve.",
    )

    @model_validator(mode="after")
    def human_review_always_required(self) -> GenerationOutput:
        """Safety invariant: clinical output always requires human review."""
        if not self.requires_human_review:
            raise ValueError(
                "requires_human_review must be true; "
                "automated clinical output cannot bypass human approval."
            )
        return self


class GenerationRequest(BaseModel):
    """Input schema for POST /api/v1/generate."""

    model_config = ConfigDict(extra="forbid")

    instruction: str = Field(
        ...,
        min_length=10,
        max_length=2000,
        description="Tightly scoped instruction telling the model what to produce.",
        examples=[
            "Generate a discharge summary and action plan for this cardiac patient "
            "based solely on the retrieved hospital policies."
        ],
    )
    patient_summary: str = Field(
        ...,
        min_length=10,
        max_length=3000,
        description=(
            "Condensed patient snapshot: conditions, medications, allergies, recent observations."
        ),
    )
    query: str = Field(
        ...,
        min_length=3,
        max_length=500,
        description="Search query used to retrieve relevant policy passages.",
        examples=["cardiac discharge follow-up requirements"],
    )
    top_k: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Number of policy passages to retrieve.",
    )


class GenerationResponse(BaseModel):
    """Full API response wrapping the validated model output."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    model_used: str
    retrieval_count: int
    retrieved_citation_keys: list[str]
    output: GenerationOutput
    generation_attempts: int = 1
