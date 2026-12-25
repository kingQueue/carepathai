import os
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from langgraph.checkpoint.memory import InMemorySaver
from langsmith.utils import tracing_is_enabled

from carepath.fhir.synthea import DATA_FILENAME, load_patients
from carepath.management.commands import generate_training_logs as command
from carepath.models import InferenceLog, PolicyDecisionFeedback, WorkflowRun
from carepath.training.batch import BATCH_ACTOR, plan_runs
from carepath.training.dataset import release_gate_patients, release_gate_requests
from carepath.workflows.graph import build_workflow
from carepath.workflows.model import WorkflowModelError
from tests.test_workflow import FakeMCPClient, FakeRoleClient, patient  # noqa: F401

# The tools read the database from another thread, so the data must be committed.
pytestmark = pytest.mark.django_db(transaction=True)
MODEL = "test-gemma"


@pytest.fixture(scope="module")
def cohort():
    return load_patients(Path("data") / DATA_FILENAME)


@pytest.fixture
def batch(patient, monkeypatch, settings, cohort):  # noqa: F811
    """The real command and workflow with a fake model, always for the one fake patient."""
    # The command selects the local model through the environment; undo that after each test.
    monkeypatch.setenv("MODEL_PROVIDER", "vertex")
    monkeypatch.setenv("OLLAMA_MODEL", MODEL)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    client = FakeRoleClient()
    client.model = f"ollama/{MODEL}"
    graph = build_workflow(InMemorySaver(), client, FakeMCPClient())
    monkeypatch.setattr("carepath.workflows.service.get_workflow_graph", lambda: graph)
    monkeypatch.setattr(command, "check_mcp", lambda: None)
    real_run = command.run_unattended
    monkeypatch.setattr(
        command,
        "run_unattended",
        lambda planned: real_run(type(planned)(patient.id, planned.request)),
    )
    return client


def test_plan_has_unique_requests_and_leaves_gate_cases_out(cohort):
    gate = release_gate_patients()
    plan = list(plan_runs(cohort, excluded_patients=gate))
    requests = [item.request for item in plan]
    assert len(plan) >= 100
    assert len(set(requests)) == len(requests)
    assert not {item.patient_id for item in plan} & gate
    assert not set(requests) & release_gate_requests()
    # The first 100 entries (17 workflows) each come from a different patient.
    assert len({item.patient_id for item in plan[:17]}) == 17
    # The planner continues where an earlier batch stopped.
    assert next(plan_runs(cohort, excluded_patients=gate, used_requests=requests[:3])) == plan[3]


def test_batch_fills_the_log_and_continues(batch, capsys):
    call_command("generate_training_logs", entries=7)
    logs = InferenceLog.objects.all()
    first = logs.count()
    assert first >= 7
    assert {log.model for log in logs} == {f"ollama/{MODEL}"}
    assert all(log.human_correct is None and not log.payload_uri for log in logs)
    assert set(WorkflowRun.objects.values_list("actor_id", flat=True)) == {BATCH_ACTOR}
    # Unattended policy choices never become precedents for real cases.
    assert not PolicyDecisionFeedback.objects.filter(approved_for_reuse=True).exists()

    call_command("generate_training_logs", entries=7)
    assert InferenceLog.objects.count() == first
    call_command("generate_training_logs", entries=first + 1)
    assert InferenceLog.objects.count() > first
    texts = list(WorkflowRun.objects.values_list("request_text", flat=True))
    assert len(texts) == len(set(texts))


def test_batch_never_uses_the_cloud_model_or_langsmith(batch):
    call_command("generate_training_logs", entries=1)
    assert os.environ["MODEL_PROVIDER"] == "ollama"
    assert not tracing_is_enabled()


def test_batch_stops_after_repeated_failures(batch, monkeypatch, capsys):
    def offline(**kwargs):
        raise WorkflowModelError("model offline")

    monkeypatch.setattr(batch, "generate", offline)
    with pytest.raises(CommandError, match="3 runs failed in a row"):
        call_command("generate_training_logs", entries=5)
    assert WorkflowRun.objects.count() == 3


@pytest.mark.parametrize(
    "evidence",
    [{"failed_tools": ["patient_summary"]}, {"missing_categories": ["policy_evidence"]}],
)
def test_answers_made_without_patient_data_or_policies_do_not_count(evidence):
    from carepath.training.batch import count_entries, problem

    run = WorkflowRun.objects.create(
        thread_id="t",
        patient_id="p",
        actor_id=BATCH_ACTOR,
        status=WorkflowRun.Status.COMPLETED,
        state_json={"evidence_sufficiency": evidence},
    )
    assert "answered without" in problem(run)
    assert count_entries([run]) == 0


def test_dry_run_calls_nothing(batch, capsys):
    call_command("generate_training_logs", entries=12, dry_run=True)
    assert not WorkflowRun.objects.exists()
    assert capsys.readouterr().out.count("\n") == 3
