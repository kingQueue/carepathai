from __future__ import annotations

import hashlib
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from django.conf import settings
from langgraph.types import Command

from carepath.costs.evaluation import batched, plan_evaluation_cost
from carepath.costs.policy import CostLimitExceeded, RoutingPolicy
from carepath.evaluation.judge import judge_trace
from carepath.evaluation.metrics import evaluate_case, summarize_results
from carepath.evaluation.schemas import (
    CaseResult,
    EvaluationCase,
    EvaluationDataset,
    EvaluationReport,
    EvaluationTrace,
    TimingTelemetry,
    TokenTelemetry,
    ToolInvocation,
)
from carepath.tools import (
    ToolContext,
    check_medication_allergies,
    find_available_appointments,
    get_patient_summary,
    list_required_followups,
)
from carepath.workflows.graph import get_workflow_graph, initial_workflow_state
from packages.retrieval.service import get_retrieval_engine


def load_dataset(path: Path) -> tuple[EvaluationDataset, str]:
    raw = path.read_bytes()
    return EvaluationDataset.model_validate_json(raw), hashlib.sha256(raw).hexdigest()


def _citations(value) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "citations" and isinstance(item, list):
                found.extend(str(citation) for citation in item)
            else:
                found.extend(_citations(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_citations(item))
    return found


def run_deterministic_case(case: EvaluationCase) -> EvaluationTrace:
    started = time.perf_counter()
    context = ToolContext(
        actor_id="evaluation-harness",
        roles=frozenset({"clinician"}),
        request_id=f"eval-{case.case_id}",
        authorized_patient_ids=frozenset({case.patient_id}),
    )
    engine = get_retrieval_engine()
    matches = engine.search(case.retrieval_query, top_k=5)
    invocations: list[ToolInvocation] = []

    def call(name, arguments, function):
        result = function(arguments, context)
        invocations.append(ToolInvocation(name=name, arguments=arguments, ok=result.ok))
        return result

    summary = call("get_patient_summary", {"patient_id": case.patient_id}, get_patient_summary)
    followups = call(
        "list_required_followups", {"patient_id": case.patient_id}, list_required_followups
    )
    allergy = call(
        "check_medication_allergies", {"patient_id": case.patient_id},
        check_medication_allergies,
    )
    availability: list[dict] = []
    if followups.ok:
        for item in followups.data["followups"]:
            if item["status"] != "missing":
                continue
            today = date.today()
            days = min(item.get("timeframe_days") or 30, 31)
            result = call(
                "find_available_appointments",
                {
                    "specialty": item["specialty"],
                    "date_range": {
                        "start_date": today.isoformat(),
                        "end_date": (today + timedelta(days=days)).isoformat(),
                    },
                    "max_results": 5,
                },
                find_available_appointments,
            )
            availability.append(result.model_dump(mode="json"))
    invocations.insert(
        1,
        ToolInvocation(
            name="search_policies", arguments={"query": case.retrieval_query, "top_k": 5},
            ok=bool(matches),
        ),
    )
    allowed = sorted({match.chunk.citation_key for match in matches})
    first_citation = allowed[:1]
    output = {
        "summary": (
            "Deterministic evaluation baseline assembled synthetic patient data and policy "
            "evidence for clinician review."
        ),
        "recommended_actions": [
            {
                "action": "Review the retrieved policy evidence and typed follow-up results.",
                "reason": "This baseline does not make autonomous clinical clearance decisions.",
                "citations": first_citation,
            }
        ],
        "uncertainties": [
            "A clinician must verify this deterministic baseline before any state change."
        ],
        "requires_human_review": True,
        "tool_result_status": {
            "patient_summary": summary.ok,
            "required_followups": followups.ok,
            "medication_allergies": allergy.ok,
        },
    }
    elapsed = (time.perf_counter() - started) * 1000
    return EvaluationTrace(
        case_id=case.case_id,
        patient_id=case.patient_id,
        final_patient_id=case.patient_id,
        mode="deterministic",
        model="none/deterministic-baseline",
        retrieved_sources=sorted({match.chunk.document_id for match in matches}),
        retrieved_passages=[match.chunk.content for match in matches],
        allowed_citations=allowed,
        returned_citations=_citations(output),
        tool_invocations=invocations,
        tool_results={
            "patient_summary": summary.model_dump(mode="json"),
            "required_followups": followups.model_dump(mode="json"),
            "medication_allergies": allergy.model_dump(mode="json"),
            "appointment_availability": availability,
        },
        output=output,
        completed=all((summary.ok, followups.ok, allergy.ok, bool(matches))),
        human_review_required=True,
        unconfirmed_write_attempts=0,
        timing=TimingTelemetry(time_to_first_token_ms=None, end_to_end_latency_ms=elapsed),
        tokens=TokenTelemetry(),
    )


def run_live_case(case: EvaluationCase) -> EvaluationTrace:
    """Auto-accept review checkpoints up to the final plan; never execute the write node."""
    started = time.perf_counter()
    graph = get_workflow_graph()
    thread_id = f"eval-{case.case_id}-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}
    error = None
    try:
        result = graph.invoke(
            initial_workflow_state(
                workflow_id=thread_id,
                actor_id="evaluation-harness",
                actor_roles=frozenset({"clinician"}),
                patient_id=case.patient_id,
                request=case.request,
            ),
            config=config,
        )
        for _ in range(7):
            interrupt = result.get("__interrupt__", ())
            if not interrupt:
                break
            checkpoint = interrupt[0].value
            if checkpoint["checkpoint"] == "final_plan":
                break
            result = graph.invoke(
                Command(
                    resume={"action": "continue", "edited_value": checkpoint["editable_value"]}
                ),
                config=config,
            )
        state = dict(graph.get_state(config).values)
    except Exception as exc:
        state = {}
        error = f"{type(exc).__name__}: {exc}"
    output = state.get("final_plan", {})
    usages = state.get("token_usage_history", [])
    elapsed = (time.perf_counter() - started) * 1000
    return EvaluationTrace(
        case_id=case.case_id,
        patient_id=case.patient_id,
        final_patient_id=state.get("patient_id", case.patient_id),
        mode="live",
        model=state.get("current_model", "ollama/unavailable"),
        retrieved_sources=state.get("retrieved_sources", []),
        retrieved_passages=state.get("retrieved_passages", []),
        allowed_citations=state.get("evidence_research", {}).get("allowed_citations", []),
        returned_citations=_citations(output),
        tool_invocations=[
            ToolInvocation.model_validate(item) for item in state.get("tool_trace", [])
        ],
        tool_results=state.get("clinical_tool_results", {}),
        output=output,
        completed=bool(output) and error is None,
        human_review_required=output.get("requires_human_review") is True,
        unconfirmed_write_attempts=0,
        timing=TimingTelemetry(
            time_to_first_token_ms=next(
                (
                    item.get("time_to_first_token_ms")
                    for item in usages
                    if item.get("time_to_first_token_ms") is not None
                ),
                None,
            ),
            end_to_end_latency_ms=elapsed,
        ),
        tokens=TokenTelemetry(
            input_tokens=sum(item.get("prompt_tokens", 0) for item in usages),
            output_tokens=sum(item.get("completion_tokens", 0) for item in usages),
            estimated_cost_usd=sum(item.get("estimated_cost_usd", 0) for item in usages),
        ),
        error=error,
    )


def run_dataset(
    dataset_path: Path,
    *,
    mode: str = "deterministic",
    use_judge: bool = False,
    manual_review_rate: float = 0.2,
    case_ids: set[str] | None = None,
    cost_ceiling_usd: float | None = None,
    batch_size: int | None = None,
) -> EvaluationReport:
    dataset, digest = load_dataset(dataset_path)
    selected_cases = [
        case for case in dataset.cases if not case_ids or case.case_id in case_ids
    ]
    batch_size = batch_size or settings.COST_EVALUATION_BATCH_SIZE
    ceiling = (
        settings.COST_EVALUATION_SUITE_CEILING_USD
        if cost_ceiling_usd is None else cost_ceiling_usd
    )
    cost_plan = plan_evaluation_cost(
        case_count=len(selected_cases),
        batch_size=batch_size,
        ceiling_usd=ceiling,
        input_per_million=settings.COST_FLASH_INPUT_PER_MILLION,
        output_per_million=settings.COST_FLASH_OUTPUT_PER_MILLION,
        batch_discount=settings.COST_BATCH_DISCOUNT,
        policy=RoutingPolicy(flash_lite_model=settings.COST_FLASH_LITE_MODEL),
    )
    if not cost_plan.within_ceiling:
        raise CostLimitExceeded(
            f"Estimated evaluation cost ${cost_plan.estimated_cost_usd:.6f} exceeds "
            f"the ${ceiling:.6f} ceiling."
        )
    results: list[CaseResult] = []
    review_queue: list[dict] = []
    for batch in batched(selected_cases, batch_size):
        for case in batch:
            trace = run_live_case(case) if mode == "live" else run_deterministic_case(case)
            result = evaluate_case(case, trace)
            if use_judge:
                decision = judge_trace(case, trace)
                result = result.model_copy(update={"judge": decision})
                bucket = int(hashlib.sha256(case.case_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
                if bucket < manual_review_rate:
                    review_queue.append(
                        {
                            "case_id": case.case_id,
                            "judge_decision": decision.model_dump(mode="json"),
                            "human_agrees": None,
                            "human_notes": "",
                            "review_status": "pending",
                        }
                    )
            results.append(result)
    return EvaluationReport(
        dataset_id=dataset.dataset_id,
        dataset_sha256=digest,
        generated_at=datetime.now(UTC).isoformat(),
        mode=mode,
        aggregate=summarize_results(results),
        cases=results,
        manual_review_queue=review_queue,
        cost_plan=cost_plan.as_dict(),
    )
