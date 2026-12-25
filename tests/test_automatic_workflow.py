import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from rest_framework.test import APIClient

from carepath.documents.pdf import render_discharge_pdf
from carepath.documents.service import load_document_payload
from carepath.models import (
    AuditEvent,
    DischargeDocument,
    PolicyDecisionFeedback,
    WorkflowActivity,
    WorkflowRun,
)
from carepath.workflows.graph import build_workflow
from carepath.workflows.model import WorkflowModelError
from carepath.workflows.service import automatic_answer
from tests.test_inference_logs import ADMIN, CLINICIAN
from tests.test_workflow import FakeMCPClient, FakeRoleClient, patient  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def start(patient, monkeypatch, settings):  # noqa: F811
    settings.CAREPATH_RATE_LIMIT_PER_MINUTE = 10_000

    def create(client=None, auth=ADMIN):
        graph = build_workflow(InMemorySaver(), client or FakeRoleClient(), FakeMCPClient())
        monkeypatch.setattr("carepath.workflows.service.get_workflow_graph", lambda: graph)
        body = {"patient_id": patient.id, "request": "Create a discharge plan for this patient."}
        response = APIClient().post("/api/v1/workflows", body, format="json", **auth)
        return response.json()["id"]

    return create


def automatic(workflow_id, auth=ADMIN):
    return APIClient().post(f"/api/v1/workflows/{workflow_id}/automatic", {}, format="json", **auth)


def activity(workflow_id, auth=ADMIN):
    return APIClient().get(f"/api/v1/workflows/{workflow_id}/activity", **auth)


def test_an_automatic_run_finishes_and_says_that_nobody_reviewed_it(start):
    workflow_id = start()
    response = automatic(workflow_id)
    assert response.status_code == 200, response.json()
    assert response.json()["status"] == "completed"
    run = WorkflowRun.objects.get(pk=workflow_id)
    assert run.automatic
    payload = load_document_payload(DischargeDocument.objects.get(workflow=run))
    assert payload["human_review"]["completed"] is False
    assert payload["human_review"]["reviewed_by"] == ""
    # Every open question stays open; no answer is made up.
    assert payload["omitted_items"]
    assert {item["disposition"] for item in payload["omitted_items"]} == {"omitted_automatically"}
    assert "No person reviewed" in str(payload)
    assert render_discharge_pdf(payload).startswith(b"%PDF")
    # Even for an administrator, a choice nobody made is not a precedent.
    assert not PolicyDecisionFeedback.objects.exists()
    assert AuditEvent.objects.filter(event_type="workflow.automatic_run").count() == 1


def test_the_log_tells_every_stage_in_plain_language(start):
    workflow_id = start()
    automatic(workflow_id)
    log = activity(workflow_id).json()
    assert log["automatic"] and log["status"] == "completed"
    stages = [item["stage"] for item in log["entries"]]
    for stage in (
        *("coordinator", "evidence_researcher", "care_operations", "governance_gate"),
        *("safety_reviewer", "clarification_coordinator", "discharge_document_writer"),
        *("review:operations_plan", "review:safety_review", "review:discharge_questions"),
    ):
        assert stage in stages, stage
    assert all(item["message"] and item["status"] != "running" for item in log["entries"])
    assert "{" not in " ".join(item["message"] for item in log["entries"])
    plan = next(item for item in log["entries"] if item["stage"] == "care_operations")
    assert "from fixed hospital rules" in plan["message"]
    decision = next(item for item in log["entries"] if item["stage"] == "review:operations_plan")
    assert "No person reviewed it" in decision["message"]


def test_a_reviewed_run_is_logged_as_reviewed(start):
    workflow_id = start()
    data = APIClient().get(f"/api/v1/workflows/{workflow_id}", **ADMIN).json()
    APIClient().post(
        f"/api/v1/workflows/{workflow_id}/resume",
        {"action": "continue", "edited_value": data["checkpoint"]["editable_value"]},
        format="json",
        **ADMIN,
    )
    log = activity(workflow_id).json()
    assert not log["automatic"]
    assert log["entries"][0]["message"] == "A person approved the patient."


def test_a_long_run_stops_between_stages_and_goes_on(start, monkeypatch):
    monkeypatch.setattr("carepath.views.AUTOMATIC_REQUEST_SECONDS", 0)
    workflow_id = start()
    calls = 0
    status = "waiting"
    while status == "waiting":
        status = automatic(workflow_id).json()["status"]
        calls += 1
        assert calls < 20
    assert status == "completed" and calls > 3
    # A finished run is not run again.
    entries = WorkflowActivity.objects.count()
    assert automatic(workflow_id).json()["status"] == "completed"
    assert WorkflowActivity.objects.count() == entries


def test_a_model_failure_is_logged(start):
    class Broken(FakeRoleClient):
        def generate(self, **kwargs):
            raise WorkflowModelError("The model did not answer.")

    workflow_id = start(Broken())
    assert automatic(workflow_id).status_code == 502
    last = activity(workflow_id).json()["entries"][-1]
    assert last["status"] == "failed" and "stopped" in last["message"]
    assert last["details"] == ["The model did not answer."]


def test_only_the_owner_or_an_administrator_can_run_or_read_it(start):
    workflow_id = start()
    for call in (automatic, activity):
        assert call(workflow_id, CLINICIAN).status_code == 404
        assert call(workflow_id, {}).status_code == 401
    assert WorkflowRun.objects.get(pk=workflow_id).status == "waiting"


def test_conflicting_policies_take_the_shortest_listed_window():
    checkpoint = {
        "checkpoint": "policy_conflicts",
        "conflicts": [
            {
                "conflict_id": "c1",
                "options": [
                    {"citation_key": "[LATE]", "day_window": [7, 14]},
                    {"citation_key": "[EARLY]", "day_window": [0, 7]},
                    {"citation_key": "[NONE]"},
                ],
                "prior_case_recommendation": {"custom_response": "Skip the visit."},
            }
        ],
    }
    chosen = json.loads(automatic_answer(checkpoint))["resolutions"]
    assert chosen == [
        {"conflict_id": "c1", "selection_type": "policy", "selected_citation": "[EARLY]"}
    ]
