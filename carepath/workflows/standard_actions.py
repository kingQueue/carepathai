"""The fixed parts of every plan and document, written by code from the record and hospital policy.

Models left these out, merged them or changed their numbers, although nothing in them is a matter
of judgement. A model now adds only what is specific to the patient. Every item is still a
proposal that a clinician must confirm."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date

from carepath.workflows.medication_safety import (
    ACE_INHIBITORS,
    ACUTE_CORONARY,
    ANTICOAGULANTS,
    CIRCUMSTANCES,
    COPD,
    DIABETES,
    DIET,
    DOCUMENTATION,
    EGFR,
    EQUIPMENT,
    FALL_RISK,
    FALLS,
    HEART,
    HEART_FAILURE,
    KIDNEY_DISEASE,
    LANGUAGE,
    MEDICATION_REVIEW,
    MORSE_SCORE,
    OPIOIDS,
    PHARMACY_CALL_MEDICATIONS,
    READMISSION,
    STROKE,
    SUBSTANCE_USE,
    TRANSPORT,
    WARNING_SIGNS,
    active_medications,
    age_in_years,
    check_medications,
    conditions_text,
    early_visits,
    inhaled_devices,
    observation,
    record_discrepancies,
    with_ingredients,
)

DISCHARGE = "[HVHS-DISCH-2026.1]"
MEDREC = "[HVHS-MEDREC-2025.2 §2.4]"
PAIN = "[HVHS-PAIN-2025.1 §2.7]"
KIDNEY = "[HVHS-NEPH-2024.1 §2.3]"
FALL = "[HVHS-FALL-2024.3 §4.1]"
DIABETES_SOURCE = "[HVHS-DIAB-2026.1]"
DIET_SOURCE = "[HVHS-DIET-2024.1 §3.2]"
PEDIATRIC = "[HVHS-PEDS-2025.1 §3.3]"
DOCUMENT = "[HVHS-DOC-2026.1]"

ACTIVITY = re.compile(r"\bactivity|exercise|mobility", re.IGNORECASE)
SOCIAL_SUPPORT = re.compile(r"social (?:support|needs)", re.IGNORECASE)
ISOLATED = re.compile(r"limited social contact|social isolation", re.IGNORECASE)
TO_COMPLETE = "To be completed by the clinician."

# In the order the documentation policy requires.
SUMMARY_SECTIONS = (
    ("Patient & Encounter", r"encounter"),
    ("Diagnoses", r"diagnos"),
    ("Hospital Course", r"hospital course"),
    ("Condition at Discharge", r"condition at discharge"),
    ("Allergies", r"allerg"),
    ("Discharge Medications", r"^(?:discharge |current |active )?medications?(?: list)?$"),
    ("Pending Results", r"pending"),
    ("Follow-Up", r"follow.?up"),
    ("Patient Instructions", r"instruction"),
    ("Code Status & Advance Directives", r"code status|advance directive"),
    ("Policies Applied", r"policies"),
    ("Attestation", r"attest"),
)

# What an action by a model must be about to repeat a rule. See merge_standard_actions.
TOPICS = {
    "allergies": r"(?:confirm|verif|clarif|document|reconcil|ask).{0,60}allerg"
    r"|allerg.{0,60}(?:confirm|verif|status)",
    "falls": r"orthostatic|bed edge|balance impairment",
    "opioid_prescribing": r"\bpdmp\b|monitoring program|3.{1,4}5.day supply",
    "opioid_dose": r"high.dose|high.alert|morphine (?:milligram )?equivalent|\bmme\b",
    "teach_back": r"high.alert|(?:insulin|anticoag).{0,80}teach|teach.{0,80}(?:insulin|anticoag)",
    "pharmacy_call": r"48.{1,5}72.{0,3}hours?.{0,60}discharge|medication check.in",
    "kidney_monitoring": r"potassium.{0,40}egfr|egfr.{0,40}potassium",
    "record_check": r"(?:confirm|settle|clarif|reconcile).{0,60}(?:kidney|ckd|renal).{0,30}stage"
    r"|stage.{0,40}(?:discrepan|confirm)",
    "insulin_kidney": r"insulin.{0,80}(?:10|25) ?%|(?:10|25) ?%.{0,80}insulin",
    "kidney_visit": r"nephrology|basic metabolic|\bbmp\b",
    "readmission": r"readmission|lace\+?",
    "copd": r"action plan|pulmonary rehab",
    "inhalers": r"\bspacers?\b|holding chamber|\bmdis?\b|metered.dose"
    r"|(?:inhaler|nebuli).{0,40}(?:techni|teach|demonstrat)"
    r"|(?:techni|teach|demonstrat).{0,40}(?:inhaler|nebuli)",
    "diabetes_education": r"cdces|diabetes care and education|glucometer",
    "stroke": r"f\.?a\.?s\.?t|stroke (?:education|warning)|driving",
    "heart_failure": r"cardiac rehab",
    "suicide_screen": r"c-ssrs|suicide",
    "documentation": r"section.{0,20}discharge summary|required sections"
    r"|discharge summary.{0,80}(?:section|within|sign)"
    r"|(?:sign|send|distribute).{0,40}discharge summary",
    "diet": r"sodium|carbohydrate|\bdiet|deli meat|table salt",
    "activity": r"\bactivity",
    "warning_signs": r"warning sign|red.flag|respiratory distress|call 911",
    "equipment": r"face.to.face eval|\bdme\b|durable medical|home health|functional deficit",
    "fall_score": r"morse|\bmfs\b|fall.risk (?:score|assess|screen)",
    "transport": r"transport",
    "language": r"interpret|translat|preferred.{0,20}language",
    "social_support": r"social support|(?:identify|name).{0,30}caregiver",
    "reconciliation": r"reconcil|must stop taking|medication list|unintended.{0,20}duplication",
}


def _listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _article(word: str) -> str:
    return "an" if word[:1].upper() in "AEIOU" else "a"


def _requested_conditions(summary: dict, request: str) -> list[str]:
    """Conditions the request names and the record confirms."""
    names = [
        re.sub(r" \((?:disorder|finding|situation)\)$", "", str(item))
        for item in summary.get("conditions") or []
    ]
    return [name for name in dict.fromkeys(names) if name.casefold() in request.casefold()]


def _uncovered(conditions: list[str]) -> list[str]:
    """The ones whose own management no rule here covers. Blood pressure, for example, only has a
    diet rule."""
    covered = (
        ACUTE_CORONARY, COPD, DIABETES, HEART_FAILURE, KIDNEY_DISEASE, STROKE, SUBSTANCE_USE,
        *(pattern for pattern, _, _ in CIRCUMSTANCES),
    )  # fmt: skip
    return [name for name in conditions if not any(item.search(name) for item in covered)]


def _visit_window(item: dict, early: dict[str, str]) -> str:
    days = item.get("timeframe_days")
    if item["specialty"] == "Pediatrics" and days == 2:
        return " within 24 to 48 hours of discharge, with a weight check"
    if item["specialty"] == "Pediatrics" and days == 3:
        return " within 48 to 72 hours of discharge"
    window = f" within {days} days of discharge" if days else ""
    if item["specialty"] == "Primary Care" and days == 14:
        window = " within 7 to 14 days of discharge"  # the range in the discharge policy
    if item["specialty"] in early:
        window += f", or within 7 days if {early[item['specialty']]}"
    return window


def _child_warning_signs(age: int, months: int) -> str:
    signs = [
        "rapid breathing",
        "chest flaring or skin pulling in between the ribs",
        "grunting",
        "blue color around the lips",
        "signs of dehydration such as no tears when crying",
        "extreme sleepiness or being hard to wake",
    ]
    if age < 2:
        signs += ["fewer than 3 wet diapers in 24 hours", "a sunken soft spot"]
    if months < 2:
        signs.append("any fever of 100.4°F (38.0°C) or higher")
    return _listed(signs)


def _kidney_actions(summary: dict, today: date, add: Callable) -> None:
    egfr = observation(summary, EGFR)
    names = active_medications(summary)
    if egfr is None or egfr >= 60:
        return
    unsettled = bool(record_discrepancies(summary, today))
    stage = "3a" if egfr >= 45 else "3b" if egfr >= 30 else "4 or 5"
    condition = f"If stage {stage} is confirmed, " if unsettled else f"For eGFR {egfr:g}, "
    ace = with_ingredients(names, ACE_INHIBITORS)
    if ace:
        add(
            "kidney_monitoring",
            f"Recommend checking potassium and the eGFR trend for {_listed(ace)}. Only if "
            "potassium is above 5.2 or eGFR fell by more than 30%, prescriber to hold or reduce "
            "it and recheck electrolytes in 7 days.",
            "An ACE inhibitor is active with reduced kidney function.",
            KIDNEY,
        )
    if with_ingredients(names, ("insulin",)):
        change = {
            "3a": "no further insulin reduction is needed; review the doses at the first visit",
            "3b": "recommend that the prescriber reduce total daily insulin by a further 10%",
            "4 or 5": "recommend that the prescriber reduce total daily insulin by a further 25%, "
            "with an endocrinology review before discharge",
        }[stage]
        add(
            "insulin_kidney",
            f"{condition}{change}.",
            f"Insulin is active and the latest eGFR is {egfr:g}.",
            DIABETES_SOURCE,
        )
    visit = (
        "primary care or nephrology follow-up within 30 days with a repeat basic metabolic panel"
        if egfr >= 30
        else "a nephrology visit within 7 to 14 days"
    )
    add(
        "kidney_visit",
        f"{condition}recommend {visit}.",
        "The kidney policy sets this window by stage.",
        KIDNEY,
    )


def _medication_actions(summary: dict, add: Callable) -> None:
    names = active_medications(summary)
    opioids = with_ingredients(names, OPIOIDS)
    for finding in check_medications(summary)["findings"]:
        add(
            f"medication:{finding['check_id']}",
            f"{_listed(finding['medications'])}: {finding['recommended_review']}",
            finding["concern"],
            *(FINDING_SOURCES[document] for document in finding["policy_documents"]),
        )
    if opioids:
        add(
            "opioid_prescribing",
            f"Before {_listed(opioids)} is prescribed at discharge, prescriber to check and "
            "document the prescription monitoring program (PDMP). Order a short-acting opioid for "
            "acute pain as needed only, for at most 3 to 5 days.",
            "An opioid is active.",
            PAIN,
        )
        add(
            "opioid_dose",
            "Clinician to confirm the total daily opioid dose. If it is high, arrange face-to-face "
            "teach-back by a pharmacist or nurse; above 50 morphine milligram equivalents a day, "
            "confirm that intranasal naloxone 4 mg is co-prescribed.",
            "The record does not give the daily dose that these rules depend on.",
            MEDREC,
            PAIN,
        )
    counselled = with_ingredients(names, ("insulin", *ANTICOAGULANTS))
    if counselled:
        add(
            "teach_back",
            f"Pharmacist or nurse to give face-to-face teach-back for {_listed(counselled)}: how "
            "to take and measure it, which side effects to watch for and which laboratory checks "
            "are scheduled.",
            "This is a high-alert medication.",
            MEDREC,
        )
    fall_risk = list(
        dict.fromkeys(
            name for group in FALL_RISK.values() for name in with_ingredients(names, group)
        )
    )
    if fall_risk:
        diuretics = with_ingredients(names, FALL_RISK["loop diuretic"])
        add(
            "falls",
            f"Include a fall warning for {_listed(fall_risk)}: it can cause dizziness on standing "
            "(orthostatic hypotension) and poor balance. Teach the patient to sit on the bed edge "
            "for 30 to 60 seconds before standing."
            + (f" Schedule {_listed(diuretics)} in the morning." if diuretics else ""),
            "A medication class named in the fall policy is active.",
            FALL,
        )


def _inhaler_action(names: list[str], add: Callable) -> None:
    """Teach-back for each inhaler, and a spacer only for the ones that take it."""
    devices = inhaled_devices(names)
    nebulized = devices.pop("nebulizer", [])
    metered, unclear = devices.get("metered dose", []), devices.get("unclear", [])
    inhalers = [name for group in devices.values() for name in group]
    parts = []
    if inhalers:
        parts.append(
            "Respiratory therapist or trained nurse to watch the patient use "
            f"{_listed(inhalers)} correctly before discharge (teach-back)."
        )
    if metered:
        parts.append(f"Recommend a valved holding chamber spacer for {_listed(metered)}.")
    if unclear:
        parts.append(
            f"Confirm the inhaler type of {_listed(unclear)}; only a metered-dose inhaler needs a "
            "spacer."
        )
    if nebulized:
        parts.append(
            f"{_listed(nebulized)}: taken with a nebulizer, not an inhaler. Confirm that the "
            "patient has a nebulizer at home and can use it."
        )
    if not parts:
        return
    if not metered and not unclear:
        parts.append("No metered-dose inhaler is active, so no spacer is needed.")
    add(
        "inhalers",
        " ".join(parts),
        "COPD is recorded with inhaled medication.",
        "[HVHS-COPD-2025.1 §5.1]",
    )


def _request_actions(summary: dict, request: str, today: date, add: Callable) -> None:
    """What the request asks for by name, where policy or the record has a fixed answer."""
    names = active_medications(summary)
    conditions = conditions_text(summary)
    requested = _requested_conditions(summary, request)
    age = age_in_years(summary, today)
    adult = age is not None and age >= 18
    child = age is not None and age < 18
    if names and MEDICATION_REVIEW.search(request):
        add(
            "reconciliation",
            f"Pharmacist to reconcile the medication list before the patient leaves: confirm the "
            f"dose, route, schedule and reason for {_listed(names)}, and mark each as new, "
            'changed, continued or stopped. List every stopped medication under "Medications You '
            'Must STOP Taking" with its stop date and reason.',
            "The request asks for a medication review.",
            MEDREC,
        )
    if READMISSION.search(request):
        if adult:
            add(
                "readmission",
                "Clinician to read the LACE+ readmission score in the EHR and apply its level. "
                "Under 28: standard instructions and primary care follow-up in 14 to 30 days. 28 "
                "to 54: nurse call within 5 days and a visit within 7 to 14 days. 55 and over: "
                "bedside medication reconciliation, home health within 24 to 48 hours, a call "
                "within 48 to 72 hours and a visit within 7 days. The earliest visit in this plan "
                "applies.",
                "The record does not contain the score.",
                "[HVHS-READM-2025.2 §4.3]",
            )
        elif child:
            add(
                "readmission",
                "Clinician to assess this child's readmission risk directly, because the "
                "hospital's LACE+ readmission score is for adults.",
                "The request asks for the readmission risk.",
            )
    if DOCUMENTATION.search(request):
        titles = "; ".join(title for title, _ in SUMMARY_SECTIONS)
        add(
            "documentation",
            f"Complete the discharge summary with its required sections in this order: {titles}. "
            'Write "None" rather than leaving a section out. Sign it within 24 hours of the '
            "patient leaving, and send it to primary care within 48 hours of discharge.",
            "The request asks for discharge documentation.",
            DOCUMENT,
        )
    if DIET.search(request):
        diets = []
        if HEART.search(conditions):
            diets.append(
                "Heart-healthy diet: less than 2,000 mg of sodium a day. Avoid deli meats, canned "
                "broths, frozen dinners, salted snacks and soy sauce; season with herbs, garlic "
                "and citrus instead of salt."
            )
        if DIABETES.search(conditions) and not child:
            diets.append(
                "Consistent-carbohydrate diet: 45 to 60 grams of complex carbohydrates per meal "
                "for men and 30 to 45 grams for women, with vegetables, lean protein and whole "
                "grains, and without sugary drinks."
            )
        diets.append(
            "Clinician to confirm the prescribed diet, whether a fluid limit applies and "
            "any food and medication interactions."
        )
        add("diet", " ".join(diets), "The request asks for the diet.", DIET_SOURCE)
    if ACTIVITY.search(request):
        add(
            "activity",
            "Clinician to state the activity limits, including lifting and driving. No supplied "
            "policy sets them for this patient.",
            "The request asks for activity advice.",
        )
    if child and (WARNING_SIGNS.search(request) or READMISSION.search(request)):
        born = date.fromisoformat(str(summary["birth_date"])[:10])
        months = (today - born).days // 30
        add(
            "warning_signs",
            "Teach the caregiver to call 911 or get urgent pediatric care for "
            f"{_child_warning_signs(age, months)}.",
            "The pediatric policy requires these warning signs, limited to the patient's age.",
            PEDIATRIC,
        )
    elif WARNING_SIGNS.search(request):
        add(
            "warning_signs",
            f"Clinician to list the warning signs of {_listed(requested or ['the conditions'])} "
            "that need a call to 911 or a return to the emergency department.",
            "The request asks for warning signs, and the supplied policies do not list them for "
            "every condition.",
        )
    if EQUIPMENT.search(request):
        add(
            "equipment",
            "Clinician to decide whether equipment or home health is needed. If so, the attending "
            "physician documents a face-to-face evaluation and the specific functional deficit, "
            "and for home health why leaving home takes considerable and taxing effort.",
            "The request asks for equipment and home health needs.",
            "[HVHS-DME-2024.3 §1.5]",
        )
    if SOCIAL_SUPPORT.search(request):
        isolated = ISOLATED.search(conditions)
        add(
            "social_support",
            ("Recorded limited social contact: s" if isolated else "S")
            + "ocial work to assess support at home and name the caregiver who will join the "
            "discharge teaching.",
            "The request asks for social support needs.",
        )
    uncovered = _uncovered(requested)
    if uncovered:
        add(
            "uncovered_conditions",
            f"Clinician to confirm the management and follow-up of {_listed(uncovered)}. This "
            "plan has no specific hospital rule for that.",
            "The request names this and the record confirms it.",
        )


FINDING_SOURCES = {
    "POL-PAIN-014": PAIN,
    "POL-MEDREC-003": MEDREC,
    "POL-ANTICOAG-008": "[HVHS-ANTICOAG-2024.3 §4.2]",
    "POL-NEPH-009": KIDNEY,
    "CLIN-DIAB-004": DIABETES_SOURCE,
}


def standard_actions(
    summary: dict, request: str, followups: list[dict], allowed: set[str], today: date
) -> list[dict]:
    """Every action that follows from the record, the request and policy without judgement.

    Only retrieved policies (allowed) are cited."""
    names = active_medications(summary)
    conditions = conditions_text(summary)
    age = age_in_years(summary, today)
    adult = age is not None and age >= 18
    text = f"{request}; {conditions}"
    actions: list[dict] = []

    def add(rule_id: str, action: str, reason: str, *sources: str, tool="get_patient_summary"):
        actions.append(
            {
                "rule_id": rule_id,
                "action": action,
                "reason": reason,
                "source_tool": tool,
                "citations": [item for item in dict.fromkeys(sources) if item in allowed],
            }
        )

    early = early_visits(summary, today)
    for item in followups:
        if item.get("status") == "missing":
            add(
                f"visit:{item['specialty']}",
                f"Recommend {_article(item['specialty'])} {item['specialty']} follow-up "
                f"visit{_visit_window(item, early)}.",
                item["reason"],
                item["source"],
                tool="list_required_followups",
            )
    _medication_actions(summary, add)
    allergies = [str(item) for item in summary.get("allergies") or []]
    add(
        "allergies",
        f"Confirm the recorded allergies ({', '.join(allergies)}) and the reaction to each."
        if allergies
        else "Confirm with the patient or caregiver whether there are any allergies.",
        "Allergies are verified before discharge."
        if allergies
        else "None are recorded, which does not confirm that there are none.",
        tool="check_medication_allergies",
    )
    for item in record_discrepancies(summary, today):
        add("record_check", item, "Two facts in the record disagree.", KIDNEY)
    if adult:
        _kidney_actions(summary, today, add)
        if len(names) >= PHARMACY_CALL_MEDICATIONS:
            add(
                "pharmacy_call",
                "Pharmacy transitions-of-care team to make a medication check-in call within 48 "
                "to 72 hours of discharge.",
                f"The patient has {len(names)} active medications; policy requires the call from "
                f"{PHARMACY_CALL_MEDICATIONS}.",
                MEDREC,
            )
        if COPD.search(conditions):
            add(
                "copd",
                "Give the patient the laminated Green-Yellow-Red COPD Zone Action Plan, and "
                "recommend an order for outpatient pulmonary rehabilitation starting 4 weeks "
                "after discharge.",
                "The COPD discharge bundle applies.",
                "[HVHS-COPD-2025.1 §5.1]",
            )
            _inhaler_action(names, add)
        if DIABETES.search(conditions):
            add(
                "diabetes_education",
                "Recommend a referral to a certified diabetes care and education specialist "
                "(CDCES) for glucometer training, dietary counseling and sharps disposal.",
                "Policy requires this referral at discharge for diabetes.",
                DIABETES_SOURCE,
            )
        if HEART_FAILURE.search(conditions):
            add(
                "heart_failure",
                "Recommend a cardiac rehabilitation referral if the patient is eligible. After a "
                "change to a diuretic or heart failure medication, recommend a renal panel and "
                "electrolytes 7 to 10 days after discharge.",
                "Heart failure is recorded.",
                "[HVHS-CARD-2025.1 §6.2]",
            )
        morse = observation(summary, MORSE_SCORE)
        if FALLS.search(request) or (morse is not None and morse >= 25):
            recorded = f" (last recorded: {morse:g})" if morse is not None else ""
            add(
                "fall_score",
                f"Repeat the Morse Fall Scale within 4 hours before discharge{recorded} and apply "
                "its level. 0 to 24: home safety mobility sheet. 25 to 50: physical therapy "
                "evaluation for an assistive device, and a review of home lighting and rugs. 51 "
                "and over: physical therapy clearance, a confirmed device and home physical "
                "therapy.",
                "Fall risk is part of the request or of the record.",
                FALL,
            )
    if STROKE.search(conditions):
        add(
            "stroke",
            "Teach the B.E. F.A.S.T. stroke signs (balance loss, eye or vision changes, face "
            "drooping, arm weakness, speech difficulty: call 911 at once). No driving for at "
            "least 30 days, until neurology or the state clears it.",
            "A stroke or transient ischemic attack is recorded.",
            "[HVHS-STROKE-2024.4 §3.5]",
        )
    if SUBSTANCE_USE.search(conditions):
        add(
            "suicide_screen",
            "Give the C-SSRS suicide risk screener within 24 hours before discharge. If it shows "
            "active suicidal thoughts with a method, intent or plan, hold the discharge for a "
            "psychiatric evaluation.",
            "Policy requires the screener when a substance use disorder is recorded.",
            "[HVHS-PSYCH-2025.1 §5.2]",
        )
    if TRANSPORT.search(text):
        add(
            "transport",
            "Recorded transportation problem: refer to inpatient social work, and confirm the "
            "ride home and to each follow-up visit. With Medicaid or Medicare Advantage, book the "
            "state transportation broker 24 to 48 hours before discharge."
            if TRANSPORT.search(conditions)
            else "Ask whether the patient has a reliable ride home and to follow-up visits; if "
            "not, refer to inpatient social work.",
            "Transportation affects a safe discharge and follow-up.",
            "[HVHS-TRANS-2024.2 §3.1]",
        )
    if LANGUAGE.search(text):
        add(
            "language",
            "Confirm the preferred spoken and written language. If an interpreter is needed, give "
            "the discharge packet in that language and document the certified interpreter's name "
            "and ID, how the interpretation was done and the patient's teach-back.",
            "The request or the record concerns language.",
            "[HVHS-LEP-2025.1 §1.8]",
        )
    for number, (pattern, item, _) in enumerate(CIRCUMSTANCES):
        if pattern.search(conditions):
            add(
                f"circumstance:{number}",
                item,
                "The patient record lists this, and it affects a safe discharge.",
            )
    _request_actions(summary, request, today, add)
    return actions


WORD = re.compile(r"[a-z]{5,}")
GENERIC = frozenset(
    "active acute capsule chronic condition disease disorder extended finding history inhalation "
    "injection medication mucosal needs oral patient release review situation solution spray "
    "status suspension tablet topical transdermal type recorded hydrochloride sodium "
    "employment education school social limited stress problem primary stage record reports "
    "actuat received findings person transport transportation service access contact higher "
    "activity environment".split()
)


def _specific_words(summary: dict) -> set[str]:
    """Names of this patient's conditions and medications: what an action must not lose."""
    text = f"{conditions_text(summary)} {' '.join(active_medications(summary))}".casefold()
    return set(WORD.findall(text)) - GENERIC


def _topic(item: dict) -> re.Pattern | None:
    kind, _, value = item["rule_id"].partition(":")
    if kind == "visit":
        # "Pediatrics" must also match "pediatrician".
        specialty = re.escape(value.casefold()[:9])
        return re.compile(rf"(?=.*{specialty})(?=.*(?:follow.?up|appointment|visit))")
    if kind == "circumstance":
        return CIRCUMSTANCES[int(value)][2]
    if kind == "medication":
        return re.compile(
            r"duplicat|consolidat|bleed|naloxone|kidney|renal|withdrawn|no longer sold|alcohol"
            r"|contraindicat|\bstop\b|discontinu|morphine|\bmme\b|daily dose"
        )
    if kind == "uncovered_conditions":
        return re.compile(r"clinician|manage|follow.?up")
    return re.compile(TOPICS[kind]) if kind in TOPICS else None


def merge_standard_actions(plan: dict, fixed: list[dict], summary: dict, request: str) -> dict:
    """Put the fixed actions first and drop only the model's actions that repeat one of them.

    An action that names a condition or medication which that fixed action does not mention always
    stays, so nothing about the patient is lost. A model never sets a rule_id."""
    specific = _specific_words(summary)

    def words(text: str) -> set[str]:
        return {word for word in specific if word in text}

    rules = []
    for item in fixed:
        topic = _topic(item)
        if topic is None:
            continue
        said = f"{item['action']} {item['reason']}".casefold()
        if item["rule_id"].startswith("circumstance:"):
            # The recorded wording of the circumstance the action is about.
            found = CIRCUMSTANCES[int(item["rule_id"].partition(":")[2])][0]
            said += " ".join(
                str(name).casefold()
                for name in summary.get("conditions") or []
                if found.search(str(name))
            )
        if item["rule_id"].startswith("visit:"):
            said += f" {request.casefold()}"  # why a visit is needed, not a separate need
        # These say nothing on their own about which medication or condition a model meant.
        must_name = item["rule_id"].startswith(("medication:", "uncovered_conditions"))
        rules.append((topic, words(said), must_name, "naloxone" in said))

    def repeats(action: dict) -> bool:
        text = " ".join(action["action"].casefold().split())
        named = words(text)
        return any(
            named <= known
            and (named or not must_name or (naloxone and "naloxone" in text))
            and topic.search(text)
            for topic, known, must_name, naloxone in rules
        )

    extra = [{**item, "rule_id": ""} for item in plan["actions"] if not repeats(item)]
    return {**plan, "actions": [*fixed, *extra]}


def approved_standard_actions(plan: dict, *, visits: bool) -> list[dict]:
    """The fixed actions as a person approved them. Without visits after a person's policy
    decision, which may name another specialty or window."""
    return [
        item
        for item in plan["actions"]
        if item.get("rule_id") and (visits or not item["rule_id"].startswith("visit:"))
    ]


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


def _medication_lines(summary: dict) -> list[str]:
    lines = []
    for item in summary.get("active_medications") or []:
        # The record adds a terminology tag to some directions.
        dosage = str(item.get("dosage") or "").replace("(qualifier value)", "").strip(" .")
        dosage = dosage or "directions not recorded"
        lines.append(
            f"{item['name']}: {dosage}. Confirm the dose and mark as new, changed or continued."
        )
    return list(dict.fromkeys(lines))


# Only a section that is about nothing else.
FOLLOWUP_HEADING = (
    r"^(?:(?:recommended|required|scheduled|outpatient) )*follow.?up"
    r"(?: (?:visits?|appointments?|care|schedule|plan))*$"
)
# Findings after which policy itself says the medication must not continue.
STOP_CHECKS = {
    "nsaid_kidney": "kidney function",
    "metformin_kidney": "kidney function",
    "withdrawn_medication": "no longer sold in the US for safety reasons",
}


def _stop_lines(plan: dict) -> list[str]:
    lines = []
    for flag in plan.get("medication_safety_flags", []):
        why = STOP_CHECKS.get(flag["check_id"])
        text = f"{flag['concern']} {flag['recommended_review']}".casefold()
        if why and (flag["check_id"] == "withdrawn_medication" or "contraindicated" in text):
            lines += [
                f"{name}: recommended to stop, pending prescriber confirmation ({why}). Stop "
                "date: to be completed by the clinician."
                for name in flag["medications"]
            ]
    return lines


# Never in papers the patient takes home, however the record labels it.
CARE_TEAM_HEADING = "For the Care Team Only: Remove Before Giving Papers to the Patient"

PRIVATE = re.compile(
    r"victim|violence|assault|partner abuse|(?:domestic|physical|sexual|emotional|child|elder) "
    r"abuse|neglect|criminal|prison|incarcerat",
    re.IGNORECASE,
)
# Records use "finding" for symptoms and for social facts. Only these are listed as diagnoses.
CLINICAL_FINDING = re.compile(
    r"pain|ache\b|fever|diabetes|obes|body mass|overweight|pregnan|diarrhea|dental|alcohol|drugs|"
    r"smok|tobacco|abnormal|hypertens|anemia|bleed|cough|nausea|vomit|dizz|fatigue|swelling|edema",
    re.IGNORECASE,
)
RECORD_TAG = re.compile(r" \((disorder|finding|situation|person|morphologic abnormality)\)$")
# Only a section that is about nothing else.
DIAGNOSES_HEADING = (
    r"^(?:(?:active|current|recorded|discharge|principal|other) )*"
    r"(?:diagnos[ie]s|(?:medical )?conditions|problem list)$"
)


def _recorded_conditions(summary: dict) -> tuple[list[str], list[str]]:
    """Every condition on the record: the diagnoses, and the rest for the care team only.

    An unknown finding goes to the care team. It may be private, and it is still in the document."""
    diagnoses, others = [], []
    for item in dict.fromkeys(str(name) for name in summary.get("conditions") or []):
        tag = RECORD_TAG.search(item)
        kind, name = (tag[1], item[: tag.start()]) if tag else ("", item)
        clinical = (
            kind in ("", "disorder", "morphologic abnormality")
            or (kind == "situation" and "history" in name.casefold())
            or bool(CLINICAL_FINDING.search(name))
        )
        (diagnoses if clinical and not PRIVATE.search(name) else others).append(name)
    return list(dict.fromkeys(diagnoses)), list(dict.fromkeys(others))


def document_sections(
    plan: dict, context: dict, request: str, *, human_decision: bool
) -> list[dict]:
    """The document sections that only repeat approved facts. Each is {heading, body, replaces}:
    replaces finds the model's section on the same subject."""
    summary = context.get("patient_summary") or {}
    allergies = [str(item) for item in summary.get("allergies") or []]
    medications = _medication_lines(summary)
    visits = [
        item["action"] for item in plan["actions"] if item.get("rule_id", "").startswith("visit:")
    ]
    booked = [
        f"{item['specialty']}: already scheduled"
        + (f" for {item['scheduled_start']}." if item.get("scheduled_start") else ".")
        for item in context.get("scheduled_followups") or []
    ]
    flags = [
        f"{', '.join(item['medications'])}: {item['concern']} {item['recommended_review']}"
        for item in plan.get("medication_safety_flags", [])
    ]
    diagnoses, others = _recorded_conditions(summary)
    sections = []
    if summary:
        body = (
            f"{_bullets(diagnoses)}\nFrom the record, which may include resolved conditions. "
            "Clinician to confirm which are active and which is the principal diagnosis."
            if diagnoses
            else "None recorded. To be confirmed by the clinician."
        )
        documentation = DOCUMENTATION.search(request)
        sections.append(
            ("Diagnoses", body, SUMMARY_SECTIONS[1][1] if documentation else DIAGNOSES_HEADING)
        )
    if DOCUMENTATION.search(request):
        sources = {key for item in plan["actions"] for key in item.get("citations") or []}
        if sources:
            sections.append(
                ("Policies Applied", _bullets(sorted(sources)), SUMMARY_SECTIONS[10][1])
            )
    sections += [
        (
            "Allergies",
            f"Recorded: {', '.join(allergies)}. Confirm each one and its reaction."
            if allergies
            else "None recorded, to be confirmed with the patient or caregiver.",
            r"^allerg",
        )
    ]
    if summary:
        sections.append(
            (
                "Discharge Medications",
                _bullets(medications) or "No active medications are recorded. To be confirmed.",
                SUMMARY_SECTIONS[5][1],
            )
        )
    if medications:
        sections.append(
            (
                "Medications You Must STOP Taking",
                _bullets(_stop_lines(plan))
                or "None recommended by the fixed checks. The prescriber completes this list after "
                "reconciliation.",
                r"stop taking",
            )
        )
    if flags:
        sections.append(("Medication Safety", _bullets(flags), r"^medication safety"))
    # After a person's policy decision the writer states the follow-up they chose.
    if (visits or booked) and not human_decision:
        sections.append(("Follow-Up", _bullets([*booked, *visits]), FOLLOWUP_HEADING))
    sections.append(
        (
            CARE_TEAM_HEADING,
            _bullets(
                [item["action"] for item in plan["actions"]]
                + ([f"Also on the record: {'; '.join(others)}."] if others else [])
            ),
            r"care team only",
        )
    )
    return [
        {"heading": heading, "body": body, "replaces": pattern}
        for heading, body, pattern in sections
        if body
    ]


VISIT_WINDOW = re.compile(
    r"(?=.*\b(?:follow.?up|appointment|visit)\b)(?=.*\b\d+ (?:calendar )?days\b)", re.IGNORECASE
)


def _without_visits(body: str, specialties: list[str]) -> str:
    """The text without sentences that state a visit window again. The writer once merged two
    visits into "one or the other" under another heading; the follow-up section has them all."""

    def repeats(sentence: str) -> bool:
        return bool(VISIT_WINDOW.search(sentence)) and any(
            name.casefold() in sentence.casefold() for name in specialties
        )

    lines = []
    for line in body.split("\n"):
        kept = [part for part in re.split(r"(?<=\.)\s+(?=[A-Z])", line) if not repeats(part)]
        if kept or not line.strip():
            lines.append(" ".join(kept))
    return "\n".join(lines).strip()


def merge_document_sections(sections: list[dict], fixed: list[dict], request: str) -> list[dict]:
    """The model's sections with the fixed ones in their place, and for discharge documentation
    every required section in the policy's order."""
    visits = next((item["body"] for item in fixed if item["heading"] == "Follow-Up"), "")
    specialties = re.findall(r"Recommend an? (.+?) follow-up visit", visits)
    merged = [{**item, "body": _without_visits(item["body"], specialties)} for item in sections]
    merged = [item for item in merged if item["body"]]
    for item in fixed:
        section = {"heading": item["heading"], "body": item["body"]}
        places = [
            index
            for index, own in enumerate(merged)
            if re.search(item["replaces"], own["heading"], re.IGNORECASE)
        ]
        if places:
            merged[places[0]] = section
            for index in reversed(places[1:]):
                del merged[index]
        else:
            merged.append(section)
    if not DOCUMENTATION.search(request):
        return merged
    ordered = []
    for title, pattern in SUMMARY_SECTIONS:
        found = next(
            (own for own in merged if re.search(pattern, own["heading"], re.IGNORECASE)), None
        )
        if found is None:
            found = {"heading": title, "body": TO_COMPLETE}
        else:
            merged.remove(found)
        ordered.append(found)
    return ordered + merged
