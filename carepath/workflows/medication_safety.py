"""Deterministic medication checks and policy selection from one patient's typed summary.

The rules are fixed code, so a risk is found whether or not a model notices it. They cover common
high-risk combinations, not every interaction: no finding never means a list is safe, and a
pharmacist or clinician must verify each result."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

DISCLAIMER = (
    "Fixed checks for common high-risk combinations of active medications. They are not a full "
    "interaction review; a pharmacist or clinician must verify the medication list."
)

# Every ingredient is matched as a whole word in the product name.
OPIOIDS = (
    "codeine", "fentanyl", "hydrocodone", "hydromorphone", "meperidine", "methadone", "morphine",
    "oxycodone", "oxymorphone", "tapentadol", "tramadol",
)  # fmt: skip
NSAIDS = (
    "celecoxib", "diclofenac", "etodolac", "ibuprofen", "indomethacin", "ketorolac", "meloxicam",
    "nabumetone", "naproxen",
)  # fmt: skip
ANTIPLATELETS = ("aspirin", "clopidogrel", "dipyridamole", "prasugrel", "ticagrelor")
ANTICOAGULANTS = (
    "apixaban", "dabigatran", "edoxaban", "enoxaparin", "heparin", "rivaroxaban", "warfarin",
)  # fmt: skip
SEDATIVES = (
    "alprazolam", "carisoprodol", "chlordiazepoxide", "clonazepam", "cyclobenzaprine", "diazepam",
    "lorazepam", "methocarbamol", "midazolam", "temazepam", "tizanidine", "zolpidem",
)  # fmt: skip
ACE_INHIBITORS = (
    "benazepril", "captopril", "enalapril", "fosinopril", "lisinopril", "quinapril", "ramipril",
)  # fmt: skip

# No longer sold in the US for safety reasons, so an active entry is an error or a danger.
WITHDRAWN = ("astemizole", "cisapride", "rofecoxib", "terfenadine", "valdecoxib")
# The classes named by the fall policy's medication precautions.
FALL_RISK = {
    "opioid": OPIOIDS,
    "sedative": SEDATIVES,
    "antipsychotic": ("aripiprazole", "haloperidol", "olanzapine", "quetiapine", "risperidone"),
    "loop diuretic": ("bumetanide", "furosemide", "torsemide"),
    "vasodilator": ("hydralazine", "isosorbide", "minoxidil", "nitroglycerin"),
}
# Recorded circumstances that decide whether a discharge home is safe.
# Pattern in the record, what the plan must say, and the words that show that it does.
CIRCUMSTANCES = (
    (
        re.compile(r"partner abuse|domestic (?:abuse|violence)", re.IGNORECASE),
        "Recorded partner abuse: social work to assess safety at home with the patient alone. Keep "
        "it out of papers the patient takes home.",
        re.compile(r"partner abuse|domestic|safety at home", re.IGNORECASE),
    ),
    (
        re.compile(r"violence in the environment", re.IGNORECASE),
        "Recorded violence in the patient's environment: social work to assess safety at home.",
        re.compile(r"violence", re.IGNORECASE),
    ),
    (
        re.compile(r"homeless", re.IGNORECASE),
        "Recorded homelessness: confirm where the patient will stay, how medications will be "
        "stored and how follow-up will reach them.",
        re.compile(r"homeless|housing|will stay", re.IGNORECASE),
    ),
    (
        re.compile(r"housing unsatisfactory", re.IGNORECASE),
        "Recorded unsatisfactory housing: social work to confirm that the home is safe.",
        re.compile(r"housing|home\b.{0,40}\bsafe|safe\w*.{0,20}\bhome", re.IGNORECASE),
    ),
    (
        re.compile(r"\boverdose\b", re.IGNORECASE),
        "Recorded overdose: clinician to confirm when and with what substance, and to plan "
        "prevention.",
        re.compile(r"overdose", re.IGNORECASE),
    ),
    (
        re.compile(r"malignant neoplasm|\bcancer\b|carcinoma", re.IGNORECASE),
        "Recorded cancer: clinician to confirm its status and who provides oncology follow-up.",
        re.compile(r"cancer|neoplasm|oncolog", re.IGNORECASE),
    ),
)
# "≥ 8 active discharge medications" in the medication reconciliation policy.
PHARMACY_CALL_MEDICATIONS = 8

SUBSTANCE_USE = re.compile(
    r"drug abuse|misuses drugs|substance (?:use|abuse)|opioid (?:use|abuse|dependence)"
    r"|drug dependence",
    re.IGNORECASE,
)
ALCOHOL = re.compile(r"alcoholism|alcohol (?:use|abuse|dependence)|unhealthy alcohol", re.I)
COPD = re.compile(r"\bcopd\b|chronic obstructive|emphysema", re.IGNORECASE)
SLEEP_APNEA = re.compile(r"sleep apnea", re.IGNORECASE)
KIDNEY_DISEASE = re.compile(r"chronic kidney disease|renal failure|kidney failure", re.IGNORECASE)
LATE_KIDNEY_DISEASE = re.compile(
    r"chronic kidney disease stage [345]|end.stage renal|(?:renal|kidney) failure", re.IGNORECASE
)
DIABETES = re.compile(r"(?<!pre-)(?<!pre )\bdiabetes\b", re.IGNORECASE)
HEART_FAILURE = re.compile(r"heart failure", re.IGNORECASE)
STROKE = re.compile(r"\bstroke\b|transient ischemic", re.IGNORECASE)
TRANSPORT = re.compile(r"\btransport", re.IGNORECASE)
LANGUAGE = re.compile(r"\blanguage|interpreter|limited english", re.IGNORECASE)
FALLS = re.compile(r"\bfalls?\b", re.IGNORECASE)
EGFR = re.compile(r"glomerular filtration rate|\begfr\b", re.IGNORECASE)
CKD_STAGE = re.compile(r"chronic kidney disease stage ([1-5])", re.IGNORECASE)
HEART = re.compile(
    r"(?<!pre-)(?<!pre )\bhypertension\b|ischemic heart|heart failure|coronary|myocardial", re.I
)
# Conditions the adult discharge policy names for a 7-day visit.
HIGH_RISK = re.compile(
    r"heart failure|acute coronary|myocardial infarction|copd|emphysema"
    r"|chronic obstructive",
    re.IGNORECASE,
)
ACUTE_CORONARY = re.compile(r"acute coronary|myocardial infarction|heart failure", re.IGNORECASE)
DOCUMENTATION = re.compile(r"documentation|discharge summary", re.IGNORECASE)
DIET = re.compile(r"\bdiet|nutrition", re.IGNORECASE)
WARNING_SIGNS = re.compile(r"warning sign|red.flag", re.IGNORECASE)
READMISSION = re.compile(r"readmission|outreach", re.IGNORECASE)
EQUIPMENT = re.compile(r"equipment|home health", re.IGNORECASE)
MEDICATION_REVIEW = re.compile(r"pharmacist|medication|reconcil", re.IGNORECASE)
INHALED = re.compile(r"\binhal|nebuli[sz]", re.IGNORECASE)
# How an inhaled product is taken, from its recorded name. The first match counts. A spacer only
# fits a metered-dose inhaler.
INHALED_DEVICES = (
    ("nebulizer", re.compile(r"nebuli[sz]|inhal\w* (?:solution|suspension)", re.I)),
    ("dry powder", re.compile(r"dry powder|inhal\w* powder", re.I)),
    ("soft mist", re.compile(r"soft mist|respimat|inhal\w* spray", re.I)),
    ("metered dose", re.compile(r"metered|\bmdi\b|\bhfa\b|inhal\w* aerosol", re.I)),
)
MORSE_SCORE = re.compile(r"fall risk total", re.IGNORECASE)

PAIN = "POL-PAIN-014"
KIDNEY = "POL-NEPH-009"
RECONCILIATION = "POL-MEDREC-003"
ANTICOAGULATION = "POL-ANTICOAG-008"
DIABETES_POLICY = "CLIN-DIAB-004"
DIET_POLICY = "POL-DIET-017"
PEDIATRIC = "POL-PEDS-020"
ADULT_DISCHARGE = "POL-DISCH-001"
# LACE+ was developed and validated for adults, so its risk tiers mean nothing for a child.
READMISSION_SCORE = "POL-HIGHREADM-016"


POLICY_SCOPE = {
    ANTICOAGULATION: re.compile(rf"anticoag|blood thinner|{'|'.join(ANTICOAGULANTS)}", re.I),
    DIABETES_POLICY: re.compile(r"(?<!pre-)(?<!pre )\bdiabet|insulin|metformin|hyperglyc", re.I),
    "CLIN-COPD-010": COPD,
    "CLIN-STROKE-011": STROKE,
    "CLIN-CARD-005": re.compile(r"heart failure|infarction|acute coronary|cardi", re.I),
}


@dataclass(frozen=True)
class PolicyTopic:
    """One policy section the patient's record or the request calls for."""

    document_id: str
    section: str


def active_medications(summary: dict) -> list[str]:
    names = [
        str(item.get("name", "")).strip()
        for item in summary.get("medications") or []
        if str(item.get("status", "")).casefold() == "active"
    ]
    return list(dict.fromkeys(name for name in names if name))


def with_ingredients(names: list[str], ingredients: tuple[str, ...]) -> list[str]:
    pattern = re.compile(rf"\b(?:{'|'.join(ingredients)})\b", re.IGNORECASE)
    return [name for name in names if pattern.search(name)]


def inhaled_devices(names: list[str]) -> dict[str, list[str]]:
    """The inhaled medications by device. "unclear" when the name does not say which."""
    devices: dict[str, list[str]] = {}
    for name in names:
        kind = next((kind for kind, found in INHALED_DEVICES if found.search(name)), None)
        if kind or INHALED.search(name):
            devices.setdefault(kind or "unclear", []).append(name)
    return devices


def _ingredients(names: list[str], ingredients: tuple[str, ...]) -> set[str]:
    return {item for item in ingredients if with_ingredients(names, (item,))}


def observation(summary: dict, pattern: re.Pattern) -> float | None:
    for item in summary.get("recent_observations") or []:
        if pattern.search(str(item.get("display_name", ""))):
            try:
                return float(item.get("value"))
            except (TypeError, ValueError):
                continue
    return None


def age_in_years(summary: dict, today: date) -> int | None:
    try:
        born = date.fromisoformat(str(summary.get("birth_date"))[:10])
    except ValueError:
        return None
    if born > today:
        return None
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def describe_age(summary: dict, today: date) -> dict | None:
    """The age in words. A model given only a birth date once took a toddler for a newborn."""
    years = age_in_years(summary, today)
    if years is None:
        return None
    born = date.fromisoformat(str(summary["birth_date"])[:10])
    days = (today - born).days
    months = (today.year - born.year) * 12 + today.month - born.month - (today.day < born.day)
    if days < 28:
        age, group = f"{days} days", "neonate (under 28 days)"
    elif months < 12:
        age, group = f"{months} months", "infant (under 1 year, not a neonate)"
    elif years < 18:
        age = f"{months} months" if months < 24 else f"{years} years"
        group = "child (1 to 17 years, not a neonate or infant)"
    else:
        age, group = f"{years} years", "adult (18 or older)"
    return {"age": age, "age_group": group, "as_of": today.isoformat()}


def conditions_text(summary: dict) -> str:
    return "; ".join(str(item) for item in summary.get("conditions") or [])


def check_medications(summary: dict) -> dict:
    """Return every rule the active medication list triggers, most urgent first."""
    names = active_medications(summary)
    conditions = conditions_text(summary)
    egfr = observation(summary, EGFR)
    opioids = with_ingredients(names, OPIOIDS)
    nsaids = with_ingredients(names, NSAIDS)
    sedatives = with_ingredients(names, SEDATIVES)
    blood_thinners = with_ingredients(names, ANTIPLATELETS + ANTICOAGULANTS)
    findings: list[dict] = []

    def add(check_id: str, medications: list[str], concern: str, review: str, *policies: str):
        findings.append(
            {
                "check_id": check_id,
                "medications": list(dict.fromkeys(medications)),
                "concern": concern,
                "recommended_review": review,
                "policy_documents": list(policies),
            }
        )

    if len(opioids) > 1:
        add(
            "duplicate_opioids",
            opioids,
            f"{len(opioids)} active opioid prescriptions at the same time raise the risk of "
            "overdose and respiratory depression.",
            "Prescriber and pharmacist to confirm which opioid, if any, continues, and to "
            "calculate the total daily morphine equivalent before discharge.",
            PAIN,
            RECONCILIATION,
        )
    if opioids:
        reasons = [
            label
            for label, present in (
                ("substance use", SUBSTANCE_USE.search(conditions)),
                ("COPD or emphysema", COPD.search(conditions)),
                ("sleep apnea", SLEEP_APNEA.search(conditions)),
                ("chronic kidney disease", KIDNEY_DISEASE.search(conditions)),
                ("a sedating medication", sedatives),
            )
            if present
        ]
        if reasons:
            add(
                "opioid_naloxone",
                opioids + sedatives,
                f"Active opioid with {', '.join(reasons)}: a higher risk of respiratory "
                "depression.",
                "Prescriber to review the opioid and confirm that naloxone is co-prescribed.",
                PAIN,
            )
        if ALCOHOL.search(conditions):
            add(
                "opioid_alcohol",
                opioids,
                "Active opioid with recorded unhealthy alcohol use: added sedation and "
                "respiratory depression.",
                "Prescriber to review the opioid, alcohol use and the need for naloxone.",
                PAIN,
            )
    if nsaids and blood_thinners:
        add(
            "nsaid_bleeding",
            nsaids + blood_thinners,
            "An NSAID with an antiplatelet or anticoagulant raises the risk of serious bleeding.",
            "Prescriber and pharmacist to confirm whether the NSAID should stop and which "
            "alternative is suitable.",
            *([ANTICOAGULATION] if with_ingredients(names, ANTICOAGULANTS) else []),
        )
    if nsaids and (
        (egfr is not None and egfr < 60)
        or KIDNEY_DISEASE.search(conditions)
        or HEART_FAILURE.search(conditions)
    ):
        contraindicated = (
            egfr < 60 if egfr is not None else bool(LATE_KIDNEY_DISEASE.search(conditions))
        )
        measured = f"eGFR {egfr:g}" if egfr is not None else "no recent eGFR in the summary"
        if contraindicated:
            concern = f"NSAID with reduced kidney function ({measured}): contraindicated by policy."
            review = "Prescriber to confirm removal of the NSAID from the active medications."
        else:
            concern = f"NSAID with kidney disease or heart failure ({measured})."
            review = "Prescriber to confirm kidney function and whether the NSAID should continue."
        add("nsaid_kidney", nsaids, concern, review, KIDNEY)
    metformin = with_ingredients(names, ("metformin",))
    if metformin and egfr is not None and egfr < 45:
        add(
            "metformin_kidney",
            metformin,
            f"Metformin with eGFR {egfr:g}: "
            + ("contraindicated by policy." if egfr < 30 else "policy limits the daily dose."),
            "Prescriber to stop metformin and choose an alternative."
            if egfr < 30
            else "Prescriber to confirm a dose of at most 1000 mg a day.",
            DIABETES_POLICY,
            KIDNEY,
        )
    acetaminophen = with_ingredients(names, ("acetaminophen", "paracetamol"))
    if len(acetaminophen) > 1:
        add(
            "duplicate_acetaminophen",
            acetaminophen,
            f"{len(acetaminophen)} active products contain acetaminophen, so the daily total can "
            "exceed the safe limit.",
            "Pharmacist to add up the daily acetaminophen dose against the 3,000 mg limit "
            "(2,000 mg with liver impairment).",
            PAIN,
            RECONCILIATION,
        )
    withdrawn = with_ingredients(names, WITHDRAWN)
    if withdrawn:
        add(
            "withdrawn_medication",
            withdrawn,
            "This product is no longer sold in the US for safety reasons.",
            "Pharmacist to verify the entry and prescriber to choose a current alternative.",
            RECONCILIATION,
        )
    for check_id, label, group in (
        ("duplicate_nsaids", "NSAID", NSAIDS),
        ("duplicate_ace_inhibitors", "ACE inhibitor", ACE_INHIBITORS),
        ("duplicate_anticoagulants", "anticoagulant", ANTICOAGULANTS),
    ):
        duplicated = with_ingredients(names, group)
        # Two strengths of one ACE inhibitor are the policy's own example of a duplicate.
        if len(duplicated) > 1:
            add(
                check_id,
                duplicated,
                f"{len(duplicated)} active {label} prescriptions: possible duplicate therapy "
                f"({', '.join(sorted(_ingredients(duplicated, group)))}).",
                "Prescriber and pharmacist to consolidate into one active prescription.",
                RECONCILIATION,
            )
    return {
        "checked_medications": len(names),
        "findings": findings,
        "disclaimer": DISCLAIMER,
    }


def record_discrepancies(summary: dict, today: date) -> list[str]:
    """Facts in the record that disagree, for a clinician to settle. Never a diagnosis."""
    age = age_in_years(summary, today)
    egfr = observation(summary, EGFR)
    if egfr is None or egfr >= 60 or age is None or age < 18:
        return []
    conditions = conditions_text(summary)
    measured = 3 if egfr >= 30 else 4 if egfr >= 15 else 5
    stages = sorted({int(stage) for stage in CKD_STAGE.findall(conditions)})
    if stages and stages[-1] < measured:
        recorded = "stage " + " and stage ".join(str(stage) for stage in stages)
    elif not stages and not KIDNEY_DISEASE.search(conditions):
        recorded = "no chronic kidney disease"
    else:
        return []
    return [
        f"The latest eGFR is {egfr:g}, which is in the range of chronic kidney disease stage "
        f"{measured}, but the record lists {recorded}. A clinician must confirm the stage; the "
        f"kidney follow-up window for stage {measured} applies if it is confirmed."
    ]


def early_visits(summary: dict, today: date) -> dict[str, str]:
    """Visits that policy moves from 14 to 7 days on a fact that the record cannot show."""
    age = age_in_years(summary, today)
    if age is None or age < 18:
        return {}
    names = active_medications(summary)
    insulin = with_ingredients(names, ("insulin",))
    kinds = [
        label
        for label, found in (
            ("anticoagulant", with_ingredients(names, ANTICOAGULANTS)),
            ("insulin", insulin),
            ("opioid", with_ingredients(names, OPIOIDS)),
        )
        if found
    ]
    visits = {}
    if kinds:
        visits["Primary Care"] = f"the prescriber confirms that the {' or '.join(kinds)} is new"
    if DIABETES.search(conditions_text(summary)):
        new_insulin = "new insulin or " if insulin else ""
        visits["Endocrinology"] = f"the clinician confirms {new_insulin}recent acute hyperglycemia"
    return visits


def discharge_facts(summary: dict, request: str, today: date) -> dict:
    """Facts worked out in code because models got them wrong or left them out. What policy then
    asks for is already an action: see standard_actions."""
    names = active_medications(summary)
    conditions = conditions_text(summary)
    age = age_in_years(summary, today)
    adult = age is not None and age >= 18
    fall_risk = [
        f"{name} ({label})"
        for label, group in FALL_RISK.items()
        for name in with_ingredients(names, group)
    ]
    rules = []
    if adult and 0 < len(names) < PHARMACY_CALL_MEDICATIONS:
        rules.append(
            f"The patient has {len(names)} active medications, fewer than the "
            f"{PHARMACY_CALL_MEDICATIONS} that require the pharmacy call within 48 to 72 hours."
        )
    if age is not None and not adult:
        rules.append("The hospital's LACE+ readmission score is for adults, so it does not apply.")
    if (
        adult
        and re.search(r"ischemic heart", conditions, re.IGNORECASE)
        and not ACUTE_CORONARY.search(conditions)
    ):
        rules.append(
            "Ischemic heart disease alone is not acute coronary syndrome or heart failure, so the "
            "7-day visit rule for those does not apply unless a clinician confirms a recent event."
        )
    for specialty, condition in early_visits(summary, today).items():
        rules.append(
            f"The {specialty} visit is due within 14 days, or within 7 days if {condition}. The "
            "record does not say, so the plan states both windows and the condition."
        )
    if record_discrepancies(summary, today):
        rules.append(
            "The kidney disease stage is not settled. Word every dose change that depends on it "
            'with that condition: "If stage ... is confirmed, recommend that the prescriber ...".'
        )
    if (
        age is not None
        and 2 <= age < 18
        and (WARNING_SIGNS.search(request) or READMISSION.search(request))
    ):
        # Naming the infant signs here made the reviewer object to signs the plan did not have.
        rules.append(
            f"The warning signs in the standard actions are already the ones for age {age}. Do not "
            "add signs that the policy gives for infants only."
        )
    elif age is not None and 2 <= age < 18:
        rules.append(
            f"The patient is {age} years old: the sunken soft spot, counting wet diapers and the "
            "fever rule for infants under 2 months do not apply."
        )
    if fall_risk and not with_ingredients(names, FALL_RISK["loop diuretic"]):
        rules.append(
            "No loop diuretic is active, so the fall policy's morning-dose rule does not apply."
        )
    devices = inhaled_devices(names)
    if devices and not devices.keys() & {"metered dose", "unclear"}:
        rules.append(
            "No metered-dose inhaler (MDI) is active, so the COPD policy's spacer rule does not "
            "apply. A nebulizer solution and a dry powder inhaler are not MDIs."
        )
    return {
        "patient_circumstances": [
            text for pattern, text, _ in CIRCUMSTANCES if pattern.search(conditions)
        ],
        "fall_risk_medications": fall_risk,
        "rule_applicability": rules,
    }


def merge_medication_flags(plan: dict, check: dict | None, evidence: list[dict]) -> dict:
    """Put every finding in the plan, with the retrieved policies as its sources.

    A finding replaces the model's wording for the same check; extra flags the model raised stay,
    except one that only says to review the whole list: it names no risk and hides the real ones."""
    total = (check or {}).get("checked_medications", 0)
    findings = (check or {}).get("findings", [])
    known = {item["check_id"] for item in findings}
    flags = [
        {
            **{key: value for key, value in item.items() if key != "policy_documents"},
            "citations": sorted(
                {
                    match["citation_key"]
                    for match in evidence
                    if match["document_id"] in item["policy_documents"]
                }
            ),
        }
        for item in findings
    ]
    extra = [
        {**item, "check_id": ""}
        for item in plan.get("medication_safety_flags", [])
        if item.get("check_id") not in known
        and not (
            len(set(item.get("medications", []))) >= total > 0
            and (total >= 3 or "medication list" in item.get("concern", "").casefold())
        )
    ]
    return {**plan, "medication_safety_flags": flags + extra}


def medication_flag_notes(plan: dict) -> list[str]:
    """The approved flags as document notes, so the final draft always shows them."""
    return [
        f"Medication safety: {', '.join(item['medications'])}. {item['concern']} "
        f"{item['recommended_review']}"
        for item in plan.get("medication_safety_flags", [])
    ]


def excluded_policies(summary: dict, today: date) -> frozenset[str]:
    """Policies whose own scope rules out this patient's age."""
    age = age_in_years(summary, today)
    if age is None:
        return frozenset()
    return frozenset({ADULT_DISCHARGE, READMISSION_SCORE} if age < 18 else {PEDIATRIC})


def out_of_scope(match: dict, summary: dict, request: str) -> bool:
    """A search result about a condition or drug that neither the record nor the request has."""
    if not summary:
        return False
    text = f"{request}; {conditions_text(summary)}; {'; '.join(active_medications(summary))}"
    if match["document_id"] == PAIN:
        opioid = re.compile(rf"\bopioid|\b(?:{'|'.join(OPIOIDS)})\b", re.IGNORECASE)
        return bool(re.search(r"opioid|naloxone", match["section_title"], re.IGNORECASE)) and (
            not opioid.search(text)
        )
    scope = POLICY_SCOPE.get(match["document_id"])
    return bool(scope) and not scope.search(text)


def policy_topics(summary: dict, request: str, today: date) -> list[PolicyTopic]:
    """Policy sections this patient's record and the request call for, by urgency."""
    age = age_in_years(summary, today)
    child = age is not None and age < 18
    adult = age is not None and not child
    names = active_medications(summary)
    conditions = conditions_text(summary)
    checks = {item["check_id"] for item in check_medications(summary)["findings"]}
    text = f"{request}; {conditions}"
    egfr = observation(summary, EGFR)
    morse = observation(summary, MORSE_SCORE)
    opioids = with_ingredients(names, OPIOIDS)
    insulin = with_ingredients(names, ("insulin",))
    metformin = with_ingredients(names, ("metformin",))
    high_alert = opioids + insulin + with_ingredients(names, ANTICOAGULANTS)
    diabetes = bool(DIABETES.search(conditions)) and not child
    heart = bool(HEART.search(conditions))
    late_kidney = bool(
        record_discrepancies(summary, today) or LATE_KIDNEY_DISEASE.search(conditions)
    )
    diet = bool(DIET.search(request))
    rules = (
        (child, PEDIATRIC, "4. Primary Pediatrician Follow-Up Window"),
        (
            bool(checks & {"opioid_naloxone", "opioid_alcohol", "duplicate_opioids"}),
            PAIN,
            "4. Mandatory Naloxone",
        ),
        (
            bool(checks & {"nsaid_kidney", "metformin_kidney"}),
            KIDNEY,
            "2. Mandatory Renally Cleared",
        ),
        (
            "nsaid_bleeding" in checks and bool(with_ingredients(names, ANTICOAGULANTS)),
            ANTICOAGULATION,
            "2.3 Strict Avoidance",
        ),
        (
            any(item.startswith("duplicate_") for item in checks),
            RECONCILIATION,
            "Step 1: Duplicate Therapy",
        ),
        (adult, ADULT_DISCHARGE, "6.1 Standard Adult Discharge"),
        (late_kidney, KIDNEY, "4. Nephrology Follow-Up"),
        (
            bool(HEART_FAILURE.search(conditions)),
            "CLIN-CARD-005",
            "3. Mandatory Outpatient Follow-Up",
        ),
        (bool(COPD.search(conditions)), "CLIN-COPD-010", "5. Follow-Up & Action Plan"),
        (diabetes, DIABETES_POLICY, "4. Required Outpatient Follow-Up"),
        # What the request asks for by name.
        (bool(DOCUMENTATION.search(request)), "POL-DOC-021", "2. Required Discharge Summary"),
        (diet and heart, DIET_POLICY, "2.1 Heart-Healthy"),
        (diet and diabetes, DIET_POLICY, "2.2 Consistent-Carbohydrate"),
        (diet and late_kidney, DIET_POLICY, "2.3 Renal Diet"),
        (diet, DIET_POLICY, "1. Clinical Scope"),
        (
            child and bool(WARNING_SIGNS.search(request) or READMISSION.search(request)),
            PEDIATRIC,
            "3. Infant & Child Warning Signs",
        ),
        (adult and bool(READMISSION.search(request)), READMISSION_SCORE, "2. Inpatient LACE+"),
        (bool(EQUIPMENT.search(request)), "POL-DURMED-015", "2. Face-to-Face Evaluation"),
        (
            bool(FALLS.search(request)) or (morse is not None and morse >= 25),
            "POL-FALL-002",
            "2. Inpatient Morse Fall Scale",
        ),
        (
            any(with_ingredients(names, group) for group in FALL_RISK.values()),
            "POL-FALL-002",
            "3. High-Risk Medication Fall",
        ),
        (bool(TRANSPORT.search(text)), "POL-TRANS-006", "2. Inpatient Transportation Screening"),
        (bool(LANGUAGE.search(text)), "POL-LANG-007", "4. Discharge Packet Translation"),
        # Other rules the record triggers.
        (
            adult and bool(high_alert or HIGH_RISK.search(conditions)),
            ADULT_DISCHARGE,
            "6.2 High-Risk Adult",
        ),
        (
            bool(SUBSTANCE_USE.search(conditions)),
            "POL-PSYCH-018",
            "2. Universal Pre-Discharge Suicide",
        ),
        (
            bool(STROKE.search(conditions)),
            "CLIN-STROKE-011",
            "4. Patient & Family Stroke Education",
        ),
        (
            bool(insulin) and egfr is not None and egfr < 60,
            DIABETES_POLICY,
            "5.3 Insulin and Sulfonylurea",
        ),
        (diabetes and bool(metformin), DIABETES_POLICY, "2.1 Metformin Resumption"),
        (bool(opioids), PAIN, "3. Opioid Prescribing Limits"),
        (bool(high_alert), RECONCILIATION, "Step 4: High-Alert"),
        (len(names) >= 8, RECONCILIATION, "3. Post-Discharge Pharmacy Verification"),
        (
            bool(MEDICATION_REVIEW.search(request)),
            RECONCILIATION,
            "Step 3: Discontinued Medications",
        ),
        # Last, because the action itself is written by code.
        (
            adult and bool(COPD.search(conditions) and inhaled_devices(names)),
            "CLIN-COPD-010",
            "2. Inhaler Delivery",
        ),
    )
    return [PolicyTopic(document_id, section) for applies, document_id, section in rules if applies]


def current_record(summary: dict | None) -> dict | None:
    """The summary as the models see it: current medications in full, past ones by name only.

    Given one mixed list, models reported finished courses as duplicate or active therapy."""
    if not isinstance(summary, dict) or "medications" not in summary:
        return summary
    active, past = [], []
    for item in summary["medications"] or []:
        if str(item.get("status", "")).casefold() == "active":
            active.append(item)
        else:
            past.append(item)
    # Earlier courses of a current medication are refills, which models reported as a conflict.
    current = {item.get("name") for item in active}
    past = [
        f"{item.get('name', '')} ({item.get('status') or 'status unknown'})"
        for item in past
        if item.get("name") not in current
    ]
    return {
        **{key: value for key, value in summary.items() if key != "medications"},
        "active_medications": active,
        "past_medications_not_being_taken": list(dict.fromkeys(past)),
    }
