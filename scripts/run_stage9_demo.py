"""Discover and call the Stage 9 MCP server without invoking a language model."""

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from carepath.fhir.synthea import DEMO_PATIENT_ID  # noqa: E402
from carepath.mcp.client import CarePathMCPClient  # noqa: E402
from carepath.tools.schemas import ToolContext  # noqa: E402


def main() -> None:
    context = ToolContext(
        actor_id="stage9-demo-client",
        roles=frozenset({"clinician"}),
        request_id="stage9-demo-request",
    )
    client = CarePathMCPClient()
    discovery = client.discover(context)
    calls = [
        client.call("get_patient_summary", {"patient_id": DEMO_PATIENT_ID}, context),
        client.call(
            "check_medication_allergies", {"patient_id": DEMO_PATIENT_ID}, context
        ),
        client.call("list_required_followups", {"patient_id": DEMO_PATIENT_ID}, context),
        client.call(
            "find_available_appointments",
            {
                "specialty": "Primary Care",
                "date_range": {
                    "start_date": date.today().isoformat(),
                    "end_date": (date.today() + timedelta(days=14)).isoformat(),
                },
                "max_results": 3,
            },
            context,
        ),
    ]
    # Demo output of synthetic patient data only. redredoak: ignore[WEB015]
    print(
        json.dumps(
            {
                "discovery": discovery.model_dump(mode="json"),
                "calls": [call.model_dump(mode="json") for call in calls],
            },
            indent=2,
            ensure_ascii=True,
        )
    )


if __name__ == "__main__":
    main()
