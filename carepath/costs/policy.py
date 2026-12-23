from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class TaskKind(StrEnum):
    VALIDATION = "validation"
    ARITHMETIC = "arithmetic"
    PERMISSIONS = "permissions"
    EMBEDDING = "embedding"
    EXTRACTION = "extraction"
    ROUTING = "routing"
    DRAFTING = "drafting"
    REVIEW = "review"
    EVALUATION = "evaluation"


class RouteTarget(StrEnum):
    DETERMINISTIC = "deterministic_code"
    LOCAL_EMBEDDINGS = "local_embeddings"
    FLASH_LITE = "flash_lite"
    STRONGER_MODEL = "stronger_model"
    BATCH_FLASH_LITE = "batch_flash_lite"
    CACHE = "cached_identical_result"


@dataclass(frozen=True)
class RoutingDecision:
    task: TaskKind
    target: RouteTarget
    model: str
    reason: str
    model_call: bool
    batch: bool = False

    def as_dict(self) -> dict:
        return {
            "task": self.task.value,
            "target": self.target.value,
            "model": self.model,
            "reason": self.reason,
            "model_call": self.model_call,
            "batch": self.batch,
        }


class CostLimitExceeded(RuntimeError):
    """Raised before a model call that would exceed a hard workflow budget."""


class RoutingPolicy:
    """Deterministic, auditable model selection for each bounded task type."""

    deterministic_tasks = {
        TaskKind.VALIDATION,
        TaskKind.ARITHMETIC,
        TaskKind.PERMISSIONS,
    }

    def __init__(
        self,
        *,
        flash_lite_model: str = "gemini-3.1-flash-lite",
        stronger_model: str = "gemini-3.1-pro",
        local_embedding_model: str = "local/hash-embedding-v1",
    ):
        self.flash_lite_model = flash_lite_model
        self.stronger_model = stronger_model
        self.local_embedding_model = local_embedding_model

    def route(
        self,
        task: TaskKind | str,
        *,
        identical_cache_hit: bool = False,
        hard_case: bool = False,
        offline_batch: bool = False,
    ) -> RoutingDecision:
        task = TaskKind(task)
        if identical_cache_hit:
            return RoutingDecision(
                task, RouteTarget.CACHE, "none", "An identical validated result is cached.", False
            )
        if task in self.deterministic_tasks:
            return RoutingDecision(
                task, RouteTarget.DETERMINISTIC, "none", "Code is safer, cheaper, and exact.", False
            )
        if task == TaskKind.EMBEDDING:
            return RoutingDecision(
                task,
                RouteTarget.LOCAL_EMBEDDINGS,
                self.local_embedding_model,
                "Development embeddings remain local and are cached by content hash.",
                False,
            )
        if task == TaskKind.EVALUATION and offline_batch:
            return RoutingDecision(
                task,
                RouteTarget.BATCH_FLASH_LITE,
                self.flash_lite_model,
                "Offline evaluation is grouped into discounted asynchronous batches.",
                True,
                batch=True,
            )
        if hard_case:
            return RoutingDecision(
                task,
                RouteTarget.STRONGER_MODEL,
                self.stronger_model,
                "A human-approved hard-case flag is required for the stronger model.",
                True,
            )
        return RoutingDecision(
            task,
            RouteTarget.FLASH_LITE,
            self.flash_lite_model,
            "Bounded extraction, routing, drafting, and review use the low-cost model.",
            True,
        )


ROLE_TASKS = {
    "coordinator": TaskKind.ROUTING,
    "evidence_researcher": TaskKind.EXTRACTION,
    "care_operations": TaskKind.DRAFTING,
    "safety_reviewer": TaskKind.REVIEW,
    "clarification_coordinator": TaskKind.EXTRACTION,
    "discharge_document_writer": TaskKind.DRAFTING,
    "best_practice_writer": TaskKind.DRAFTING,
    "evaluation_judge": TaskKind.REVIEW,
    "self_check": TaskKind.REVIEW,
}
