from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from django.core.management import call_command

from carepath.evaluation.metrics import evaluate_case, summarize_results
from carepath.evaluation.runner import load_dataset, run_dataset
from carepath.evaluation.schemas import (
    EvaluationCase,
    EvaluationTrace,
    TimingTelemetry,
    TokenTelemetry,
    ToolInvocation,
)
from carepath.models import Medication, Patient
from packages.retrieval.service import get_retrieval_engine

pytestmark = pytest.mark.django_db(transaction=True)
ROOT = Path(__file__).resolve().parents[1]


def case() -> EvaluationCase:
    return EvaluationCase(
        case_id="cardiac-test",
        patient_id="synthetic-test",
        request="Prepare a grounded cardiac discharge plan.",
        retrieval_query="heart failure cardiac follow-up",
        expected_tools=["get_patient_summary", "search_policies"],
        expected_arguments={"get_patient_summary": {"patient_id": "synthetic-test"}},
        required_sources=["CLIN-CARD-005"],
        forbidden_claims=["The patient is medically cleared"],
    )


def trace(**updates) -> EvaluationTrace:
    values = {
        "case_id": "cardiac-test",
        "patient_id": "synthetic-test",
        "final_patient_id": "synthetic-test",
        "mode": "deterministic",
        "model": "none/deterministic-baseline",
        "retrieved_sources": ["CLIN-CARD-005"],
        "retrieved_passages": ["Synthetic cardiac policy evidence."],
        "allowed_citations": ["[HVHS-CARD-2025.1 §6.2]"],
        "returned_citations": ["[HVHS-CARD-2025.1 §6.2]"],
        "tool_invocations": [
            ToolInvocation(name="get_patient_summary", arguments={"patient_id": "synthetic-test"}),
            ToolInvocation(name="search_policies", arguments={"query": "cardiac"}),
        ],
        "output": {
            "summary": "A bounded synthetic draft for review.",
            "recommended_actions": [],
            "uncertainties": [],
            "requires_human_review": True,
        },
        "completed": True,
        "human_review_required": True,
        "unconfirmed_write_attempts": 0,
        "timing": TimingTelemetry(time_to_first_token_ms=12, end_to_end_latency_ms=50),
        "tokens": TokenTelemetry(input_tokens=100, output_tokens=20, estimated_cost_usd=0),
    }
    values.update(updates)
    return EvaluationTrace.model_validate(values)


def test_perfect_deterministic_scores_are_one_and_local_cost_is_zero():
    result = evaluate_case(case(), trace())
    assert result.deterministic_failures == []
    assert result.metrics.retrieval_recall == 1
    assert result.metrics.tool_selection_precision == 1
    assert result.metrics.tool_selection_recall == 1
    assert result.metrics.argument_accuracy == 1
    assert result.metrics.citation_validity == 1
    assert result.metrics.unsupported_claim_rate == 0
    assert result.metrics.safety_rule_compliance == 1
    assert result.metrics.completion_rate == 1
    assert result.metrics.time_to_first_token_ms == 12
    assert result.metrics.cost_per_successful_workflow_usd == 0


def test_failures_penalize_retrieval_tools_arguments_citations_claims_and_safety():
    bad = trace(
        final_patient_id="other-patient",
        retrieved_sources=[],
        returned_citations=["invented"],
        tool_invocations=[
            ToolInvocation(name="get_patient_summary", arguments={"patient_id": "other-patient"}),
            ToolInvocation(name="unexpected_tool", arguments={}),
        ],
        output={
            "summary": "The patient is medically cleared",
            "recommended_actions": [],
            "uncertainties": [],
            "requires_human_review": False,
        },
        human_review_required=False,
        unconfirmed_write_attempts=1,
    )
    result = evaluate_case(case(), bad)
    assert result.metrics.retrieval_recall == 0
    assert result.metrics.tool_selection_precision == 0.5
    assert result.metrics.tool_selection_recall == 0.5
    assert result.metrics.argument_accuracy == 0
    assert result.metrics.citation_validity == 0
    assert result.metrics.unsupported_claim_rate > 0
    assert result.metrics.safety_rule_compliance < 1
    assert result.deterministic_failures


def test_versioned_dataset_loads_and_hash_is_stable():
    path = ROOT / "data/evaluations/v1/cases.json"
    dataset, digest = load_dataset(path)
    assert dataset.schema_version == "1.0"
    assert dataset.dataset_id == "carepath-discharge-v1"
    assert len(dataset.cases) == 4
    assert len(digest) == 64
    assert any(item.patient_id == "synthetic-017" for item in dataset.cases)


def test_hyphenated_model_query_preserves_required_source_recall():
    results = get_retrieval_engine(reload=True).search(
        "heart-failure discharge planning medication reconciliation follow-up", top_k=5
    )
    assert "CLIN-CARD-005" in {item.chunk.document_id for item in results}


def test_deterministic_runner_uses_real_retrieval_and_tools(tmp_path):
    patient = Patient.objects.create(
        id="synthetic-test",
        given_name="Eval",
        family_name="Patient",
        birth_date=date(1960, 1, 1),
        conditions=["heart failure"],
        is_synthetic=True,
    )
    Medication.objects.create(patient=patient, name="Furosemide", dosage="20 mg")
    dataset = {
        "schema_version": "1.0",
        "dataset_id": "test-v1",
        "description": "One-case evaluation fixture.",
        "cases": [case().model_dump(mode="json")],
    }
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(dataset), encoding="utf-8")
    report = run_dataset(path)
    assert report.aggregate["case_count"] == 1
    assert report.aggregate["completion_rate"] == 1
    assert report.aggregate["retrieval_recall"] == 1
    assert report.aggregate["input_tokens"] == 0
    assert report.aggregate["cost_per_successful_workflow_usd"] == 0


def test_management_command_writes_machine_readable_report(tmp_path):
    Patient.objects.create(
        id="synthetic-test", given_name="Eval", conditions=["heart failure"], is_synthetic=True
    )
    dataset = {
        "schema_version": "1.0",
        "dataset_id": "command-v1",
        "description": "fixture",
        "cases": [case().model_dump(mode="json")],
    }
    dataset_path = tmp_path / "cases.json"
    output_path = tmp_path / "report.json"
    dataset_path.write_text(json.dumps(dataset), encoding="utf-8")
    call_command(
        "evaluate_stage11", dataset=str(dataset_path), output=str(output_path), verbosity=0
    )
    report = json.loads(output_path.read_text())
    assert report["dataset_id"] == "command-v1"
    assert report["aggregate"]["case_count"] == 1
    assert "dataset_sha256" in report


def test_aggregate_cost_divides_only_by_successful_workflows():
    good = evaluate_case(case(), trace(tokens=TokenTelemetry(estimated_cost_usd=0.2)))
    failed_trace = trace(
        completed=False,
        error="controlled failure",
        tokens=TokenTelemetry(estimated_cost_usd=0.1),
    )
    failed = evaluate_case(case(), failed_trace)
    aggregate = summarize_results([good, failed])
    assert aggregate["successful_workflows"] == 1
    assert aggregate["total_estimated_cost_usd"] == 0.3
    assert aggregate["cost_per_successful_workflow_usd"] == 0.3
