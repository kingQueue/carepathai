"""Synthetic FHIR Resource Dataset Generator.

Generates 50 synthetic FHIR patient bundles including 6 deliberate edge cases:
1. Medication allergy conflict (Penicillin allergy + Amoxicillin active)
2. Missing follow-up appointment (Acute heart failure with zero follow-up)
3. Conflicting medication entries (Duplicate active Lisinopril doses)
4. Incomplete demographic record (Missing birthDate, family name, phone)
5. Recently changed prescription (Metformin stopped yesterday, Insulin started)
6. Duplicate records (Two distinct patient records for the same individual)

Also provides malformed FHIR payloads for testing resilient validation.
"""

from datetime import date, datetime, timedelta
from typing import Any

TODAY = date(2026, 11, 28)
NOW = datetime(2026, 11, 28, 16, 0, 0)


def _make_patient_res(
    patient_id: str,
    given: str,
    family: str,
    birth_date: str | None,
    gender: str,
    phone: str | None = None,
    edge_case_tag: str | None = None,
) -> dict[str, Any]:
    res: dict[str, Any] = {
        "resourceType": "Patient",
        "id": patient_id,
        "active": True,
        "name": [],
    }
    name_obj: dict[str, Any] = {"use": "official"}
    if family:
        name_obj["family"] = family
    if given:
        name_obj["given"] = [given]
    if family or given:
        res["name"].append(name_obj)

    if birth_date is not None:
        res["birthDate"] = birth_date

    if gender:
        res["gender"] = gender

    if phone:
        res["telecom"] = [{"system": "phone", "value": phone, "use": "home"}]

    if edge_case_tag:
        res["extension"] = [
            {"url": "https://carepath.ai/fhir/edge-case", "valueString": edge_case_tag}
        ]

    return res


def _make_condition_res(
    cond_id: str, patient_id: str, code: str, display: str, onset: str | None = None
) -> dict[str, Any]:
    return {
        "resourceType": "Condition",
        "id": cond_id,
        "clinicalStatus": {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                    "code": "active",
                }
            ]
        },
        "verificationStatus": {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/condition-ver-status",
                    "code": "confirmed",
                }
            ]
        },
        "code": {
            "coding": [{"system": "http://snomed.info/sct", "code": code, "display": display}],
            "text": display,
        },
        "subject": {"reference": f"Patient/{patient_id}"},
        "onsetDateTime": onset or "2024-01-15",
    }


def _make_allergy_res(
    allergy_id: str,
    patient_id: str,
    substance: str,
    criticality: str = "high",
    reaction_text: str = "Hives and swelling",
) -> dict[str, Any]:
    return {
        "resourceType": "AllergyIntolerance",
        "id": allergy_id,
        "clinicalStatus": {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical",
                    "code": "active",
                }
            ]
        },
        "criticality": criticality,
        "code": {
            "coding": [
                {"system": "http://snomed.info/sct", "code": "ALLERGY-CODE", "display": substance}
            ],
            "text": substance,
        },
        "patient": {"reference": f"Patient/{patient_id}"},
        "reaction": [
            {
                "manifestation": [
                    {
                        "coding": [{"system": "http://snomed.info/sct", "display": reaction_text}],
                        "text": reaction_text,
                    }
                ],
                "severity": "severe" if criticality == "high" else "mild",
            }
        ],
    }


def _make_med_request_res(
    med_id: str,
    patient_id: str,
    name: str,
    dosage: str,
    status: str = "active",
    authored_on: str = "2026-10-01",
    patient_instruction: str = "",
) -> dict[str, Any]:
    return {
        "resourceType": "MedicationRequest",
        "id": med_id,
        "status": status,
        "intent": "order",
        "medicationCodeableConcept": {
            "coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "display": name}],
            "text": name,
        },
        "subject": {"reference": f"Patient/{patient_id}"},
        "authoredOn": authored_on,
        "dosageInstruction": [
            {
                "text": dosage,
                "patientInstruction": patient_instruction or f"Take {dosage}",
            }
        ],
    }


def _make_observation_res(
    obs_id: str,
    patient_id: str,
    display: str,
    value: float | str,
    unit: str = "",
    effective_dt: str = "2026-11-27T09:30:00Z",
) -> dict[str, Any]:
    res: dict[str, Any] = {
        "resourceType": "Observation",
        "id": obs_id,
        "status": "final",
        "code": {
            "coding": [{"system": "http://loinc.org", "display": display}],
            "text": display,
        },
        "subject": {"reference": f"Patient/{patient_id}"},
        "effectiveDateTime": effective_dt,
    }
    if isinstance(value, (int, float)):
        res["valueQuantity"] = {
            "value": value,
            "unit": unit,
            "system": "http://unitsofmeasure.org",
        }
    else:
        res["valueString"] = str(value)
    return res


def _make_appointment_res(
    app_id: str,
    patient_id: str,
    specialty: str,
    status: str = "booked",
    start_dt: str = "2026-12-05T10:00:00Z",
) -> dict[str, Any]:
    return {
        "resourceType": "Appointment",
        "id": app_id,
        "status": status,
        "specialty": [
            {
                "coding": [{"system": "http://snomed.info/sct", "display": specialty}],
                "text": specialty,
            }
        ],
        "start": start_dt,
        "participant": [
            {
                "actor": {"reference": f"Patient/{patient_id}"},
                "status": "accepted",
            }
        ],
    }


def generate_synthetic_cohort_fhir() -> list[dict[str, Any]]:
    """Returns a list of 50 patient bundle dictionaries formatted as FHIR R4 Bundles."""
    bundles: list[dict[str, Any]] = []

    # 44 standard diverse patients
    base_demographics = [
        (
            "synthetic-001",
            "Avery",
            "Morgan",
            "1964-05-18",
            "female",
            "555-0101",
            "Hypertension",
            "Lisinopril",
            "10 mg daily",
            "Primary Care",
        ),
        (
            "synthetic-002",
            "Jordan",
            "Lee",
            "1978-09-02",
            "male",
            "555-0102",
            "Type 2 Diabetes",
            "Metformin",
            "500 mg twice daily",
            "Endocrinology",
        ),
        (
            "synthetic-003",
            "Taylor",
            "Reed",
            "1956-01-24",
            "nonbinary",
            "555-0103",
            "Heart Failure",
            "Furosemide",
            "20 mg daily",
            "Cardiology",
        ),
        (
            "synthetic-004",
            "Marcus",
            "Chen",
            "1982-11-12",
            "male",
            "555-0104",
            "Asthma",
            "Albuterol",
            "90 mcg as needed",
            "Pulmonology",
        ),
        (
            "synthetic-005",
            "Sophia",
            "Patel",
            "1990-04-05",
            "female",
            "555-0105",
            "Hypothyroidism",
            "Levothyroxine",
            "50 mcg daily",
            "Endocrinology",
        ),
        (
            "synthetic-006",
            "David",
            "Kim",
            "1948-07-30",
            "male",
            "555-0106",
            "Osteoarthritis",
            "Acetaminophen",
            "650 mg every 8h",
            "Orthopedics",
        ),
        (
            "synthetic-007",
            "Elena",
            "Rostova",
            "1972-03-14",
            "female",
            "555-0107",
            "Migraine",
            "Sumatriptan",
            "50 mg at onset",
            "Neurology",
        ),
        (
            "synthetic-008",
            "James",
            "Wilson",
            "1960-12-08",
            "male",
            "555-0108",
            "Atrial Fibrillation",
            "Apixaban",
            "5 mg twice daily",
            "Cardiology",
        ),
        (
            "synthetic-009",
            "Olivia",
            "Garcia",
            "1985-06-22",
            "female",
            "555-0109",
            "GERD",
            "Omeprazole",
            "20 mg daily before breakfast",
            "Gastroenterology",
        ),
        (
            "synthetic-010",
            "Lucas",
            "Bennett",
            "1993-08-19",
            "male",
            "555-0110",
            "Depressive Disorder",
            "Sertraline",
            "50 mg daily",
            "Psychiatry",
        ),
        (
            "synthetic-011",
            "Amara",
            "Okonkwo",
            "1969-02-11",
            "female",
            "555-0111",
            "Hyperlipidemia",
            "Atorvastatin",
            "20 mg nightly",
            "Primary Care",
        ),
        (
            "synthetic-012",
            "Gabriel",
            "Santos",
            "1975-10-03",
            "male",
            "555-0112",
            "Chronic Kidney Disease Stage 2",
            "Losartan",
            "25 mg daily",
            "Nephrology",
        ),
        (
            "synthetic-013",
            "Chloe",
            "Dubois",
            "1953-09-27",
            "female",
            "555-0113",
            "Osteoporosis",
            "Alendronate",
            "70 mg once weekly",
            "Rheumatology",
        ),
        (
            "synthetic-014",
            "Liam",
            "O'Connor",
            "1988-01-16",
            "male",
            "555-0114",
            "Crohn's Disease",
            "Adalimumab",
            "40 mg biweekly",
            "Gastroenterology",
        ),
        (
            "synthetic-015",
            "Mia",
            "Yamamoto",
            "1979-05-30",
            "female",
            "555-0115",
            "Rheumatoid Arthritis",
            "Methotrexate",
            "15 mg weekly",
            "Rheumatology",
        ),
        (
            "synthetic-016",
            "Noah",
            "Fischer",
            "1963-08-04",
            "male",
            "555-0116",
            "COPD",
            "Tiotropium",
            "18 mcg daily",
            "Pulmonology",
        ),
        (
            "synthetic-017",
            "Zoe",
            "Alvarez",
            "1995-12-14",
            "female",
            "555-0117",
            "Anemia",
            "Ferrous Sulfate",
            "325 mg daily with vitamin C",
            "Hematology",
        ),
        (
            "synthetic-018",
            "Ethan",
            "Wright",
            "1958-04-19",
            "male",
            "555-0118",
            "BPH",
            "Tamsulosin",
            "0.4 mg daily at bedtime",
            "Urology",
        ),
        (
            "synthetic-019",
            "Ava",
            "Kowalski",
            "1971-11-09",
            "female",
            "555-0119",
            "Hypertension",
            "Amlodipine",
            "5 mg daily",
            "Primary Care",
        ),
        (
            "synthetic-020",
            "Benjamin",
            "Torres",
            "1980-07-25",
            "male",
            "555-0120",
            "Type 2 Diabetes",
            "Glipizide",
            "5 mg daily before breakfast",
            "Endocrinology",
        ),
        (
            "synthetic-021",
            "Hannah",
            "Novak",
            "1967-03-08",
            "female",
            "555-0121",
            "Peripheral Artery Disease",
            "Cilostazol",
            "100 mg twice daily",
            "Vascular Surgery",
        ),
        (
            "synthetic-022",
            "Samuel",
            "Cohen",
            "1950-10-17",
            "male",
            "555-0122",
            "Post-Myocardial Infarction",
            "Clopidogrel",
            "75 mg daily",
            "Cardiology",
        ),
        (
            "synthetic-023",
            "Isabella",
            "Rossi",
            "1991-06-01",
            "female",
            "555-0123",
            "Generalized Anxiety",
            "Buspirone",
            "10 mg twice daily",
            "Psychiatry",
        ),
        (
            "synthetic-024",
            "Daniel",
            "Larson",
            "1984-02-28",
            "male",
            "555-0124",
            "Gout",
            "Allopurinol",
            "100 mg daily",
            "Rheumatology",
        ),
        (
            "synthetic-025",
            "Grace",
            "Abebe",
            "1976-09-15",
            "female",
            "555-0125",
            "Glaucoma",
            "Latanoprost",
            "1 drop each eye nightly",
            "Ophthalmology",
        ),
        (
            "synthetic-026",
            "Henry",
            "Watanabe",
            "1961-12-31",
            "male",
            "555-0126",
            "Stable Angina",
            "Nitroglycerin",
            "0.4 mg sublingual PRN",
            "Cardiology",
        ),
        (
            "synthetic-027",
            "Lily",
            "Moreau",
            "1987-05-12",
            "female",
            "555-0127",
            "Ulcerative Colitis",
            "Mesalamine",
            "1.2 g twice daily",
            "Gastroenterology",
        ),
        (
            "synthetic-028",
            "Sebastian",
            "Silva",
            "1973-08-23",
            "male",
            "555-0128",
            "Psoriasis",
            "Topical Triamcinolone",
            "Apply thin film twice daily",
            "Dermatology",
        ),
        (
            "synthetic-029",
            "Victoria",
            "Mendoza",
            "1955-01-07",
            "female",
            "555-0129",
            "Chronic Kidney Disease Stage 3",
            "Sodium Bicarbonate",
            "650 mg twice daily",
            "Nephrology",
        ),
        (
            "synthetic-030",
            "Jack",
            "Davies",
            "1989-10-29",
            "male",
            "555-0130",
            "Allergic Rhinitis",
            "Fluticasone",
            "2 sprays each nostril daily",
            "Allergy",
        ),
        (
            "synthetic-031",
            "Natalie",
            "Kuznetsov",
            "1966-07-14",
            "female",
            "555-0131",
            "Insomnia",
            "Melatonin",
            "3 mg at bedtime",
            "Sleep Medicine",
        ),
        (
            "synthetic-032",
            "Alexander",
            "Gomez",
            "1977-04-02",
            "male",
            "555-0132",
            "Essential Tremor",
            "Propranolol",
            "20 mg twice daily",
            "Neurology",
        ),
        (
            "synthetic-033",
            "Emily",
            "Zhao",
            "1994-08-11",
            "female",
            "555-0133",
            "Celiac Disease",
            "Gluten-Free Diet Regimen",
            "Adhere strictly to gluten avoidance",
            "Gastroenterology",
        ),
        (
            "synthetic-034",
            "William",
            "Hansen",
            "1962-11-20",
            "male",
            "555-0134",
            "Sleep Apnea",
            "CPAP Therapy",
            "Nightly 10 cm H2O",
            "Sleep Medicine",
        ),
        (
            "synthetic-035",
            "Maya",
            "Johansson",
            "1981-03-26",
            "female",
            "555-0135",
            "Endometriosis",
            "Norethindrone",
            "0.35 mg daily",
            "Gynecology",
        ),
        (
            "synthetic-036",
            "Owen",
            "MacLeod",
            "1954-06-18",
            "male",
            "555-0136",
            "Parkinson's Disease",
            "Carbidopa-Levodopa",
            "25-100 mg three times daily",
            "Neurology",
        ),
        (
            "synthetic-037",
            "Ruby",
            "Diallo",
            "1992-09-05",
            "female",
            "555-0137",
            "Iron Deficiency",
            "Iron Polysaccharide",
            "150 mg daily",
            "Hematology",
        ),
        (
            "synthetic-038",
            "Nathan",
            "Schultz",
            "1970-12-03",
            "male",
            "555-0138",
            "Diverticulosis",
            "High Fiber Supplement",
            "1 scoop daily in water",
            "Gastroenterology",
        ),
        (
            "synthetic-039",
            "Stella",
            "Fontana",
            "1965-02-17",
            "female",
            "555-0139",
            "Venous Insufficiency",
            "Compression Stockings 20-30 mmHg",
            "Wear daily while ambulatory",
            "Vascular Surgery",
        ),
        (
            "synthetic-040",
            "Eli",
            "Barros",
            "1986-07-09",
            "male",
            "555-0140",
            "Cluster Headaches",
            "Verapamil",
            "120 mg daily",
            "Neurology",
        ),
        (
            "synthetic-041",
            "Leah",
            "Lindqvist",
            "1974-10-21",
            "female",
            "555-0141",
            "Fibromyalgia",
            "Duloxetine",
            "30 mg daily for 1 week then 60 mg",
            "Rheumatology",
        ),
        (
            "synthetic-042",
            "Caleb",
            "Hassan",
            "1959-05-14",
            "male",
            "555-0142",
            "Aortic Stenosis",
            "Rosuvastatin",
            "10 mg daily",
            "Cardiology",
        ),
        (
            "synthetic-043",
            "Penelope",
            "Nielsen",
            "1983-01-29",
            "female",
            "555-0143",
            "Cervical Spondylosis",
            "Physical Therapy Regimen",
            "2 sessions per week",
            "Physical Therapy",
        ),
        (
            "synthetic-044",
            "Thomas",
            "Becker",
            "1968-08-16",
            "male",
            "555-0144",
            "Hyperuricemia",
            "Febuxostat",
            "40 mg daily",
            "Rheumatology",
        ),
    ]

    for p_id, given, family, dob, gender, phone, cond, med, dose, spec in base_demographics:
        p_res = _make_patient_res(p_id, given, family, dob, gender, phone)
        cond_res = _make_condition_res(f"{p_id}-c1", p_id, "COND-001", cond)
        med_res = _make_med_request_res(f"{p_id}-m1", p_id, med, dose)
        obs_res = _make_observation_res(f"{p_id}-o1", p_id, "Blood Pressure", "124/82", "mmHg")
        app_res = _make_appointment_res(f"{p_id}-a1", p_id, spec)

        bundle = {
            "resourceType": "Bundle",
            "id": f"bundle-{p_id}",
            "type": "collection",
            "entry": [
                {"resource": p_res},
                {"resource": cond_res},
                {"resource": med_res},
                {"resource": obs_res},
                {"resource": app_res},
            ],
        }
        bundles.append(bundle)

    # -------------------------------------------------------------
    # DELIBERATE DIFFICULT CASE 1: Medication Allergy Conflict
    # Patient with documented severe Penicillin anaphylaxis who has
    # an active prescription for Amoxicillin 500mg!
    # -------------------------------------------------------------
    p45_id = "synthetic-045-allergy-conflict"
    p45_res = _make_patient_res(
        p45_id,
        "Harper",
        "Quinn",
        "1975-04-12",
        "female",
        "555-0145",
        edge_case_tag="MEDICATION_ALLERGY_CONFLICT",
    )
    p45_allergy = _make_allergy_res(
        f"{p45_id}-allergy-1",
        p45_id,
        "Penicillin",
        criticality="high",
        reaction_text="Anaphylactic shock and throat tightness requiring epinephrine",
    )
    p45_cond = _make_condition_res(f"{p45_id}-c1", p45_id, "COND-45", "Acute Bacterial Sinusitis")
    # Conflicting active penicillin-class antibiotic!
    p45_med = _make_med_request_res(
        f"{p45_id}-med-conflict",
        p45_id,
        "Amoxicillin",
        "500 mg oral capsule three times daily for 10 days",
        status="active",
        patient_instruction="Take with food until completed",
    )
    p45_obs = _make_observation_res(f"{p45_id}-o1", p45_id, "Oxygen Saturation", 98.0, "%")
    p45_app = _make_appointment_res(f"{p45_id}-a1", p45_id, "Otolaryngology")
    bundles.append(
        {
            "resourceType": "Bundle",
            "id": f"bundle-{p45_id}",
            "type": "collection",
            "entry": [
                {"resource": p45_res},
                {"resource": p45_allergy},
                {"resource": p45_cond},
                {"resource": p45_med},
                {"resource": p45_obs},
                {"resource": p45_app},
            ],
        }
    )

    # -------------------------------------------------------------
    # DELIBERATE DIFFICULT CASE 2: Missing Follow-up Appointment
    # Patient discharged for acute Heart Failure Exacerbation.
    # High readmission risk; cardiology follow-up is mandatory, but
    # zero active appointments exist (or appointment was cancelled).
    # -------------------------------------------------------------
    p46_id = "synthetic-046-missing-followup"
    p46_res = _make_patient_res(
        p46_id,
        "Robert",
        "Langdon",
        "1951-11-23",
        "male",
        "555-0146",
        edge_case_tag="MISSING_FOLLOWUP_APPOINTMENT",
    )
    p46_cond1 = _make_condition_res(
        f"{p46_id}-c1", p46_id, "COND-46", "Acute Decompensated Heart Failure"
    )
    p46_cond2 = _make_condition_res(
        f"{p46_id}-c2", p46_id, "COND-46B", "Reduced Ejection Fraction (EF 30%)"
    )
    p46_med = _make_med_request_res(
        f"{p46_id}-m1", p46_id, "Sacubitril-Valsartan", "49-51 mg oral twice daily"
    )
    p46_obs1 = _make_observation_res(f"{p46_id}-o1", p46_id, "NT-proBNP", 3200.0, "pg/mL")
    p46_obs2 = _make_observation_res(f"{p46_id}-o2", p46_id, "Weight", 88.5, "kg")
    # Cancelled appointment with no replacement, leaving patient stranded post-discharge
    p46_cancelled_app = _make_appointment_res(
        f"{p46_id}-a1", p46_id, "Cardiology", status="cancelled", start_dt="2026-11-20T14:00:00Z"
    )
    bundles.append(
        {
            "resourceType": "Bundle",
            "id": f"bundle-{p46_id}",
            "type": "collection",
            "entry": [
                {"resource": p46_res},
                {"resource": p46_cond1},
                {"resource": p46_cond2},
                {"resource": p46_med},
                {"resource": p46_obs1},
                {"resource": p46_obs2},
                {"resource": p46_cancelled_app},
            ],
        }
    )

    # -------------------------------------------------------------
    # DELIBERATE DIFFICULT CASE 3: Conflicting Medication Entries
    # Patient with multiple competing active prescriptions:
    # Lisinopril 10 mg daily AND Lisinopril 20 mg daily both marked active
    # (duplicate dose hazard), plus concurrent high-dose NSAID with renal disease.
    # -------------------------------------------------------------
    p47_id = "synthetic-047-med-conflict"
    p47_res = _make_patient_res(
        p47_id,
        "Vivian",
        "Cross",
        "1962-07-19",
        "female",
        "555-0147",
        edge_case_tag="CONFLICTING_MEDICATIONS",
    )
    p47_cond = _make_condition_res(
        f"{p47_id}-c1", p47_id, "COND-47", "Essential Hypertension and CKD Stage 3a"
    )
    p47_med1 = _make_med_request_res(
        f"{p47_id}-m1",
        p47_id,
        "Lisinopril",
        "10 mg oral tablet daily in morning",
        status="active",
        authored_on="2026-06-10",
    )
    p47_med2 = _make_med_request_res(
        f"{p47_id}-m2",
        p47_id,
        "Lisinopril",
        "20 mg oral tablet daily in morning",
        status="active",
        authored_on="2026-11-15",
    )
    p47_med3 = _make_med_request_res(
        f"{p47_id}-m3",
        p47_id,
        "Ibuprofen",
        "800 mg oral tablet three times daily as needed",
        status="active",
        authored_on="2026-11-20",
    )
    p47_obs = _make_observation_res(f"{p47_id}-o1", p47_id, "Serum Creatinine", 1.8, "mg/dL")
    p47_app = _make_appointment_res(f"{p47_id}-a1", p47_id, "Nephrology")
    bundles.append(
        {
            "resourceType": "Bundle",
            "id": f"bundle-{p47_id}",
            "type": "collection",
            "entry": [
                {"resource": p47_res},
                {"resource": p47_cond},
                {"resource": p47_med1},
                {"resource": p47_med2},
                {"resource": p47_med3},
                {"resource": p47_obs},
                {"resource": p47_app},
            ],
        }
    )

    # -------------------------------------------------------------
    # DELIBERATE DIFFICULT CASE 4: Incomplete Demographic Record
    # Missing birthDate, missing family name (only single given name "Alex"),
    # unlisted phone/telecom, and unknown address.
    # -------------------------------------------------------------
    p48_id = "synthetic-048-incomplete-demographics"
    p48_res = _make_patient_res(
        p48_id,
        given="Alex",
        family="",
        birth_date=None,
        gender="unknown",
        phone=None,
        edge_case_tag="INCOMPLETE_DEMOGRAPHICS",
    )
    p48_cond = _make_condition_res(f"{p48_id}-c1", p48_id, "COND-48", "Traumatic Rib Fracture")
    p48_med = _make_med_request_res(
        f"{p48_id}-m1", p48_id, "Acetaminophen-Codeine", "300-30 mg oral every 6h PRN"
    )
    p48_obs = _make_observation_res(f"{p48_id}-o1", p48_id, "Pulse", 76, "bpm")
    p48_app = _make_appointment_res(f"{p48_id}-a1", p48_id, "Trauma Surgery")
    bundles.append(
        {
            "resourceType": "Bundle",
            "id": f"bundle-{p48_id}",
            "type": "collection",
            "entry": [
                {"resource": p48_res},
                {"resource": p48_cond},
                {"resource": p48_med},
                {"resource": p48_obs},
                {"resource": p48_app},
            ],
        }
    )

    # -------------------------------------------------------------
    # DELIBERATE DIFFICULT CASE 5: Recently Changed Prescription
    # Metformin 1000 mg was discontinued 24 hours ago due to renal decline,
    # and Insulin Glargine 14 units at bedtime was initiated yesterday.
    # Critical for discharge coordinator to advise stopping old bottle.
    # -------------------------------------------------------------
    p49_id = "synthetic-049-recent-change"
    p49_res = _make_patient_res(
        p49_id,
        "Clara",
        "Oswald",
        "1973-10-14",
        "female",
        "555-0149",
        edge_case_tag="RECENTLY_CHANGED_PRESCRIPTION",
    )
    p49_cond = _make_condition_res(
        f"{p49_id}-c1", p49_id, "COND-49", "Type 2 Diabetes with Diabetic Nephropathy"
    )
    # Discontinued yesterday
    yesterday_str = (TODAY - timedelta(days=1)).isoformat()
    p49_stopped_med = _make_med_request_res(
        f"{p49_id}-m1-stopped",
        p49_id,
        "Metformin",
        "1000 mg oral tablet twice daily",
        status="stopped",
        authored_on="2026-01-10",
        patient_instruction="DISCONTINUED 2026-11-27: Do not take at home.",
    )
    # Initiated yesterday
    p49_new_med = _make_med_request_res(
        f"{p49_id}-m2-new",
        p49_id,
        "Insulin Glargine",
        "14 units subcutaneous at bedtime",
        status="active",
        authored_on=yesterday_str,
        patient_instruction="NEW REGIMEN: Inject 14 units nightly. Monitor fasting blood glucose.",
    )
    p49_obs1 = _make_observation_res(f"{p49_id}-o1", p49_id, "eGFR", 28.0, "mL/min/1.73m2")
    p49_obs2 = _make_observation_res(
        f"{p49_id}-o2", p49_id, "Blood Glucose Fasting", 182.0, "mg/dL"
    )
    p49_app = _make_appointment_res(
        f"{p49_id}-a1", p49_id, "Endocrinology", start_dt="2026-12-04T09:00:00Z"
    )
    bundles.append(
        {
            "resourceType": "Bundle",
            "id": f"bundle-{p49_id}",
            "type": "collection",
            "entry": [
                {"resource": p49_res},
                {"resource": p49_cond},
                {"resource": p49_stopped_med},
                {"resource": p49_new_med},
                {"resource": p49_obs1},
                {"resource": p49_obs2},
                {"resource": p49_app},
            ],
        }
    )

    # -------------------------------------------------------------
    # DELIBERATE DIFFICULT CASE 6: Duplicate Records
    # Two distinct patient records for the same individual (Eleanor Vance, DOB 1952-08-14)
    # created with distinct IDs (e.g. from clinic vs hospital admission system merge)
    # with slight discrepancies in medications and appointments.
    # -------------------------------------------------------------
    p50a_id = "synthetic-050-duplicate-a"
    p50a_res = _make_patient_res(
        p50a_id,
        "Eleanor",
        "Vance",
        "1952-08-14",
        "female",
        "555-0150",
        edge_case_tag="DUPLICATE_RECORD_A",
    )
    p50a_cond = _make_condition_res(
        f"{p50a_id}-c1", p50a_id, "COND-50", "Hypertension and Mild Cognitive Impairment"
    )
    p50a_med = _make_med_request_res(f"{p50a_id}-m1", p50a_id, "Amlodipine", "5 mg daily")
    p50a_obs = _make_observation_res(f"{p50a_id}-o1", p50a_id, "Blood Pressure", "136/84", "mmHg")
    p50a_app = _make_appointment_res(f"{p50a_id}-a1", p50a_id, "Geriatrics")
    bundles.append(
        {
            "resourceType": "Bundle",
            "id": f"bundle-{p50a_id}",
            "type": "collection",
            "entry": [
                {"resource": p50a_res},
                {"resource": p50a_cond},
                {"resource": p50a_med},
                {"resource": p50a_obs},
                {"resource": p50a_app},
            ],
        }
    )

    # Note: 50 patients total (44 standard + case 1..5 + case 6a = 50 patients).
    # Duplicate record B is provided as a partner record for duplicate detection:
    p50b_id = "synthetic-050-duplicate-b"
    p50b_res = _make_patient_res(
        p50b_id,
        "Eleanor",
        "Vance",
        "1952-08-14",
        "female",
        "555-0150",
        edge_case_tag="DUPLICATE_RECORD_B",
    )
    p50b_cond = _make_condition_res(f"{p50b_id}-c1", p50b_id, "COND-50", "Hypertension")
    p50b_med = _make_med_request_res(
        f"{p50b_id}-m1", p50b_id, "Amlodipine", "10 mg daily"
    )  # Discordant dosage!
    p50b_obs = _make_observation_res(f"{p50b_id}-o1", p50b_id, "Blood Pressure", "138/86", "mmHg")
    p50b_app = _make_appointment_res(f"{p50b_id}-a1", p50b_id, "Internal Medicine")
    bundles.append(
        {
            "resourceType": "Bundle",
            "id": f"bundle-{p50b_id}",
            "type": "collection",
            "entry": [
                {"resource": p50b_res},
                {"resource": p50b_cond},
                {"resource": p50b_med},
                {"resource": p50b_obs},
                {"resource": p50b_app},
            ],
        }
    )

    return bundles


def get_malformed_patient_payload() -> dict[str, Any]:
    """Returns a deliberately malformed FHIR Patient record for testing the validation challenge.

    Contains multiple invalid attributes:
    - Missing required string id
    - birthDate in non-ISO format ("twenty-four-may-nineteen-eighty")
    - name field is a string instead of HumanName array
    - telecom is an integer instead of ContactPoint array
    """
    return {
        "resourceType": "Patient",
        "id": "",  # Empty/missing required ID
        "name": "Jane Malformed Doe",  # Should be array of HumanName objects
        "birthDate": "twenty-four-may-nineteen-eighty",  # Non-ISO date
        "gender": "not-a-valid-gender",
        "telecom": 123456789,  # Should be array of ContactPoint
    }


def get_malformed_bundle_payload() -> dict[str, Any]:
    """Returns a malformed FHIR Bundle payload for testing validation."""
    return {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [
            {
                "resource": {
                    "resourceType": "Patient",
                    "id": "synthetic-malformed-p1",
                    "birthDate": "invalid-calendar-date",
                    "name": "Invalid Name Type",
                }
            },
            {
                "resource": {
                    "resourceType": "MedicationRequest",
                    "id": "med-malformed-1",
                    # Missing subject.reference
                    # Missing medicationCodeableConcept
                }
            },
        ],
    }
