"""
Grounded generation service — Stage 6.

Pipeline:
  1. BM25 retrieval (packages.retrieval)
  2. Build prompt: instruction + passages + patient summary + JSON schema
  3. Call local Ollama (Gemma 4 by default) or optional Gemini API
  4. Parse + Pydantic-validate JSON output
  5. Reject any citation absent from retrieved context
  6. Controlled retry on invalid JSON (max 2 attempts)

Environment:
  MODEL_PROVIDER  — ollama (default), gemini, or offline
  OLLAMA_MODEL    — local model name (default: gemma4:31b)
  OLLAMA_BASE_URL — local Ollama server (default: http://127.0.0.1:11434)
  GEMINI_API_KEY  — required only when MODEL_PROVIDER=gemini
  GEMINI_MODEL    — optional Gemini model override

No FHIR types cross this boundary. BM25 citation keys are the only
citation format accepted; hallucinated references are rejected.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
import uuid
from typing import Any
from urllib.parse import urlparse

from django.conf import settings
from pydantic import ValidationError

from carepath.costs.optimization import deduplicate_evidence, get_embedding_cache
from carepath.generation.schemas import (
    GenerationOutput,
    GenerationRequest,
    GenerationResponse,
    RecommendedAction,
)
from packages.retrieval.service import get_retrieval_engine

logger = logging.getLogger(__name__)

DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"
DEFAULT_OLLAMA_MODEL = "gemma4:31b"
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"

# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

OUTPUT_SCHEMA_EXAMPLE = json.dumps(
    {
        "summary": "...",
        "recommended_actions": [
            {
                "action": "...",
                "reason": "...",
                "citations": ["[HVHS-DOC-001 §1.1]"],
            }
        ],
        "uncertainties": [],
        "requires_human_review": True,
    },
    indent=2,
)


def _build_prompt(
    *,
    instruction: str,
    patient_summary: str,
    passages: list[dict[str, Any]],
    citation_keys: list[str],
) -> str:
    passages_text = "\n\n".join(
        f"[Passage {i + 1} | citation: {p['citation_key']}]\n{p['content']}"
        for i, p in enumerate(passages)
    )

    allowed_keys_str = "\n".join(f"  - {k}" for k in citation_keys)

    return f"""You are a clinical decision-support assistant for HVHS.
Your role is to help clinicians — not to replace them. All output requires human approval.

## INSTRUCTION
{instruction}

## PATIENT SUMMARY
{patient_summary}

## RETRIEVED POLICY PASSAGES
{passages_text if passages_text else "(no passages retrieved — insufficient evidence)"}

## ALLOWED CITATION KEYS
You may ONLY cite passages from the list below. Any citation not on this list will be rejected.
{allowed_keys_str if allowed_keys_str else "(none — do not add any citations)"}

## OUTPUT FORMAT
Return ONLY valid JSON matching this schema exactly — no markdown fences, no preamble:
{OUTPUT_SCHEMA_EXAMPLE}

Rules:
- citations must be citation keys exactly as listed above (or empty list if no evidence)
- requires_human_review must always be true
- If passages are empty, set summary to explain lack of evidence, leave recommended_actions empty,
  add an uncertainty explaining the gap, and set requires_human_review to true
- Do NOT invent clinical facts; only use what is in the passages"""


# ---------------------------------------------------------------------------
# Gemini API call
# ---------------------------------------------------------------------------


def _call_gemini(prompt: str, api_key: str) -> str:
    """Call the Gemini generateContent REST API, return raw text."""
    model_name = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip()
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 1500,
            "responseMimeType": "application/json",
            "responseJsonSchema": GenerationOutput.model_json_schema(),
        },
    }

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model_name}:generateContent?key={api_key}"
    )
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        # The request URL is constructed from the fixed Google Gemini API origin.
        with urllib.request.urlopen(req, timeout=30) as resp:  # nosec B310
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Gemini API error {exc.code}: {body_text}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Gemini API connection failed: {exc}") from exc

    try:
        return payload["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as exc:
        raise RuntimeError(f"Unexpected Gemini response shape: {payload}") from exc


def _call_ollama(prompt: str, model_name: str, base_url: str) -> str:
    """Call a local Ollama model with the same Pydantic JSON schema."""
    parsed_base = urlparse(base_url)
    if parsed_base.scheme != "http" or parsed_base.hostname not in {
        "127.0.0.1",
        "localhost",
        "::1",
    }:
        raise RuntimeError("Ollama base URL must be a local loopback HTTP address.")
    body = {
        "model": model_name,
        "prompt": prompt,
        "stream": False,
        "format": GenerationOutput.model_json_schema(),
        "think": False,
        "keep_alive": "5m",
        "options": {"temperature": 0, "num_predict": 1500},
    }
    url = f"{base_url.rstrip('/')}/api/generate"
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=300) as response:  # nosec B310
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Ollama API error {exc.code}: {body_text}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(
            "Ollama connection failed. Start it with 'ollama serve' and verify "
            f"the model '{model_name}' is installed: {exc}"
        ) from exc

    try:
        return payload["response"]
    except KeyError as exc:
        raise RuntimeError(f"Unexpected Ollama response shape: {payload}") from exc


# ---------------------------------------------------------------------------
# Citation validation
# ---------------------------------------------------------------------------


def _validate_citations(output: GenerationOutput, allowed: set[str]) -> list[str]:
    """Return a list of citation strings that are NOT in the allowed set."""
    bad: list[str] = []
    for action in output.recommended_actions:
        for cit in action.citations:
            if cit not in allowed:
                bad.append(cit)
    return bad


# ---------------------------------------------------------------------------
# No-evidence fallback (when retrieval returns nothing)
# ---------------------------------------------------------------------------


def _no_evidence_output(query: str) -> GenerationOutput:
    return GenerationOutput(
        summary=(
            "Insufficient evidence: no relevant policy passages were retrieved "
            f"for the query '{query}'. A clinician must consult HVHS policy directly."
        ),
        recommended_actions=[],
        uncertainties=[
            f"No policy passages matched the query: '{query}'. "
            "Cannot generate evidence-based recommendations without retrieved context."
        ],
        requires_human_review=True,
    )


# ---------------------------------------------------------------------------
# No-API-key fallback (dev / test mode)
# ---------------------------------------------------------------------------


def _offline_output(passages: list[dict[str, Any]], citation_keys: list[str]) -> GenerationOutput:
    """Deterministic structured response used when offline mode is selected."""
    if not passages:
        return _no_evidence_output("(offline mode)")

    actions = [
        RecommendedAction(
            action="Review retrieved policy passages before discharge.",
            reason=(
                "The model provider is running in explicit offline mode. "
                "Retrieved passages are attached for clinician review."
            ),
            citations=citation_keys[:3],
        )
    ]
    return GenerationOutput(
        summary=(
            "[OFFLINE MODE — no model call made] "
            f"{len(passages)} policy passages were retrieved. "
            "Configure Ollama or Gemini for grounded AI generation."
        ),
        recommended_actions=actions,
        uncertainties=[
            "No model call was made because the selected provider is unavailable or offline.",
            "Clinician must review retrieved passages manually.",
        ],
        requires_human_review=True,
    )


# ---------------------------------------------------------------------------
# Main service entry point
# ---------------------------------------------------------------------------


def run_grounded_generation(request: GenerationRequest) -> GenerationResponse:
    """
    Full pipeline: retrieve → prompt → model → validate → return.

    Raises ValueError with a user-facing message on:
      - bad citations (not in context)
      - model returning invalid JSON after 2 attempts
    """
    request_id = str(uuid.uuid4())

    # 1. Retrieval
    engine = get_retrieval_engine()
    get_embedding_cache().embed(request.query)
    results = engine.search(
        query=request.query,
        top_k=min(request.top_k, settings.COST_MAX_RETRIEVED_CHUNKS),
    )

    passages = [
        {
            "citation_key": r.chunk.citation_key,
            "content": r.chunk.content,
            "section_title": r.chunk.section_title,
            "document_title": r.chunk.document_title,
            "score": r.score,
        }
        for r in results
    ]
    passages = deduplicate_evidence(passages, limit=settings.COST_MAX_RETRIEVED_CHUNKS)
    # Multiple chunks can share one section-level citation. Keep the public
    # allow-list stable and concise without discarding any retrieved passage.
    citation_keys = list(dict.fromkeys(p["citation_key"] for p in passages))
    allowed_citation_set = set(citation_keys)

    # 2. No-evidence short-circuit
    if not passages:
        logger.warning(
            "generate[%s]: no passages retrieved for query=%r", request_id, request.query
        )
        output = _no_evidence_output(request.query)
        return GenerationResponse(
            request_id=request_id,
            model_used="none (no evidence)",
            retrieval_count=0,
            retrieved_citation_keys=[],
            output=output,
            generation_attempts=0,
        )

    # 3. Choose a provider. Ollama stays local and needs no API key.
    provider = os.environ.get("MODEL_PROVIDER", "ollama").strip().lower()
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if provider == "offline" or (provider == "gemini" and not api_key):
        reason = "MODEL_PROVIDER=offline" if provider == "offline" else "GEMINI_API_KEY not set"
        logger.warning("generate[%s]: %s — running offline", request_id, reason)
        output = _offline_output(passages, citation_keys)
        return GenerationResponse(
            request_id=request_id,
            model_used="offline",
            retrieval_count=len(passages),
            retrieved_citation_keys=citation_keys,
            output=output,
            generation_attempts=0,
        )

    if provider not in {"ollama", "gemini"}:
        raise RuntimeError(
            f"Unsupported MODEL_PROVIDER '{provider}'. Use ollama, gemini, or offline."
        )

    if provider == "ollama":
        model_name = os.environ.get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL).strip()
        base_url = os.environ.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_BASE_URL).strip()
        model_used = f"ollama/{model_name}"
    else:
        model_name = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip()
        base_url = ""
        model_used = model_name

    # 4. Build prompt
    prompt = _build_prompt(
        instruction=request.instruction,
        patient_summary=request.patient_summary,
        passages=passages,
        citation_keys=citation_keys,
    )

    # 5. Model call with retry (max 2 attempts)
    attempts = 0
    last_error: str = ""
    output: GenerationOutput | None = None

    for attempt in range(1, 3):
        attempts = attempt
        try:
            if provider == "ollama":
                raw_text = _call_ollama(prompt, model_name, base_url)
            else:
                raw_text = _call_gemini(prompt, api_key)
            # Strip markdown fences if model ignores responseMimeType
            stripped = raw_text.strip()
            if stripped.startswith("```"):
                stripped = "\n".join(stripped.split("\n")[1:])
                stripped = stripped.rsplit("```", 1)[0].strip()

            parsed = json.loads(stripped)
            output = GenerationOutput.model_validate(parsed)

            # 6. Citation grounding check
            bad_cits = _validate_citations(output, allowed_citation_set)
            if bad_cits:
                last_error = (
                    f"Model returned citations not present in retrieved context: {bad_cits}. "
                    "Retrying with stricter instruction."
                )
                logger.warning(
                    "generate[%s] attempt %d: bad citations %s", request_id, attempt, bad_cits
                )
                # Inject a corrective note into prompt for retry
                prompt += (
                    "\n\nPREVIOUS ATTEMPT REJECTED: "
                    f"Citations {bad_cits} are not in the allowed list. "
                    "Only use citation keys from the ALLOWED CITATION KEYS section."
                )
                output = None
                continue

            break  # success

        except (json.JSONDecodeError, ValidationError) as exc:
            last_error = str(exc)
            logger.warning(
                "generate[%s] attempt %d: parse/validation error: %s", request_id, attempt, exc
            )
            prompt += (
                "\n\nPREVIOUS ATTEMPT FAILED: Output was not valid JSON matching "
                "the required schema. "
                "Return ONLY the raw JSON object, no markdown, no explanation."
            )

    if output is None:
        raise ValueError(
            f"Model failed to produce valid, grounded JSON after {attempts} attempts. "
            f"Last error: {last_error}"
        )

    return GenerationResponse(
        request_id=request_id,
        model_used=model_used,
        retrieval_count=len(passages),
        retrieved_citation_keys=citation_keys,
        output=output,
        generation_attempts=attempts,
    )
