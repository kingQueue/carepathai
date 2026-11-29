"""Run the Stage 6 prefilled request through the Django API without starting a server."""

import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from rest_framework.test import APIClient  # noqa: E402

PAYLOAD = {
    "instruction": (
        "Generate a discharge summary and evidence-based action plan for this cardiac "
        "patient. Use only the retrieved HVHS policy passages. Do not add clinical advice "
        "beyond what the policies state. Flag any missing follow-up appointments."
    ),
    "patient_summary": (
        "Patient: Eleanor Vance, 68 F\n"
        "Conditions: Acute decompensated heart failure (ADHF), Type 2 diabetes mellitus, "
        "CKD Stage 3\n"
        "Medications: Furosemide 40mg daily, Metoprolol succinate 50mg daily, Insulin "
        "Glargine 20U nightly (started 2 days ago — recent change from Metformin)\n"
        "Allergies: Penicillin (anaphylaxis)\n"
        "Recent observations: BNP 820 pg/mL (elevated), eGFR 42 mL/min, SpO2 97% on room air\n"
        "Appointment status: All follow-up appointments are CANCELLED — no scheduled "
        "cardiology or primary care visit post-discharge.\n"
        "Flag: Patient has active Amoxicillin prescription despite documented Penicillin allergy."
    ),
    "query": "cardiac discharge follow-up requirements heart failure",
    "top_k": 5,
}


def main() -> None:
    response = APIClient().post(
        "/api/v1/generate",
        PAYLOAD,
        format="json",
        HTTP_HOST="localhost",
    )
    print("INPUT")
    print(json.dumps(PAYLOAD, indent=2, ensure_ascii=False))
    print(f"\nHTTP {response.status_code}\n")
    print("RESULT")
    print(json.dumps(response.json(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
