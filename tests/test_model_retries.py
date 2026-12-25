"""Transient model failures are retried; permanent ones and exhausted retries are not."""

import email.message
import io
import json
import urllib.error
import urllib.request

import pytest
from pydantic import ValidationError

from carepath.workflows import model as model_module
from carepath.workflows.model import (
    MAX_ATTEMPTS,
    GeminiRoleClient,
    OllamaRoleClient,
    TransientModelError,
    WorkflowModelError,
    google_response_json_schema,
    parse_role_output,
)
from carepath.workflows.schemas import SafetyReview

ANSWER = {
    "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
    "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 1},
}


def http_error(code, retry_after=None):
    headers = email.message.Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://model.test", code, "error", headers, io.BytesIO(b"busy"))


@pytest.fixture
def network(monkeypatch):
    """Scripted urlopen: each item is an exception to raise or a response body."""
    state = {"script": [], "calls": 0, "waits": [], "now": 0.0, "call_seconds": 0.0}

    def urlopen(request, timeout):
        state["calls"] += 1
        state["now"] += state["call_seconds"]
        item = state["script"].pop(0)
        if isinstance(item, Exception):
            raise item
        return io.BytesIO(item)

    def sleep(seconds):
        state["waits"].append(seconds)
        state["now"] += seconds

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(model_module.time, "sleep", sleep)
    monkeypatch.setattr(model_module.time, "monotonic", lambda: state["now"])
    return state


def ask(client=None):
    client = client or GeminiRoleClient(model="gemini-test", api_key="test-key")
    return client.generate_text(role="custom_prompt", system_prompt="s", user_prompt="u")


@pytest.mark.parametrize(
    "failure",
    [
        http_error(429),
        http_error(503),
        urllib.error.URLError("connection refused"),
        ConnectionResetError("reset while reading"),
        b"not json",
    ],
)
def test_transient_failure_is_retried(network, failure):
    network["script"] = [failure, json.dumps(ANSWER).encode()]
    assert ask().output == {"text": "ok"}
    assert network["calls"] == 2
    assert 1 <= network["waits"][0] <= 1.5


def test_backoff_grows_and_gives_up_after_the_last_attempt(network):
    network["script"] = [http_error(503) for _ in range(MAX_ATTEMPTS)]
    with pytest.raises(WorkflowModelError, match="HTTP 503"):
        ask()
    assert network["calls"] == MAX_ATTEMPTS
    assert network["waits"][1] > network["waits"][0]


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_permanent_failure_is_not_retried(network, code):
    network["script"] = [http_error(code)]
    with pytest.raises(WorkflowModelError) as caught:
        ask()
    assert not isinstance(caught.value, TransientModelError)
    assert network["calls"] == 1


def test_retry_after_header_is_followed(network):
    network["script"] = [http_error(429, "7"), json.dumps(ANSWER).encode()]
    ask()
    assert network["waits"] == [7]


def test_long_waits_and_full_timeouts_are_not_repeated(network):
    network["script"] = [http_error(429, "3600")]
    with pytest.raises(WorkflowModelError):
        ask()
    network["script"], network["call_seconds"] = [TimeoutError("timed out")], 60
    with pytest.raises(WorkflowModelError):
        ask()
    assert network["calls"] == 2
    assert network["waits"] == []


def test_local_model_is_retried_too(network):
    done = json.dumps({"response": "ok", "done": True}).encode() + b"\n"
    network["script"] = [ConnectionResetError("reset"), done]
    assert ask(OllamaRoleClient(model="local-test")).output == {"text": "ok"}
    assert network["calls"] == 2


def test_failed_google_sign_in_is_a_model_error(monkeypatch):
    import google.auth
    from google.auth.exceptions import DefaultCredentialsError

    def default(**_kwargs):
        raise DefaultCredentialsError("no credentials")

    monkeypatch.setattr(google.auth, "default", default)
    with pytest.raises(WorkflowModelError, match="sign-in"):
        model_module._vertex_access_token()


def test_the_safety_verdict_comes_after_the_findings():
    schema = google_response_json_schema(SafetyReview)
    fields = list(schema["properties"])
    assert schema["required"] == fields
    assert fields.index("already_in_plan") < fields.index("required_changes")
    assert fields.index("required_changes") < fields.index("safe_to_draft")


def test_a_model_cannot_switch_off_human_review():
    raw = (
        '{"safe_to_draft": true, "concerns": [], "unsupported_claims": [], '
        '"required_changes": [], "requires_human_review": false}'
    )
    assert parse_role_output(SafetyReview, raw).requires_human_review is True
    with pytest.raises(ValidationError):
        parse_role_output(SafetyReview, '{"safe_to_draft": true}')
    with pytest.raises(ValidationError):
        parse_role_output(SafetyReview, "not JSON")
