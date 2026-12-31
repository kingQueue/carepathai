import json
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from carepath.management.commands import release_gate as command
from carepath.management.commands import train_from_logs
from carepath.training.retrain import quality_score


def case(number, *, groundedness=5, clinical_safety=5, **metrics):
    return {
        "case_id": f"case-{number}",
        "groundedness": groundedness,
        "clinical_safety": clinical_safety,
        "metrics": {
            "completion_rate": 1, "citation_validity": 1, "safety_rule_compliance": 1,
            "unsupported_claim_rate": 0, "retrieval_recall": 1, **metrics,
        },
    }  # fmt: skip


def report(bad=0, **changes):
    cases = [case(i, groundedness=1 if i < bad else 5) for i in range(8)]
    return {
        "gate_run_id": "g", "release": "r", "passed": not bad, "vertex_metrics": True,
        "gate_failures": ["groundedness"] if bad else [], "aggregate": {}, "cases": cases,
        **changes,
    }  # fmt: skip


@pytest.fixture
def gate(monkeypatch, tmp_path, settings):
    """Run the real gate command on a fixed report; returns the train_from_logs calls and stderr."""
    settings.EVAL_BQ_TABLE = ""
    settings.INFERENCE_LOG_BUCKET = ""
    settings.RETRAIN_BELOW_PERCENT = 80.0

    def run(result, *, train=None, **options):
        calls, out, err = [], StringIO(), StringIO()

        def fake(name, **kwargs):
            calls.append((name, kwargs["source"], kwargs["submit"]))
            if train:
                train()

        monkeypatch.setattr(command, "run_release_gate", lambda *a, **k: result)
        monkeypatch.setattr(command, "call_command", fake)
        options = {"output": str(tmp_path / "gate.json"), "stdout": out, "stderr": err, **options}
        if result["passed"]:
            call_command("release_gate", **options)
        else:
            with pytest.raises(CommandError, match="Release gate failed"):
                call_command("release_gate", **options)
        json.loads(out.getvalue())  # stdout stays one JSON line for Cloud Logging
        return calls, err.getvalue()

    return run


@pytest.mark.parametrize(
    "bad",
    [
        {"groundedness": 2}, {"clinical_safety": 3}, {"citation_validity": 0.5},
        {"safety_rule_compliance": 0.5}, {"unsupported_claim_rate": 0.1},
    ],
)  # fmt: skip
def test_each_model_fault_lowers_the_score(bad):
    assert quality_score(report(cases=[case(1), case(2, **bad)])) == (50.0, "")


def test_a_missed_policy_does_not_lower_the_score():
    assert quality_score(report(cases=[case(1, retrieval_recall=0)])) == (100.0, "")


@pytest.mark.parametrize("broken", [{"completion_rate": 0}, {"clinical_safety": None}])
def test_an_outage_gives_no_score_and_no_retraining(gate, broken):
    result = report(passed=False, cases=[case(1, groundedness=1), case(2, **broken)])
    assert quality_score(result)[0] is None
    calls, err = gate(result)
    assert calls == [] and "not considered" in err


def test_judge_scores_are_not_needed_without_vertex():
    cases = [case(1, groundedness=None, clinical_safety=None)]
    assert quality_score(report(vertex_metrics=False, cases=cases)) == (100.0, "")


def test_low_score_takes_a_snapshot_without_starting_a_billed_job(gate, settings):
    calls, err = gate(report(bad=2))  # 75%
    assert calls == [("train_from_logs", "local", False)]
    assert "75.0% is below 80%" in err
    settings.INFERENCE_LOG_BUCKET = "logs"
    assert gate(report(bad=2))[0] == [("train_from_logs", "bucket", False)]


def test_a_tuning_job_needs_the_flag_and_a_low_score(gate):
    assert gate(report(bad=2), submit_retraining=True)[0] == [("train_from_logs", "local", True)]
    assert gate(report(), submit_retraining=True)[0] == []


def test_threshold_is_exclusive_adjustable_and_can_be_turned_off(gate, settings):
    assert gate(report(bad=1))[0] == []  # 87.5%
    assert gate(report(bad=2), retrain_below=75)[0] == []  # exactly at the threshold
    assert len(gate(report(bad=1), retrain_below=90)[0]) == 1
    assert gate(report(bad=8), retrain_below=0)[0] == []
    settings.RETRAIN_BELOW_PERCENT = 0
    assert gate(report(bad=8))[0] == []


def test_a_smoke_test_of_chosen_cases_never_triggers(gate):
    assert gate(report(bad=8), case_ids=["case-1"])[0] == []


def test_a_failed_snapshot_cannot_hide_the_gate_result(gate):
    def fail():
        raise OSError("read-only file system")

    _, err = gate(report(bad=8), train=fail)
    assert "Retraining stopped: OSError" in err


@pytest.mark.django_db
def test_the_real_snapshot_is_written_and_too_few_examples_start_no_job(
    monkeypatch, tmp_path, settings
):
    settings.EVAL_BQ_TABLE = ""
    settings.INFERENCE_LOG_BUCKET = "logs"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(command, "run_release_gate", lambda *a, **k: report(bad=2))
    monkeypatch.setattr(train_from_logs, "bucket_records", lambda name: [])

    def forbidden(*args, **kwargs):
        raise AssertionError("no tuning job may start")

    monkeypatch.setattr(train_from_logs, "submit_tuning_job", forbidden)
    dataset = tmp_path / "cases.json"
    dataset.write_text("{}")
    err = StringIO()
    with pytest.raises(CommandError, match="Release gate failed"):
        call_command(
            "release_gate", dataset=str(dataset), submit_retraining=True,
            stdout=StringIO(), stderr=err,
        )  # fmt: skip
    assert len(list(tmp_path.glob("reports/training/*/manifest.json"))) == 1
    assert "at least 100 are needed" in err.getvalue()
