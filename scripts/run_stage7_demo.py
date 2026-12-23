"""Exercise all six Stage 7 tools without giving the model direct database access."""

import json
import os
import sys
from pathlib import Path
from datetime import date, timedelta

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from carepath.models import Patient  # noqa: E402
from carepath.tools import (  # noqa: E402
    ToolContext,
    check_medication_allergies,
    find_available_appointments,
    get_patient_summary,
    list_required_followups,
    save_draft_plan,
    search_policies,
)


def main() -> None:
    patient = Patient.objects.filter(is_synthetic=True).first()
    if patient is None:
        raise SystemExit("No synthetic patients found. Run: python manage.py seed_synthetic")

    context = ToolContext(
        actor_id="stage7-demo-coordinator",
        roles=frozenset({"care_coordinator", "clinician"}),
        request_id="stage7-demo-request",
    )
    policy_result = search_policies(
        {"query": "discharge follow-up medication reconciliation", "top_k": 3},
        context,
    )
    citations = []
    if policy_result.ok and policy_result.data["matches"]:
        citations = [policy_result.data["matches"][0]["citation_key"]]

    results = {
        "get_patient_summary": get_patient_summary({"patient_id": patient.id}, context).model_dump(
            mode="json"
        ),
        "check_medication_allergies": check_medication_allergies(
            {"patient_id": patient.id}, context
        ).model_dump(mode="json"),
        "search_policies": policy_result.model_dump(mode="json"),
        "list_required_followups": list_required_followups(
            {"patient_id": patient.id}, context
        ).model_dump(mode="json"),
        "find_available_appointments": find_available_appointments(
            {
                "specialty": "Cardiology",
                "date_range": {
                    "start_date": date.today().isoformat(),
                    "end_date": (date.today() + timedelta(days=14)).isoformat(),
                },
            },
            context,
        ).model_dump(mode="json"),
        "save_draft_plan": save_draft_plan(
            {
                "patient_id": patient.id,
                "idempotency_key": f"stage7-demo:{patient.id}",
                "plan": {
                    "request_text": "Create a Stage 7 tool-calling demonstration draft.",
                    "summary": "Synthetic training draft created by the bounded Stage 7 tool.",
                    "recommended_actions": [
                        {
                            "action": "Have a clinician review the draft.",
                            "reason": "All generated healthcare output requires human review.",
                            "citations": citations,
                        }
                    ],
                    "uncertainties": ["This is synthetic training data."],
                    "requires_human_review": True,
                },
            },
            context,
        ).model_dump(mode="json"),
    }
    # ASCII escaping keeps the demo portable in Windows terminals using cp1252.
    # Demo output of synthetic patient data only. redredoak: ignore[WEB015]
    print(json.dumps(results, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
