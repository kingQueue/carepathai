from __future__ import annotations

from dataclasses import dataclass

from carepath.costs.policy import CostLimitExceeded, RouteTarget, RoutingDecision


@dataclass(frozen=True)
class WorkflowBudget:
    max_model_calls: int
    max_total_tokens: int
    max_estimated_cost_usd: float

    def check(
        self,
        *,
        prior_calls: int,
        prior_tokens: int,
        prior_cost_usd: float,
        estimated_input_tokens: int,
        decision: RoutingDecision,
        flash_input_per_million: float,
        strong_input_per_million: float,
    ) -> float:
        if not decision.model_call:
            return 0
        rate = (
            strong_input_per_million
            if decision.target == RouteTarget.STRONGER_MODEL
            else flash_input_per_million
        )
        estimated_cost = estimated_input_tokens / 1_000_000 * rate
        if prior_calls + 1 > self.max_model_calls:
            raise CostLimitExceeded("Workflow model-call budget exceeded.")
        if prior_tokens + estimated_input_tokens > self.max_total_tokens:
            raise CostLimitExceeded("Workflow token budget exceeded before model invocation.")
        if prior_cost_usd + estimated_cost > self.max_estimated_cost_usd:
            raise CostLimitExceeded("Workflow dollar budget exceeded before model invocation.")
        return estimated_cost


def estimate_tokens(*texts: str) -> int:
    return max(1, sum(len(text) for text in texts) // 4)
