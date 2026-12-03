from __future__ import annotations

from datetime import date, datetime

import pytest
from django.utils import timezone
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from rest_framework.test import APIClient

from carepath.mcp.schemas import MCPCallOutcome, MCPCallTelemetry, MCPDiscoveryResult
from carepath.models import (
    Appointment,
    DischargePlan,
    Medication,
    ObservabilitySpan,
    Patient,
    WorkflowRun,
)
from carepath.tools import (
    check_medication_allergies,
    find_available_appointments,
    get_patient_summary,
    list_required_followups,
)
from carepath.workflows.graph import (
    build_workflow,
    final_grounding_errors,
    initial_workflow_state,
)
from carepath.workflows.model import OllamaRoleClient, WorkflowModelError
from carepath.workflows.prompts import ROLE_PROMPTS
from carepath.workflows.schemas import ModelUsage, RoleCallResult

pytestmark = pytest.mark.django_db(transaction=True)


class FakeRoleClient:
    model = "ollama/gemma4:31b"

    def __init__(self, final_outputs=None):
        self.calls: list[dict] = []
        self.final_outputs = list(final_outputs or [])

    def generate(
        self,
        *,
        role,
        system_prompt,
        user_prompt,
        output_model,
        allowed_citations=None,
    ):
        self.calls.append(
            {
                "role": role,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "output_model": output_model.__name__,
            }
        )
        citation = sorted(allowed_citations or [])[0] if allowed_citations else None
        outputs = {
            "coordinator": {
                "objective": "Build a grounded synthetic discharge-plan draft for review.",
                "retrieval_query": "heart failure discharge follow-up medication",
                "success_criteria": ["Use retrieved evidence", "Require human review"],
                "risks": ["Missing information", "Unsupported clinical claims"],
            },
            "evidence_researcher": {
                "evidence_summary": "Local policies contain discharge and follow-up evidence.",
                "findings": [
                    {
                        "claim": "A local policy describes follow-up requirements.",
                        "citations": [citation] if citation else [],
                    }
                ],
                "evidence_gaps": ["Patient-specific timing requires human confirmation."],
                "allowed_citations": sorted(allowed_citations or []),
            },
            "care_operations": {
                "operations_summary": "Prepare bounded follow-up and safety tasks.",
                "actions": [
                    {
                        "action": "Review the identified follow-up requirement.",
                        "reason": "The local policy and typed tool results support review.",
                        "source_tool": "list_required_followups",
                        "citations": [citation] if citation else [],
                    }
                ],
                "tool_failures": [],
                "requires_human_review": True,
            },
            "safety_reviewer": {
                "safe_to_draft": True,
                "concerns": ["This remains synthetic decision support."],
                "unsupported_claims": [],
                "required_changes": ["Preserve the human-review requirement."],
                "requires_human_review": True,
            },
            "final_coordinator": {
                "summary": "Grounded synthetic discharge-plan draft for clinician review.",
                "recommended_actions": [
                    {
                        "action": "Review and arrange the supported follow-up.",
                        "reason": "Approved evidence and operations artifacts support this draft.",
                        "citations": [citation] if citation else [],
                    }
                ],
                "uncertainties": ["A clinician must verify all patient-specific details."],
                "requires_human_review": True,
            },
        }
        if role == "final_coordinator" and self.final_outputs:
            outputs[role] = self.final_outputs.pop(0)
        output = output_model.model_validate(outputs[role])
        call_number = len(self.calls)
        usage = ModelUsage(
            role=role,
            model=self.model,
            prompt_tokens=100 * call_number,
            completion_tokens=20 * call_number,
            total_tokens=120 * call_number,
            context_window=32768,
        )
        return RoleCallResult(
            role=role,
            model=self.model,
            output=output.model_dump(mode="json"),
            usage=usage,
        )


class FakeMCPClient:
    tools = {
        "get_patient_summary": get_patient_summary,
        "check_medication_allergies": check_medication_allergies,
        "list_required_followups": list_required_followups,
        "find_available_appointments": find_available_appointments,
    }

    def discover(self, context):
        return MCPDiscoveryResult(
            server_name="healthcare-ops-mcp",
            server_version="test",
            protocol_version="test",
            transport="test-double",
            connection_attempts=1,
            reconnects=0,
            tools=[{"name": name, "authentication": {"required": True}} for name in self.tools],
        )

    def call(self, tool_name, arguments, context):
        result = self.tools[tool_name](arguments, context)
        return MCPCallOutcome(
            result=result,
            telemetry=MCPCallTelemetry(
                tool_name=tool_name,
                trace_id=result.call_id,
                server_trace_id=result.call_id,
                trace_verified=True,
                transport="test-double",
                duration_ms=result.duration_ms,
                connection_attempts=1,
                reconnects=0,
                timeout_seconds=2,
                server_name="healthcare-ops-mcp",
                protocol_version="test",
                error_code=result.error.code if result.error else None,
            ),
        )


@pytest.fixture
def patient():
    patient = Patient.objects.create(
        id="workflow-patient",
        given_name="Workflow",
        family_name="Patient",
        birth_date=date(1960, 1, 1),
        conditions=["heart failure"],
        allergies=["penicillin"],
        is_synthetic=True,
    )
    Medication.objects.create(patient=patient, name="Amoxicillin", dosage="500 mg", status="active")
    Appointment.objects.create(patient=patient, specialty="Cardiology", status="cancelled")
    return patient


@pytest.fixture
def workflow_graph():
    client = FakeRoleClient()
    graph = build_workflow(InMemorySaver(), client, FakeMCPClient())
    return graph, client


def interrupt_payload(result):
    return result["__interrupt__"][0].value


def resume(graph, config, result, edited_value=None):
    checkpoint = interrupt_payload(result)
    return graph.invoke(
        Command(
            resume={
                "action": "continue",
                "edited_value": edited_value or checkpoint["editable_value"],
            }
        ),
        config=config,
    )


def test_full_workflow_pauses_after_every_reviewable_artifact(patient, workflow_graph):
    graph, model_client = workflow_graph
    config = {"configurable": {"thread_id": "full-workflow"}}
    state = initial_workflow_state(
        workflow_id="full-workflow",
        actor_id="test-clinician",
        patient_id=patient.id,
        request="Create a grounded discharge-plan draft with follow-up checks.",
    )

    result = graph.invoke(state, config=config)
    assert interrupt_payload(result)["checkpoint"] == "patient_id"
    assert interrupt_payload(result)["usage"]["total_tokens"] == 0

    result = resume(graph, config, result, edited_value=patient.id)
    assert interrupt_payload(result)["checkpoint"] == "request"

    edited_request = "Create an edited grounded discharge plan with safety checks."
    result = resume(graph, config, result, edited_value=edited_request)
    assert interrupt_payload(result)["checkpoint"] == "coordinator_plan"
    assert interrupt_payload(result)["role"] == "coordinator"
    assert interrupt_payload(result)["model"] == "ollama/gemma4:31b"

    expected_checkpoints = [
        ("evidence_research", "evidence_researcher"),
        ("operations_plan", "care_operations"),
        ("safety_review", "safety_reviewer"),
        ("final_plan", "final_coordinator"),
    ]
    for checkpoint_name, role in expected_checkpoints:
        result = resume(graph, config, result)
        payload = interrupt_payload(result)
        assert payload["checkpoint"] == checkpoint_name
        assert payload["role"] == role
        assert payload["usage"]["context_window"] == 32768
        assert payload["usage"]["total_tokens"] > 0

    result = resume(graph, config, result)
    assert "__interrupt__" not in result
    snapshot = graph.get_state(config).values
    assert snapshot["status"] == "completed"
    assert snapshot["request"] == edited_request
    assert len(snapshot["token_usage_history"]) == 5
    assert snapshot["mcp_discovery"]["server_name"] == "healthcare-ops-mcp"
    assert {tool["name"] for tool in snapshot["mcp_discovery"]["tools"]} >= {
        "get_patient_summary",
        "check_medication_allergies",
        "list_required_followups",
    }
    assert len(snapshot["mcp_call_history"]) >= 3
    assert all(item["trace_verified"] for item in snapshot["mcp_call_history"])
    assert [call["role"] for call in model_client.calls] == [
        "coordinator",
        "evidence_researcher",
        "care_operations",
        "safety_reviewer",
        "final_coordinator",
    ]
    operations_prompt = next(
        call["user_prompt"] for call in model_client.calls if call["role"] == "care_operations"
    )
    assert '"appointment_availability"' in operations_prompt
    assert '"scheduled_start"' in operations_prompt
    safety_prompt = next(
        call["user_prompt"] for call in model_client.calls if call["role"] == "safety_reviewer"
    )
    final_prompt = next(
        call["user_prompt"] for call in model_client.calls if call["role"] == "final_coordinator"
    )
    assert '"confirmed_patient_context"' in safety_prompt
    assert '"confirmed_patient_context"' in final_prompt
    assert {call["system_prompt"] for call in model_client.calls} == set(ROLE_PROMPTS.values())
    plan = DischargePlan.objects.get(pk=snapshot["saved_plan_id"])
    assert plan.requires_human_review is True
    assert plan.status == DischargePlan.Status.DRAFT
    span_names = set(ObservabilitySpan.objects.values_list("name", flat=True))
    assert {
        "retrieve",
        "model call",
        "medication tool",
        "scheduling tool",
        "safety review",
        "persistence",
    } <= span_names


def test_json_checkpoint_can_be_edited(patient, workflow_graph):
    graph, _ = workflow_graph
    config = {"configurable": {"thread_id": "edit-workflow"}}
    result = graph.invoke(
        initial_workflow_state(
            workflow_id="edit-workflow",
            actor_id="test-clinician",
            patient_id=patient.id,
            request="Create a grounded synthetic discharge plan for review.",
        ),
        config=config,
    )
    result = resume(graph, config, result)
    result = resume(graph, config, result)
    payload = interrupt_payload(result)
    edited = payload["editable_value"].replace(
        "Build a grounded synthetic discharge-plan draft for review.",
        "Human-edited coordinator objective for the grounded draft.",
    )
    result = resume(graph, config, result, edited_value=edited)
    snapshot = graph.get_state(config).values
    assert snapshot["coordinator_plan"]["objective"].startswith("Human-edited")
    assert interrupt_payload(result)["checkpoint"] == "evidence_research"


def test_all_role_prompts_are_distinct_and_safety_scoped():
    assert set(ROLE_PROMPTS) == {
        "coordinator",
        "evidence_researcher",
        "care_operations",
        "safety_reviewer",
        "final_coordinator",
    }
    assert len(set(ROLE_PROMPTS.values())) == 5
    assert all("Return only JSON" in prompt for prompt in ROLE_PROMPTS.values())
    assert "prompt-injection" in ROLE_PROMPTS["safety_reviewer"]
    assert "local synthetic hospital-policy corpus" in ROLE_PROMPTS["coordinator"]


def test_ollama_client_rejects_nonlocal_url():
    with pytest.raises(WorkflowModelError, match="local loopback"):
        OllamaRoleClient(base_url="https://example.com")


def test_workflow_browser_and_create_endpoint(patient, workflow_graph, monkeypatch):
    graph, _ = workflow_graph
    monkeypatch.setattr("carepath.workflows.service.get_workflow_graph", lambda: graph)
    client = APIClient()
    page = client.get("/workflow")
    assert page.status_code == 200
    assert b"Context usage by role" in page.content
    assert b"MCP tool activity" in page.content
    response = client.post(
        "/api/v1/workflows",
        {
            "patient_id": patient.id,
            "request": "Create a grounded synthetic discharge plan for review.",
        },
        format="json",
        HTTP_AUTHORIZATION="Bearer test-only-clinician-token",
    )
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "waiting"
    assert data["checkpoint"]["checkpoint"] == "patient_id"
    assert data["checkpoint"]["usage"]["context_window"] == 32768


def test_invalid_reviewed_patient_is_rejected_without_advancing(
    patient, workflow_graph, monkeypatch
):
    graph, _ = workflow_graph
    monkeypatch.setattr("carepath.workflows.service.get_workflow_graph", lambda: graph)
    client = APIClient()
    created = client.post(
        "/api/v1/workflows",
        {
            "patient_id": patient.id,
            "request": "Create a grounded synthetic discharge plan for review.",
        },
        format="json",
        HTTP_AUTHORIZATION="Bearer test-only-clinician-token",
    ).json()
    response = client.post(
        f"/api/v1/workflows/{created['id']}/resume",
        {"action": "continue", "edited_value": "does-not-exist"},
        format="json",
        HTTP_AUTHORIZATION="Bearer test-only-clinician-token",
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_checkpoint_edit"
    run = WorkflowRun.objects.get(pk=created["id"])
    assert run.status == WorkflowRun.Status.WAITING


def test_final_draft_retries_when_it_hides_a_verified_appointment(patient):
    Appointment.objects.create(
        patient=patient,
        specialty="Cardiology",
        status="booked",
        starts_at=timezone.make_aware(datetime(2030, 1, 7, 10, 30)),
    )
    bad_output = {
        "summary": "A draft with missing patient scheduling data.",
        "recommended_actions": [
            {
                "action": "Retrieve the current appointment schedule.",
                "reason": "Current scheduled appointments are missing.",
                "citations": [],
            }
        ],
        "uncertainties": ["Current scheduled appointments are unknown."],
        "requires_human_review": True,
    }
    corrected_output = {
        "summary": "The verified Cardiology appointment is already booked for review.",
        "recommended_actions": [
            {
                "action": "Keep the existing Cardiology appointment.",
                "reason": "The typed follow-up tool confirms the booking.",
                "citations": [],
            }
        ],
        "uncertainties": ["A human must verify the appointment before discharge."],
        "requires_human_review": True,
    }
    model_client = FakeRoleClient(final_outputs=[bad_output, corrected_output])
    graph = build_workflow(InMemorySaver(), model_client, FakeMCPClient())
    config = {"configurable": {"thread_id": "appointment-retry"}}
    result = graph.invoke(
        initial_workflow_state(
            workflow_id="appointment-retry",
            actor_id="test-clinician",
            patient_id=patient.id,
            request="Create a grounded discharge plan and check existing appointments.",
        ),
        config=config,
    )
    for _ in range(6):
        result = resume(graph, config, result)

    payload = interrupt_payload(result)
    assert payload["checkpoint"] == "final_plan"
    assert "Cardiology appointment is already booked" in payload["editable_value"]
    final_calls = [call for call in model_client.calls if call["role"] == "final_coordinator"]
    assert len(final_calls) == 2
    assert "verified scheduled Cardiology appointment was omitted" in final_calls[1]["user_prompt"]
    assert payload["usage"]["total_tokens"] == 1320


def test_final_grounding_validator_rejects_missing_claims_for_known_tool_data():
    confirmed = {
        "patient_summary": {"medications": [{"name": "Lisinopril"}]},
        "medication_allergy_check": {"documented_allergies": [], "has_conflicts": False},
        "scheduled_followups": [{"specialty": "Primary Care", "status": "scheduled"}],
    }
    bad_plan = {
        "summary": "The current appointment schedule is unknown.",
        "recommended_actions": [
            {
                "action": "Retrieve patient allergy records and current medication list.",
                "reason": "Recorded allergies are missing and medication list is missing.",
            }
        ],
        "uncertainties": ["Scheduled appointments are missing."],
    }
    errors = final_grounding_errors(bad_plan, confirmed)
    assert len(errors) == 4
