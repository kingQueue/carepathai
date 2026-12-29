from datetime import date

from carepath.workflows.standard_actions import (
    SUMMARY_SECTIONS,
    TO_COMPLETE,
    approved_standard_actions,
    document_sections,
    merge_document_sections,
    merge_standard_actions,
    standard_actions,
)
from tests.test_medication_safety import TODAY, summary


def visit(specialty, days, source, status="missing"):
    return {
        "specialty": specialty,
        "timeframe_days": days,
        "source": source,
        "status": status,
        "reason": "Rule matched.",
    }


def rules(record, request="Go home", followups=(), allowed=frozenset(), today: date = TODAY):
    actions = standard_actions(record, request, list(followups), set(allowed), today)
    return {item["rule_id"]: item for item in actions}


def model_action(text):
    return {
        "action": text,
        "reason": "Asked for.",
        "source_tool": "get_patient_summary",
        "citations": [],
        "rule_id": "allergies",
    }


def test_each_missing_visit_is_its_own_action_with_its_window():
    record = summary("Oxycodone 5 MG")
    found = rules(
        record,
        followups=[
            visit("Pulmonology", 14, "[COPD]"),
            visit("Primary Care", 14, "[DISCH]"),
            visit("Cardiology", 7, "[CARD]", status="scheduled"),
        ],
        allowed={"[COPD]"},
    )
    assert found["visit:Pulmonology"]["action"] == (
        "Recommend a Pulmonology follow-up visit within 14 days of discharge."
    )
    assert found["visit:Pulmonology"]["citations"] == ["[COPD]"]
    # The policy was not retrieved, so it is not cited.
    assert found["visit:Primary Care"]["citations"] == []
    # Policy asks for 7 days when an opioid is new, which only the prescriber knows.
    assert "or within 7 days if" in found["visit:Primary Care"]["action"]
    assert "visit:Cardiology" not in found
    child = rules(summary(born="2021-06-01"), followups=[visit("Pediatrics", 3, "[PEDS]")])
    assert "48 to 72 hours" in child["visit:Pediatrics"]["action"]


def test_medications_bring_their_fixed_rules():
    found = rules(summary("Oxycodone 5 MG", "Fentanyl 0.025 MG/HR Patch", "Furosemide 20 MG"))
    assert "medication:duplicate_opioids" in found
    assert "3 to 5 days" in found["opioid_prescribing"]["action"]
    assert "PDMP" in found["opioid_prescribing"]["action"]
    assert "30 to 60 seconds" in found["falls"]["action"]
    assert "in the morning" in found["falls"]["action"]
    assert "pharmacy_call" not in found
    assert "whether there are any allergies" in found["allergies"]["action"]
    many = summary(*(f"Medication {number}" for number in range(8)))
    assert "pharmacy_call" in rules(many)
    assert "Penicillin" in rules({**many, "allergies": ["Penicillin"]})["allergies"]["action"]
    assert not {"falls", "opioid_dose", "teach_back"} & set(rules(many))


SOLUTION = "albuterol 5 MG/ML Inhalation Solution"
POWDER = "60 ACTUAT Fluticasone propionate 0.25 MG/ACTUAT Dry Powder Inhaler"
METERED = "200 ACTUAT albuterol 0.09 MG/ACTUAT Metered Dose Inhaler"


def test_only_a_metered_dose_inhaler_gets_a_spacer():
    def action(*names, **changes):
        record = summary(*names, conditions=["Pulmonary emphysema (disorder)"], **changes)
        return rules(record).get("inhalers", {}).get("action", "")

    found = action(SOLUTION, POWDER)
    assert f"use {POWDER} correctly" in found
    assert f"{SOLUTION}: taken with a nebulizer" in found
    assert "no spacer is needed" in found and "Recommend" not in found
    found = action(METERED, POWDER)
    assert f"spacer for {METERED}." in found and "nebulizer" not in found
    assert "Confirm the inhaler type of Ventolin inhaler" in action("Ventolin inhaler")
    # A mouth spray and a finished course are not inhaled medication.
    assert action("Nitroglycerin 0.4 MG/ACTUAT Mucosal Spray", completed=[METERED]) == ""
    assert "inhalers" not in rules(summary(SOLUTION, conditions=["Asthma (disorder)"]))


def test_wrong_spacer_advice_by_a_model_is_replaced():
    record = summary(SOLUTION, POWDER, conditions=["Pulmonary emphysema (disorder)"])
    fixed = list(rules(record).values())
    wrong = "Recommend prescribing an approved valved holding chamber spacer for albuterol MDI."
    keep = "Refill the Dry Powder Inhaler before the patient leaves."
    plan = {"actions": [model_action(wrong), model_action(keep)]}
    texts = [a["action"] for a in merge_standard_actions(plan, fixed, record, "Go")["actions"]]
    assert wrong not in texts and keep in texts


def test_insulin_and_kidney_rules_follow_the_egfr():
    def with_egfr(egfr, *conditions):
        record = summary(
            "Insulin human 70 UNT/ML", "Lisinopril 10 MG", conditions=conditions, egfr=egfr
        )
        return rules(record)

    settled = "Chronic kidney disease stage 3"
    assert "further 10%" in with_egfr(40, settled)["insulin_kidney"]["action"]
    assert "no further insulin" in with_egfr(50, settled)["insulin_kidney"]["action"]
    late = with_egfr(20, "Chronic kidney disease stage 4")
    assert "further 25%" in late["insulin_kidney"]["action"]
    assert "7 to 14 days" in late["kidney_visit"]["action"]
    assert "potassium" in late["kidney_monitoring"]["action"]
    assert "insulin_kidney" not in with_egfr(90)
    unsettled = with_egfr(44, "Chronic kidney disease stage 1")
    assert "record_check" in unsettled
    assert unsettled["insulin_kidney"]["action"].startswith("If stage 3b is confirmed")


def test_children_do_not_get_adult_rules():
    record = summary(*(f"Medication {n}" for n in range(9)), born="2021-06-01")
    found = rules(record, "Assess readmission risk")
    assert "pharmacy_call" not in found
    assert "for adults" in found["readmission"]["action"]
    # A sunken soft spot is an infant's sign.
    assert "soft spot" not in found["warning_signs"]["action"]
    infant = rules(summary(born="2026-11-15"), "Cover the warning signs")
    assert "soft spot" in infant["warning_signs"]["action"]
    assert "100.4" in infant["warning_signs"]["action"]


def test_the_request_brings_its_rules():
    record = summary(
        "Metformin 500 MG", conditions=["Anemia (disorder)", "Diabetes mellitus type 2 (disorder)"]
    )
    request = (
        "Prepare discharge documentation for Anemia and Asthma. Cover diet, activity and warning "
        "signs, transportation, language and social support, equipment and medication review."
    )
    found = rules(record, request)
    assert {
        *("documentation", "diet", "activity", "warning_signs", "transport", "language"),
        *("social_support", "equipment", "reconciliation", "uncovered_conditions"),
    } <= set(found)
    # Asthma is not in the record, so the plan does not state it as a fact.
    assert "Anemia" in found["uncovered_conditions"]["action"]
    assert "Asthma" not in str(found)
    assert not {"documentation", "diet", "equipment"} & set(rules(record))


def test_a_model_action_is_dropped_only_when_it_repeats_a_rule():
    record = summary(
        "Oxycodone 5 MG", conditions=["Anemia", "Victim of intimate partner abuse (finding)"]
    )
    fixed = standard_actions(record, "Go home", [visit("Primary Care", 14, "[D]")], set(), TODAY)
    repeated = [
        "Schedule a primary care follow-up visit within 14 days.",
        "Confirm the patient's allergy status.",
        "Social work to assess safety at home regarding the intimate partner abuse.",
    ]
    own = [
        "Schedule a primary care follow-up visit to recheck the anemia.",
        "Arrange a wound check.",
    ]
    plan = {"actions": [model_action(text) for text in [*repeated, *own]]}
    merged = merge_standard_actions(plan, fixed, record, "Go home")["actions"]
    assert merged[: len(fixed)] == fixed
    assert [item["action"] for item in merged[len(fixed) :]] == own
    # A model cannot present its own action as a hospital rule.
    assert all(item["rule_id"] == "" for item in merged[len(fixed) :])


def test_a_revision_keeps_the_actions_a_person_approved():
    plan = {
        "actions": [
            {"rule_id": "visit:Primary Care", "action": "Visit"},
            {"rule_id": "falls", "action": "Edited by a clinician"},
            {"rule_id": "", "action": "Model"},
        ]
    }
    kept = approved_standard_actions(plan, visits=False)
    assert [item["action"] for item in kept] == ["Edited by a clinician"]
    assert len(approved_standard_actions(plan, visits=True)) == 2


def test_the_document_lists_every_medication_and_approved_action():
    names = [f"Medication {number}" for number in range(30)]
    plan = {
        "actions": [
            {"rule_id": "", "action": f"Action {number}", "citations": ["[D]"]}
            for number in range(40)
        ],
        "medication_safety_flags": [
            {
                "check_id": "nsaid_kidney",
                "medications": ["Medication 3"],
                "concern": "NSAIDs are contraindicated at this eGFR.",
                "recommended_review": "Prescriber to stop it.",
            }
        ],
    }
    context = {
        "patient_summary": {
            "conditions": ["Anemia (disorder)", "Victim of intimate partner abuse (finding)"],
            "allergies": [],
            "active_medications": [{"name": name, "dosage": "1 daily"} for name in names],
        }
    }
    sections = document_sections(
        plan, context, "Prepare discharge documentation", human_decision=False
    )
    body = {item["heading"]: item["body"] for item in sections}
    assert all(f"{name}: 1 daily" in body["Discharge Medications"] for name in names)
    actions = next(
        text for title, text in body.items() if title.startswith("For the Care Team Only")
    )
    assert actions.count("\n") == 40
    assert actions.endswith("- Also on the record: Victim of intimate partner abuse.")
    assert "Medication 3: recommended to stop" in body["Medications You Must STOP Taking"]
    assert "None recorded, to be confirmed" in body["Allergies"]
    # Sensitive findings stay out of the diagnoses a patient could read.
    assert "Anemia" in body["Diagnoses"] and "abuse" not in body["Diagnoses"]


def test_the_document_lists_every_condition_when_the_request_names_none():
    diagnoses = [
        "Anemia (disorder)",
        "Prediabetes (finding)",
        "Body mass index 30+ - obesity (finding)",
        "History of myocardial infarction (situation)",
        "Joint pain",
    ]
    others = [
        "Victim of sexual abuse (finding)",
        "Physical abuse (disorder)",
        "History of domestic violence (situation)",
        "Medication review due (situation)",
        "Refugee (person)",
        "A finding nobody has seen before (finding)",
    ]
    context = {"patient_summary": {"conditions": [*diagnoses, *others, "Anemia (disorder)"]}}
    plan = {"actions": [], "medication_safety_flags": []}
    sections = document_sections(plan, context, "Go home", human_decision=False)
    body = {item["heading"]: item["body"] for item in sections}
    listed = body["Diagnoses"].split("\n")[:-1]
    assert listed == [f"- {name.rsplit(' (', 1)[0]}" for name in diagnoses]
    care_team = body["For the Care Team Only: Remove Before Giving Papers to the Patient"]
    assert all(name.rsplit(" (", 1)[0] in care_team for name in others)
    # The writer's own list is replaced, but not advice about a diagnosis.
    own = [
        {"heading": "Active Conditions", "body": "COPD."},
        {"heading": "Living With Your Diagnosis", "body": "Kept."},
    ]
    merged = merge_document_sections(own, sections, "Go home")
    assert merged[0] == {"heading": "Diagnoses", "body": body["Diagnoses"]}
    assert merged[1]["body"] == "Kept."


def test_a_discharge_summary_has_every_required_section_in_order():
    own = [
        {"heading": "Extra", "body": "Kept."},
        {"heading": "Diagnoses", "body": "Anemia."},
        {"heading": "Allergies and reactions", "body": "None at all."},
    ]
    fixed = [{"heading": "Allergies", "body": "To be confirmed.", "replaces": "^allerg"}]
    merged = merge_document_sections(own, fixed, "Prepare discharge documentation")
    titles = [title for title, _ in SUMMARY_SECTIONS]
    assert [item["heading"] for item in merged] == [*titles, "Extra"]
    body = {item["heading"]: item["body"] for item in merged}
    assert body["Allergies"] == "To be confirmed."
    assert body["Diagnoses"] == "Anemia."
    assert body["Pending Results"] == TO_COMPLETE
    # Other requests keep the writer's order.
    assert [item["heading"] for item in merge_document_sections(own, fixed, "Go home")] == [
        *("Extra", "Diagnoses", "Allergies"),
    ]


def test_a_reworded_warning_sign_rule_is_not_added_twice():
    record = summary(born="2021-06-01")
    fixed = standard_actions(record, "Cover the warning signs", [], set(), TODAY)
    plan = {"actions": [model_action("Teach the caregiver to call 911 for rapid breathing.")]}
    assert merge_standard_actions(plan, fixed, record, "Go home")["actions"] == fixed


def test_primary_care_states_the_whole_policy_window():
    found = rules(summary(), followups=[visit("Primary Care", 14, "[D]")])
    assert "within 7 to 14 days" in found["visit:Primary Care"]["action"]


def test_the_writer_cannot_merge_two_visits_into_one():
    body = "- Recommend a Pulmonology follow-up visit within 14 days of discharge."
    fixed = [{"heading": "Follow-Up", "body": body, "replaces": "^follow.?up$"}]
    own = [
        {
            "heading": "Clinical Review",
            "body": "Recommend a Pulmonology or Primary Care appointment within 14 calendar days "
            "[HVHS-COPD-2025.1 §5.1]. The pulmonology action plan is given at discharge.",
        }
    ]
    merged = merge_document_sections(own, fixed, "Go home")
    assert merged[0]["body"] == "The pulmonology action plan is given at discharge."
    assert merged[1]["body"] == body
