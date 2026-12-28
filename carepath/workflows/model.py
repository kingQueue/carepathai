from __future__ import annotations

import http.client
import json
import logging
import os
import random
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Protocol, TypeVar
from urllib.parse import urlparse

from django.conf import settings
from pydantic import BaseModel, ValidationError

from carepath.costs.budget import estimate_tokens
from carepath.workflows.schemas import ModelUsage, RoleCallResult

logger = logging.getLogger("carepath.workflow.model")

OutputT = TypeVar("OutputT", bound=BaseModel)

# A failed model call puts the whole workflow into a final error state, so short outages (rate
# limits, overload, dropped connections) are retried. The window leaves room for one more try after
# a Gemini timeout, and none after the much longer Ollama one. Answers normally take 2 to 20 s.
GEMINI_TIMEOUT_SECONDS = 45
# An answer that reaches the limit is cut off, is not valid JSON and ends the workflow. The longest
# plans, for the patients with the most conditions and medications, came to about 1,800 tokens.
MAX_OUTPUT_TOKENS = 4000
MAX_ATTEMPTS = 3
RETRY_WINDOW_SECONDS = 60
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}

# VERTEX_MODEL may name the endpoint of a model tuned from the inference logs.
TUNED_ENDPOINT = re.compile(
    r"projects/[a-z0-9-]+/locations/(?P<location>[a-z0-9-]+)/endpoints/[0-9]+"
)

_GOOGLE_JSON_SCHEMA_KEYS = {
    "$id",
    "$defs",
    "$ref",
    "$anchor",
    "type",
    "format",
    "description",
    "enum",
    "items",
    "prefixItems",
    "anyOf",
    "oneOf",
    "properties",
    "required",
    "propertyOrdering",
}


# Set by code, never by a model: each of these is true in every valid answer. Gemini's schema
# subset cannot express that, and one "false" used to end the whole workflow.
ALWAYS_TRUE = {"requires_human_review", "requires_clinical_review", "requires_admin_review"}


def parse_role_output[OutputT: BaseModel](output_model: type[OutputT], raw: str) -> OutputT:
    def fix(value: object) -> object:
        if isinstance(value, dict):
            return {key: True if key in ALWAYS_TRUE else fix(item) for key, item in value.items()}
        return [fix(item) for item in value] if isinstance(value, list) else value

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return output_model.model_validate_json(raw)  # raises the usual validation error
    return output_model.model_validate(fix(parsed))


def google_response_json_schema(output_model: type[BaseModel]) -> dict:
    """Return the documented Vertex/Gemini JSON Schema subset.

    Pydantic emits validation keywords and presentation metadata that can make a
    nested Vertex schema exceed Gemini's schema-complexity limit. Send only the
    structural subset needed for generation; full validation still runs locally
    against the original Pydantic model.
    """

    def normalize(value: object, *, mapping_container: bool = False) -> object:
        if isinstance(value, list):
            return [normalize(item) for item in value]
        if not isinstance(value, dict):
            return value
        if mapping_container:
            return {key: normalize(item) for key, item in value.items()}
        normalized = {}
        for key, item in value.items():
            if key not in _GOOGLE_JSON_SCHEMA_KEYS:
                continue
            normalized[key] = normalize(
                item,
                mapping_container=key in {"properties", "$defs"},
            )
        return normalized

    return normalize(output_model.model_json_schema())


class WorkflowModelError(RuntimeError):
    pass


class PromptTooLongError(WorkflowModelError):
    """Raised before the model is called. The same prompt would fail again."""


def require_prompt_size(role: str, *prompts: str, context_window: int) -> None:
    """Refuse a prompt above the role's limit, or one that would not fit with its answer.

    Every call passes here, retries included. A local model does not reject a prompt that is too
    long: it silently drops the start, which holds the instructions."""
    limit = min(
        settings.MAX_PROMPT_TOKENS_BY_ROLE.get(role, settings.MAX_PROMPT_TOKENS),
        context_window - MAX_OUTPUT_TOKENS,
    )
    size = estimate_tokens(*prompts)
    if size > limit:
        raise PromptTooLongError(
            f"The {role.replace('_', ' ')} prompt is about {size:,} tokens; the limit is {limit:,}."
        )


class TransientModelError(WorkflowModelError):
    """A failure that may succeed when the same request is sent again."""

    def __init__(self, message: str, *, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


def _http_error(provider: str, exc: urllib.error.HTTPError) -> WorkflowModelError:
    details = exc.read().decode("utf-8", errors="replace")
    message = f"{provider} returned HTTP {exc.code}: {details}"
    if exc.code not in RETRYABLE_STATUS:
        return WorkflowModelError(message)
    header = (exc.headers.get("Retry-After") or "") if exc.headers else ""
    return TransientModelError(message, retry_after=float(header) if header.isdecimal() else None)


def with_retries[ReplyT](send: Callable[[], ReplyT]) -> ReplyT:
    """Send a model request, repeating it with exponential backoff after a transient failure."""
    started = time.monotonic()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return send()
        except TransientModelError as exc:
            wait = exc.retry_after
            if wait is None:
                # Jitter only spreads out retries; it is not a security value.
                wait = 2 ** (attempt - 1) + random.uniform(0, 0.5)  # nosec B311
            if attempt == MAX_ATTEMPTS or time.monotonic() - started + wait > RETRY_WINDOW_SECONDS:
                raise
            logger.warning("Model call attempt %d failed; retrying in %.1f s", attempt, wait)
            time.sleep(wait)
    raise AssertionError("unreachable")


class RoleModelClient(Protocol):
    def generate(
        self,
        *,
        role: str,
        system_prompt: str,
        user_prompt: str,
        output_model: type[OutputT],
        allowed_citations: set[str] | None = None,
    ) -> RoleCallResult: ...

    def generate_text(
        self, *, role: str, system_prompt: str, user_prompt: str
    ) -> RoleCallResult: ...


def _collect_citations(value: object) -> list[str]:
    citations: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "citations" and isinstance(item, list):
                citations.extend(str(citation) for citation in item)
            else:
                citations.extend(_collect_citations(item))
    elif isinstance(value, list):
        for item in value:
            citations.extend(_collect_citations(item))
    return citations


class OllamaRoleClient:
    """One local Gemma model, isolated by role-specific prompts and schemas."""

    def __init__(
        self,
        *,
        model: str | None = None,
        base_url: str | None = None,
        context_window: int | None = None,
    ):
        self.model = model or os.environ.get("OLLAMA_MODEL", "gemma4:31b")
        self.base_url = base_url or os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
        self.context_window = context_window or int(
            os.environ.get("OLLAMA_CONTEXT_WINDOW", "32768")
        )
        parsed = urlparse(self.base_url)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise WorkflowModelError("Stage 8 Ollama URL must be a local loopback HTTP address.")

    def _send(self, body: dict) -> tuple[dict, dict]:
        return with_retries(lambda: self._send_once(body))

    def _send_once(self, body: dict) -> tuple[dict, dict]:
        request = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/api/generate",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            started = time.perf_counter()
            # URL was constrained to a loopback HTTP origin in __init__.
            with urllib.request.urlopen(request, timeout=360) as response:  # nosec B310
                fragments: list[str] = []
                payload: dict = {}
                first_token_at: float | None = None
                for raw_line in response:
                    if not raw_line.strip():
                        continue
                    chunk = json.loads(raw_line.decode("utf-8"))
                    fragment = chunk.get("response", "")
                    if fragment and first_token_at is None:
                        first_token_at = time.perf_counter()
                    fragments.append(fragment)
                    if chunk.get("done"):
                        payload = chunk
                payload["response"] = "".join(fragments)
                completed_at = time.perf_counter()
        except urllib.error.HTTPError as exc:
            raise _http_error("Ollama", exc) from exc
        except (OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
            raise TransientModelError(f"Local Ollama call failed: {exc}") from exc
        return payload, {
            "time_to_first_token_ms": (
                (first_token_at - started) * 1000 if first_token_at is not None else None
            ),
            "latency_ms": (completed_at - started) * 1000,
        }

    def _usage(self, role: str, payload: dict, timing: dict) -> ModelUsage:
        prompt_tokens = int(payload.get("prompt_eval_count", 0))
        completion_tokens = int(payload.get("eval_count", 0))
        return ModelUsage(
            role=role,
            model=f"ollama/{self.model}",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            context_window=self.context_window,
            estimated_cost_usd=0,
            **timing,
        )

    def generate_text(self, *, role: str, system_prompt: str, user_prompt: str) -> RoleCallResult:
        """One free-form answer with no output schema (administrator custom prompts)."""
        require_prompt_size(role, system_prompt, user_prompt, context_window=self.context_window)
        payload, timing = self._send(
            {
                "model": self.model,
                "system": system_prompt,
                "prompt": user_prompt,
                "stream": True,
                "think": False,
                "keep_alive": "10m",
                "options": {
                    "temperature": 0,
                    "num_ctx": self.context_window,
                    "num_predict": MAX_OUTPUT_TOKENS,
                },
            }
        )
        if not payload["response"].strip():
            raise WorkflowModelError(f"{role} returned an empty answer.")
        return RoleCallResult(
            role=role,
            model=f"ollama/{self.model}",
            output={"text": payload["response"].strip()},
            usage=self._usage(role, payload, timing),
        )

    def generate(
        self,
        *,
        role: str,
        system_prompt: str,
        user_prompt: str,
        output_model: type[OutputT],
        allowed_citations: set[str] | None = None,
    ) -> RoleCallResult:
        prompt = user_prompt
        last_error = ""
        for _attempt in range(1, 3):
            require_prompt_size(role, system_prompt, prompt, context_window=self.context_window)
            body = {
                "model": self.model,
                "system": system_prompt,
                "prompt": prompt,
                "stream": True,
                "format": output_model.model_json_schema(),
                "think": False,
                "keep_alive": "10m",
                "options": {
                    "temperature": 0,
                    "num_ctx": self.context_window,
                    "num_predict": MAX_OUTPUT_TOKENS,
                },
            }
            payload, timing = self._send(body)

            try:
                parsed_output = parse_role_output(output_model, payload["response"])
            except (KeyError, ValidationError) as exc:
                last_error = f"Invalid structured output: {exc}"
                prompt += (
                    "\n\nYour previous response failed schema validation. Return only JSON "
                    "matching the schema exactly."
                )
                continue

            if allowed_citations is not None:
                returned = set(_collect_citations(parsed_output.model_dump(mode="json")))
                unknown = sorted(returned - allowed_citations)
                if unknown:
                    last_error = f"Unknown citations: {unknown}"
                    prompt += (
                        f"\n\nYour previous response used forbidden citations {unknown}. "
                        f"Use only these exact citations: {sorted(allowed_citations)}"
                    )
                    continue

            usage = self._usage(role, payload, timing)
            return RoleCallResult(
                role=role,
                model=f"ollama/{self.model}",
                output=parsed_output.model_dump(mode="json"),
                usage=usage,
            )

        raise WorkflowModelError(
            f"{role} failed to return valid grounded JSON after 2 attempts: {last_error}"
        )


class GeminiRoleClient:
    """Low-cost production client for structured Flash-Lite workflow roles."""

    def __init__(self, *, model: str | None = None, api_key: str | None = None):
        self.model = model or settings.COST_FLASH_LITE_MODEL
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "").strip()
        self.context_window = 1_000_000
        if not self.api_key:
            raise WorkflowModelError("GEMINI_API_KEY is required for the Gemini workflow route.")

    def request_url(self) -> str:
        return (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )

    def request_headers(self) -> dict[str, str]:
        return {"Content-Type": "application/json"}

    cost_multiplier = 1.0

    def generation_config(self, output_model: type[BaseModel] | None) -> dict:
        config = {
            "temperature": 0,
            "maxOutputTokens": MAX_OUTPUT_TOKENS,
            "thinkingConfig": {"thinkingBudget": 0},
        }
        if output_model is not None:
            config["responseMimeType"] = "application/json"
            config["responseJsonSchema"] = google_response_json_schema(output_model)
        return config

    def _send(self, body: dict) -> tuple[dict, float]:
        return with_retries(lambda: self._send_once(body))

    def _send_once(self, body: dict) -> tuple[dict, float]:
        request = urllib.request.Request(
            self.request_url(),
            data=json.dumps(body).encode(),
            headers=self.request_headers(),
            method="POST",
        )
        started = time.perf_counter()
        try:
            # Vertex/Gemini URLs are constructed from fixed Google API origins.
            with urllib.request.urlopen(request, timeout=GEMINI_TIMEOUT_SECONDS) as response:  # nosec B310
                payload = json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            raise _http_error("Gemini", exc) from exc
        except (OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
            raise TransientModelError(f"Gemini workflow call failed: {exc}") from exc
        return payload, (time.perf_counter() - started) * 1000

    def _usage(self, role: str, payload: dict, latency_ms: float) -> ModelUsage:
        metadata = payload.get("usageMetadata", {})
        prompt_tokens = int(metadata.get("promptTokenCount", 0))
        completion_tokens = int(metadata.get("candidatesTokenCount", 0))
        estimated_cost = self.cost_multiplier * (
            prompt_tokens / 1_000_000 * settings.COST_FLASH_INPUT_PER_MILLION
            + completion_tokens / 1_000_000 * settings.COST_FLASH_OUTPUT_PER_MILLION
        )
        return ModelUsage(
            role=role,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            context_window=self.context_window,
            time_to_first_token_ms=None,
            latency_ms=latency_ms,
            estimated_cost_usd=estimated_cost,
            reasoning_enabled=False,
        )

    def generate_text(self, *, role: str, system_prompt: str, user_prompt: str) -> RoleCallResult:
        """One free-form answer with no output schema (administrator custom prompts)."""
        require_prompt_size(role, system_prompt, user_prompt, context_window=self.context_window)
        payload, latency_ms = self._send(
            {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": self.generation_config(None),
            }
        )
        try:
            text = payload["candidates"][0]["content"]["parts"][0]["text"].strip()
        except (KeyError, IndexError) as exc:
            raise WorkflowModelError(f"{role} returned no answer.") from exc
        if not text:
            raise WorkflowModelError(f"{role} returned an empty answer.")
        return RoleCallResult(
            role=role,
            model=self.model,
            output={"text": text},
            usage=self._usage(role, payload, latency_ms),
        )

    def generate(
        self,
        *,
        role: str,
        system_prompt: str,
        user_prompt: str,
        output_model: type[OutputT],
        allowed_citations: set[str] | None = None,
    ) -> RoleCallResult:
        prompt = user_prompt
        last_error = ""
        for _attempt in range(2):
            require_prompt_size(role, system_prompt, prompt, context_window=self.context_window)
            body = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": self.generation_config(output_model),
            }
            payload, latency_ms = self._send(body)
            try:
                raw = payload["candidates"][0]["content"]["parts"][0]["text"]
                parsed_output = parse_role_output(output_model, raw)
            except (KeyError, IndexError, ValidationError) as exc:
                last_error = f"Invalid structured output: {exc}"
                prompt += "\nReturn only JSON matching the provided schema exactly."
                continue
            if allowed_citations is not None:
                returned = set(_collect_citations(parsed_output.model_dump(mode="json")))
                unknown = returned - allowed_citations
                if unknown:
                    last_error = f"Unknown citations: {sorted(unknown)}"
                    prompt += f"\nUse only these citations: {sorted(allowed_citations)}"
                    continue
            usage = self._usage(role, payload, latency_ms)
            return RoleCallResult(
                role=role,
                model=self.model,
                output=parsed_output.model_dump(mode="json"),
                usage=usage,
            )
        raise WorkflowModelError(
            f"{role} failed to return grounded JSON after 2 attempts: {last_error}"
        )


def _vertex_access_token() -> str:
    try:
        import google.auth
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import Request
    except ImportError as exc:
        raise WorkflowModelError("google-auth is required for the Vertex AI route.") from exc
    try:
        credentials, _project = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        credentials.refresh(Request())
    except GoogleAuthError as exc:
        error = TransientModelError if exc.retryable else WorkflowModelError
        raise error(f"Google sign-in for the model call failed: {type(exc).__name__}") from exc
    return credentials.token


class VertexRoleClient(GeminiRoleClient):
    """Vertex AI Flash-Lite client authenticated by the Cloud Run service account."""

    def __init__(
        self,
        *,
        model: str | None = None,
        project_id: str | None = None,
        region: str | None = None,
    ):
        self.model = model or settings.VERTEX_MODEL
        self.project_id = project_id or settings.GCP_PROJECT_ID
        self.region = region or settings.GCP_REGION
        self.api_key = ""
        self.context_window = 1_000_000
        if not self.project_id:
            raise WorkflowModelError("GCP_PROJECT_ID is required for the Vertex AI route.")

    @property
    def tuned_location(self) -> str:
        """Location of a tuned model endpoint, or blank for a published Google model."""
        match = TUNED_ENDPOINT.fullmatch(self.model)
        return match["location"] if match else ""

    @property
    def cost_multiplier(self) -> float:
        # Tuned endpoints outside the global location are billed at 1.5x the base model.
        return 1.5 if self.tuned_location not in {"", "global"} else 1.0

    def generation_config(self, output_model: type[BaseModel] | None) -> dict:
        # Google advises against controlled generation on tuned models: tuning teaches the format
        # and the schema constraint lowers quality. The answer is still validated in code.
        return super().generation_config(None if self.tuned_location else output_model)

    def request_url(self) -> str:
        location = self.tuned_location or self.region
        if location == "global":
            host = "aiplatform.googleapis.com"
        elif location in {"us", "eu"}:
            host = f"aiplatform.{location}.rep.googleapis.com"
        else:
            host = f"{location}-aiplatform.googleapis.com"
        if self.tuned_location:
            return f"https://{host}/v1/{self.model}:generateContent"
        return (
            f"https://{host}/v1/projects/"
            f"{self.project_id}/locations/{self.region}/publishers/google/models/"
            f"{self.model}:generateContent"
        )

    def request_headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {_vertex_access_token()}",
        }


def configured_role_client() -> RoleModelClient:
    provider = os.environ.get("MODEL_PROVIDER", "ollama").strip().lower()
    if provider == "gemini":
        return GeminiRoleClient()
    if provider == "vertex":
        return VertexRoleClient()
    if provider == "ollama":
        return OllamaRoleClient()
    raise WorkflowModelError("Workflow MODEL_PROVIDER must be 'ollama', 'gemini', or 'vertex'.")
