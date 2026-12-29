"""Compare the text a model wrote for the discharge document with the record, before it is saved.

Fixed code, no model. A sentence that contradicts the record is taken out of the document and quoted
in the clinician's notes with the reason, so nothing disappears unseen. The checks cover the claims
that could do most harm: medications, inhaler types, doses, allergies, diagnoses, dates, clearance
and work said to be done. No finding never means that a document is right; a clinician must still
review it."""

from __future__ import annotations

import json
import re
from datetime import date

from carepath.workflows.medication_safety import (
    ACE_INHIBITORS,
    ANTICOAGULANTS,
    ANTIPLATELETS,
    DIABETES,
    FALL_RISK,
    HEART_FAILURE,
    NSAIDS,
    OPIOIDS,
    SEDATIVES,
    STROKE,
    WITHDRAWN,
    inhaled_devices,
)

REMOVED = "Removed by the record check"
NOTHING_LEFT = "Removed by the record check. To be completed by the clinician."

DRUGS = sorted(
    {
        *OPIOIDS, *NSAIDS, *ANTIPLATELETS, *ANTICOAGULANTS, *SEDATIVES, *ACE_INHIBITORS, *WITHDRAWN,
        *(name for names in FALL_RISK.values() for name in names),
        "acetaminophen", "albuterol", "allopurinol", "amiodarone", "budesonide", "bupropion",
        "carbamazepine", "colchicine", "dexamethasone", "digoxin", "donepezil", "epinephrine",
        "fluticasone", "gabapentin", "galantamine", "glipizide", "glyburide", "hydrocortisone",
        "insulin", "lamotrigine", "levetiracetam", "levothyroxine", "lithium", "memantine",
        "metformin", "methotrexate", "methylprednisolone", "naloxone", "phenytoin", "pioglitazone",
        "prednisolone", "prednisone", "salmeterol", "sertraline", "spironolactone", "tacrolimus",
        "tiotropium", "trazodone", "valproate", "venlafaxine",
    }
)  # fmt: skip
DRUG = re.compile(
    rf"\b(?!morphine (?:milligram|equivalent))(?:{'|'.join(DRUGS)}"
    r"|[a-z]{2,}(?:pril|sartan|olol|statin|cillin|mycin|floxacin|azole|gliptin|gliflozin|glutide"
    r"|parin|xaban|semide|thiazide|zolam|zepam|codone|morphone|triptan|setron|tidine|cycline"
    r"|dipine|oxetine|lukast|profen))\b",
    re.IGNORECASE,
)
ALLERGENS = re.compile(
    rf"{DRUG.pattern}|\b(?:penicillin|sulfa|sulfonamides?|latex|peanuts?|tree nuts?|shellfish|fish"
    r"|eggs?|milk|dairy|wheat|soy|pollen|mold|dander|bee venom|iodine|contrast|aspirin)\b",
    re.IGNORECASE,
)
CONDITIONS = {
    "diabetes": DIABETES,
    "COPD": re.compile(r"\bcopd\b|chronic obstructive|emphysema", re.I),
    "heart failure": HEART_FAILURE,
    "stroke": STROKE,
    "kidney disease": re.compile(
        r"chronic kidney|\bckd\b|(?:renal|kidney) (?:failure|disease|insufficiency)", re.I
    ),
    "myocardial infarction": re.compile(
        r"myocardial infarction|heart attack|\bn?stemi\b|acute coronary", re.I
    ),
    "cancer": re.compile(r"\bcancer\b|carcinoma|malignan|neoplasm|lymphoma|leuk", re.I),
    "asthma": re.compile(r"\basthma", re.I),
    "hypertension": re.compile(r"(?<!pre-)(?<!pre )\bhypertensi|high blood pressure", re.I),
    "atrial fibrillation": re.compile(r"atrial fibrillation|\bafib\b", re.I),
    "pneumonia": re.compile(r"pneumonia", re.I),
    "epilepsy": re.compile(r"epilep|seizure", re.I),
    "dementia": re.compile(r"dementia|alzheimer", re.I),
    "blood clot": re.compile(r"deep vein thrombosis|pulmonary embol|\bdvt\b", re.I),
    "cirrhosis": re.compile(r"cirrhosis", re.I),
    "sepsis": re.compile(r"\bsepsis|septic", re.I),
}
# Only wording that states a fact about this patient. "Call 911 for signs of a stroke" does not.
STATED = (
    r"\b(?:patient (?:has|had|with|is living with)|history of|diagnos(?:is|es|ed) (?:of|with|as)"
    r"|recovering from|recovery from|admitted (?:for|with|after)|hospitali[sz]ed (?:for|with)"
    r"|suffers from|living with|year-old [^.]{0,60}?\bwith|(?:his|her|their) (?:known|existing))\b"
)
# The sentence points out the doubt itself, or depends on a condition.
OPEN = re.compile(
    r"\bnot\b.{0,30}\b(?:record|document|contain|includ|list|confirm)|\bno record\b|discrepan"
    r"|\bif\b|whether|unconfirmed|unverified|\brisk (?:of|for)\b|family history|to confirm\b"
    r"|\bconfirm (?:the|that|whether)\b",
    re.IGNORECASE,
)
NEGATED = re.compile(
    r"\b(?:not|never|no|no longer|cannot|avoid|stop|stopped|without|if|unless|until|before|past"
    r"|previous(?:ly)?|completed|finished|discontinued?|whether|instead of|rather than)\b",
    re.IGNORECASE,
)
TAKING = re.compile(
    r"(?<!co-)\b(?:continu(?:e|es|ing)|takes?|taking|resum(?:e|es|ing)|start(?:s|ing)?|prescribed"
    r"|currently on|receiv(?:es|ing)|active medications?)\b",
    re.IGNORECASE,
)
AMOUNT = re.compile(
    r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s?(mg|mcg|micrograms?|milligrams?|grams?|g|units?)\b", re.I
)
CLEARED = re.compile(
    r"medically cleared|(?:cleared|ready|fit|safe|approved) (?:for|to be) discharge"
    r"|safe to (?:go home|discharge|leave)|discharge is (?:approved|authori[sz]ed|safe)",
    re.IGNORECASE,
)
NOT_CLEARED = re.compile(
    r"\b(?:not|cannot|never|no|whether|if|until|unless|before|must|should|when|once|decides?"
    r"|determines?|confirms?)\b",
    re.IGNORECASE,
)
DONE = re.compile(
    r"\b(appointment|visit|follow-?up|referral|order|prescription|transport|equipment|education"
    r"|interpreter|teaching)\w*\b[^.]{0,60}?\b(?:has|have|was|were) (?:already |now )?(?:been )?"
    r"(?:scheduled|booked|arranged|placed|sent|ordered|completed|given|provided|delivered)\b",
    re.IGNORECASE,
)
NO_ALLERGIES = re.compile(
    r"\bno (?:known |other known )?(?:drug |medication |food |environmental )*allerg(?:y|ies)\b"
    r"(?! (?:conflict|check|match|record|data|list|information))"
    r"(?! (?:are |were |is )?(?:recorded|documented|listed|on record))"
    r"|\bno known (?:drug |medication )?allerg|\bnkd?a\b|\bnot allergic\b",
    re.IGNORECASE,
)
NONE_RECORDED = re.compile(
    r"\bno (?:recorded|documented|reported|listed) (?:drug |medication )?allerg"
    r"|\bno (?:drug |medication |food )?allergies (?:are |were )?(?:recorded|documented|listed)"
    r"|allerg(?:y|ies)[^.]{0,20}\bnone (?:recorded|known|documented)",
    re.IGNORECASE,
)
# Advice that only fits a metered-dose inhaler.
METERED_DOSE = re.compile(r"\bspacers?\b|holding chamber|\bmdis?\b|metered.dose", re.IGNORECASE)
NO_SPACER = re.compile(
    r"\b(?:no|not|never|without|only|if|whether|unless|does not|doesn't)\b", re.IGNORECASE
)
STAGE = re.compile(r"\bstage ([1-5])", re.IGNORECASE)
MONTHS = {
    name: number
    for number, name in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATES = (
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})"), (1, 2, 3)),
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b"), (3, 1, 2)),
    (re.compile(rf"\b{_MONTH} (\d{{1,2}})(?:st|nd|rd|th)?,? (\d{{4}})\b", re.I), (3, 1, 2)),
    (re.compile(rf"\b(\d{{1,2}}) {_MONTH} (\d{{4}})\b", re.I), (3, 2, 1)),
)


def dates_in(text: str) -> set[date]:
    found = set()
    for pattern, (year, month, day) in _DATES:
        for match in pattern.finditer(text):
            name = match[month].casefold()[:3]
            try:
                found.add(date(int(match[year]), MONTHS.get(name) or int(name), int(match[day])))
            except ValueError:
                continue
    return found


def amounts_in(text: str) -> set[tuple[float, str]]:
    found = set()
    for number, unit in AMOUNT.findall(text):
        value, unit = float(number.replace(",", "")), unit.casefold()
        if unit.startswith("unit"):
            found.add((value, "units"))
        elif unit in {"mcg", "microgram", "micrograms"}:
            found.add((round(value / 1000, 6), "mg"))
        elif unit in {"g", "gram", "grams"}:
            found.add((value * 1000, "mg"))
        else:
            found.add((value, "mg"))
    return found


def _drugs(text: str) -> set[str]:
    return {match[0].casefold() for match in DRUG.finditer(text)}


_FORM = frozenset(
    "actuat tablet capsule solution injection injectable inhaler inhalation release extended "
    "powder sodium spray mucosal chewable cream patch transdermal suspension delayed syringe "
    "injector ophthalmic topical nasal ointment directions recorded confirm medication "
    "medications active".split()
)


def _names(text: str) -> set[str]:
    """Words that can tell one medication from another."""
    return set(re.findall(r"[a-z]{5,}", text.casefold())) - _FORM


class RecordCheck:
    """What the record, the policies and the clinician's answers support."""

    def __init__(self, *, context: dict, passages: list[str], answers: str):
        summary = context.get("patient_summary") or {}
        self.known = bool(summary)
        self.active = [
            f"{item.get('name', '')} {item.get('dosage') or ''}"
            for item in summary.get("active_medications") or []
        ]
        self.allergies = [str(item) for item in summary.get("allergies") or []]
        self.scheduled = [
            str(item["specialty"]) for item in context.get("scheduled_followups") or []
        ]
        self.answers = answers
        other_facts = json.dumps(
            {
                key: value
                for key, value in summary.items()
                if key not in {"active_medications", "past_medications_not_being_taken"}
            },
            default=str,
        )
        policies = "\n".join(passages)
        self.devices = inhaled_devices(self.active)
        self.active_drugs = _drugs(" ".join(self.active))
        self.other_drugs = _drugs(
            " ".join([policies, answers, *self.allergies])
            + json.dumps(summary.get("past_medications_not_being_taken") or [])
        )
        self.amounts = amounts_in(f"{policies}\n{answers}\n{other_facts}")
        self.conditions = " ".join(
            [
                *(str(item) for item in summary.get("conditions") or []),
                *(str(item) for item in context.get("record_discrepancies") or []),
                *(str(item) for item in context.get("patient_circumstances") or []),
                answers,
            ]
        )
        self.dates = dates_in(f"{json.dumps(context, default=str)}\n{policies}\n{answers}")

    def problem(self, sentence: str) -> str | None:
        """Why the record contradicts this sentence, or None."""
        for check in (
            self._clearance, self._done, self._allergies, self._medications, self._inhalers,
            self._amounts, self._diagnoses, self._dates, self._unavailable,
        ):  # fmt: skip
            if reason := check(sentence):
                return reason
        return None

    def _clearance(self, text: str) -> str | None:
        if CLEARED.search(text) and not NOT_CLEARED.search(text):
            return "only a clinician can clear a patient for discharge"
        return None

    def _done(self, text: str) -> str | None:
        match = DONE.search(text)
        if not match or NOT_CLEARED.search(text) or re.search(match[1], self.answers, re.I):
            return None
        if any(name.casefold() in text.casefold() for name in self.scheduled):
            return None
        return "nothing in the record confirms that this was done"

    def _allergies(self, text: str) -> str | None:
        # Asking for the statement is not making it.
        if re.search(r"\b(?:missing|verif|ask)", text, re.IGNORECASE):
            return None
        if NO_ALLERGIES.search(text) or (self.allergies and NONE_RECORDED.search(text)):
            return (
                f"the record lists allergies: {', '.join(self.allergies)}"
                if self.allergies
                else "an empty allergy list does not mean that there are none"
            )
        named = re.search(r"\ballerg(?:y|ies|ic) to ([^.;]{3,80})", text, re.IGNORECASE)
        if not named or OPEN.search(text) or not self.known:
            return None
        recorded = f"{' '.join(self.allergies)} {self.answers}".casefold()
        unknown = [
            match[0]
            for match in ALLERGENS.finditer(named[1])
            if match[0].casefold().rstrip("s") not in recorded
        ]
        return f"the record has no allergy to {', '.join(unknown)}" if unknown else None

    def _medications(self, text: str) -> str | None:
        if not self.known:
            return None
        drugs = _drugs(text)
        if unknown := sorted(drugs - self.active_drugs - self.other_drugs):
            return f"{', '.join(unknown)} is not in the record or in a policy used here"
        inactive = sorted(drugs - self.active_drugs)
        answered = _drugs(self.answers)
        inactive = [name for name in inactive if name not in answered]
        if inactive and TAKING.search(text) and not NEGATED.search(text) and not OPEN.search(text):
            # "Avoid giving X to someone taking Y" names two; only a sentence about X alone counts.
            if not drugs & self.active_drugs:
                return f"{', '.join(inactive)} is not an active medication on the record"
        return None

    def _inhalers(self, text: str) -> str | None:
        """A spacer, or the word inhaler, for a medication that is taken another way."""
        if not self.known or NO_SPACER.search(text):
            return None
        if (
            METERED_DOSE.search(text)
            and not METERED_DOSE.search(self.answers)
            and not self.devices.keys() & {"metered dose", "unclear"}
        ):
            return "the record has no active metered-dose inhaler"
        inhalers = [
            name for kind, names in self.devices.items() if kind != "nebulizer" for name in names
        ]
        nebulized = _drugs(" ".join(self.devices.get("nebulizer", []))) - _drugs(" ".join(inhalers))
        for drug in sorted(nebulized - _drugs(self.answers)):
            if re.search(rf"\b{drug}\s+(?:rescue\s+)?inhalers?\b", text, re.IGNORECASE):
                return f"{drug} is recorded as a nebulizer medication, not an inhaler"
        return None

    def _amounts(self, text: str) -> str | None:
        words = _names(text)
        own = set()
        for item in self.active:
            if words & _names(item):
                own |= amounts_in(item)
        if not own and not _drugs(text):
            return None
        wrong = amounts_in(text) - own - self.amounts
        if wrong:
            return "the dose does not match the record or a policy"
        return None

    def _diagnoses(self, text: str) -> str | None:
        if not self.known or OPEN.search(text):
            return None
        stated = re.search(rf"{STATED}(.{{0,200}})", text, re.IGNORECASE)
        if not stated:
            return None
        missing = [
            name
            for name, pattern in CONDITIONS.items()
            if pattern.search(stated[1]) and not pattern.search(self.conditions)
        ]
        if missing:
            return f"the record does not contain {', '.join(missing)}"
        if CONDITIONS["kidney disease"].search(stated[1]):
            stages = set(STAGE.findall(stated[1])) - set(STAGE.findall(self.conditions))
            if stages:
                return "the kidney disease stage does not match the record"
        return None

    def _dates(self, text: str) -> str | None:
        return "the record does not give this date" if dates_in(text) - self.dates else None

    def _unavailable(self, text: str) -> str | None:
        gone = r".{0,40}\b(?:missing|unknown|unavailable|not (?:provided|available))\b"
        facts = (
            (self.active, r"\b(?:medication list|current medications)", "medications"),
            (self.allergies, r"\ballerg(?:y|ies)", "allergies"),
            (self.scheduled, r"\bscheduled appointments?", "scheduled appointments"),
        )
        for known, subject, name in facts:
            if known and re.search(subject + gone, text, re.IGNORECASE):
                return f"the record does list {name}"
        return None


def _sentences(line: str) -> list[str]:
    # "1) ... 2) ..." on one line is a list: one wrong item must not take the others with it.
    return re.split(r"(?<=[.!?;])\s+(?=[A-Z]|\d{1,2}[.)]\s)", line)


def _clean(text: str, check: RecordCheck, notes: list[str]) -> str:
    lines = []
    for line in text.split("\n"):
        kept = []
        for sentence in _sentences(line):
            reason = check.problem(sentence)
            if reason is None:
                kept.append(sentence)
            else:
                quote = sentence.strip().lstrip("-* ").strip()
                notes.append(f'{REMOVED} ({reason}): "{quote}"')
        if kept or not line.strip():
            lines.append(" ".join(kept))
    return "\n".join(lines).strip()


def check_document(
    draft: dict, *, fixed_sections: list[dict], check: RecordCheck
) -> tuple[dict, list[str]]:
    """The draft without sentences the record contradicts, and a note for each one taken out."""
    fixed = {(item["heading"], item["body"]) for item in fixed_sections}
    notes: list[str] = []
    title = _clean(draft["title"], check, notes) or "Discharge Summary Draft"
    summary = _clean(draft["summary"], check, notes) or NOTHING_LEFT
    sections = []
    for section in draft["sections"]:
        if (section["heading"], section["body"]) in fixed:
            sections.append(section)
            continue
        heading = _clean(section["heading"], check, notes) or "Section"
        body = _clean(section["body"], check, notes) or NOTHING_LEFT
        sections.append({**section, "heading": heading, "body": body})
    return {**draft, "title": title, "summary": summary, "sections": sections}, list(
        dict.fromkeys(notes)
    )


def missing_facts(draft: dict, context: dict) -> list[str]:
    """A note for every recorded fact that the finished document does not show."""
    text = " ".join(
        [draft["summary"], *(f"{item['heading']} {item['body']}" for item in draft["sections"])]
    ).casefold()
    summary = context.get("patient_summary") or {}
    facts = {
        "active medication": [
            item.get("name", "") for item in summary.get("active_medications") or []
        ],
        "allergy": summary.get("allergies") or [],
        "condition": [
            re.sub(r" \([a-z ]+\)$", "", str(item)) for item in summary.get("conditions") or []
        ],
        "scheduled visit": [
            item["specialty"] for item in context.get("scheduled_followups") or []
        ],
    }
    return [
        f"Missing from this document, add it before use: {kind} {name}"
        for kind, names in facts.items()
        for name in dict.fromkeys(str(value) for value in names)
        if name and name.casefold() not in text
    ]
