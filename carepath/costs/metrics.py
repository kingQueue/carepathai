from __future__ import annotations

import json
import os
from pathlib import Path

from django.conf import settings

from carepath.costs.cache import get_prompt_cache
from carepath.costs.evaluation import plan_evaluation_cost
from carepath.costs.optimization import get_embedding_cache
from carepath.costs.policy import RoutingPolicy, TaskKind
from carepath.models import ObservabilitySpan


def cost_summary() -> dict:
    policy = RoutingPolicy(
        flash_lite_model=settings.COST_FLASH_LITE_MODEL,
        stronger_model=settings.COST_STRONGER_MODEL,
    )
    routes = [
        policy.route(TaskKind.VALIDATION),
        policy.route(TaskKind.EMBEDDING),
        policy.route(TaskKind.EXTRACTION),
        policy.route(TaskKind.ROUTING),
        policy.route(TaskKind.DRAFTING),
        policy.route(TaskKind.REVIEW),
        policy.route(TaskKind.DRAFTING, hard_case=True),
        policy.route(TaskKind.EVALUATION, offline_batch=True),
        policy.route(TaskKind.DRAFTING, identical_cache_hit=True),
    ]
    dataset_path = Path(settings.BASE_DIR) / "data/evaluations/v1/cases.json"
    case_count = len(json.loads(dataset_path.read_text(encoding="utf-8"))["cases"])
    plan = plan_evaluation_cost(
        case_count=case_count,
        batch_size=settings.COST_EVALUATION_BATCH_SIZE,
        ceiling_usd=settings.COST_EVALUATION_SUITE_CEILING_USD,
        input_per_million=settings.COST_FLASH_INPUT_PER_MILLION,
        output_per_million=settings.COST_FLASH_OUTPUT_PER_MILLION,
        batch_discount=settings.COST_BATCH_DISCOUNT,
        policy=policy,
    )
    recent_spans = ObservabilitySpan.objects.filter(name="model call").order_by("-started_at")[:20]
    return {
        "routing_policy": [decision.as_dict() for decision in routes],
        "runtime": {
            "development_backend": os.environ.get("MODEL_PROVIDER", "ollama"),
            "flash_lite_model": settings.COST_FLASH_LITE_MODEL,
            "stronger_model": settings.COST_STRONGER_MODEL,
            "reasoning_enabled": False,
        },
        "budgets": {
            "max_model_calls_per_workflow": settings.COST_WORKFLOW_MAX_MODEL_CALLS,
            "max_tokens_per_workflow": settings.COST_WORKFLOW_MAX_TOTAL_TOKENS,
            "max_cost_per_workflow_usd": settings.COST_WORKFLOW_MAX_USD,
            "evaluation_suite_ceiling_usd": settings.COST_EVALUATION_SUITE_CEILING_USD,
        },
        "evaluation_cost_plan": plan.as_dict(),
        "caches": {
            "stable_prompts": get_prompt_cache().stats(),
            "local_embeddings": get_embedding_cache().stats(),
        },
        "optimizations": [
            {"name": "Summarized patient context", "status": "active"},
            {
                "name": (
                    f"Retrieved chunks capped at {settings.COST_MAX_RETRIEVED_CHUNKS}, plus "
                    f"{settings.COST_MAX_PATIENT_POLICY_CHUNKS} the patient record calls for"
                ),
                "status": "active",
            },
            {"name": "Evidence deduplicated by citation and content hash", "status": "active"},
            {"name": "Local embeddings cached by content hash", "status": "active"},
            {"name": "Stable structured prompts cached", "status": "active"},
            {"name": "Tool transport telemetry removed before prompts", "status": "active"},
            {"name": "Reasoning disabled for bounded tasks", "status": "active"},
            {"name": "Evaluation cases grouped into batches", "status": "active"},
            {"name": "Hard calls, token, and dollar budgets", "status": "active"},
        ],
        "recent_routes": [
            {
                "correlation_id": str(item.correlation_id),
                "role": item.metadata.get("role"),
                "target": item.metadata.get("route_target", item.metadata.get("target")),
                "model": item.metadata.get("model"),
                "cache_hit": item.metadata.get("cache_hit", False),
                "tokens": item.metadata.get("total_tokens", 0),
                "cost_usd": item.metadata.get("estimated_cost_usd", 0),
            }
            for item in recent_spans
        ],
        "architecture_changes": [
            "Workflow model calls now pass through policy → cache → budget → backend.",
            "Retrieval now caps and deduplicates evidence and warms a local embedding cache.",
            "Evaluation now creates a batch cost plan and fails closed above its ceiling.",
            "Cost route, cache, token, and estimate metadata are attached to model spans.",
        ],
    }
