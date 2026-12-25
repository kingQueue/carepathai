from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, time, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from carepath.models import Appointment, DischargePlan, Patient
from carepath.tools.errors import ToolConflictError, ToolNotFoundError, ToolTransientError
from carepath.tools.schemas import (
    AvailableAppointment,
    AvailableAppointmentsResult,
    CheckMedicationAllergiesInput,
    FindAvailableAppointmentsInput,
    GetPatientSummaryInput,
    ListRequiredFollowupsInput,
    MedicationAllergyConflict,
    MedicationAllergyResult,
    MedicationSummary,
    ObservationSummary,
    PatientSummaryResult,
    PolicyMatch,
    PolicySearchResult,
    RequiredFollowup,
    RequiredFollowupsResult,
    SaveDraftPlanInput,
    SaveDraftPlanResult,
    SearchPoliciesInput,
    ToolContext,
)
from packages.retrieval.service import get_retrieval_engine

SYNTHETIC_MEDICATION_GROUPS = {
    "penicillin": {"penicillin", "amoxicillin", "ampicillin"},
    "sulfonamides": {"sulfonamide", "sulfamethoxazole", "trimethoprim-sulfamethoxazole"},
}

SYNTHETIC_FOLLOWUP_RULES = (
    ("heart failure", "Cardiology", 7, "[HVHS-CARD-2025.1 §6.2]"),
    ("diabetes", "Endocrinology", 14, "[HVHS-DIAB-2026.1]"),
    ("hypertension", "Primary Care", 14, "[HVHS-DISCH-2026.1]"),
    ("stroke", "Neurology", 7, "[HVHS-STROKE-2024.4 §3.5]"),
    ("copd", "Pulmonology", 14, "[HVHS-COPD-2025.1 §5.1]"),
    ("emphysema", "Pulmonology", 14, "[HVHS-COPD-2025.1 §5.1]"),
    ("chronic obstructive", "Pulmonology", 14, "[HVHS-COPD-2025.1 §5.1]"),
)
ACTIVE_APPOINTMENT_STATUSES = {"booked", "pending", "proposed", "scheduled", "waitlist"}


def _patient_or_error(patient_id: str) -> Patient:
    try:
        return Patient.objects.prefetch_related("medications", "observations", "appointments").get(
            pk=patient_id, is_synthetic=True
        )
    except Patient.DoesNotExist as exc:
        raise ToolNotFoundError(
            "Synthetic patient was not found.", details={"patient_id": patient_id}
        ) from exc


def _display_value(value: object, *keys: str) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in keys:
            if value.get(key):
                return str(value[key])
    return str(value)


def handle_get_patient_summary(
    tool_input: GetPatientSummaryInput, context: ToolContext
) -> PatientSummaryResult:
    patient = _patient_or_error(tool_input.patient_id)
    conditions = [_display_value(item, "display", "code") for item in patient.conditions]
    allergies = [_display_value(item, "substance", "display", "code") for item in patient.allergies]
    return PatientSummaryResult(
        patient_id=patient.id,
        full_name=f"{patient.given_name} {patient.family_name}".strip() or "Unknown Patient",
        birth_date=patient.birth_date,
        conditions=conditions,
        allergies=allergies,
        medications=[
            MedicationSummary(name=item.name, dosage=item.dosage, status=item.status)
            for item in patient.medications.all()
        ],
        recent_observations=[
            ObservationSummary(
                display_name=item.display_name,
                value=item.value,
                unit=item.unit,
            )
            for item in patient.observations.all()[:10]
        ],
        is_synthetic=patient.is_synthetic,
    )


def handle_check_medication_allergies(
    tool_input: CheckMedicationAllergiesInput, context: ToolContext
) -> MedicationAllergyResult:
    patient = _patient_or_error(tool_input.patient_id)
    allergies = [_display_value(item, "substance", "display", "code") for item in patient.allergies]
    medications = list(patient.medications.filter(status__iexact="active"))
    conflicts: list[MedicationAllergyConflict] = []

    for allergy in allergies:
        normalized_allergy = allergy.casefold().strip()
        related_names = SYNTHETIC_MEDICATION_GROUPS.get(normalized_allergy, {normalized_allergy})
        for medication in medications:
            normalized_medication = medication.name.casefold().strip()
            if any(name in normalized_medication for name in related_names):
                conflicts.append(
                    MedicationAllergyConflict(
                        medication=medication.name,
                        allergy=allergy,
                        rule="deterministic synthetic-name cross-check",
                    )
                )

    return MedicationAllergyResult(
        patient_id=patient.id,
        checked_medications=len(medications),
        documented_allergies=allergies,
        conflicts=conflicts,
        has_conflicts=bool(conflicts),
        disclaimer=(
            "Training-only deterministic check against synthetic data; a pharmacist or "
            "clinician must verify the result."
        ),
    )


def handle_search_policies(
    tool_input: SearchPoliciesInput, context: ToolContext
) -> PolicySearchResult:
    try:
        results = get_retrieval_engine().search(query=tool_input.query, top_k=tool_input.top_k)
    except OSError as exc:
        raise ToolTransientError("The local policy index is temporarily unavailable.") from exc

    matches = [
        PolicyMatch(
            citation_key=result.chunk.citation_key,
            document_id=result.chunk.document_id,
            document_title=result.chunk.document_title,
            section_title=result.chunk.section_title,
            content=result.chunk.content,
            score=result.score,
        )
        for result in results
    ]
    return PolicySearchResult(query=tool_input.query, count=len(matches), matches=matches)


def _has_condition(keyword: str, conditions: str) -> bool:
    """Whole words only, so "prediabetes" (also "pre-diabetes") is not taken for diabetes."""
    return bool(re.search(rf"(?<!pre-)(?<!pre )\b{re.escape(keyword)}\b", conditions))


def with_age_visit(rules: list[tuple], born: date | None, today: date) -> list[tuple]:
    """Add the visit policy requires for everyone: primary care for adults, a pediatrician for
    children. The adult rule replaces the one for hypertension, which a child must not get."""
    if born is None or born > today:
        return rules
    others = [rule for rule in rules if rule[0] != "Primary Care"]
    if today.year - born.year - ((today.month, today.day) < (born.month, born.day)) >= 18:
        reason = "Policy requires a primary care visit for every adult discharged home."
        return [*others, ("Primary Care", 14, "[HVHS-DISCH-2026.1]", reason)]
    days = 2 if (today - born).days < 28 else 3
    reason = "Policy requires a primary pediatrician visit after every pediatric discharge."
    return [*others, ("Pediatrics", days, "[HVHS-PEDS-2025.1 §3.3]", reason)]


def handle_list_required_followups(
    tool_input: ListRequiredFollowupsInput, context: ToolContext
) -> RequiredFollowupsResult:
    patient = _patient_or_error(tool_input.patient_id)
    condition_text = " ".join(
        _display_value(item, "display", "code") for item in patient.conditions
    ).casefold()
    existing = list(patient.appointments.all())
    followups: list[RequiredFollowup] = []

    rules = [
        (specialty, days, citation, f"Follow-up rule matched condition keyword '{keyword}'.")
        for keyword, specialty, days, citation in SYNTHETIC_FOLLOWUP_RULES
        if _has_condition(keyword, condition_text)
    ]
    rules = with_age_visit(rules, patient.birth_date, timezone.localdate())
    for specialty, days, citation, reason in rules:
        if any(item.specialty == specialty for item in followups):
            continue  # two names for one condition need one visit
        matching = [item for item in existing if item.specialty.casefold() == specialty.casefold()]
        active = next(
            (
                item
                for item in matching
                if item.status.casefold() in ACTIVE_APPOINTMENT_STATUSES
                and (item.starts_at is None or item.starts_at >= timezone.now())
            ),
            None,
        )
        status = "scheduled" if active else "missing"
        followups.append(
            RequiredFollowup(
                specialty=specialty,
                timeframe_days=days,
                status=status,
                source=citation,
                reason=reason,
                appointment_id=active.id if active else None,
                scheduled_start=active.starts_at if active else None,
                appointment_status=active.status if active else None,
            )
        )

    for appointment in existing:
        if any(item.specialty.casefold() == appointment.specialty.casefold() for item in followups):
            continue
        normalized_status = appointment.status.casefold()
        is_upcoming = appointment.starts_at is None or appointment.starts_at >= timezone.now()
        if normalized_status in ACTIVE_APPOINTMENT_STATUSES and is_upcoming:
            followups.append(
                RequiredFollowup(
                    specialty=appointment.specialty,
                    status="scheduled",
                    source="patient appointment record",
                    reason=f"Existing appointment status is '{appointment.status}'.",
                    appointment_id=appointment.id,
                    scheduled_start=appointment.starts_at,
                    appointment_status=appointment.status,
                )
            )
            continue
        if normalized_status not in {"needed", "cancelled"}:
            continue
        followups.append(
            RequiredFollowup(
                specialty=appointment.specialty,
                status="missing",
                source="patient appointment record",
                reason=f"Appointment status is '{appointment.status}'.",
                appointment_id=appointment.id,
                scheduled_start=appointment.starts_at,
                appointment_status=appointment.status,
            )
        )

    return RequiredFollowupsResult(
        patient_id=patient.id,
        followups=followups,
        missing_count=sum(item.status == "missing" for item in followups),
    )


def handle_find_available_appointments(
    tool_input: FindAvailableAppointmentsInput, context: ToolContext
) -> AvailableAppointmentsResult:
    """Return bounded synthetic slots without calling an external scheduling system."""
    start = tool_input.date_range.start_date
    end = tool_input.date_range.end_date
    specialty = tool_input.specialty.strip()
    occupied = {
        starts_at
        for starts_at in Appointment.objects.filter(
            specialty__iexact=specialty,
            starts_at__date__range=(start, end),
        )
        .exclude(status__iexact="cancelled")
        .exclude(status__iexact="needed")
        .values_list("starts_at", flat=True)
        .iterator()
        if starts_at is not None
    }
    slots: list[AvailableAppointment] = []
    current = start
    clinic_times = (time(hour=9), time(hour=13))
    while current <= end and len(slots) < tool_input.max_results:
        if current.weekday() < 5:
            for clinic_time in clinic_times:
                candidate = timezone.make_aware(
                    datetime.combine(current, clinic_time), timezone.get_current_timezone()
                )
                if candidate not in occupied:
                    slots.append(AvailableAppointment(specialty=specialty, starts_at=candidate))
                    if len(slots) >= tool_input.max_results:
                        break
        current += timedelta(days=1)

    return AvailableAppointmentsResult(
        specialty=specialty,
        date_range=tool_input.date_range,
        slots=slots,
        count=len(slots),
        disclaimer=(
            "Synthetic local training availability only; a human must verify and book through "
            "the authorized scheduling system."
        ),
    )


def _plan_fingerprint(tool_input: SaveDraftPlanInput) -> str:
    canonical = json.dumps(
        tool_input.model_dump(mode="json", exclude={"idempotency_key"}),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _saved_plan_result(plan: DischargePlan, *, created: bool) -> SaveDraftPlanResult:
    return SaveDraftPlanResult(
        patient_id=plan.patient_id,
        plan_id=str(plan.id),
        status="draft",
        created=created,
        idempotent_replay=not created,
        created_by=plan.created_by,
        created_at=plan.created_at,
    )


def handle_save_draft_plan(
    tool_input: SaveDraftPlanInput, context: ToolContext
) -> SaveDraftPlanResult:
    fingerprint = _plan_fingerprint(tool_input)
    existing = DischargePlan.objects.filter(idempotency_key=tool_input.idempotency_key).first()
    if existing:
        if existing.request_fingerprint != fingerprint:
            raise ToolConflictError(
                "The idempotency key was already used for a different draft request.",
                details={"idempotency_key": tool_input.idempotency_key},
            )
        return _saved_plan_result(existing, created=False)

    payload = tool_input.plan
    try:
        with transaction.atomic():
            # Read-side clinical records live behind the standalone MCP boundary. The app keeps
            # only a non-clinical synthetic reference row so its local draft FK remains valid.
            # Authorization and explicit confirmation were already enforced by ToolExecutor.
            patient = Patient.objects.filter(
                pk=tool_input.patient_id, is_synthetic=True
            ).first()
            if patient is None:
                if not tool_input.patient_id.startswith("synthetic-"):
                    raise ToolNotFoundError(
                        "Only synthetic patient references may be persisted.",
                        details={"patient_id": tool_input.patient_id},
                    )
                patient, _created = Patient.objects.get_or_create(
                    pk=tool_input.patient_id,
                    defaults={
                        "given_name": "Synthetic",
                        "family_name": "Reference",
                        "is_synthetic": True,
                        "metadata": {"source": "authorized-mcp-reference"},
                    },
                )
            plan = DischargePlan.objects.create(
                patient=patient,
                request_text=payload.request_text,
                summary=payload.summary,
                recommended_actions=[
                    action.model_dump(mode="json") for action in payload.recommended_actions
                ],
                uncertainties=payload.uncertainties,
                requires_human_review=True,
                status=DischargePlan.Status.DRAFT,
                idempotency_key=tool_input.idempotency_key,
                request_fingerprint=fingerprint,
                created_by=context.actor_id,
            )
    except IntegrityError:
        plan = DischargePlan.objects.get(idempotency_key=tool_input.idempotency_key)
        if plan.request_fingerprint != fingerprint:
            raise ToolConflictError(
                "The idempotency key was concurrently used for a different draft request."
            ) from None
        return _saved_plan_result(plan, created=False)

    return _saved_plan_result(plan, created=True)
