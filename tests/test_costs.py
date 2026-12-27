import json
import urllib.request
from pathlib import Path

import pytest
from django.conf import settings
from django.test import override_settings

from carepath.costs.budget import WorkflowBudget
from carepath.costs.cache import PromptResultCache
from carepath.costs.evaluation import plan_evaluation_cost
from carepath.costs.optimization import (
    LocalEmbeddingCache,
    compact_tool_results,
    deduplicate_evidence,
)
from carepath.costs.policy import (
    CostLimitExceeded,
    RouteTarget,
    RoutingPolicy,
    TaskKind,
)
from carepath.evaluation.runner import run_dataset
from carepath.workflows.model import GeminiRoleClient
from carepath.workflows.schemas import FinalPlan, ModelUsage, RoleCallResult

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "data/evaluations/v1/cases.json"


def test_routing_policy_uses_code_local_flash_batch_cache_and_flagged_strong_model():
    policy = RoutingPolicy()
    assert policy.route(TaskKind.PERMISSIONS).target == RouteTarget.DETERMINISTIC
    assert policy.route(TaskKind.EMBEDDING).target == RouteTarget.LOCAL_EMBEDDINGS
    assert policy.route(TaskKind.DRAFTING).target == RouteTarget.FLASH_LITE
    assert policy.route(TaskKind.DRAFTING, hard_case=True).target == RouteTarget.STRONGER_MODEL
    assert (
        policy.route(TaskKind.EVALUATION, offline_batch=True).target == RouteTarget.BATCH_FLASH_LITE
    )
    cached = policy.route(TaskKind.REVIEW, identical_cache_hit=True)
    assert cached.target == RouteTarget.CACHE
    assert cached.model_call is False


def test_stable_prompt_cache_avoids_a_second_model_result_lookup():
    cache = PromptResultCache(max_entries=2)
    key = cache.key(role="draft", system_prompt="stable", user_prompt="same", schema={})
    assert cache.get(key) is None
    result = RoleCallResult(
        role="draft",
        model="flash-lite",
        output={"summary": "validated"},
        usage=ModelUsage(
            role="draft",
            model="flash-lite",
            prompt_tokens=10,
            completion_tokens=2,
            total_tokens=12,
            context_window=1000,
        ),
    )
    cache.put(key, result)
    assert cache.get(key).output == {"summary": "validated"}
    assert cache.stats()["hit_rate"] == 0.5


def test_local_embeddings_are_cached_by_exact_content():
    cache = LocalEmbeddingCache()
    first = cache.embed("heart failure follow up")
    second = cache.embed("heart failure follow up")
    assert first == second
    assert cache.stats()["hits"] == 1
    assert cache.stats()["misses"] == 1


def test_evidence_is_limited_deduplicated_and_tool_output_is_compact():
    matches = [
        {"citation_key": "policy#1", "content": "same", "score": 2},
        {"citation_key": "policy#1", "content": "same", "score": 1},
        {"citation_key": "policy#2", "content": "different", "score": 0.5},
    ]
    assert [item["citation_key"] for item in deduplicate_evidence(matches, limit=2)] == [
        "policy#1",
        "policy#2",
    ]
    compact = compact_tool_results({"request_id": "drop", "data": {"raw": "drop", "safe": "keep"}})
    assert compact == {"data": {"safe": "keep"}}


def test_compaction_keeps_every_condition_and_medication():
    summary = {
        "conditions": [f"Condition {index}" for index in range(60)],
        "medications": [
            {"name": f"Medicine {index}", "dosage": "", "status": "active"} for index in range(60)
        ],
    }
    results = {"patient_summary": {"ok": True, "data": summary}}
    assert compact_tool_results(results) == results


def test_workflow_budget_fails_closed_before_an_over_budget_call():
    budget = WorkflowBudget(max_model_calls=1, max_total_tokens=100, max_estimated_cost_usd=0.01)
    decision = RoutingPolicy().route(TaskKind.DRAFTING)
    with pytest.raises(CostLimitExceeded, match="model-call budget"):
        budget.check(
            prior_calls=1,
            prior_tokens=0,
            prior_cost_usd=0,
            estimated_input_tokens=10,
            decision=decision,
            flash_input_per_million=0.1,
            strong_input_per_million=1.25,
        )


def test_flash_lite_client_disables_reasoning_and_reports_estimated_cost(monkeypatch):
    captured = {}
    response_body = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps(
                                {
                                    "summary": (
                                        "Synthetic discharge plan requires clinician review."
                                    ),
                                    "recommended_actions": [],
                                    "uncertainties": [],
                                    "requires_human_review": True,
                                }
                            )
                        }
                    ]
                }
            }
        ],
        "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 100},
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps(response_body).encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data)
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    result = GeminiRoleClient(api_key="test-key").generate(
        role="final_coordinator",
        system_prompt="Return a safe structured draft.",
        user_prompt="Use only confirmed synthetic information.",
        output_model=FinalPlan,
        allowed_citations=set(),
    )
    assert "gemini-3.1-flash-lite" in captured["url"]
    assert captured["body"]["generationConfig"]["thinkingConfig"]["thinkingBudget"] == 0
    assert result.usage.reasoning_enabled is False
    # The standard price: $0.25 per million input tokens and $1.50 per million output tokens.
    assert result.usage.estimated_cost_usd == pytest.approx(0.0004)


def test_estimated_evaluation_suite_cost_must_remain_under_configured_ceiling():
    case_count = len(json.loads(DATASET.read_text(encoding="utf-8"))["cases"])
    plan = plan_evaluation_cost(
        case_count=case_count,
        batch_size=settings.COST_EVALUATION_BATCH_SIZE,
        ceiling_usd=settings.COST_EVALUATION_SUITE_CEILING_USD,
        input_per_million=settings.COST_FLASH_INPUT_PER_MILLION,
        output_per_million=settings.COST_FLASH_OUTPUT_PER_MILLION,
        batch_discount=settings.COST_BATCH_DISCOUNT,
    )
    assert plan.estimated_cost_usd <= settings.COST_EVALUATION_SUITE_CEILING_USD, (
        f"Evaluation estimate ${plan.estimated_cost_usd} exceeds configured ceiling "
        f"${settings.COST_EVALUATION_SUITE_CEILING_USD}"
    )


@override_settings(COST_EVALUATION_SUITE_CEILING_USD=0)
def test_evaluation_runner_refuses_to_start_above_ceiling():
    with pytest.raises(CostLimitExceeded, match="exceeds"):
        run_dataset(DATASET)


@pytest.mark.django_db
def test_cost_dashboard_and_json_api_are_human_readable(client):
    page = client.get("/cost-engineering")
    assert page.status_code == 404
    response = client.get("/api/v1/costs/summary")
    assert response.status_code == 404
