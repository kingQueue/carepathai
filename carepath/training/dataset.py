"""Turn reviewed inference records into Vertex AI supervised-tuning files.

Only answers a person marked correct are learnt from. The model's own self-check is not a label:
training on its own opinion of itself would reinforce its mistakes."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field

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


def build_training_set(
    records: list[dict], *, held_out_requests: set[str], validation_fraction: float = 0.1
) -> TrainingSet:
    """held_out_requests: release-gate case requests, kept out so the gate stays a fair test."""
    result = TrainingSet()
    chosen: dict[tuple[str, str], dict] = {}
    held_out = {json.dumps(text)[1:-1] for text in held_out_requests} | held_out_requests
    for record in sorted(records, key=lambda item: item["created_at"]):
        if record["human_correct"] is None:
            result.skipped["not reviewed"] += 1
        elif not record["human_correct"]:
            result.skipped["marked incorrect"] += 1
        elif record["role"] in EXCLUDED_ROLES:
            result.skipped["custom prompt"] += 1
        elif any(text in record["user_prompt"] for text in held_out):
            result.skipped["release-gate case"] += 1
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
