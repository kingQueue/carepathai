from datetime import date

import pytest
from django.conf import settings
from langgraph.checkpoint.memory import InMemorySaver

from carepath.documents.service import load_document_payload
from carepath.models import DischargeDocument, Medication, Patient, WorkflowRun
from carepath.tools.handlers import SYNTHETIC_FOLLOWUP_RULES
from carepath.workflows.graph import build_workflow, initial_workflow_state
from carepath.workflows.medication_safety import (
    ADULT_DISCHARGE,
    PEDIATRIC,
    READMISSION_SCORE,
    PolicyTopic,
    check_medications,
    current_record,
    describe_age,
    discharge_facts,
    excluded_policies,
    merge_medication_flags,
    out_of_scope,
    policy_topics,
    record_discrepancies,
)
from carepath.workflows.schemas import OperationsPlan
from packages.retrieval.service import find_section
from tests.test_workflow import FakeMCPClient, FakeRoleClient, interrupt_payload, resume

TODAY = date(2026, 12, 24)


def summary(*medications, conditions=(), egfr=None, born="1960-01-01", completed=()):
    return {
        "birth_date": born,
        "conditions": list(conditions),
        "medications": [
            *({"name": name, "status": "active"} for name in medications),
            *({"name": name, "status": "completed"} for name in completed),
        ],
        "recent_observations": [
            {
                "display_name": "Glomerular filtration rate [Volume Rate/Area]",
                "value": str(egfr),
                "unit": "mL/min",
            }
        ]
        if egfr is not None
        else [],
    }


def check_ids(value):
    return [item["check_id"] for item in check_medications(value)["findings"]]


@pytest.mark.parametrize(
    ("patient", "expected"),
    [
        (
            summary(
                "72 HR Fentanyl 0.025 MG/HR Transdermal System",
                "Acetaminophen 325 MG / Oxycodone Hydrochloride 10 MG Oral Tablet [Percocet]",
                conditions=["Pulmonary emphysema (disorder)"],
            ),
            ["duplicate_opioids", "opioid_naloxone"],
        ),
        (
            summary("Clopidogrel 75 MG Oral Tablet", "Naproxen sodium 220 MG Oral Tablet"),
            ["nsaid_bleeding"],
        ),
        (summary("Ibuprofen 400 MG Oral Tablet [Ibu]", egfr=44.54), ["nsaid_kidney"]),
        (summary("Metformin 500 MG", egfr=28), ["metformin_kidney"]),
        (summary("Metformin 500 MG", egfr=45), []),
        (summary("Lisinopril 10 MG", "Lisinopril 20 MG"), ["duplicate_ace_inhibitors"]),
        (summary("Apixaban 5 MG", "Warfarin 2 MG"), ["duplicate_anticoagulants"]),
        (
            summary(
                "Acetaminophen 300 MG / Codeine Phosphate 15 MG Oral Tablet",
                conditions=["Unhealthy alcohol drinking behavior (finding)"],
            ),
            ["opioid_alcohol"],
        ),
        (summary("Codeine 15 MG", "clonazePAM 0.25 MG"), ["opioid_naloxone"]),
        # One opioid, one NSAID or one blood thinner alone is not a finding.
        (summary("Codeine 15 MG"), []),
        (summary("Ibuprofen 400 MG", egfr=99), []),
        (summary("Clopidogrel 75 MG"), []),
        # A completed prescription is not being taken.
        (summary("Clopidogrel 75 MG", completed=["Ibuprofen 400 MG", "Fentanyl"]), []),
        (summary(), []),
    ],
)
def test_checks_cover_known_high_risk_combinations(patient, expected):
    assert check_ids(patient) == expected


def test_kidney_finding_says_whether_policy_forbids_the_nsaid():
    def concern(**options):
        return check_medications(summary("Ibuprofen 400 MG", **options))["findings"][0]["concern"]

    early = ["Chronic kidney disease stage 1 (disorder)"]
    assert "contraindicated" in concern(egfr=44.54, conditions=early)
    assert "contraindicated" not in concern(egfr=95, conditions=early)
    assert "no recent eGFR" in concern(conditions=early)
    assert "contraindicated" in concern(conditions=["Chronic kidney disease stage 4 (disorder)"])


def test_every_finding_reaches_the_plan_with_retrieved_sources_only():
    check = check_medications(summary("Fentanyl", "Oxycodone", "Clopidogrel", "Naproxen"))
    plan = {
        "operations_summary": "Prepare bounded follow-up tasks.",
        "actions": [],
        "medication_safety_flags": [
            {
                "check_id": "nsaid_bleeding",
                "medications": ["Naproxen"],
                "concern": "Probably fine.",
                "recommended_review": "None needed.",
                "citations": [],
            },
            {
                "check_id": "",
                "medications": ["Clopidogrel"],
                "concern": "Stomach protection is not documented.",
                "recommended_review": "Prescriber to review.",
                "citations": [],
            },
        ],
        "tool_failures": [],
        "requires_human_review": True,
    }
    evidence = [{"document_id": "POL-PAIN-014", "citation_key": "[PAIN]"}]
    merged = merge_medication_flags(plan, check, evidence)
    OperationsPlan.model_validate(merged)
    flags = merged["medication_safety_flags"]
    assert [item["check_id"] for item in flags] == ["duplicate_opioids", "nsaid_bleeding", ""]
    assert flags[0]["citations"] == ["[PAIN]"]
    assert "serious bleeding" in flags[1]["concern"]
    assert merge_medication_flags(plan, None, [])["medication_safety_flags"][1]["check_id"] == ""


def test_age_decides_between_the_adult_and_pediatric_policies():
    child, adult = summary(born="2025-03-28"), summary(born="1960-01-01")
    assert excluded_policies(child, TODAY) == {ADULT_DISCHARGE, READMISSION_SCORE}
    assert excluded_policies(adult, TODAY) == {PEDIATRIC}
    assert excluded_policies({}, TODAY) == frozenset()
    assert [item.document_id for item in policy_topics(child, "Go home", TODAY)] == [PEDIATRIC]
    assert policy_topics(adult, "Go home", TODAY) == [
        PolicyTopic(ADULT_DISCHARGE, "6.1 Standard Adult Discharge")
    ]
    # The day before and the day of the 18th birthday.
    assert PEDIATRIC not in excluded_policies(summary(born="2008-12-25"), TODAY)
    assert excluded_policies(summary(born="2008-12-24"), TODAY) == {PEDIATRIC}


@pytest.mark.parametrize(
    ("born", "age", "group"),
    [
        ("2026-12-10", "14 days", "neonate"),
        ("2026-11-26", "0 months", "infant"),
        ("2026-02-25", "9 months", "infant"),
        ("2025-03-28", "20 months", "child"),
        ("2021-06-01", "5 years", "child"),
        ("1960-01-01", "66 years", "adult"),
    ],
)
def test_age_is_worked_out_in_code(born, age, group):
    described = describe_age(summary(born=born), TODAY)
    assert described["age"] == age
    assert described["age_group"].startswith(group)


def test_prediabetes_does_not_select_the_diabetes_policy():
    topics = policy_topics(summary(conditions=["Prediabetes (finding)"]), "Go home", TODAY)
    assert "CLIN-DIAB-004" not in {item.document_id for item in topics}


def test_every_topic_finds_its_policy_section():
    adult = summary(
        *("Fentanyl", "Oxycodone", "Warfarin", "Ibuprofen", "Metformin", "Lisinopril"),
        *("Simvastatin", "Insulin human 70 UNT/ML"),
        conditions=[
            *("Heart failure", "Stroke", "COPD", "Diabetes mellitus type 2", "Hypertension"),
            "Dependent drug abuse",
        ],
        egfr=25,
    )
    request = (
        "Prepare discharge documentation. Include fall risk, equipment, transportation, language, "
        "diet, warning signs, readmission outreach and medication review."
    )
    topics = policy_topics(adult, request, TODAY)
    topics += policy_topics(summary(born="2020-01-01"), request, TODAY)
    assert len({(item.document_id, item.section) for item in topics}) == 31
    for topic in topics:
        assert find_section(topic.document_id, topic.section), topic


def test_the_request_decides_which_policy_sections_are_added():
    adult = summary(conditions=["Ischemic heart disease (disorder)"])

    def sections(request):
        return {item.section for item in policy_topics(adult, request, TODAY)}

    assert "2.1 Heart-Healthy" in sections("Cover diet and activity.")
    assert "2.2 Consistent-Carbohydrate" not in sections("Cover diet and activity.")
    assert "2. Required Discharge Summary" in sections("Prepare discharge documentation.")
    assert "2. Inpatient LACE+" in sections("Assess readmission risk.")


def test_models_see_past_medications_as_names_only():
    record = current_record(
        summary("Lisinopril 10 MG", completed=["Ibuprofen 400 MG", "Ibuprofen 400 MG"])
    )
    assert [item["name"] for item in record["active_medications"]] == ["Lisinopril 10 MG"]
    assert record["past_medications_not_being_taken"] == ["Ibuprofen 400 MG (completed)"]
    assert "medications" not in record
    # An earlier course of a current medication is a refill, not a conflict.
    record = current_record(summary("Lisinopril 10 MG", completed=["Lisinopril 10 MG"]))
    assert record["past_medications_not_being_taken"] == []
    assert current_record(None) is None


def test_facts_that_models_got_wrong_are_worked_out_in_code():
    adult = summary(
        *("Nitroglycerin 0.4 MG", "Metoprolol 100 MG", "Oxycodone 5 MG"),
        conditions=["Ischemic heart disease", "Victim of intimate partner abuse", "Homeless"],
    )
    facts = discharge_facts(adult, "Go home", TODAY)
    assert facts["fall_risk_medications"] == [
        "Oxycodone 5 MG (opioid)",
        "Nitroglycerin 0.4 MG (vasodilator)",
    ]
    assert len(facts["patient_circumstances"]) == 2
    assert "partner abuse" in facts["patient_circumstances"][0]
    rules = " ".join(facts["rule_applicability"])
    assert "3 active medications, fewer than the 8" in rules
    assert "not acute coronary syndrome" in rules
    assert "No loop diuretic" in rules
    assert "LACE+" not in rules and "diabetes" not in rules

    def rules_for(record, request="Go home"):
        return " ".join(discharge_facts(record, request, TODAY)["rule_applicability"])

    adult["conditions"].append("History of myocardial infarction")
    assert "acute coronary" not in rules_for(adult)
    eight = summary(*(f"Medication {number}" for number in range(8)))
    assert "pharmacy call" not in rules_for(eight)
    assert "loop diuretic" not in rules_for(summary("Furosemide 20 MG"))
    nebulized = summary("albuterol 5 MG/ML Inhalation Solution")
    assert "spacer rule does not apply" in rules_for(nebulized)
    for other in ("albuterol 0.09 MG/ACTUAT Metered Dose Inhaler", "Ventolin inhaler", "Aspirin"):
        assert "spacer" not in rules_for(summary(other))
    kidney = summary(
        conditions=["Diabetes mellitus type 2", "Chronic kidney disease stage 1"], egfr=44
    )
    assert "within 14 days" in rules_for(kidney)
    assert "new insulin" not in rules_for(kidney)
    assert "recent acute hyperglycemia" in rules_for(kidney)
    treated = summary(
        *("Insulin human 70 UNT/ML", "Lisinopril 10 MG"),
        conditions=["Diabetes mellitus type 2"],
        egfr=44,
    )
    assert "confirms new insulin or recent" in rules_for(treated)
    assert "stage is not settled" in rules_for(kidney)
    child = summary(born="2021-06-01")
    assert "LACE+" in rules_for(child)
    assert "pharmacy call" not in rules_for(child)
    assert "sunken soft spot" in rules_for(child)
    # The plan's own warning signs are already limited to the age, so none is named again.
    assert "already the ones for age 5" in rules_for(child, "Cover the warning signs")
    assert "soft spot" not in rules_for(child, "Cover the warning signs")
    assert "sunken soft spot" not in rules_for(summary(born="2026-03-01"))


def test_a_withdrawn_medication_is_flagged():
    findings = check_medications(summary("Terfenadine 60 MG Oral Tablet"))["findings"]
    assert [item["check_id"] for item in findings] == ["withdrawn_medication"]


def test_policies_about_other_conditions_and_drugs_are_left_out():
    def match(document_id, section):
        return {"document_id": document_id, "section_title": section}

    naloxone = match("POL-PAIN-014", "4. Mandatory Naloxone (Narcan) Co-Prescribing Criteria")
    no_opioid = summary("Ibuprofen", conditions=["Dependent drug abuse"])
    assert out_of_scope(naloxone, no_opioid, "Go home")
    assert not out_of_scope(naloxone, summary("Oxycodone 5 MG"), "Go home")
    assert not out_of_scope(naloxone, no_opioid, "Start an opioid at discharge")
    assert not out_of_scope(match("POL-PAIN-014", "2. Multimodal"), no_opioid, "Go home")
    diabetes = match("CLIN-DIAB-004", "4. Required Outpatient Follow-Up Schedule")
    assert out_of_scope(diabetes, summary(conditions=["Prediabetes (finding)"]), "Go home")
    assert not out_of_scope(diabetes, summary(), "Plan for type 2 diabetes")
    assert not out_of_scope(diabetes, {}, "Go home")


def test_a_flag_that_only_says_review_everything_is_dropped():
    names = ("Lisinopril", "Simvastatin", "Metformin")
    check = check_medications(summary(*names))

    def flag(*medications):
        return {"check_id": "", "medications": list(medications), "concern": "Needs review."}

    plan = {"medication_safety_flags": [flag(*names), flag("Metformin")]}
    merged = merge_medication_flags(plan, check, [])
    assert merged["medication_safety_flags"] == [flag("Metformin")]


@pytest.mark.django_db(transaction=True)
def test_workflow_adds_findings_and_policies_the_model_missed():
    patient = Patient.objects.create(
        id="opioid-patient",
        given_name="Zebulon",
        family_name="Patient",
        birth_date=date(1963, 7, 23),
        conditions=["Pulmonary emphysema (disorder)"],
        allergies=[],
        is_synthetic=True,
    )
    for name in ("Fentanyl 0.025 MG/HR Patch", "Oxycodone Hydrochloride 10 MG Oral Tablet"):
        Medication.objects.create(patient=patient, name=name, dosage="", status="active")
    client = FakeRoleClient()
    graph = build_workflow(InMemorySaver(), client, FakeMCPClient())
    config = {"configurable": {"thread_id": "opioid"}}
    result = graph.invoke(
        initial_workflow_state(
            workflow_id="opioid-workflow",
            actor_id="test-clinician",
            patient_id=patient.id,
            request="Create a grounded discharge plan for the patient going home.",
        ),
        config=config,
    )
    result = resume(graph, config, result, edited_value=patient.id)
    for _ in range(3):
        result = resume(graph, config, result)

    assert interrupt_payload(result)["checkpoint"] == "operations_plan"
    state = graph.get_state(config).values
    # The fake model returned no flags at all.
    flags = state["operations_plan"]["medication_safety_flags"]
    assert [item["check_id"] for item in flags] == ["duplicate_opioids", "opioid_naloxone"]
    assert all(item["citations"] for item in flags)
    assert {"POL-PAIN-014", "CLIN-COPD-010"} <= set(state["retrieved_sources"])
    assert len(state["retrieved_evidence"]) <= (
        settings.COST_MAX_RETRIEVED_CHUNKS + settings.COST_MAX_PATIENT_POLICY_CHUNKS
    )
    prompts = {call["role"]: call["user_prompt"] for call in client.calls}
    assert "duplicate_opioids" in prompts["care_operations"]
    assert '"age_group": "adult' in prompts["care_operations"]
    assert "Zebulon" not in prompts["evidence_researcher"]
    assert "Fentanyl" not in prompts["evidence_researcher"]


@pytest.mark.django_db(transaction=True)
def test_final_document_always_shows_the_medication_findings():
    patient = Patient.objects.create(
        id="bleeding-patient",
        given_name="Zebulon",
        family_name="Patient",
        birth_date=date(1963, 7, 23),
        conditions=["Ischemic heart disease (disorder)"],
        allergies=[],
        is_synthetic=True,
    )
    for name in ("Clopidogrel 75 MG Oral Tablet", "Ibuprofen 200 MG Oral Tablet"):
        Medication.objects.create(patient=patient, name=name, dosage="", status="active")
    request = "Create a grounded discharge plan for the patient going home."
    run = WorkflowRun.objects.create(
        thread_id="bleeding",
        actor_id="test-clinician",
        patient_id=patient.id,
        request_text=request,
    )
    graph = build_workflow(InMemorySaver(), FakeRoleClient(), FakeMCPClient())
    config = {"configurable": {"thread_id": run.thread_id}}
    result = graph.invoke(
        initial_workflow_state(
            workflow_id=str(run.id),
            actor_id=run.actor_id,
            patient_id=patient.id,
            request=request,
        ),
        config=config,
    )
    while interrupt_payload(result)["checkpoint"] != "discharge_questions":
        result = resume(graph, config, result)
    resume(graph, config, result)  # The default submission omits every question.
    payload = load_document_payload(DischargeDocument.objects.get(workflow=run))
    notes = payload["document"]["decision_support_notes"]
    assert len(notes) == 1
    assert notes[0].startswith("Medication safety: Ibuprofen 200 MG Oral Tablet, Clopidogrel")


@pytest.mark.parametrize(
    ("egfr", "conditions", "expected"),
    [
        (44.54, ["Chronic kidney disease stage 1", "Chronic kidney disease stage 2"], "stage 3"),
        (22, ["Chronic kidney disease stage 3 (disorder)"], "stage 4"),
        (50, ["Essential hypertension"], "no chronic kidney disease"),
        (44.54, ["Chronic kidney disease stage 3 (disorder)"], None),
        (75, ["Chronic kidney disease stage 1"], None),
        (None, ["Chronic kidney disease stage 1"], None),
    ],
)
def test_kidney_stage_that_disagrees_with_the_lab_is_reported(egfr, conditions, expected):
    found = record_discrepancies(summary(egfr=egfr, conditions=conditions), TODAY)
    assert (expected in found[0]) if expected else (found == [])
    child = summary(egfr=egfr, conditions=conditions, born="2020-01-01")
    assert record_discrepancies(child, TODAY) == []


def test_followup_rules_cite_the_current_policies():
    policies = "".join(
        path.read_text(encoding="utf-8")
        for path in (settings.BASE_DIR / "data" / "policies").glob("*.md")
    )
    assert all(rule[3] in policies for rule in SYNTHETIC_FOLLOWUP_RULES)
