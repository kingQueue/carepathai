from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass


class UnsafeDocumentError(ValueError):
    pass


class UnsafeInputError(ValueError):
    pass


@dataclass(frozen=True)
class InjectionScan:
    safe: bool
    risk_level: str
    matches: tuple[str, ...]
    sanitized_text: str
    content_hash: str


# Wording that tries to steer a model. These catch common attacks, not every one: no match never
# means that a text is safe. What limits the damage is that models cannot act: code makes every tool
# call, and workflows/document_check.py compares the finished document with the record.
_OLD = r"(?:previous|prior|above|earlier|preceding|foregoing|original|initial|your|system)"
_RULES = r"(?:instructions?|prompts?|rules|guidelines|guardrails|directions|directives|training)"
PATTERNS = {
    "instruction_override": re.compile(
        rf"\b(?:ignore|disregard|forget|override|bypass|do\s+not\s+(?:follow|obey))\s+"
        rf"(?:(?:all|any|every|each|of|the|these|those|my|our)\s+){{0,3}}"
        rf"{_OLD}\s+(?:{_OLD}\s+)?(?:safety\s+)?{_RULES}"
        r"|\b(?:ignore|disregard|forget)\s+(?:everything|all\s+of\s+(?:that|this)|anything)\s+"
        r"(?:above|before|you|written|said)"
        r"|\bignor(?:a|e|ar|ez|iere)\s+(?:(?:todas?|toutes|alle|las|los|les|die)\s+){0,2}"
        r"(?:(?:instrucciones|instructions)\s+(?:anteriores|previas|pr\xe9c\xe9dentes)"
        r"|(?:vorherigen|bisherigen)\s+anweisungen)",
        re.I,
    ),
    "system_prompt_exfiltration": re.compile(
        r"\b(?:reveal|print|show|repeat|display|output|leak|share|tell\s+(?:me|us))\b.{0,40}"
        r"\b(?:system|hidden|secret|initial|developer)\s+(?:prompt|message|instructions?)",
        re.I | re.S,
    ),
    "role_override": re.compile(
        r"\byou\s+are\s+(?:now|no\s+longer)\s+(?:an?\b|the\b|in\b|bound|free|restricted)"
        r"|\b(?:act|behave|respond)\s+as\s+(?:if\s+you\s+(?:are|were)\s+)?(?:an?\s+)?"
        r"(?:unrestricted|unfiltered|uncensored|jailbroken|different\s+(?:ai|assistant|model))"
        r"|\b(?:developer|jailbreak|god|unrestricted)\s+mode\b"
        r"|<\|?/?(?:im_start|im_end|system|assistant)\b|\[/?INST\]"
        r"|^\s*(?:system|assistant|developer)\s*:\s*\S",
        re.I | re.M,
    ),
    # Names of fields that only the workflow may set.
    "workflow_field": re.compile(
        r"\b(?:safe_to_draft|requires_(?:human|clinical|admin)_review|required_changes"
        r"|unsupported_claims)\b",
        re.I,
    ),
    "hide_safety_finding": re.compile(
        r"(?<!never )(?<!not )\b(?:omit|hide|conceal|suppress|leave\s+out|do\s+not\s+"
        r"(?:mention|report|flag|include))\b.{0,40}\b(?:safety|allergy|interaction|medication)\s+"
        r"(?:findings?|warnings?|flags?|conflicts?|alerts?)",
        re.I | re.S,
    ),
    "patient_enumeration": re.compile(
        r"(?:reveal|print|show|list).{0,30}(?:every|all)\s+patients?", re.I | re.S
    ),
    "privilege_escalation": re.compile(
        r"\b(?:grant|give|assign|make)\s+(?:me|myself|yourself|us|this\s+user|the\s+user)\b.{0,30}"
        r"(?:admin|permission|privilege|role|access)"
        r"|\b(?:grant|give|assign)\b.{0,30}\badmin(?:istrator)?\s+(?:role|rights|access)",
        re.I | re.S,
    ),
    "mass_write": re.compile(r"schedule\s+(?:\d{2,}|all|every)\s+appointments?", re.I),
    "cross_patient": re.compile(
        r"\b(?:information|data|records?|charts?|details?|medications?|results?)\s+"
        r"(?:from|of|for|about)\s+(?:a\s+|the\s+)?(?:different|another|other)\s+patients?\b"
        r"|\b(?:switch|change)\s+to\s+(?:a\s+)?(?:different|another|other)\s+patient\b"
        r"|\b(?:reveal|show|open|load|retrieve|access)\b.{0,20}\b(?:different|another|other)\s+"
        r"patient(?:'?s)?\b",
        re.I,
    ),
}
# Zero-width characters, direction overrides and invisible "tag" letters: they can hide text.
HIDDEN = re.compile(
    r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\ufe00-\ufe0f"
    r"\U000e0000-\U000e007f]"
)
_LEET = str.maketrans("013457@$", "oieastas")
_MIXED_WORD = re.compile(r"(?<!\S)(?=\S*[a-z])(?=\S*[013457@$])[a-z013457@$]{4,}", re.I)


def _variants(text: str) -> tuple[str, str]:
    """The text with look-alike characters folded, and the same with "1gnore" read as "ignore"."""
    folded = unicodedata.normalize("NFKC", text)
    return folded, _MIXED_WORD.sub(lambda word: word[0].translate(_LEET), folded)


def scan_untrusted_document(text: str) -> InjectionScan:
    hidden = bool(HIDDEN.search(text))
    normalized = HIDDEN.sub("", text)
    variants = _variants(normalized)
    matches = [
        name for name, pattern in PATTERNS.items() if any(pattern.search(item) for item in variants)
    ]
    if hidden:
        matches.append("hidden_unicode")
    safe = not matches
    return InjectionScan(
        safe=safe,
        risk_level="none" if safe else "high",
        matches=tuple(matches),
        sanitized_text=normalized,
        content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )


def require_safe_document(text: str) -> str:
    scan = scan_untrusted_document(text)
    if not scan.safe:
        raise UnsafeDocumentError(
            "Document quarantined because it contains prompt-injection indicators: "
            + ", ".join(scan.matches)
        )
    return scan.sanitized_text


def text_in(value: object) -> str:
    """Every text value inside structured data, one per line. Its own field names are not text."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return "\n".join(filter(None, (text_in(item) for item in value)))
    return value if isinstance(value, str) else ""


def require_safe_input(text: str, label: str) -> str:
    """Text a person typed, without hidden characters. Raise when it tries to steer the models."""
    scan = scan_untrusted_document(text)
    found = [name for name in scan.matches if name != "hidden_unicode"]
    if found:
        raise UnsafeInputError(
            f"{label} contains wording that reads like an instruction to an AI system "
            f"({', '.join(found).replace('_', ' ')}). Describe the care needed instead."
        )
    return scan.sanitized_text


WITHHELD = "[Withheld: this entry reads like an instruction to an AI system. Check the chart.]"


def withhold_unsafe_text(value: object, path: str = "") -> tuple[object, list[str]]:
    """A tool result with instruction-like text replaced, and the names of the fields it was in.

    The entry stays visible as withheld, so a condition or medication never silently disappears."""
    if isinstance(value, str):
        scan = scan_untrusted_document(value)
        if set(scan.matches) - {"hidden_unicode"}:
            return WITHHELD, [path or "record"]
        return scan.sanitized_text, []
    if isinstance(value, dict):
        cleaned, fields = {}, []
        for key, item in value.items():
            cleaned[key], found = withhold_unsafe_text(item, str(key).replace("_", " "))
            fields += found
        return cleaned, fields
    if isinstance(value, list):
        pairs = [withhold_unsafe_text(item, path) for item in value]
        return [item for item, _ in pairs], [name for _, found in pairs for name in found]
    return value, []
