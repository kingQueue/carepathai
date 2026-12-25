"""Plan and run unattended workflows that fill the inference log for later review.

Nothing here is approved for training: every answer stays unreviewed until an administrator
marks it, so a batch never reaches the bucket or a tuning job by itself."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from carepath.domain.entities import DomainPatient
from carepath.models import InferenceLog, WorkflowRun
from carepath.workflows.service import create_workflow, run_automatically

BATCH_ACTOR = "training-batch"
# Not an administrator: its default policy choices must not become reusable precedents.
BATCH_ROLES = frozenset({"clinician"})

# Used in turn, so the batch covers different policies and wordings.
REQUESTS = (
    "Create a discharge-plan draft for a patient with {conditions}. Reconcile the medication "
    "list, check medication allergies and identify missing follow-up appointments.",
    "Prepare discharge planning for {conditions}. Focus on which follow-up visits are needed, how "
    "soon, and who should provide them.",
    "Draft a discharge plan covering {conditions}. Review medication safety and list what the "
    "pharmacist should verify before the patient leaves.",
    "The patient is going home with {conditions}. Assess readmission risk and propose the "
    "outreach and follow-up our policies call for.",
    "Plan a safe discharge home for a patient with {conditions}. Include fall risk, equipment "
    "and home health needs where policy supports them.",
    "Prepare discharge documentation for {conditions}. Note what the discharge summary must "
    "contain and any information that is still missing.",
    "Put together a discharge draft for {conditions}. Cover diet, activity and the warning signs "
    "the patient should be taught to report.",
    "Review discharge readiness for a patient with {conditions}. Check transportation, language "
    "and social support needs along with allergies and follow-up.",
)

# Conditions the hospital policies cover, asked about first.
POLICY_CONDITIONS = re.compile(
    r"diabet|hypertension|heart|kidney|renal|bronchitis|emphysema|stroke|alzheimer|seizure"
    r"|osteoporosis|fracture|drug abuse|asthma",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PlannedRun:
    patient_id: str
    request: str


def _disorders(patient: DomainPatient) -> list[str]:
    names = []
    for condition in patient.conditions:
        name, tag, _ = condition.display.partition(" (disorder)")
        if tag and name not in names:
            names.append(name)
    return sorted(names, key=lambda name: not POLICY_CONDITIONS.search(name))


def plan_runs(
    patients: list[DomainPatient], *, excluded_patients=frozenset(), used_requests=frozenset()
) -> Iterator[PlannedRun]:
    """One run per patient, then further rounds with other requests.

    Requests are unique: after de-identification two equal ones would give the same coordinator
    prompt, and the training set keeps only one answer per prompt."""
    # Patients without a disorder or medication give the workflow nothing to plan.
    eligible = [
        (patient, _disorders(patient))
        for patient in patients
        if patient.id not in excluded_patients and patient.medications and _disorders(patient)
    ]
    eligible.sort(
        key=lambda item: (
            -sum(bool(POLICY_CONDITIONS.search(name)) for name in item[1]),
            item[0].id,
        )
    )
    used = set(used_requests)
    for round_number in range(len(REQUESTS)):
        for index, (patient, disorders) in enumerate(eligible):
            # Later rounds start further down the list, so they also ask about other conditions.
            start = (round_number * 3) % len(disorders)
            chosen = (disorders[start:] + disorders[:start])[:3]
            request = REQUESTS[(index + round_number) % len(REQUESTS)].format(
                conditions=re.sub(r", ([^,]+)$", r" and \1", ", ".join(chosen))
            )
            if request not in used:
                used.add(request)
                yield PlannedRun(patient.id, request)


def run_unattended(planned: PlannedRun) -> WorkflowRun:
    """Accept every checkpoint as shown. Open questions are omitted, never answered: an invented
    patient fact would teach the model to invent them too."""
    run = create_workflow(
        patient_id=planned.patient_id,
        request=planned.request,
        actor_id=BATCH_ACTOR,
        actor_roles=BATCH_ROLES,
    )
    return run_automatically(run)


def problem(run: WorkflowRun) -> str:
    """Why this run's answers are not worth reviewing, or ""."""
    if run.status != WorkflowRun.Status.COMPLETED:
        return run.error_message or f"ended with status {run.status}"
    if run.error_message:
        return run.error_message
    # Without the patient's data or any policy text, every later answer is about the gap.
    evidence = run.state_json.get("evidence_sufficiency", {})
    gaps = [*evidence.get("missing_categories", []), *evidence.get("failed_tools", [])]
    return f"answered without: {', '.join(gaps)}" if gaps else ""


def batch_runs(model: str) -> list[WorkflowRun]:
    return list(
        WorkflowRun.objects.filter(
            actor_id=BATCH_ACTOR, inference_logs__model=f"ollama/{model}"
        ).distinct()
    )


def count_entries(runs: list[WorkflowRun]) -> int:
    good = [run.pk for run in runs if not problem(run)]
    return InferenceLog.objects.filter(
        workflow_id__in=good, kind=InferenceLog.Kind.WORKFLOW
    ).count()
