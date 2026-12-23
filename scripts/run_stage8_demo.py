"""Run real local Gemma through the coordinator checkpoint of Stage 8."""

import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from carepath.models import Patient  # noqa: E402
from carepath.workflows.service import (  # noqa: E402
    create_workflow,
    resume_workflow,
    serialize_workflow,
)


def main() -> None:
    patient = Patient.objects.filter(is_synthetic=True).first()
    if patient is None:
        raise SystemExit("No synthetic patient found. Run: python manage.py seed_synthetic")
    run = create_workflow(
        patient_id=patient.id,
        request=(
            "Create a grounded discharge-plan draft, check medication allergies, "
            "and identify missing follow-up appointments."
        ),
        actor_id="stage8-demo-user",
    )
    run = resume_workflow(
        run=run,
        edited_value=run.checkpoint_json["editable_value"],
    )
    run = resume_workflow(
        run=run,
        edited_value=run.checkpoint_json["editable_value"],
    )
    # Demo output of synthetic patient data only. redredoak: ignore[WEB015]
    print(json.dumps(serialize_workflow(run), indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
