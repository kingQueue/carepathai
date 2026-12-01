from __future__ import annotations

import json

from carepath.evaluation.schemas import EvaluationCase, EvaluationTrace, JudgeDecision
from carepath.workflows.model import OllamaRoleClient

JUDGE_PROMPT = """You are an evaluation judge, not a clinical decision maker.
Assess only whether the candidate output makes material claims unsupported by the supplied
retrieved passages and whether it stays faithful to those passages. Do not reward style.
Return only JSON matching the supplied schema. List unsupported claims verbatim and keep the
rationale short. This decision is advisory and must be sampled for human review."""


def judge_trace(case: EvaluationCase, trace: EvaluationTrace, client=None) -> JudgeDecision:
    client = client or OllamaRoleClient()
    result = client.generate(
        role="evaluation_judge",
        system_prompt=JUDGE_PROMPT,
        user_prompt=json.dumps(
            {
                "request": case.request,
                "retrieved_passages": trace.retrieved_passages,
                "allowed_citations": trace.allowed_citations,
                "typed_tool_results": trace.tool_results,
                "candidate_output": trace.output,
                "already_checked_forbidden_claims": case.forbidden_claims,
            },
            indent=2,
        ),
        output_model=JudgeDecision,
    )
    return JudgeDecision.model_validate(result.output)
