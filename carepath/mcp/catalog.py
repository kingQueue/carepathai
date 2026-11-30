"""Human-facing roadmap entries that are deliberately not registered as MCP tools."""

FUTURE_TOOL_CANDIDATES = [
    {
        "name": "get_lab_trends",
        "domain": "clinical data",
        "summary": "Return normalized lab trends for selected codes and a bounded lookback period.",
        "why": "Helps reviewers spot whether discharge-related measurements are stable or missing.",
        "safety_gate": (
            "Requires terminology normalization and clinician-reviewed reference ranges."
        ),
    },
    {
        "name": "check_formulary_coverage",
        "domain": "pharmacy / payer",
        "summary": "Check plan-specific coverage, prior authorization, and preferred alternatives.",
        "why": "Reduces discharge delays caused by an unaffordable or non-covered medication.",
        "safety_gate": (
            "Needs current payer contracts and must never substitute medications automatically."
        ),
    },
    {
        "name": "request_patient_transport",
        "domain": "transportation",
        "summary": "Create a draft transport request for an approved appointment.",
        "why": "Makes a scheduled follow-up actionable for patients with transportation barriers.",
        "safety_gate": (
            "External write requiring explicit human approval, idempotency, and "
            "cancellation support."
        ),
    },
    {
        "name": "find_home_health_agencies",
        "domain": "post-acute care",
        "summary": "Find credentialed agencies by service type, geography, and availability.",
        "why": "Supports safe handoffs for nursing, therapy, wound, and equipment needs.",
        "safety_gate": "Needs credential, network, capacity, and patient-consent validation.",
    },
    {
        "name": "check_bed_and_equipment_availability",
        "domain": "hospital operations",
        "summary": "Read current bed, DME, and discharge-equipment availability.",
        "why": "Helps teams identify operational blockers before the planned discharge time.",
        "safety_gate": (
            "Inventory must be real-time and reservations require a separate approved write tool."
        ),
    },
    {
        "name": "send_discharge_packet",
        "domain": "communications",
        "summary": "Send an approved packet to a patient, caregiver, or downstream provider.",
        "why": (
            "Closes the loop after clinical approval instead of leaving a completed draft "
            "in the app."
        ),
        "safety_gate": (
            "High-risk external write requiring approval, consent, destination verification, "
            "and audit logs."
        ),
    },
]
