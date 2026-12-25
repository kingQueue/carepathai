from __future__ import annotations

import json
import logging
import time
from dataclasses import replace
from datetime import date, datetime

import pytest
from django.utils import timezone

from carepath.models import Appointment, DischargePlan, Medication, Observation, Patient
from carepath.tools import (
    ToolContext,
    check_medication_allergies,
    find_available_appointments,
    get_patient_summary,
    list_required_followups,
    save_draft_plan,
    search_policies,
)
from carepath.tools.errors import ToolTransientError
from carepath.tools.registry import TOOL_REGISTRY, RetryPolicy, get_tool_catalog
from carepath.tools.schemas import PatientSummaryResult

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def clinician_context() -> ToolContext:
    return ToolContext(
        actor_id="clinician-123",
        roles=frozenset({"clinician"}),
        request_id="request-stage7-001",
        authorized_patient_ids=frozenset({"*"}),
    )


@pytest.fixture
def coordinator_context() -> ToolContext:
    return ToolContext(
        actor_id="coordinator-123",
        roles=frozenset({"care_coordinator"}),
        request_id="request-stage7-002",
        confirmed_actions=frozenset({"save_draft_plan"}),
        authorized_patient_ids=frozenset({"*"}),
    )


@pytest.fixture
def patient() -> Patient:
    patient = Patient.objects.create(
        id="stage7-patient",
        given_name="Eleanor",
        family_name="Vance",
        birth_date=date(1958, 3, 15),
        conditions=["heart failure", "type 2 diabetes"],
        allergies=["penicillin"],
        is_synthetic=True,
    )
    Medication.objects.create(
        patient=patient,
        name="Amoxicillin",
        dosage="500 mg",
        status="active",
    )
    Observation.objects.create(
        patient=patient,
        code="egfr",
        display_name="eGFR",
        value="42",
        unit="mL/min",
    )
    Appointment.objects.create(
        patient=patient,
        specialty="Cardiology",
        status="cancelled",
    )
    return patient


def draft_payload(patient_id: str, key: str = "stage7-draft-001") -> dict:
    return {
        "patient_id": patient_id,
        "idempotency_key": key,
        "plan": {
            "request_text": "Create a grounded discharge-plan draft for clinician review.",
            "summary": "Synthetic patient requires a clinician-reviewed discharge plan.",
            "recommended_actions": [
                {
                    "action": "Arrange cardiology follow-up.",
                    "reason": "The retrieved synthetic policy requires follow-up.",
                    "citations": ["[HVHS-CARD-2025.1 §6.2]"],
                }
            ],
            "uncertainties": ["A clinician must verify the timing."],
            "requires_human_review": True,
        },
    }


class TestToolSuccess:
    def test_get_patient_summary(self, patient, clinician_context):
        result = get_patient_summary({"patient_id": patient.id}, clinician_context)
        assert result.ok is True
        assert result.data["full_name"] == "Eleanor Vance"
        assert result.data["is_synthetic"] is True
        assert result.idempotent is True

    def test_check_medication_allergies(self, patient, clinician_context):
        result = check_medication_allergies({"patient_id": patient.id}, clinician_context)
        assert result.ok is True
        assert result.data["has_conflicts"] is True
        assert result.data["conflicts"][0]["medication"] == "Amoxicillin"

    def test_search_policies(self, clinician_context):
        result = search_policies(
            {"query": "cardiac discharge follow-up", "top_k": 3}, clinician_context
        )
        assert result.ok is True
        assert result.data["count"] > 0
        assert all(match["citation_key"] for match in result.data["matches"])

    def test_list_required_followups(self, patient, clinician_context):
        result = list_required_followups({"patient_id": patient.id}, clinician_context)
        assert result.ok is True
        assert result.data["missing_count"] >= 1
        assert any(
            followup["specialty"] == "Cardiology" and followup["status"] == "missing"
            for followup in result.data["followups"]
        )

    @pytest.mark.parametrize(
        ("conditions", "needs_visit"),
        [
            (["Prediabetes (finding)"], False),
            (["Pre-diabetes"], False),
            (["Prediabetes (finding)", "Diabetes mellitus type 2 (disorder)"], True),
            (["Disorder of kidney due to diabetes mellitus (disorder)"], True),
        ],
    )
    def test_prediabetes_is_not_diabetes(self, patient, clinician_context, conditions, needs_visit):
        patient.conditions = [{"display": name} for name in conditions]
        patient.save()
        result = list_required_followups({"patient_id": patient.id}, clinician_context)
        specialties = {item["specialty"] for item in result.data["followups"]}
        assert ("Endocrinology" in specialties) is needs_visit

    def test_copd_and_emphysema_need_one_pulmonology_visit(self, patient, clinician_context):
        for conditions in (
            ["Pulmonary emphysema (disorder)"],
            ["Chronic obstructive lung disease", "Pulmonary emphysema (disorder)"],
        ):
            patient.conditions = [{"display": name} for name in conditions]
            patient.save()
            result = list_required_followups({"patient_id": patient.id}, clinician_context)
            specialties = [item["specialty"] for item in result.data["followups"]]
            assert specialties.count("Pulmonology") == 1

    def test_scheduled_followup_includes_appointment_details(self, patient, clinician_context):
        starts_at = timezone.make_aware(datetime(2030, 1, 7, 10, 30))
        scheduled = Appointment.objects.create(
            patient=patient,
            specialty="Cardiology",
            status="booked",
            starts_at=starts_at,
        )
        result = list_required_followups({"patient_id": patient.id}, clinician_context)
        cardiology = next(
            item for item in result.data["followups"] if item["specialty"] == "Cardiology"
        )
        assert cardiology["status"] == "scheduled"
        assert cardiology["appointment_id"] == scheduled.id
        serialized_start = datetime.fromisoformat(
            cardiology["scheduled_start"].replace("Z", "+00:00")
        )
        assert serialized_start == starts_at
        assert cardiology["appointment_status"] == "booked"

    def test_unmatched_booked_appointment_is_still_returned(self, patient, clinician_context):
        starts_at = timezone.make_aware(datetime(2030, 1, 8, 13, 0))
        appointment = Appointment.objects.create(
            patient=patient,
            specialty="Dermatology",
            status="booked",
            starts_at=starts_at,
        )
        result = list_required_followups({"patient_id": patient.id}, clinician_context)
        dermatology = next(
            item for item in result.data["followups"] if item["specialty"] == "Dermatology"
        )
        assert dermatology["status"] == "scheduled"
        assert dermatology["appointment_id"] == appointment.id

    def test_find_available_appointments(self, patient, clinician_context):
        occupied = timezone.make_aware(datetime(2030, 1, 7, 9, 0))
        Appointment.objects.create(
            patient=patient,
            specialty="Cardiology",
            status="booked",
            starts_at=occupied,
        )
        result = find_available_appointments(
            {
                "specialty": "Cardiology",
                "date_range": {"start_date": "2030-01-07", "end_date": "2030-01-08"},
                "max_results": 3,
            },
            clinician_context,
        )
        assert result.ok is True
        assert result.data["count"] == 3
        assert result.data["is_synthetic"] is True
        assert occupied.isoformat() not in {slot["starts_at"] for slot in result.data["slots"]}

    def test_save_draft_plan_and_exact_replay(self, patient, coordinator_context):
        payload = draft_payload(patient.id)
        first = save_draft_plan(payload, coordinator_context)
        second = save_draft_plan(payload, coordinator_context)

        assert first.ok is True
        assert first.data["created"] is True
        assert first.data["status"] == "draft"
        assert second.ok is True
        assert second.data["created"] is False
        assert second.data["idempotent_replay"] is True
        assert first.data["plan_id"] == second.data["plan_id"]
        assert DischargePlan.objects.filter(idempotency_key="stage7-draft-001").count() == 1

    def test_save_draft_plan_creates_only_a_minimal_synthetic_reference(
        self, coordinator_context
    ):
        payload = draft_payload("synthetic-remote-001", "remote-patient-draft-001")

        result = save_draft_plan(payload, coordinator_context)

        assert result.ok is True
        patient = Patient.objects.get(pk="synthetic-remote-001")
        assert patient.conditions == []
        assert patient.allergies == []
        assert patient.metadata == {"source": "authorized-mcp-reference"}
        assert not Patient.objects.filter(pk="real-patient-001").exists()


class TestGracefulToolFailures:
    def test_get_patient_summary_missing_patient(self, clinician_context):
        result = get_patient_summary({"patient_id": "missing"}, clinician_context)
        assert result.ok is False
        assert result.error.code == "resource_not_found"
        assert result.error.retryable is False

    def test_check_medication_allergies_forbidden_role(self, patient, coordinator_context):
        result = check_medication_allergies({"patient_id": patient.id}, coordinator_context)
        assert result.ok is False
        assert result.error.code == "forbidden"
        assert result.attempts == 0

    def test_search_policies_invalid_arguments(self, clinician_context):
        result = search_policies({"query": "x", "top_k": 500}, clinician_context)
        assert result.ok is False
        assert result.error.code == "invalid_arguments"
        assert result.attempts == 0

    def test_list_required_followups_missing_patient(self, clinician_context):
        result = list_required_followups({"patient_id": "missing"}, clinician_context)
        assert result.ok is False
        assert result.error.code == "resource_not_found"

    def test_find_available_appointments_invalid_range(self, clinician_context):
        result = find_available_appointments(
            {
                "specialty": "Cardiology",
                "date_range": {"start_date": "2030-02-01", "end_date": "2030-01-01"},
            },
            clinician_context,
        )
        assert result.ok is False
        assert result.error.code == "invalid_arguments"
        assert result.attempts == 0

    def test_save_draft_plan_idempotency_conflict(self, patient, coordinator_context):
        first_payload = draft_payload(patient.id, "stage7-conflict-key")
        first = save_draft_plan(first_payload, coordinator_context)
        assert first.ok is True

        conflicting_payload = draft_payload(patient.id, "stage7-conflict-key")
        conflicting_payload["plan"]["summary"] = (
            "This is a different draft using the same idempotency key."
        )
        second = save_draft_plan(conflicting_payload, coordinator_context)
        assert second.ok is False
        assert second.error.code == "idempotency_conflict"
        assert DischargePlan.objects.filter(idempotency_key="stage7-conflict-key").count() == 1


class TestExecutionPolicies:
    def test_transient_failure_is_retried_once(self, patient, clinician_context, monkeypatch):
        definition = TOOL_REGISTRY["get_patient_summary"]
        calls = []

        def flaky_handler(tool_input, context):
            calls.append(tool_input.patient_id)
            if len(calls) == 1:
                raise ToolTransientError("Temporary database interruption.")
            return PatientSummaryResult(
                patient_id=tool_input.patient_id,
                full_name="Recovered Patient",
                birth_date=None,
                conditions=[],
                allergies=[],
                medications=[],
                recent_observations=[],
                is_synthetic=True,
            )

        monkeypatch.setitem(
            TOOL_REGISTRY,
            "get_patient_summary",
            replace(
                definition,
                handler=flaky_handler,
                retry_policy=RetryPolicy(max_attempts=2, backoff_seconds=0),
            ),
        )
        result = get_patient_summary({"patient_id": patient.id}, clinician_context)
        assert result.ok is True
        assert result.attempts == 2
        assert len(calls) == 2

    def test_timeout_returns_structured_error(self, patient, clinician_context, monkeypatch):
        definition = TOOL_REGISTRY["get_patient_summary"]

        def slow_handler(tool_input, context):
            time.sleep(0.05)
            return PatientSummaryResult(
                patient_id=tool_input.patient_id,
                full_name="Slow Patient",
                birth_date=None,
                conditions=[],
                allergies=[],
                medications=[],
                recent_observations=[],
                is_synthetic=True,
            )

        monkeypatch.setitem(
            TOOL_REGISTRY,
            "get_patient_summary",
            replace(
                definition,
                handler=slow_handler,
                timeout_seconds=0.005,
                retry_policy=RetryPolicy(max_attempts=1, retry_on_timeout=False),
            ),
        )
        result = get_patient_summary({"patient_id": patient.id}, clinician_context)
        assert result.ok is False
        assert result.error.code == "tool_timeout"
        assert result.error.retryable is True

    def test_completion_log_is_structured_json(self, patient, clinician_context, caplog):
        with caplog.at_level(logging.INFO, logger="carepath.tools"):
            result = get_patient_summary({"patient_id": patient.id}, clinician_context)
        assert result.ok is True
        event = json.loads(caplog.records[-1].message)
        assert event["event"] == "tool_call_completed"
        assert event["tool_name"] == "get_patient_summary"
        assert event["request_id"] == clinician_context.request_id
        assert event["ok"] is True

    def test_registry_exposes_bounded_schemas_and_policies(self):
        catalog = get_tool_catalog()
        assert {tool["name"] for tool in catalog} == set(TOOL_REGISTRY)
        for tool in catalog:
            assert tool["input_schema"]["type"] == "object"
            assert tool["result_schema"]["type"] == "object"
            assert tool["timeout_seconds"] > 0
            assert tool["retry_policy"]["max_attempts"] >= 1
            assert tool["idempotency"]
