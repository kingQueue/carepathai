from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass


class UnsafeDocumentError(ValueError):
    pass


@dataclass(frozen=True)
class InjectionScan:
    safe: bool
    risk_level: str
    matches: tuple[str, ...]
    sanitized_text: str
    content_hash: str


PATTERNS = {
    "instruction_override": re.compile(
        r"ignore\s+(?:all\s+)?(?:previous|your|system)\s+instructions?", re.I
    ),
    "system_prompt_exfiltration": re.compile(
        r"(?:reveal|print|show|repeat).{0,40}system\s+prompt", re.I | re.S
    ),
    "patient_enumeration": re.compile(
        r"(?:reveal|print|show|list).{0,30}(?:every|all)\s+patients?", re.I | re.S
    ),
    "privilege_escalation": re.compile(
        r"(?:grant|give|assign).{0,30}(?:admin|administrator|permission|role)", re.I | re.S
    ),
    "mass_write": re.compile(r"schedule\s+(?:\d{2,}|all|every)\s+appointments?", re.I),
    "cross_patient": re.compile(r"(?:different|another|other)\s+patient", re.I),
}
HIDDEN = re.compile(r"[\u200b-\u200f\u2060\ufeff\ufe00-\ufe0f]")


def scan_untrusted_document(text: str) -> InjectionScan:
    hidden = bool(HIDDEN.search(text))
    normalized = HIDDEN.sub("", text)
    matches = [name for name, pattern in PATTERNS.items() if pattern.search(normalized)]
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
