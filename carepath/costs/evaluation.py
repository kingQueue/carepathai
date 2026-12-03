from __future__ import annotations

import math
from dataclasses import dataclass

from carepath.costs.policy import RoutingPolicy, TaskKind


@dataclass(frozen=True)
class EvaluationCostPlan:
    case_count: int
    batch_count: int
    batch_size: int
    route: str
    model: str
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_cost_usd: float
    ceiling_usd: float

    @property
    def within_ceiling(self) -> bool:
        return self.estimated_cost_usd <= self.ceiling_usd

    def as_dict(self) -> dict:
        return {**self.__dict__, "within_ceiling": self.within_ceiling}


def plan_evaluation_cost(
    *,
    case_count: int,
    batch_size: int,
    ceiling_usd: float,
    input_tokens_per_case: int = 6000,
    output_tokens_per_case: int = 1200,
    input_per_million: float = 0.10,
    output_per_million: float = 0.40,
    batch_discount: float = 0.50,
    policy: RoutingPolicy | None = None,
) -> EvaluationCostPlan:
    policy = policy or RoutingPolicy()
    decision = policy.route(TaskKind.EVALUATION, offline_batch=True)
    input_tokens = case_count * input_tokens_per_case
    output_tokens = case_count * output_tokens_per_case
    cost = (
        input_tokens / 1_000_000 * input_per_million
        + output_tokens / 1_000_000 * output_per_million
    ) * batch_discount
    return EvaluationCostPlan(
        case_count=case_count,
        batch_count=math.ceil(case_count / batch_size) if case_count else 0,
        batch_size=batch_size,
        route=decision.target.value,
        model=decision.model,
        estimated_input_tokens=input_tokens,
        estimated_output_tokens=output_tokens,
        estimated_cost_usd=round(cost, 8),
        ceiling_usd=ceiling_usd,
    )


def batched(items: list, batch_size: int):
    for index in range(0, len(items), batch_size):
        yield items[index : index + batch_size]
