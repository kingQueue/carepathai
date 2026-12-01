from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Protocol, TypeVar
from urllib.parse import urlparse

from pydantic import BaseModel, ValidationError

from carepath.workflows.schemas import ModelUsage, RoleCallResult

OutputT = TypeVar("OutputT", bound=BaseModel)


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
                with urllib.request.urlopen(request, timeout=360) as response:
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
