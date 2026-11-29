from carepath.models import DischargePlan, Patient


def create_placeholder_plan(*, patient: Patient, request_text: str) -> DischargePlan:
    """Create a deterministic draft; model generation is intentionally a later milestone."""
    actions = [
        {
            "action": "Perform clinician review of the discharge draft.",
            "reason": "This foundation API does not make clinical decisions.",
            "citations": [],
        }
    ]
    uncertainties = [
        "Policy retrieval and medication-allergy checks are not connected yet.",
        "A qualified clinician must verify every action before approval.",
    ]
    return DischargePlan.objects.create(
        patient=patient,
        request_text=request_text,
        summary=(
            f"Draft discharge-plan shell for synthetic patient {patient.id}. "
            "No AI or clinical recommendation has been applied."
        ),
        recommended_actions=actions,
        uncertainties=uncertainties,
        requires_human_review=True,
    )
