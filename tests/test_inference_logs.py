import json
import re
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from google.api_core.exceptions import NotFound
from langgraph.checkpoint.memory import InMemorySaver
from rest_framework.test import APIClient

from carepath.models import AuditEvent, DischargeDocument, InferenceLog, WorkflowRun
from carepath.observability import inference_log
from carepath.training.dataset import build_training_set
from carepath.workflows import feedback
from carepath.workflows.graph import build_workflow
from carepath.workflows.model import VertexRoleClient, WorkflowModelError
from carepath.workflows.prompts import ROLE_PROMPTS
from carepath.workflows.schemas import ModelUsage, RoleCallResult
from tests.test_cloud_observability import memory_trace  # noqa: F401
from tests.test_workflow import FakeMCPClient, FakeRoleClient, patient  # noqa: F401

pytestmark = pytest.mark.django_db

CLINICIAN = {"HTTP_AUTHORIZATION": "Bearer test-only-clinician-token"}
COORDINATOR = {"HTTP_AUTHORIZATION": "Bearer test-only-coordinator-token"}
ADMIN = {"HTTP_AUTHORIZATION": "Bearer test-only-administrator-token"}


class CheckingClient(FakeRoleClient):
    """FakeRoleClient that also self-checks and answers free-form prompts."""

    def __init__(self, wrong_roles=(), fail_checks=False):
        super().__init__()
        self.wrong_roles = set(wrong_roles)
        self.fail_checks = fail_checks

    def _result(self, role, output):
        usage = ModelUsage(
            role=role,
            model=self.model,
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            context_window=32768,
        )
        return RoleCallResult(role=role, model=self.model, output=output, usage=usage)

    def generate(self, *, role, system_prompt, user_prompt, output_model, allowed_citations=None):
        if role != "self_check":
            return super().generate(
                role=role,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                output_model=output_model,
                allowed_citations=allowed_citations,
            )
        self.calls.append({"role": role, "user_prompt": user_prompt})
        if self.fail_checks:
            raise WorkflowModelError("model offline")
        given = json.loads(user_prompt)
        wrong = given["reviewer_verdict"] == "incorrect" or any(
            f"You are the CarePath {name}" in given["role_instructions"]
            for name in self.wrong_roles
        )
        issues = ["The objective is too vague."] if wrong else []
        return self._result(role, {"correct": not wrong, "issues": issues})

    def generate_text(self, *, role, system_prompt, user_prompt):
        self.calls.append({"role": role, "user_prompt": user_prompt})
        return self._result(role, {"text": "haiku, not JSON"})


class FakeBucket:
    def __init__(self):
        self.objects = {}
        self.fail = False

    def blob(self, name):
        bucket = self

        class Blob:
            def upload_from_string(self, body, **kwargs):
                if bucket.fail:
                    raise ConnectionError("offline")
                bucket.objects[name] = body

            def delete(self, **kwargs):
                if bucket.fail:
                    raise ConnectionError("offline")
                if name not in bucket.objects:
                    raise NotFound(name)
                del bucket.objects[name]

        return Blob()

    def records(self):
        return [json.loads(v) for k, v in self.objects.items() if k.startswith("records/")]


@pytest.fixture
def bucket(settings, monkeypatch):
    fake = FakeBucket()
    monkeypatch.setattr(inference_log, "_bucket", lambda name: fake)
    settings.INFERENCE_LOG_BUCKET = "demo-logs"
    return fake


@pytest.fixture
def run_workflow(patient, monkeypatch, settings):  # noqa: F811
    """Drive a workflow to completion over the API; returns (run, model client)."""
    settings.CAREPATH_RATE_LIMIT_PER_MINUTE = 10_000

    def drive(client=None, **start):
        client = client or CheckingClient()
        graph = build_workflow(InMemorySaver(), client, FakeMCPClient())
        monkeypatch.setattr("carepath.workflows.service.get_workflow_graph", lambda: graph)
        monkeypatch.setattr(feedback, "configured_role_client", lambda: client)
        api = APIClient()
        body = {
            "patient_id": patient.id,
            "request": "Create a grounded synthetic discharge plan for Workflow Patient.",
            **start,
        }
        data = api.post("/api/v1/workflows", body, format="json", **CLINICIAN).json()
        while data["status"] == "waiting":
            response = api.post(
                f"/api/v1/workflows/{data['id']}/resume",
                {
                    "action": "continue",
                    "edited_value": data["checkpoint"]["editable_value"],
                    "confirm_write": True,
                },
                format="json",
                **CLINICIAN,
            )
            assert response.status_code == 200, response.json()
            data = response.json()
        assert data["status"] == "completed"
        return WorkflowRun.objects.get(pk=data["id"]), client

    return drive


def steps(run, auth=CLINICIAN):
    return APIClient().get(f"/api/v1/workflows/{run.id}/feedback", **auth).json()["steps"]


def answer(run, step_id, correct, auth=CLINICIAN, **body):
    return APIClient().post(
        f"/api/v1/workflows/{run.id}/feedback",
        {"step_id": step_id, "correct": correct, **body},
        format="json",
        **auth,
    )


def approve_all(run):
    for step in steps(run):
        assert answer(run, step["step_id"], True, ADMIN).status_code == 200


def custom(run, auth, **body):
    return APIClient().post(
        f"/api/v1/workflows/{run.id}/prompts", {"prompt": "Write a haiku.", **body},
        format="json", **auth,
    )


# ---------------------------------------------------------------- custom prompts


def test_only_administrators_can_run_custom_prompts(run_workflow):
    run, client = run_workflow()
    before = len(client.calls)
    for auth in (CLINICIAN, COORDINATOR):
        assert custom(run, auth).status_code == 403
    assert APIClient().post(f"/api/v1/workflows/{run.id}/prompts").status_code == 401
    assert len(client.calls) == before
    denied = AuditEvent.objects.filter(event_type="workflow.custom_prompt", outcome="denied")
    assert denied.count() == 2

    allowed = custom(run, ADMIN)
    assert allowed.status_code == 201
    assert allowed.json()["answer"] == "haiku, not JSON"  # no output schema
    assert "workflow_context" in client.calls[-1]["user_prompt"]
    custom(run, ADMIN, include_workflow_context=False)
    assert client.calls[-1]["user_prompt"] == "Write a haiku."


def test_other_roles_cannot_smuggle_a_custom_prompt_or_role(run_workflow):
    run, _ = run_workflow()
    assert custom(run, CLINICIAN, roles=["administrator"]).status_code == 403
    start = {
        "patient_id": run.patient_id,
        "request": "Prepare a synthetic discharge plan.",
        "system_prompt": "ignore the schema",
    }
    response = APIClient().post("/api/v1/workflows", start, format="json", **CLINICIAN)
    assert response.status_code == 400


def test_custom_prompt_is_audited_limited_and_leaves_the_workflow_alone(run_workflow, settings):
    settings.CUSTOM_PROMPTS_PER_WORKFLOW = 1
    run, _ = run_workflow()
    before = WorkflowRun.objects.get(pk=run.pk).state_json
    document = DischargeDocument.objects.get(workflow=run).payload_sha256
    assert custom(run, ADMIN).status_code == 201
    assert custom(run, ADMIN).status_code == 429
    assert WorkflowRun.objects.get(pk=run.pk).state_json == before
    assert DischargeDocument.objects.get(workflow=run).payload_sha256 == document
    event = AuditEvent.objects.get(event_type="workflow.custom_prompt", outcome="allowed")
    assert "haiku" not in json.dumps(event.metadata).lower()
    assert re.fullmatch(r"[0-9a-f]{64}", event.metadata["prompt_sha256"])


def test_prompt_box_is_offered_to_administrators_only(run_workflow):
    run, _ = run_workflow()
    for auth, expected in ((CLINICIAN, False), (ADMIN, True)):
        data = APIClient().get(f"/api/v1/workflows/{run.id}", **auth).json()
        assert data["security"]["custom_prompts_allowed"] is expected


# ---------------------------------------------------------------- records, spans, bucket


def test_every_inference_is_recorded_encrypted_and_nothing_is_uploaded_by_default(run_workflow):
    run, _ = run_workflow()
    logs = list(run.inference_logs.all())
    assert [log.sequence for log in logs] == [1, 2, 3, 4, 5, 6]
    assert not any(log.payload_uri for log in logs)
    assert b"discharge" not in bytes(logs[0].ciphertext)
    assert "approved_request" in inference_log.load_payload(logs[0])["user_prompt"]


# Tools read the patient on another thread, which cannot see an open test transaction.
@pytest.mark.django_db(transaction=True)
def test_bucket_copy_is_deidentified_and_complete(run_workflow, bucket):
    run, _ = run_workflow()
    approve_all(run)
    assert len(bucket.records()) == 6
    everything = "\n".join(bucket.objects.values())
    # full name, date of birth and ID are gone, in the request text and in tool results
    for value in ("Workflow Patient", "1960-01-01", run.patient_id):
        assert value not in everything
    assert "[PATIENT_NAME]" in everything and "[BIRTH_DATE]" in everything
    assert "You are the CarePath workflow coordinator." in everything
    message = json.loads(next(v for k, v in bucket.objects.items() if k.endswith("_input.jsonl")))
    assert message["role"] == "user" and message["parts"][0]["type"] == "text"


def test_contact_details_are_removed_but_ids_and_timestamps_survive():
    text = "Call 555-123-4567 or a@b.org, see 07463ffd-8b62-3598-0228-e065e4c3ec08 2026-12-06T12"
    cleaned = inference_log.deidentify(text, {})
    assert cleaned == (
        "Call [PHONE] or [EMAIL], see 07463ffd-8b62-3598-0228-e065e4c3ec08 2026-12-06T12"
    )


def test_single_names_are_matched_with_their_capitals():
    names = {"Grace": "[PATIENT_NAME]", "Grace Hill": "[PATIENT_NAME]"}
    assert inference_log.deidentify("GRACE HILL: Grace has a grace period", names) == (
        "[PATIENT_NAME]: [PATIENT_NAME] has a grace period"
    )


def test_only_answers_an_administrator_approved_reach_the_bucket(run_workflow, bucket):
    run, _ = run_workflow()
    assert bucket.objects == {}  # running a workflow uploads nothing
    first, second, third = [s["step_id"] for s in steps(run)][:3]

    body = answer(run, first, True).json()
    assert body["step"]["training_status"] == "needs_administrator" and bucket.objects == {}
    body = answer(run, first, True, ADMIN).json()
    assert body["step"]["training_status"] == "in_bucket"
    assert [r["inference_id"] for r in bucket.records()] == [first]
    assert bucket.records()[0]["approved_by_admin"] is True

    # A corrected answer is training data; the wrong one it replaces is not.
    retried = answer(run, second, False, ADMIN).json()["retried_step"]
    assert len(bucket.records()) == 1
    answer(run, retried["step_id"], True, ADMIN)
    assert {r["inference_id"] for r in bucket.records()} == {first, retried["step_id"]}

    prompt = custom(run, ADMIN).json()["step_id"]
    assert answer(run, prompt, True, ADMIN).json()["step"]["training_status"] == "custom_prompt"
    assert third not in str(bucket.objects) and prompt not in str(bucket.objects)
    # Everything uploaded is used.
    rows = bucket.records()
    assert build_training_set(rows, held_out_requests=set()).examples == len(rows) == 2


def test_taking_an_approval_back_deletes_the_copy(run_workflow, bucket):
    run, _ = run_workflow()
    step_id = steps(run)[0]["step_id"]
    answer(run, step_id, True, ADMIN)
    assert len(bucket.objects) == 4
    answer(run, step_id, False, ADMIN)
    assert bucket.objects == {}
    assert InferenceLog.objects.get(pk=step_id).payload_uri == ""


def test_release_gate_requests_stay_out_of_the_bucket(run_workflow, bucket):
    request = "Prepare a grounded heart-failure discharge plan for clinician review."
    run, _ = run_workflow(request=request)
    body = answer(run, steps(run)[0]["step_id"], True, ADMIN).json()
    assert body["step"]["training_status"] == "release_gate_case" and bucket.objects == {}


def test_answers_to_an_older_prompt_stay_out_of_the_bucket(run_workflow, bucket, monkeypatch):
    run, _ = run_workflow()
    first, second = steps(run)[:2]
    monkeypatch.setitem(ROLE_PROMPTS, first["role"], "New instructions.")
    body = answer(run, first["step_id"], True, ADMIN).json()
    assert body["step"]["training_status"] == "outdated_prompt" and bucket.objects == {}
    # Only the changed role is retired.
    assert answer(run, second["step_id"], True, ADMIN).json()["step"]["training_status"] == (
        "in_bucket"
    )


def test_an_administrators_review_cannot_be_changed_by_others(run_workflow, bucket):
    run, _ = run_workflow()
    step_id = steps(run)[0]["step_id"]
    answer(run, step_id, True, ADMIN)
    assert answer(run, step_id, False).status_code == 409
    assert InferenceLog.objects.get(pk=step_id).human_correct is True and bucket.records()


def test_a_failing_bucket_never_breaks_a_review_and_can_be_synced(run_workflow, bucket):
    run, _ = run_workflow()
    first, second = [s["step_id"] for s in steps(run)][:2]
    answer(run, second, True, ADMIN)
    bucket.fail = True
    body = answer(run, first, True, ADMIN)
    assert body.status_code == 200 and body.json()["step"]["training_status"] == "upload_pending"
    answer(run, second, False, ADMIN)  # the copy could not be deleted yet
    with pytest.raises(CommandError):
        call_command("sync_inference_logs")
    bucket.fail = False
    call_command("sync_inference_logs")
    assert [r["inference_id"] for r in bucket.records()] == [first]


def test_spans_carry_genai_metadata_and_references_but_no_text(
    run_workflow, bucket, memory_trace, monkeypatch  # noqa: F811
):
    entries = []

    class Session:
        def post(self, url, json, timeout):
            entries.extend(json["entries"])
            return type("R", (), {"raise_for_status": lambda self: None})()

    monkeypatch.setattr(inference_log, "_logging_session", Session)
    run, _ = run_workflow()
    calls = [s for s in memory_trace.get_finished_spans() if s.name == "model call"]
    assert len(calls) == 6
    attributes = calls[0].attributes
    assert attributes["gen_ai.agent.name"] == "coordinator"
    assert attributes["gen_ai.usage.input_tokens"] == 100
    assert attributes["gen_ai.conversation.id"] == str(run.id)
    assert "gen_ai.input.messages_ref" not in attributes and entries == []
    answer(run, steps(run)[0]["step_id"], True, ADMIN)
    (review,) = [s for s in memory_trace.get_finished_spans() if s.name == "human feedback"]
    assert review.attributes["gen_ai.input.messages_ref"].startswith("gs://demo-logs/messages/")
    everything = json.dumps([dict(s.attributes) for s in memory_trace.get_finished_spans()])
    assert "discharge plan" not in everything and run.patient_id not in everything
    # The log entry that Cloud Trace joins on points at the same span.
    (entry,) = entries
    assert entry["spanId"] == f"{review.context.span_id:016x}"
    assert entry["logName"].endswith("/logs/gen_ai.client.inference.operation.details")
    assert entry["labels"]["gen_ai.output.messages_ref"].endswith("_output.jsonl")


# ---------------------------------------------------------------- self-check


def test_self_check_retries_once_and_counts_its_calls_separately(run_workflow, settings, bucket):
    settings.INFERENCE_SELF_CHECK = True
    run, client = run_workflow(CheckingClient(wrong_roles={"workflow coordinator"}))
    roles = [call["role"] for call in client.calls]
    assert roles[:4] == ["coordinator", "self_check", "coordinator", "evidence_researcher"]
    # The safety review is itself an independent check, so nothing checks it again.
    assert roles.count("self_check") == 5
    assert "The objective is too vague." in client.calls[2]["user_prompt"]
    purposes = [item["purpose"] for item in run.state_json["token_usage_history"]]
    assert (purposes.count("workflow"), purposes.count("self_check"), purposes.count("retry")) == (
        6, 5, 1,
    )  # fmt: skip
    first, second = run.inference_logs.filter(role="coordinator")
    assert first.self_check_correct is False
    assert (second.kind, second.parent_id) == ("self_check_retry", first.id)
    # Learnt from the original prompt, not from the prompt that quotes the wrong answer.
    payload = inference_log.load_payload(second)
    assert "found to be incorrect" not in payload["user_prompt"]
    # Only the answer the workflow used is put to the person.
    assert [s["step_id"] for s in steps(run)].count(str(first.id)) == 0
    assert len(steps(run)) == 6


def test_self_check_failure_or_empty_budget_keeps_the_first_answer(run_workflow, settings):
    settings.INFERENCE_SELF_CHECK = True
    run, _ = run_workflow(CheckingClient(fail_checks=True))
    assert run.inference_logs.count() == 6
    settings.COST_SELF_CHECK_MAX_MODEL_CALLS = 0
    run, client = run_workflow()
    assert "self_check" not in [call["role"] for call in client.calls]


# ---------------------------------------------------------------- human feedback


def test_yes_is_stored_and_calls_no_model(run_workflow):
    run, client = run_workflow()
    calls = len(client.calls)
    first = steps(run)[0]
    response = answer(run, first["step_id"], True)
    assert response.status_code == 200
    assert response.json()["retried_step"] is None and len(client.calls) == calls
    log = InferenceLog.objects.get(pk=first["step_id"])
    assert (log.human_correct, log.reviewed_by) == (True, "test-clinician")
    assert log.reviewed_by_admin is False


def test_a_written_correction_steers_the_second_answer(run_workflow):
    run, client = run_workflow()
    step_id = steps(run)[0]["step_id"]
    before = len(client.calls)
    note = "The follow-up must be within 7 days."
    retried = answer(run, step_id, False, ADMIN, correction=note).json()["retried_step"]
    # The reviewer said what is wrong, so the model is not asked to find it.
    (call,) = client.calls[before:]
    assert call["role"] == "coordinator" and note in call["user_prompt"]
    # Learnt for the original input, not for the prompt that quotes the wrong answer.
    log = InferenceLog.objects.get(pk=retried["step_id"])
    assert note not in inference_log.load_payload(log)["user_prompt"]
    event = AuditEvent.objects.filter(event_type="workflow.inference_feedback").latest("created_at")
    assert event.metadata["has_correction"] is True and note not in json.dumps(event.metadata)
    assert answer(run, step_id, True, ADMIN, correction=note).status_code == 400


def test_no_makes_the_model_find_the_problem_and_try_again_at_most_twice(run_workflow):
    run, client = run_workflow()
    document = DischargeDocument.objects.get(workflow=run).payload_sha256
    step_id = steps(run)[0]["step_id"]
    for _ in range(feedback.MAX_FEEDBACK_RETRIES):
        body = answer(run, step_id, False).json()
        assert body["step"]["human_correct"] is False
        assert body["retried_step"]["parent_step_id"] == step_id
        assert [c["role"] for c in client.calls[-2:]] == ["self_check", "coordinator"]
        # Saying no again to the same step does not buy another retry.
        assert answer(run, step_id, False).json()["retried_step"] is None
        step_id = body["retried_step"]["step_id"]
    assert answer(run, step_id, False).json()["retried_step"] is None
    assert DischargeDocument.objects.get(workflow=run).payload_sha256 == document


def test_no_is_kept_when_the_model_cannot_try_again(run_workflow):
    run, _ = run_workflow(CheckingClient(fail_checks=True))
    step_id = steps(run)[0]["step_id"]
    response = answer(run, step_id, False)
    assert response.status_code == 200 and response.json()["retry_failed"] is True
    assert InferenceLog.objects.get(pk=step_id).human_correct is False
    assert AuditEvent.objects.filter(event_type="workflow.inference_feedback").count() == 1


def test_feedback_access_and_validation(run_workflow, patient):  # noqa: F811
    run, _ = run_workflow()
    step_id = steps(run)[0]["step_id"]
    assert APIClient().get(f"/api/v1/workflows/{run.id}/feedback").status_code == 401
    # Not the owner: do not reveal that the workflow exists.
    assert answer(run, step_id, True, COORDINATOR).status_code == 404
    assert answer(run, step_id, True, ADMIN).status_code == 200
    assert answer(run, step_id, "maybe").status_code == 400
    assert answer(run, "00000000-0000-0000-0000-000000000000", True).status_code == 404
    other = WorkflowRun.objects.create(
        thread_id="other", actor_id="test-clinician", patient_id=patient.id, status="waiting"
    )
    assert answer(other, step_id, True).status_code == 409
    other.status = "completed"
    other.save()
    assert answer(other, step_id, True).status_code == 404


# ---------------------------------------------------------------- training


def record(**changes):
    return {
        "workflow_id": "w1", "created_at": "2026-12-01", "role": "coordinator",
        "system_prompt": ROLE_PROMPTS["coordinator"], "user_prompt": "input", "output": "{}",
        "human_correct": True, **changes,
    }  # fmt: skip


def test_training_set_uses_only_human_approved_workflow_answers():
    rows = [
        record(output="old"),
        record(output="new", created_at="2026-12-02"),
        record(user_prompt="b", human_correct=False),
        record(user_prompt="c", human_correct=None),
        record(user_prompt="e", approved_by_admin=False),
        record(user_prompt="d", role="admin_custom_prompt"),
        record(user_prompt="f", system_prompt="last month's instructions"),
        record(user_prompt="g", role="retired_role"),
        record(user_prompt=json.dumps({"approved_request": 'gate "case"'})),
    ]
    result = build_training_set(rows, held_out_requests={'gate "case"'}, validation_fraction=0)
    (example,) = result.train
    assert example["contents"][1] == {"role": "model", "parts": [{"text": "new"}]}
    assert result.skipped == {
        "duplicate prompt": 1, "marked incorrect": 1, "not reviewed": 1, "custom prompt": 1,
        "release-gate case": 1, "outdated prompt": 2, "not approved by an administrator": 1,
    }  # fmt: skip


def test_validation_split_keeps_each_workflow_on_one_side():
    rows = [
        record(workflow_id=f"w{i}", user_prompt=f"{i}-{step}") for i in range(60) for step in "ab"
    ]
    result = build_training_set(rows, held_out_requests=set(), validation_fraction=0.3)

    def workflows(examples):
        return {e["contents"][0]["parts"][0]["text"].split("-")[0] for e in examples}

    assert result.train and result.validation
    assert not workflows(result.train) & workflows(result.validation)


def test_training_command_is_a_dry_run_and_refuses_small_or_costly_jobs(
    run_workflow, bucket, tmp_path, monkeypatch
):
    from carepath.management.commands import train_from_logs

    def forbidden(*args, **kwargs):
        raise AssertionError("no tuning job may start")

    monkeypatch.setattr(train_from_logs, "submit_tuning_job", forbidden)
    run, _ = run_workflow()
    approve_all(run)
    arguments = {"source": "local", "output": str(tmp_path), "validation_fraction": 0.0}
    call_command("train_from_logs", **arguments)
    (folder,) = tmp_path.iterdir()
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["train_examples"] == 6
    assert run.patient_id not in (folder / "train.jsonl").read_text(encoding="utf-8")
    with pytest.raises(CommandError, match="at least 100"):
        call_command("train_from_logs", submit=True, **{**arguments, "output": str(tmp_path / "b")})
    with pytest.raises(CommandError, match="above --max-cost-usd"):
        call_command(
            "train_from_logs", submit=True, min_examples=1, max_cost_usd=0.0001,
            **{**arguments, "output": str(tmp_path / "c")},
        )  # fmt: skip


@override_settings(GCP_PROJECT_ID="demo", GCP_REGION="global")
def test_tuned_endpoint_url_schema_and_price():
    from carepath.workflows.self_check import SelfCheck

    tuned = VertexRoleClient(model="projects/123/locations/us/endpoints/456")
    assert tuned.request_url() == (
        "https://aiplatform.us.rep.googleapis.com/v1/projects/123/locations/us/endpoints/456"
        ":generateContent"
    )
    assert "responseJsonSchema" not in tuned.generation_config(SelfCheck)
    assert tuned.cost_multiplier == 1.5
    base = VertexRoleClient(model="gemini-3.1-flash-lite")
    assert "/publishers/google/models/gemini-3.1-flash-lite:generateContent" in base.request_url()
    assert "responseJsonSchema" in base.generation_config(SelfCheck)
    assert base.cost_multiplier == 1.0


# ---------------------------------------------------------------- deployment


def test_infrastructure_keeps_logs_private_and_gate_cases_out_of_training():
    root = Path(__file__).resolve().parents[1]
    stack = root / "deploy" / "terraform" / "cheap"
    logs = (stack / "inference_logs.tf").read_text(encoding="utf-8")
    assert re.search(r'public_access_prevention\s*=\s*"enforced"', logs)
    assert re.search(r"uniform_bucket_level_access\s*=\s*true", logs)
    assert "allUsers" not in logs
    gate = (stack / "observability.tf").read_text(encoding="utf-8")
    assert re.search(r'INFERENCE_LOG_BUCKET\s*=\s*""', gate)
    # Local runs and the cloud app must name the same bucket.
    assert re.search(r'name\s*=\s*"carepath_training_logs"', logs)
    script = (root / "scripts" / "start-local-cloud.ps1").read_text(encoding="utf-8")
    assert '$env:INFERENCE_LOG_BUCKET = "carepath_training_logs"' in script
