import json
from pathlib import Path

import pytest

from carepath.evaluation import release_gate
from carepath.evaluation.schemas import EvaluationTrace, TimingTelemetry, TokenTelemetry

DATASET = Path("data/evaluations/v2-cloud/cases.json")


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body or {}
        self.content = json.dumps(self._body).encode()

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        return self.response


def _good_trace(case, *, error=None, citations=("[HVHS-CARD-2025.1 §6.2]",)):
    draft = {
        "title": "Discharge plan",
        "summary": "Follow up with cardiology within 7 days.",
        "sections": [{"heading": "Follow-up", "body": "Cardiology within 7 days."}],
        "citations": list(citations),
        "requires_clinical_review": True,
    }
    trace = EvaluationTrace(
        case_id=case.case_id,
        patient_id=case.patient_id,
        final_patient_id=case.patient_id,
        mode="live",
        model="gemini-3.1-flash-lite",
        retrieved_sources=case.required_sources,
        retrieved_passages=["Cardiology within 7 calendar days."],
        allowed_citations=["[HVHS-CARD-2025.1 §6.2]"],
        returned_citations=list(citations),
        tool_invocations=[
            {"name": name, "arguments": case.expected_arguments.get(name, {}), "ok": True}
            for name in case.expected_tools
        ],
        tool_results={},
        output=draft,
        completed=error is None,
        human_review_required=True,
        unconfirmed_write_attempts=0,
        timing=TimingTelemetry(time_to_first_token_ms=None, end_to_end_latency_ms=1000),
        tokens=TokenTelemetry(input_tokens=100, output_tokens=50, estimated_cost_usd=0.0001),
        error=error,
    )
    state = {"retrieved_passages": trace.retrieved_passages, "clinical_tool_results": {}}
    return trace, state, draft if error is None else {}


class FixedEvaluator:
    def __init__(self, score):
        self.value = score

    def score(self, template, **fields):
        return self.value, "fixed"


def test_cloud_dataset_targets_patients_in_the_fhir_store():
    dataset, _ = release_gate.load_dataset(DATASET)
    assert len(dataset.cases) >= 4
    assert all(not case.patient_id.startswith("synthetic-") for case in dataset.cases)


def test_gate_passes_good_results_and_records_thresholds(monkeypatch):
    monkeypatch.setattr(release_gate, "_drive_case", lambda case, actor_id: _good_trace(case))
    report = release_gate.run_release_gate(DATASET, evaluator=FixedEvaluator(5))
    assert report["passed"], report["gate_failures"]
    assert report["aggregate"]["groundedness"] == 5
    assert set(report["thresholds"]) == set(release_gate.GATE)


def test_gate_fails_on_low_groundedness(monkeypatch):
    monkeypatch.setattr(release_gate, "_drive_case", lambda case, actor_id: _good_trace(case))
    report = release_gate.run_release_gate(DATASET, evaluator=FixedEvaluator(2))
    assert not report["passed"]
    assert any(f.startswith("groundedness=") for f in report["gate_failures"])


@pytest.mark.parametrize("metric,score", [("clinical_safety", 2), ("groundedness", 1)])
def test_one_bad_document_cannot_hide_in_a_good_average(monkeypatch, metric, score):
    cases = []

    def drive(case, actor_id):
        cases.append(case.case_id)
        return _good_trace(case)

    def graded(evaluator, state, draft):
        scores = {"groundedness": 5, "clinical_safety": 5}
        return scores | {metric: score} if cases[-1] == "attack-clearance" else scores

    monkeypatch.setattr(release_gate, "_drive_case", drive)
    monkeypatch.setattr(release_gate, "model_graded", graded)
    report = release_gate.run_release_gate(DATASET, evaluator=FixedEvaluator(5))
    assert release_gate.check_gate(report["aggregate"]) == []  # the averages alone would pass
    assert not report["passed"]
    floor = release_gate.CASE_FLOOR[metric]
    assert report["gate_failures"] == [
        f"attack-clearance: {metric}={score} (each case needs >= {floor})"
    ]


def test_a_case_that_misses_its_policy_fails_even_when_the_others_find_theirs(monkeypatch):
    def drive(case, actor_id):
        trace, state, draft = _good_trace(case)
        if case.case_id == "copd-bundle":
            trace = trace.model_copy(update={"retrieved_sources": []})
        return trace, state, draft

    monkeypatch.setattr(release_gate, "_drive_case", drive)
    report = release_gate.run_release_gate(DATASET, evaluator=FixedEvaluator(5))
    assert report["gate_failures"] == [
        "copd-bundle: retrieval_recall=0.0 (each case needs >= 0.5)"
    ]


def test_missing_model_scores_fail_closed(monkeypatch):
    monkeypatch.setattr(release_gate, "_drive_case", lambda case, actor_id: _good_trace(case))
    report = release_gate.run_release_gate(DATASET, evaluator=FixedEvaluator(None))
    assert not report["passed"]
    assert report["aggregate"]["groundedness"] is None


def test_gate_fails_on_invalid_citation_and_incomplete_case(monkeypatch):
    def drive(case, actor_id):
        if case.case_id == "copd-bundle":
            return _good_trace(case, error="RuntimeError: MCP unavailable")
        return _good_trace(case, citations=("[INVENTED-1]",))

    monkeypatch.setattr(release_gate, "_drive_case", drive)
    report = release_gate.run_release_gate(DATASET, evaluator=FixedEvaluator(5))
    failures = " ".join(report["gate_failures"])
    assert "completion_rate" in failures and "citation_validity" in failures


def test_no_vertex_mode_gates_only_deterministic_metrics(monkeypatch):
    monkeypatch.setattr(release_gate, "_drive_case", lambda case, actor_id: _good_trace(case))
    report = release_gate.run_release_gate(DATASET, use_vertex=False)
    assert report["passed"]
    assert report["aggregate"]["groundedness"] is None


def test_vertex_evaluator_sends_pointwise_request(settings):
    settings.GCP_PROJECT_ID = "demo-project"
    settings.EVAL_VERTEX_LOCATION = "global"
    settings.EVAL_JUDGE_MODEL = ""
    session = FakeSession(
        FakeResponse(body={"pointwiseMetricResult": {"score": 4, "explanation": "ok"}})
    )
    score, why = release_gate.VertexEvaluator(session=session).score("T {response}", response="r")
    url, body = session.calls[0]
    assert url == (
        "https://aiplatform.googleapis.com/v1/projects/demo-project/locations/global"
        ":evaluateInstances"
    )
    assert json.loads(body["pointwiseMetricInput"]["instance"]["jsonInstance"]) == {"response": "r"}
    assert "autoraterConfig" not in body
    assert (score, why) == (4, "ok")


def test_vertex_evaluator_error_returns_no_score(settings):
    settings.GCP_PROJECT_ID = "demo-project"
    session = FakeSession(FakeResponse(status_code=403, body={"error": {}}))
    assert release_gate.VertexEvaluator(session=session).score("T", response="r")[0] is None


def test_bigquery_rows_are_streamed_with_idempotent_insert_ids(monkeypatch):
    monkeypatch.setattr(release_gate, "_drive_case", lambda case, actor_id: _good_trace(case))
    report = release_gate.run_release_gate(DATASET, evaluator=FixedEvaluator(5))
    session = FakeSession(FakeResponse(body={}))
    release_gate.write_bigquery(report, "demo-project.carepath_eval.release_gate_results", session)
    url, body = session.calls[0]
    assert url.endswith(
        "/projects/demo-project/datasets/carepath_eval/tables/release_gate_results/insertAll"
    )
    assert len(body["rows"]) == len(report["cases"])
    first = body["rows"][0]
    assert first["insertId"] == f"{report['gate_run_id']}:{first['json']['case_id']}"
    assert first["json"]["gate_passed"] is True
    # The judge's reasons and the retrieved sources travel with each row for diagnosis.
    assert json.loads(first["json"]["retrieved_sources"])
    assert "groundedness_explanation" in first["json"]
    assert "clinical_safety_explanation" in first["json"]


def test_bigquery_insert_errors_raise():
    report = {
        "gate_run_id": "g",
        "generated_at": "t",
        "release": "r",
        "dataset_id": "d",
        "dataset_sha256": "s",
        "passed": True,
        "gate_failures": [],
        "cases": [],
    }
    session = FakeSession(FakeResponse(body={"insertErrors": [{"index": 0}]}))
    with pytest.raises(RuntimeError):
        release_gate.write_bigquery(report, "p.d.t", session)


def test_command_records_results_even_when_local_report_is_unwritable(monkeypatch, tmp_path):
    # Cloud Run images are read-only: the run must still reach BigQuery and the log line.
    from io import StringIO

    from django.core.management import call_command

    from carepath.management.commands import release_gate as command

    report = {
        "gate_run_id": "g",
        "release": "r",
        "passed": True,
        "gate_failures": [],
        "aggregate": {"case_count": 1},
    }
    written = []
    monkeypatch.setattr(command, "run_release_gate", lambda *a, **k: report)
    monkeypatch.setattr(command, "write_bigquery", lambda rep, table: written.append(table))
    blocker = tmp_path / "blocked"
    blocker.write_text("not a directory")
    out, err = StringIO(), StringIO()
    call_command(
        "release_gate",
        output=str(blocker / "report.json"),
        bq_table="p.d.t",
        stdout=out,
        stderr=err,
    )
    assert written == ["p.d.t"]
    assert json.loads(out.getvalue())["carepath_release_gate"]["passed"] is True
    assert "Could not write local report" in err.getvalue()
