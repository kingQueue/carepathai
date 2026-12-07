from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Protocol, TypeVar
from urllib.parse import urlparse

from django.conf import settings
from pydantic import BaseModel, ValidationError

from carepath.workflows.schemas import ModelUsage, RoleCallResult

OutputT = TypeVar("OutputT", bound=BaseModel)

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
                    "num_predict": 1800,
                },
            }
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
                details = exc.read().decode("utf-8", errors="replace")
                raise WorkflowModelError(f"Ollama returned HTTP {exc.code}: {details}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                raise WorkflowModelError(f"Local Ollama call failed: {exc}") from exc

            try:
                parsed_output = output_model.model_validate_json(payload["response"])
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

            prompt_tokens = int(payload.get("prompt_eval_count", 0))
            completion_tokens = int(payload.get("eval_count", 0))
            usage = ModelUsage(
                role=role,
                model=f"ollama/{self.model}",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
                context_window=self.context_window,
                time_to_first_token_ms=(
                    (first_token_at - started) * 1000 if first_token_at is not None else None
                ),
                latency_ms=(completed_at - started) * 1000,
                estimated_cost_usd=0,
            )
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
            body = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0,
                    "maxOutputTokens": 1800,
                    "responseMimeType": "application/json",
                    "responseJsonSchema": google_response_json_schema(output_model),
                    "thinkingConfig": {"thinkingBudget": 0},
                },
            }
            request = urllib.request.Request(
                self.request_url(),
                data=json.dumps(body).encode(),
                headers=self.request_headers(),
                method="POST",
            )
            started = time.perf_counter()
            try:
                # Vertex/Gemini URLs are constructed from fixed Google API origins.
                with urllib.request.urlopen(request, timeout=60) as response:  # nosec B310
                    payload = json.loads(response.read().decode())
            except urllib.error.HTTPError as exc:
                details = exc.read().decode(errors="replace")
                raise WorkflowModelError(f"Gemini returned HTTP {exc.code}: {details}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                raise WorkflowModelError(f"Gemini workflow call failed: {exc}") from exc
            completed = time.perf_counter()
            try:
                raw = payload["candidates"][0]["content"]["parts"][0]["text"]
                parsed_output = output_model.model_validate_json(raw)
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
            metadata = payload.get("usageMetadata", {})
            prompt_tokens = int(metadata.get("promptTokenCount", 0))
            completion_tokens = int(metadata.get("candidatesTokenCount", 0))
            estimated_cost = (
                prompt_tokens / 1_000_000 * settings.COST_FLASH_INPUT_PER_MILLION
                + completion_tokens / 1_000_000 * settings.COST_FLASH_OUTPUT_PER_MILLION
            )
            usage = ModelUsage(
                role=role,
                model=self.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
                context_window=self.context_window,
                time_to_first_token_ms=None,
                latency_ms=(completed - started) * 1000,
                estimated_cost_usd=estimated_cost,
                reasoning_enabled=False,
            )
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
        from google.auth.transport.requests import Request
    except ImportError as exc:
        raise WorkflowModelError("google-auth is required for the Vertex AI route.") from exc
    credentials, _project = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    credentials.refresh(Request())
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

    def request_url(self) -> str:
        endpoint = (
            "aiplatform.googleapis.com"
            if self.region == "global"
            else f"{self.region}-aiplatform.googleapis.com"
        )
        return (
            f"https://{endpoint}/v1/projects/"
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
