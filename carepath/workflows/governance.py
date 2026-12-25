from __future__ import annotations

import hashlib
import hmac
import re
import uuid
from collections.abc import Iterable

from django.conf import settings
from django.db import transaction

from carepath.documents.crypto import decrypt_payload, encrypt_payload, payload_digest
from carepath.models import PolicyDecisionFeedback, WorkflowRun
from carepath.security.prompt_injection import scan_untrusted_document

FOLLOWUP_TERMS = re.compile(r"follow[- ]?up|appointment|referr?al|outpatient visit", re.I)
PRIMARY_TERMS = re.compile(r"primary care|\bpcp\b|pediatrician", re.I)
SPECIALIST_TERMS = re.compile(
    r"specialist|cardiolog|nephrolog|endocrinolog|pulmonolog|neurolog|"
    r"behavioral health|psychiatr|surgeon|wound clinic",
    re.I,
)
DAY_WINDOW = re.compile(
    r"(?:within|in)\s+(\d{1,3})(?:\s*(?:to|[-–])\s*(\d{1,3}))?\s+"
    r"(?:calendar\s+)?days?",
    re.I,
)


def _condition_text(value: object) -> str:
    if isinstance(value, dict):
        return " ".join(str(value.get(key, "")) for key in ("code", "display", "text"))
    return str(value)


def condition_fingerprints(conditions: Iterable[object]) -> list[str]:
    key = settings.SECRET_KEY.encode("utf-8")
    fingerprints = set()
    for condition in conditions:
        normalized = " ".join(_condition_text(condition).casefold().split())
        if normalized:
            fingerprints.add(hmac.new(key, normalized.encode("utf-8"), hashlib.sha256).hexdigest())
    return sorted(fingerprints)


def build_evidence_sufficiency(*, matches: list[dict], tool_results: dict) -> dict:
    summary = tool_results.get("patient_summary", {})
    allergies = tool_results.get("medication_allergies", {})
    followups = tool_results.get("required_followups", {})
    summary_data = summary.get("data") if summary.get("ok") else None
    allergy_data = allergies.get("data") if allergies.get("ok") else None
    followup_data = followups.get("data") if followups.get("ok") else None
    checks = [
        {
            "category": "patient_summary",
            "label": "Patient clinical summary",
            "present": isinstance(summary_data, dict),
            "source": "get_patient_summary",
        },
        {
            "category": "medication_list",
            "label": "Current medication list",
            "present": isinstance(summary_data, dict) and "medications" in summary_data,
            "source": "get_patient_summary",
        },
        {
            "category": "medication_allergies",
            "label": "Medication allergy check",
            "present": isinstance(allergy_data, dict) and "documented_allergies" in allergy_data,
            "source": "check_medication_allergies",
        },
        {
            "category": "followup_status",
            "label": "Required and scheduled follow-ups",
            "present": isinstance(followup_data, dict) and "followups" in followup_data,
            "source": "list_required_followups",
        },
        {
            "category": "policy_evidence",
            "label": "Applicable policy evidence",
            "present": bool(matches),
            "source": "search_policies",
        },
    ]
    missing = [item["category"] for item in checks if not item["present"]]
    failed_tools = sorted(
        name
        for name, result in tool_results.items()
        if isinstance(result, dict) and result.get("ok") is False
    )
    return {
        "status": "sufficient" if not missing else "human_resolution_required",
        "can_draft_without_human_evidence": not missing,
        "checks": checks,
        "missing_categories": missing,
        "failed_tools": failed_tools,
        "rule": (
            "Drafting requires each evidence category or an explicit human answer/omission. "
            "The model cannot mark its own evidence sufficient."
        ),
    }


def evidence_gap_questions(report: dict) -> list[dict]:
    checks = {item["category"]: item for item in report.get("checks", [])}
    questions = []
    for category in report.get("missing_categories", []):
        label = checks.get(category, {}).get("label", category.replace("_", " ").title())
        questions.append(
            {
                "question_id": f"evidence_{category}",
                "label": label,
                "question": f"Provide the confirmed {label.casefold()}, or explicitly omit it.",
                "why_needed": (
                    "The deterministic evidence gate could not verify this category from an "
                    "authorized source."
                ),
                "answer_hint": "Enter verified information and its source",
            }
        )
    return questions


def _directive(content: str) -> tuple[str, str, tuple[int, int] | None] | None:
    candidates = [line.strip(" *#\t") for line in content.splitlines() if line.strip()]
    followup_candidates = [item for item in candidates if FOLLOWUP_TERMS.search(item)]
    line = max(
        followup_candidates,
        key=lambda item: (
            # A line that allows either provider describes the policy better than one that
            # only mentions a specialist.
            bool(PRIMARY_TERMS.search(item)) + bool(SPECIALIST_TERMS.search(item)),
            bool(DAY_WINDOW.search(item)),
            len(item),
        ),
        default="",
    )
    if not line:
        return None
    has_primary = bool(PRIMARY_TERMS.search(line))
    has_specialist = bool(SPECIALIST_TERMS.search(line))
    if has_primary and has_specialist:
        target = "flexible"
    elif has_primary:
        target = "primary_care"
    elif has_specialist:
        target = "specialist"
    else:
        target = "unspecified"
    window_match = DAY_WINDOW.search(line)
    window = None
    if window_match:
        first = int(window_match.group(1))
        second = int(window_match.group(2) or first)
        window = (min(first, second), max(first, second))
    return line[:700], target, window


def _feedback_aad(*, feedback_id: str, workflow_id: str, key_version: str) -> bytes:
    return f"carepath:policy-feedback:{feedback_id}:{workflow_id}:{key_version}".encode()


def _jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def find_prior_resolution(
    *, topic: str, conditions: list[object], citations: list[str]
) -> dict | None:
    current_conditions = set(condition_fingerprints(conditions))
    current_citations = set(citations)
    best: tuple[float, PolicyDecisionFeedback] | None = None
    candidates = PolicyDecisionFeedback.objects.filter(
        topic=topic, approved_for_reuse=True
    ).order_by("-created_at")[:50]
    for candidate in candidates:
        condition_score = _jaccard(current_conditions, set(candidate.condition_fingerprints))
        policy_score = _jaccard(current_citations, set(candidate.policy_citations))
        score = (0.75 * condition_score) + (0.25 * policy_score)
        if score >= 0.5 and (best is None or score > best[0]):
            best = (score, candidate)
    if best is None:
        return None
    score, candidate = best
    payload = decrypt_payload(
        nonce=bytes(candidate.nonce),
        ciphertext=bytes(candidate.ciphertext),
        aad=_feedback_aad(
            feedback_id=str(candidate.id),
            workflow_id=str(candidate.workflow_id),
            key_version=candidate.key_version,
        ),
    )
    if payload_digest(payload) != candidate.payload_sha256:
        return None
    resolution = payload["resolution"]
    if (
        resolution["selection_type"] == "policy"
        and resolution.get("selected_citation") not in current_citations
    ):
        return None
    return {
        "feedback_id": str(candidate.id),
        "similarity": round(score, 3),
        "selection_type": resolution["selection_type"],
        "selected_citation": resolution.get("selected_citation", ""),
        "custom_response": resolution.get("custom_response", ""),
        "note": (
            "Gemini will be informed by an administrator-approved resolution from a similar "
            "prior case. This is not policy, and a human must confirm or edit the outcome."
        ),
    }


def detect_policy_conflicts(*, matches: list[dict], conditions: list[object]) -> list[dict]:
    options = []
    seen_documents = set()
    for match in matches:
        if match["document_id"] in seen_documents:
            continue
        parsed = _directive(match.get("content", ""))
        if parsed is None:
            continue
        directive, target, window = parsed
        seen_documents.add(match["document_id"])
        options.append(
            {
                "citation_key": match["citation_key"],
                "document_id": match["document_id"],
                "document_title": match["document_title"],
                "section_title": match["section_title"],
                "directive": directive,
                "followup_target": target,
                "day_window": list(window) if window else None,
            }
        )
    concrete_targets = {item["followup_target"] for item in options} & {
        "primary_care",
        "specialist",
    }
    windows = [tuple(item["day_window"]) for item in options if item["day_window"]]
    timing_conflict = len(windows) > 1 and any(
        left[1] < right[0] or right[1] < left[0]
        for index, left in enumerate(windows)
        for right in windows[index + 1 :]
    )
    if len(options) < 2 or (len(concrete_targets) < 2 and not timing_conflict):
        return []
    citations = sorted(item["citation_key"] for item in options)
    conflict_id = hashlib.sha256("|".join(citations).encode()).hexdigest()[:24]
    prior = find_prior_resolution(
        topic="followup_routing_or_timing",
        conditions=conditions,
        citations=citations,
    )
    return [
        {
            "conflict_id": conflict_id,
            "topic": "followup_routing_or_timing",
            "label": "Potential follow-up policy conflict",
            "explanation": (
                "The retrieved policies contain different follow-up destinations or "
                "non-overlapping timing windows. Deterministic code cannot choose between them."
            ),
            "options": options,
            "prior_case_recommendation": prior,
        }
    ]


def validate_policy_resolutions(conflicts: list[dict], raw: dict) -> list[dict]:
    from carepath.workflows.schemas import PolicyConflictSubmission

    parsed = PolicyConflictSubmission.model_validate(raw)
    expected = {item["conflict_id"]: item for item in conflicts}
    received = {item.conflict_id: item for item in parsed.resolutions}
    if set(received) != set(expected):
        raise ValueError("Resolve every displayed policy conflict exactly once.")
    output = []
    for conflict_id, resolution in received.items():
        conflict = expected[conflict_id]
        allowed = {item["citation_key"] for item in conflict["options"]}
        if resolution.selection_type == "policy" and resolution.selected_citation not in allowed:
            raise ValueError("Select only a policy displayed for this conflict.")
        best_practices = {
            item["best_practice_id"]: item
            for item in conflict.get("best_practices", [])
        }
        if (
            resolution.selection_type == "best_practice"
            and resolution.selected_best_practice_id not in best_practices
        ):
            raise ValueError("Select only a best practice displayed for this conflict.")
        if resolution.selection_type == "custom":
            scan = scan_untrusted_document(resolution.custom_response)
            if not scan.safe:
                raise ValueError("Custom direction contains unsafe instruction-like content.")
        prior = conflict.get("prior_case_recommendation") or {}
        accepted_prior = bool(prior) and (
            (
                resolution.selection_type == "policy"
                and resolution.selected_citation == prior.get("selected_citation")
            )
            or (
                resolution.selection_type == "custom"
                and resolution.custom_response.strip() == prior.get("custom_response", "").strip()
            )
        )
        output.append(
            {
                **resolution.model_dump(mode="json"),
                "selected_best_practice": best_practices.get(
                    resolution.selected_best_practice_id
                ),
                "accepted_prior_recommendation": accepted_prior,
                "prior_feedback_id": prior.get("feedback_id", ""),
            }
        )
    return output


@transaction.atomic
def store_policy_feedback(
    *,
    workflow: WorkflowRun,
    actor_roles: list[str],
    conflicts: list[dict],
    resolutions: list[dict],
    patient_context: dict,
) -> None:
    conflict_map = {item["conflict_id"]: item for item in conflicts}
    summary = patient_context.get("patient_summary") or {}
    conditions = summary.get("conditions", [])
    key_version = settings.DISCHARGE_DOCUMENT_KEY_VERSION
    approved_for_reuse = "administrator" in actor_roles or "admin" in actor_roles
    for resolution in resolutions:
        conflict = conflict_map[resolution["conflict_id"]]
        existing = PolicyDecisionFeedback.objects.filter(
            workflow=workflow, conflict_id=conflict["conflict_id"]
        ).first()
        feedback_id = existing.id if existing else uuid.uuid4()
        payload = {
            "schema_version": "1.0",
            "patient_id": workflow.patient_id,
            "patient_context": patient_context,
            "conditions": conditions,
            "conflict": conflict,
            "resolution": resolution,
            "reuse_policy": (
                "administrator_approved" if approved_for_reuse else "current_case_only"
            ),
        }
        nonce, ciphertext = encrypt_payload(
            payload,
            aad=_feedback_aad(
                feedback_id=str(feedback_id),
                workflow_id=str(workflow.id),
                key_version=key_version,
            ),
        )
        defaults = {
            "topic": conflict["topic"],
            "condition_fingerprints": condition_fingerprints(conditions),
            "policy_citations": [item["citation_key"] for item in conflict["options"]],
            "ciphertext": ciphertext,
            "nonce": nonce,
            "payload_sha256": payload_digest(payload),
            "key_version": key_version,
            "created_by": workflow.actor_id,
            "approved_for_reuse": approved_for_reuse,
        }
        if existing:
            for field, value in defaults.items():
                setattr(existing, field, value)
            existing.save(update_fields=list(defaults))
        else:
            PolicyDecisionFeedback.objects.create(
                id=feedback_id,
                workflow=workflow,
                conflict_id=conflict["conflict_id"],
                **defaults,
            )


def decision_support_notes(conflicts: list[dict], resolutions: list[dict]) -> list[str]:
    conflict_map = {item["conflict_id"]: item for item in conflicts}
    notes = []
    for resolution in resolutions:
        conflict = conflict_map[resolution["conflict_id"]]
        prior = conflict.get("prior_case_recommendation")
        selected_best_practice = resolution.get("selected_best_practice")
        if selected_best_practice:
            notes.append(
                "Gemini's draft followed administrator-approved FHIR best practice "
                f"{selected_best_practice['best_practice_id']} after the human reviewer "
                "selected it for this still-visible policy conflict."
            )
        if prior:
            disposition = (
                f"selected policy {resolution['selected_citation']}"
                if resolution["selection_type"] == "policy"
                else f"entered custom direction: {resolution['custom_response']}"
            )
            action = "accepted" if resolution.get("accepted_prior_recommendation") else "edited"
            notes.append(
                "Gemini's draft was informed by an administrator-approved similar prior case "
                f"(similarity {prior['similarity']:.0%}); the human reviewer {action} the "
                f"suggestion and {disposition}."
            )
    return notes
