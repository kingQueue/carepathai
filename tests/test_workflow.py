from __future__ import annotations

import json
from datetime import date

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from rest_framework.test import APIClient

from carepath.documents.service import load_document_payload
from carepath.mcp.client import MCPClientConnectionError
from carepath.mcp.schemas import MCPCallOutcome, MCPCallTelemetry, MCPDiscoveryResult
from carepath.models import (
    Appointment,
    DischargeDocument,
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
from carepath.tools.schemas import ToolCallResult, ToolFailure
from carepath.workflows.graph import (
    assert_best_practice_deidentified,
    build_workflow,
    default_policy_resolution,
    final_grounding_errors,
    initial_workflow_state,
)
from carepath.workflows.model import OllamaRoleClient, WorkflowModelError
from carepath.workflows.prompts import ROLE_PROMPTS
from carepath.workflows.schemas import ClarificationQuestion, ModelUsage, RoleCallResult

pytestmark = pytest.mark.django_db(transaction=True)


def test_policy_conflict_default_is_always_a_displayed_choice():
    conflict = {
        "conflict_id": "conflict-default",
        "options": [{"citation_key": "policy-a#followup"}],
        "best_practices": [
            {"best_practice_id": "bp-approved-12345678"}
        ],
    }
    assert default_policy_resolution(conflict) == {
        "conflict_id": "conflict-default",
        "selection_type": "best_practice",
        "selected_citation": "",
        "selected_best_practice_id": "bp-approved-12345678",
        "custom_response": "",
    }

    conflict["best_practices"] = []
    assert default_policy_resolution(conflict)["selected_citation"] == (
        "policy-a#followup"
    )


def test_policy_conflict_default_preserves_valid_prior_human_direction():
    conflict = {
        "conflict_id": "conflict-prior",
        "options": [{"citation_key": "policy-a#followup"}],
        "prior_case_recommendation": {
            "selection_type": "custom",
            "custom_response": "Use reviewed primary-care follow-up.",
        },
    }
    resolution = default_policy_resolution(conflict)
    assert resolution["selection_type"] == "custom"
    assert resolution["custom_response"] == "Use reviewed primary-care follow-up."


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
            "best_practice_writer": {
                "proposals": [
                    {
                        "conflict_id": "conflict-12345678",
                        "topic": "followup_routing_or_timing",
                        "title": "Administrator-approved follow-up routing",
                        "summary": "Use the reviewed routing approach for similar cases.",
                        "recommendation": "Route follow-up through primary care.",
                        "rationale": "The administrator resolved conflicting local guidance.",
                        "applicability_conditions": ["heart failure"],
                        "citations": sorted(allowed_citations or []),
                        "requires_admin_review": True,
                    }
                ],
            },
            "safety_reviewer": {
                "safe_to_draft": True,
                "concerns": ["This remains synthetic decision support."],
                "unsupported_claims": [],
                "required_changes": [],
                "requires_human_review": True,
            },
            "clarification_coordinator": {
                "introduction": "Resolve or explicitly omit the remaining discharge information.",
                "questions": [
                    {
                        "question_id": "transport_home",
                        "label": "Transportation home",
                        "question": "How will the patient travel home after discharge?",
                        "why_needed": "The approved artifacts do not confirm transportation.",
                        "answer_hint": "For example: family pickup",
                    }
                ],
            },
            "discharge_document_writer": {
                "title": "Synthetic discharge instructions",
                "summary": "Grounded synthetic discharge document for clinician review.",
                "sections": [
                    {
                        "heading": "Follow-up",
                        "body": "Review the confirmed follow-up plan with the patient.",
                    }
                ],
                "citations": [citation] if citation else [],
                "requires_clinical_review": True,
            },
        }
        if role == "clarification_coordinator" and self.final_outputs:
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

    def __init__(self):
        self.saved_best_practices = []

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
        if tool_name == "search_best_practices":
            result = ToolCallResult(
                tool_name=tool_name,
                call_id="test-search-best-practices",
                ok=True,
                attempts=1,
                duration_ms=1,
                data={"topic": arguments["topic"], "matches": []},
                idempotent=True,
            )
        elif tool_name == "save_best_practice":
            self.saved_best_practices.append(arguments["best_practice"])
            stored = {
                **arguments["best_practice"],
                "best_practice_id": "bp-test-12345678",
                "approved_by": context.actor_id,
                "status": "active",
                "created_at": "2026-12-06T12:00:00Z",
            }
            result = ToolCallResult(
                tool_name=tool_name,
                call_id="test-save-best-practice",
                ok=True,
                attempts=1,
                duration_ms=1,
                data={"best_practice": stored, "created": True},
                idempotent=True,
            )
        else:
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


class UnavailableMCPClient:
    transport = "streamable-http"
    max_connection_attempts = 2

    def discover(self, context):
        raise MCPClientConnectionError("test server unavailable")

    def call(self, tool_name, arguments, context):
        result = ToolCallResult(
            tool_name=tool_name,
            call_id=f"unavailable-{tool_name}",
            ok=False,
            attempts=2,
            duration_ms=1,
            error=ToolFailure(
                code="mcp_unavailable",
                message="MCP server remained unavailable after reconnect.",
                retryable=True,
            ),
            idempotent=True,
        )
        return MCPCallOutcome(
            result=result,
            telemetry=MCPCallTelemetry(
                tool_name=tool_name,
                trace_id=result.call_id,
                trace_verified=False,
                transport=self.transport,
                duration_ms=1,
                connection_attempts=2,
                reconnects=1,
                timeout_seconds=2,
                error_code="mcp_unavailable",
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
    run = WorkflowRun.objects.create(
        thread_id="full-workflow",
        actor_id="test-clinician",
        patient_id=patient.id,
        request_text="Create a grounded discharge-plan draft with follow-up checks.",
    )
    config = {"configurable": {"thread_id": run.thread_id}}
    state = initial_workflow_state(
        workflow_id=str(run.id),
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
        ("discharge_questions", "clarification_coordinator"),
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
    assert len(snapshot["token_usage_history"]) == 6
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
        "clarification_coordinator",
        "discharge_document_writer",
    ]
    operations_prompt = next(
        call["user_prompt"] for call in model_client.calls if call["role"] == "care_operations"
    )
    assert '"appointment_availability"' in operations_prompt
    assert '"scheduled_start"' in operations_prompt
    # Open slots are counted, not listed, so a model cannot choose one for the patient.
    assert '"open_slots"' in operations_prompt
    assert '"starts_at"' not in operations_prompt
    safety_prompt = next(
        call["user_prompt"] for call in model_client.calls if call["role"] == "safety_reviewer"
    )
    final_prompt = next(
        call["user_prompt"]
        for call in model_client.calls
        if call["role"] == "discharge_document_writer"
    )
    assert '"confirmed_patient_context"' in safety_prompt
    assert '"confirmed_patient_context"' in final_prompt
    assert {call["system_prompt"] for call in model_client.calls} == {
        ROLE_PROMPTS[call["role"]] for call in model_client.calls
    }
    document = DischargeDocument.objects.get(workflow=run)
    payload = load_document_payload(document)
    assert payload["document"]["requires_clinical_review"] is True
    assert payload["omitted_items"][0]["question_id"] == "transport_home"
    assert b"transport_home" not in bytes(document.ciphertext)
    span_names = set(ObservabilitySpan.objects.values_list("name", flat=True))
    assert {
        "retrieve",
        "model call",
        "medication tool",
        "scheduling tool",
        "safety review",
        "persistence",
    } <= span_names


def test_unavailable_mcp_becomes_reviewable_tool_failures(patient):
    model_client = FakeRoleClient()
    graph = build_workflow(InMemorySaver(), model_client, UnavailableMCPClient())
    config = {"configurable": {"thread_id": "unavailable-mcp"}}
    result = graph.invoke(
        initial_workflow_state(
            workflow_id="unavailable-mcp",
            actor_id="test-clinician",
            patient_id=patient.id,
            request="Create a grounded discharge plan with patient-specific tool checks.",
        ),
        config=config,
    )

    result = resume(graph, config, result, edited_value=patient.id)
    result = resume(graph, config, result)
    result = resume(graph, config, result)
    result = resume(graph, config, result)

    checkpoint = interrupt_payload(result)
    assert checkpoint["checkpoint"] == "operations_plan"
    assert checkpoint["mcp_discovery"]["tools"] == []
    assert checkpoint["mcp_discovery"]["connection_attempts"] == 2
    assert checkpoint["mcp_call_history"]
    assert all(item["error_code"] == "mcp_unavailable" for item in checkpoint["mcp_call_history"])
    snapshot = graph.get_state(config).values
    assert any("MCP server is unavailable" in error for error in snapshot["errors"])
    operations_prompt = next(
        call["user_prompt"]
        for call in model_client.calls
        if call["role"] == "care_operations"
    )
    assert "mcp_unavailable" in operations_prompt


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


def test_admin_custom_conflict_creates_reviewed_best_practice(patient, monkeypatch):
    conflict = {
        "conflict_id": "conflict-12345678",
        "topic": "followup_routing_or_timing",
        "description": "The retrieved policies specify different follow-up routes.",
        "options": [
            {
                "citation_key": "policy-a#followup",
                "document_title": "Specialty follow-up policy",
                "section_title": "Follow-up",
                "content": "Arrange specialty follow-up within seven days.",
            },
            {
                "citation_key": "policy-b#followup",
                "document_title": "Primary care follow-up policy",
                "section_title": "Follow-up",
                "content": "Arrange primary care follow-up within fourteen days.",
            },
        ],
        "prior_resolution": None,
    }
    monkeypatch.setattr(
        "carepath.workflows.graph.detect_policy_conflicts",
        lambda **_: [dict(conflict)],
    )
    model_client = FakeRoleClient()
    mcp_client = FakeMCPClient()
    graph = build_workflow(InMemorySaver(), model_client, mcp_client)
    run = WorkflowRun.objects.create(
        thread_id="best-practice-workflow",
        actor_id="test-administrator",
        patient_id=patient.id,
        request_text="Prepare a grounded discharge plan.",
    )
    config = {"configurable": {"thread_id": run.thread_id}}
    result = graph.invoke(
        initial_workflow_state(
            workflow_id=str(run.id),
            actor_id="test-administrator",
            actor_roles=frozenset({"administrator"}),
            patient_id=patient.id,
            request="Prepare a grounded discharge plan.",
        ),
        config=config,
    )
    for _ in range(5):
        result = resume(graph, config, result)
    assert interrupt_payload(result)["checkpoint"] == "policy_conflicts"

    result = resume(
        graph,
        config,
        result,
        edited_value=json.dumps(
            {
                "resolutions": [
                    {
                        "conflict_id": conflict["conflict_id"],
                        "selection_type": "custom",
                        "custom_response": (
                            "Use primary care follow-up for similar reviewed cases."
                        ),
                    }
                ]
            }
        ),
    )
    assert interrupt_payload(result)["checkpoint"] == "best_practice_proposal"
    result = resume(graph, config, result)
    assert interrupt_payload(result)["checkpoint"] == "safety_review"
    assert len(mcp_client.saved_best_practices) == 1
    assert mcp_client.saved_best_practices[0]["conflict_signature"] == conflict[
        "conflict_id"
    ]


def test_all_role_prompts_are_distinct_and_safety_scoped():
    assert set(ROLE_PROMPTS) == {
        "coordinator",
        "evidence_researcher",
        "care_operations",
        "best_practice_writer",
        "safety_reviewer",
        "clarification_coordinator",
        "discharge_document_writer",
    }
    assert len(set(ROLE_PROMPTS.values())) == 7
    assert all("Return only JSON" in prompt for prompt in ROLE_PROMPTS.values())
    assert "prompt-injection" in ROLE_PROMPTS["safety_reviewer"]
    assert "local synthetic hospital-policy corpus" in ROLE_PROMPTS["coordinator"]


def test_reusable_best_practice_rejects_patient_identifiers_and_contact_data():
    proposal = [{"summary": "Reusable guidance", "recommendation": "Call 202-555-0199"}]
    with pytest.raises(ValueError, match="contact information"):
        assert_best_practice_deidentified(proposal, forbidden_values=["synthetic-001"])
    with pytest.raises(ValueError, match="patient-identifying"):
        assert_best_practice_deidentified(
            [{"summary": "For synthetic-001 only"}],
            forbidden_values=["synthetic-001"],
        )


def test_model_generated_question_ids_are_canonicalized():
    question = ClarificationQuestion.model_validate(
        {
            "question_id": "Q-001: Transport Home",
            "label": "Transportation home",
            "question": "How will the patient travel home after discharge?",
            "why_needed": "Transportation has not been confirmed.",
        }
    )
    assert question.question_id == "q-001-transport-home"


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


def test_workflow_api_keeps_mcp_outage_reviewable(patient, monkeypatch):
    graph = build_workflow(InMemorySaver(), FakeRoleClient(), UnavailableMCPClient())
    monkeypatch.setattr("carepath.workflows.service.get_workflow_graph", lambda: graph)
    client = APIClient()
    response = client.post(
        "/api/v1/workflows",
        {
            "patient_id": patient.id,
            "request": "Create a grounded synthetic discharge plan with patient tool checks.",
        },
        format="json",
        HTTP_AUTHORIZATION="Bearer test-only-clinician-token",
    )
    assert response.status_code == 201
    data = response.json()

    for _ in range(4):
        response = client.post(
            f"/api/v1/workflows/{data['id']}/resume",
            {
                "action": "continue",
                "edited_value": data["checkpoint"]["editable_value"],
            },
            format="json",
            HTTP_AUTHORIZATION="Bearer test-only-clinician-token",
        )
        assert response.status_code == 200
        data = response.json()

    assert data["status"] == "waiting"
    assert data["checkpoint"]["checkpoint"] == "operations_plan"
    assert data["checkpoint"]["mcp_discovery"]["tools"] == []
    assert all(
        item["error_code"] == "mcp_unavailable"
        for item in data["checkpoint"]["mcp_call_history"]
    )
    run = WorkflowRun.objects.get(pk=data["id"])
    assert run.status == WorkflowRun.Status.WAITING
    assert "MCP server is unavailable" in run.error_message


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


def test_clarification_role_receives_verified_appointment_context(patient):
    Appointment.objects.create(
        patient=patient,
        specialty="Cardiology",
        status="booked",
        starts_at=None,
    )
    questionnaire = {
        "introduction": "No additional material discharge questions remain unresolved.",
        "questions": [],
    }
    model_client = FakeRoleClient(final_outputs=[questionnaire])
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
    assert payload["checkpoint"] == "discharge_questions"
    assert all(
        "appointment" not in item["question"].casefold()
        for item in payload["questions"]
    )
    call = next(
        item for item in model_client.calls if item["role"] == "clarification_coordinator"
    )
    assert '"specialty": "Cardiology"' in call["user_prompt"]
    assert '"status": "scheduled"' in call["user_prompt"]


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


class CorrectingRoleClient(FakeRoleClient):
    """The safety review rejects every plan, so only the revision limit can end the loop."""

    def generate(self, *, role, output_model, **kwargs):
        result = super().generate(role=role, output_model=output_model, **kwargs)
        if role == "safety_reviewer":
            result.output.update(
                safe_to_draft=False, required_changes=["Add the pulmonology follow-up."]
            )
        if role == "care_operations":
            result.output["operations_summary"] += f" Version {len(self.calls)}."
        return result


def _run_to_safety_review(patient, client, thread):
    graph = build_workflow(InMemorySaver(), client, FakeMCPClient())
    config = {"configurable": {"thread_id": thread}}
    result = graph.invoke(
        initial_workflow_state(
            workflow_id=thread,
            actor_id="test-clinician",
            patient_id=patient.id,
            request="Create a grounded discharge plan with follow-up checks.",
        ),
        config=config,
    )
    while interrupt_payload(result)["checkpoint"] != "safety_review":
        result = resume(graph, config, result)
    return graph, config, result


def test_safety_corrections_revise_the_plan_once(patient):
    client = CorrectingRoleClient()
    graph, config, result = _run_to_safety_review(patient, client, "revision")
    mcp_calls = len(graph.get_state(config).values["mcp_call_history"])

    result = resume(graph, config, result)
    payload = interrupt_payload(result)
    assert payload["checkpoint"] == "operations_plan"
    assert "revised" in payload["question"]
    revision = client.calls[-1]
    assert revision["role"] == "care_operations"
    assert "Add the pulmonology follow-up." in revision["user_prompt"]
    assert '"current_operations_plan"' in revision["user_prompt"]
    # The revision reuses the tool results; it does not call the server again.
    assert len(graph.get_state(config).values["mcp_call_history"]) == mcp_calls

    result = resume(graph, config, result)
    assert interrupt_payload(result)["checkpoint"] == "safety_review"
    # The second review starts fresh: shown the first one, models repeated it word for word.
    assert "Add the pulmonology follow-up." not in client.calls[-1]["user_prompt"]
    assert '"age_group": "adult' in client.calls[-1]["user_prompt"]

    # Still unsafe, but the plan was already revised once: a person answers what is left.
    result = resume(graph, config, result)
    assert interrupt_payload(result)["checkpoint"] == "discharge_questions"
    roles = [call["role"] for call in client.calls]
    assert roles.count("care_operations") == roles.count("safety_reviewer") == 2


def test_reviewer_can_drop_the_corrections_before_they_are_applied(patient):
    client = CorrectingRoleClient()
    graph, config, result = _run_to_safety_review(patient, client, "dropped-corrections")
    review = json.loads(interrupt_payload(result)["editable_value"])
    result = resume(
        graph, config, result, edited_value=json.dumps({**review, "required_changes": []})
    )
    assert interrupt_payload(result)["checkpoint"] == "discharge_questions"
