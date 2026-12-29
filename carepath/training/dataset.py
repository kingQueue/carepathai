"""Turn reviewed inference records into Vertex AI supervised-tuning files.

Only answers an administrator approved are learnt from, including the corrected ones. The model's
own self-check is not a label: training on its own opinion of itself would only
reinforce its mistakes."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from carepath.workflows.prompts import ROLE_PROMPTS

# Gemini 3.1 Flash-Lite supervised tuning, https://cloud.google.com/vertex-ai/generative-ai/pricing
TRAINING_USD_PER_MILLION_TOKENS = 3.0
# Google recommends at least 100 to 500 examples.
RECOMMENDED_EXAMPLES = 100
# Free-form prompts are a different task from the workflow roles.
EXCLUDED_ROLES = frozenset({"admin_custom_prompt"})


@dataclass
class TrainingSet:
    train: list[dict] = field(default_factory=list)
    validation: list[dict] = field(default_factory=list)
    roles: Counter = field(default_factory=Counter)
    skipped: Counter = field(default_factory=Counter)

    @property
    def examples(self) -> int:
        return len(self.train) + len(self.validation)

    def training_tokens(self, epochs: int) -> int:
        """Billed training tokens, estimated at 4 characters per token."""
        return sum(len(to_jsonl([row])) for row in self.train) // 4 * epochs

    def estimated_cost_usd(self, epochs: int) -> float:
        return self.training_tokens(epochs) / 1_000_000 * TRAINING_USD_PER_MILLION_TOKENS


def to_example(record: dict) -> dict:
    return {
        "systemInstruction": {"role": "system", "parts": [{"text": record["system_prompt"]}]},
        "contents": [
            {"role": "user", "parts": [{"text": record["user_prompt"]}]},
            {"role": "model", "parts": [{"text": record["output"]}]},
        ],
    }


def to_jsonl(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def is_validation(workflow_id: str, fraction: float) -> bool:
    """Split by workflow: its steps share text, so splitting them would leak answers."""
    digest = hashlib.sha256(f"validation:{workflow_id}".encode()).hexdigest()
    return int(digest[:8], 16) / 0xFFFFFFFF < fraction


@lru_cache(maxsize=1)
def _release_gate_cases() -> tuple[dict, ...]:
    folder = Path(settings.BASE_DIR) / "data" / "evaluations"
    return tuple(
        case
        for path in folder.rglob("cases.json")
        for case in json.loads(path.read_text(encoding="utf-8")).get("cases", [])
    )


def release_gate_requests() -> frozenset[str]:
    """Requests the release gate tests with. Training on them would make the gate unfair."""
    return frozenset(case["request"] for case in _release_gate_cases() if case.get("request"))


def release_gate_patients() -> frozenset[str]:
    """Patients the release gate tests with. Generated training runs leave them out."""
    return frozenset(case["patient_id"] for case in _release_gate_cases() if case.get("patient_id"))


def exclusion_reason(record: dict, held_out_requests) -> str:
    """Why this record is not training data, or "". Decides both what is uploaded and what is
    learnt from, so the bucket never holds answers the training run would skip."""
    if record["human_correct"] is None:
        return "not reviewed"
    if not record["human_correct"]:
        return "marked incorrect"
    # Records from before v1.2 have no such field; only the administrator could make those.
    if not record.get("approved_by_admin", True):
        return "not approved by an administrator"
    if record["role"] in EXCLUDED_ROLES:
        return "custom prompt"
    # The app no longer sends these instructions, so the answer teaches the model an old task.
    if record["system_prompt"] != ROLE_PROMPTS.get(record["role"]):
        return "outdated prompt"
    # The request appears in the prompt as JSON, so also look for its escaped form.
    if any(
        text in record["user_prompt"] or json.dumps(text)[1:-1] in record["user_prompt"]
        for text in held_out_requests
    ):
        return "release-gate case"
    return ""


def build_training_set(
    records: list[dict], *, held_out_requests, validation_fraction: float = 0.1
) -> TrainingSet:
    """held_out_requests: release-gate case requests, kept out so the gate stays a fair test."""
    result = TrainingSet()
    chosen: dict[tuple[str, str], dict] = {}
    for record in sorted(records, key=lambda item: item["created_at"]):
        reason = exclusion_reason(record, held_out_requests)
        if reason:
            result.skipped[reason] += 1
        else:
            key = (record["system_prompt"], record["user_prompt"])
            if key in chosen:
                result.skipped["duplicate prompt"] += 1
            chosen[key] = record  # the newest approved answer wins
    for record in chosen.values():
        held = is_validation(record["workflow_id"], validation_fraction)
        (result.validation if held else result.train).append(to_example(record))
        result.roles[record["role"]] += 1
    return result
