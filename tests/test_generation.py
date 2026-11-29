"""
Acceptance tests for Stage 6 — Grounded Generation.

Tests:
  - Form renders (GET /generate/form)
  - Valid request returns structured output (offline mode)
  - No hallucinated citations: every citation in output is in retrieved context
  - Empty retrieval → "lacks evidence" response (not a 500)
  - Invalid request body → 400
  - Model returning invalid JSON → controlled 422 (mocked)
  - Citation grounding enforcement (mocked bad model output)
"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from carepath.generation.schemas import GenerationOutput, GenerationRequest, RecommendedAction
from carepath.generation.service import (
    _no_evidence_output,
    _offline_output,
    _validate_citations,
    run_grounded_generation,
)


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture(autouse=True)
def default_test_provider(monkeypatch):
    """Keep tests network-free unless a test explicitly selects Ollama."""
    monkeypatch.setenv("MODEL_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


# ---------------------------------------------------------------------------
# Schema / Pydantic tests
# ---------------------------------------------------------------------------


class TestGenerationSchemas:
    def test_valid_output_parses(self):
        data = {
            "summary": "Patient is ready for discharge with outpatient follow-up.",
            "recommended_actions": [
                {
                    "action": "Schedule cardiology follow-up within 7 days.",
                    "reason": "Per cardiac policy, ADHF patients require close follow-up.",
                    "citations": ["[HVHS-CARD-007 §2.1]"],
                }
            ],
            "uncertainties": [],
            "requires_human_review": True,
        }
        output = GenerationOutput.model_validate(data)
        assert output.requires_human_review is True
        assert len(output.recommended_actions) == 1

    def test_human_review_always_true(self):
        """Safety invariant: requires_human_review=False must be rejected by the schema."""
        data = {
            "summary": "All good.",
            "recommended_actions": [],
            "uncertainties": [],
            "requires_human_review": False,  # ← forbidden
        }
        import pydantic

        with pytest.raises(pydantic.ValidationError):
            GenerationOutput.model_validate(data)

    def test_action_citations_are_required(self):
        """The output schema rejects an action that omits its citations field."""
        import pydantic

        with pytest.raises(pydantic.ValidationError):
            GenerationOutput.model_validate(
                {
                    "summary": "A sufficiently detailed grounded summary.",
                    "recommended_actions": [
                        {
                            "action": "Arrange follow-up care.",
                            "reason": "The retrieved policy requires follow-up.",
                        }
                    ],
                    "uncertainties": [],
                    "requires_human_review": True,
                }
            )

    def test_citation_validation_clean(self):
        output = GenerationOutput(
            summary="Test summary for citation check.",
            recommended_actions=[
                RecommendedAction(
                    action="Do action X now.",
                    reason="Because policy Y states so.",
                    citations=["[HVHS-CARD-007 §2.1]"],
                )
            ],
            uncertainties=[],
            requires_human_review=True,
        )
        allowed = {"[HVHS-CARD-007 §2.1]", "[HVHS-DISCH-001 §1.0]"}
        bad = _validate_citations(output, allowed)
        assert bad == []

    def test_citation_validation_detects_hallucination(self):
        output = GenerationOutput(
            summary="Test summary for hallucination check.",
            recommended_actions=[
                RecommendedAction(
                    action="Do action X now.",
                    reason="Because policy Y states so.",
                    citations=["[HVHS-FAKE-999 §9.9]"],
                )
            ],
            uncertainties=[],
            requires_human_review=True,
        )
        allowed = {"[HVHS-CARD-007 §2.1]"}
        bad = _validate_citations(output, allowed)
        assert "[HVHS-FAKE-999 §9.9]" in bad


# ---------------------------------------------------------------------------
# Service-level tests (no network)
# ---------------------------------------------------------------------------


class TestGenerationService:
    def test_no_evidence_output_structure(self):
        out = _no_evidence_output("cardiac follow-up")
        assert out.requires_human_review is True
        assert out.recommended_actions == []
        assert any("cardiac follow-up" in u for u in out.uncertainties)

    def test_offline_output_with_passages(self):
        passages = [
            {
                "citation_key": "[HVHS-CARD-007 §2.1]",
                "content": "Cardiac patients require 7-day follow-up.",
                "section_title": "Follow-up",
                "document_title": "Cardiac Policy",
                "score": 3.5,
            }
        ]
        out = _offline_output(passages, ["[HVHS-CARD-007 §2.1]"])
        assert out.requires_human_review is True
        assert "[HVHS-CARD-007 §2.1]" in out.recommended_actions[0].citations

    def test_offline_output_no_passages(self):
        out = _offline_output([], [])
        assert out.requires_human_review is True
        assert out.recommended_actions == []

    def test_run_grounded_generation_offline_mode(self):
        """With no GEMINI_API_KEY set, pipeline returns offline structured output."""
        req = GenerationRequest(
            instruction="Generate discharge plan for cardiac patient.",
            patient_summary="Patient: John Doe, 65M, ADHF, Furosemide 40mg.",
            query="cardiac discharge follow-up",
            top_k=3,
        )
        with patch.dict("os.environ", {}, clear=False):
            # Remove API key if set
            import os

            os.environ.pop("GEMINI_API_KEY", None)
            result = run_grounded_generation(req)

        assert result.output.requires_human_review is True
        assert result.model_used in ("offline", "none (no evidence)")
        assert isinstance(result.request_id, str)

    def test_valid_model_call_is_parsed_and_grounded(self):
        """A valid model response completes the real model-call branch once."""
        req = GenerationRequest(
            instruction="Generate a discharge plan using retrieved policies only.",
            patient_summary="Patient has heart failure and needs discharge follow-up planning.",
            query="cardiac discharge follow-up heart failure",
            top_k=3,
        )

        def valid_model_response(prompt: str, api_key: str) -> str:
            assert api_key == "test-key"
            allowed_line = next(
                line for line in prompt.splitlines() if line.startswith("  - [HVHS-")
            )
            citation = allowed_line.removeprefix("  - ")
            return json.dumps(
                {
                    "summary": "Retrieved policy supports clinician-reviewed follow-up planning.",
                    "recommended_actions": [
                        {
                            "action": "Arrange the policy-directed follow-up.",
                            "reason": (
                                "The retrieved cardiac policy describes follow-up requirements."
                            ),
                            "citations": [citation],
                        }
                    ],
                    "uncertainties": ["The clinician must confirm patient-specific timing."],
                    "requires_human_review": True,
                }
            )

        with (
            patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}),
            patch(
                "carepath.generation.service._call_gemini",
                side_effect=valid_model_response,
            ) as model_call,
        ):
            result = run_grounded_generation(req)

        assert result.model_used == "gemini-3.1-flash-lite"
        assert result.generation_attempts == 1
        assert result.output.recommended_actions[0].citations[0] in set(
            result.retrieved_citation_keys
        )
        model_call.assert_called_once()

    def test_valid_local_ollama_call_is_parsed_and_grounded(self):
        req = GenerationRequest(
            instruction="Generate a discharge plan using retrieved policies only.",
            patient_summary="Patient has heart failure and needs discharge follow-up planning.",
            query="cardiac discharge follow-up heart failure",
            top_k=3,
        )

        def valid_local_response(prompt: str, model_name: str, base_url: str) -> str:
            assert model_name == "gemma4:31b"
            assert base_url == "http://127.0.0.1:11434"
            citation = next(
                line.removeprefix("  - ")
                for line in prompt.splitlines()
                if line.startswith("  - [HVHS-")
            )
            return json.dumps(
                {
                    "summary": "Local Gemma produced a grounded discharge-plan draft.",
                    "recommended_actions": [
                        {
                            "action": "Arrange the policy-directed follow-up.",
                            "reason": "Retrieved policy requires clinician-reviewed follow-up.",
                            "citations": [citation],
                        }
                    ],
                    "uncertainties": ["A clinician must confirm patient-specific timing."],
                    "requires_human_review": True,
                }
            )

        with (
            patch.dict(
                "os.environ",
                {
                    "MODEL_PROVIDER": "ollama",
                    "OLLAMA_MODEL": "gemma4:31b",
                    "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
                },
            ),
            patch(
                "carepath.generation.service._call_ollama",
                side_effect=valid_local_response,
            ) as model_call,
        ):
            result = run_grounded_generation(req)

        assert result.model_used == "ollama/gemma4:31b"
        assert result.generation_attempts == 1
        assert result.output.recommended_actions[0].citations[0] in set(
            result.retrieved_citation_keys
        )
        model_call.assert_called_once()

    def test_no_evidence_when_query_matches_nothing(self):
        """Retrieval returning empty → no-evidence response, not an error."""
        req = GenerationRequest(
            instruction="Generate plan.",
            patient_summary="Patient: X.",
            query="xyzzy frobnicate quux unmatched gibberish 999",
            top_k=3,
        )
        import os

        os.environ.pop("GEMINI_API_KEY", None)
        result = run_grounded_generation(req)
        # Either no-evidence (retrieval empty) or offline with 0 passages
        assert result.output.requires_human_review is True
        assert result.retrieval_count == 0 or result.model_used in ("offline", "none (no evidence)")


# ---------------------------------------------------------------------------
# API endpoint tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestGenerateFormEndpoint:
    def test_form_renders(self, client):
        resp = client.get("/generate/form")
        assert resp.status_code == 200
        assert b"CarePath AI" in resp.content
        assert b"generation_attempts" in resp.content or b"output_schema" in resp.content.lower()


@pytest.mark.django_db
class TestGenerateAPIEndpoint:
    VALID_PAYLOAD = {
        "instruction": "Generate a discharge action plan using retrieved policies only.",
        "patient_summary": "Patient: Jane Doe, 68F, ADHF, Furosemide 40mg, Penicillin allergy.",
        "query": "cardiac discharge follow-up heart failure",
        "top_k": 5,
    }

    def test_valid_request_offline_returns_200(self, client):
        import os

        os.environ.pop("GEMINI_API_KEY", None)
        resp = client.post("/api/v1/generate", self.VALID_PAYLOAD, format="json")
        assert resp.status_code == 200
        data = resp.json()
        assert "output" in data
        assert data["output"]["requires_human_review"] is True
        assert "request_id" in data
        assert "retrieved_citation_keys" in data

    def test_no_hallucinated_citations(self, client):
        """Acceptance test: every citation in output must be in retrieved_citation_keys."""
        import os

        os.environ.pop("GEMINI_API_KEY", None)
        resp = client.post("/api/v1/generate", self.VALID_PAYLOAD, format="json")
        assert resp.status_code == 200
        data = resp.json()
        allowed = set(data["retrieved_citation_keys"])
        for action in data["output"]["recommended_actions"]:
            for cit in action["citations"]:
                assert cit in allowed, (
                    f"Hallucinated citation '{cit}' not in retrieved context {allowed}"
                )

    def test_empty_query_no_evidence_not_500(self, client):
        """Retrieval returning nothing → structured lacks-evidence response, not 500."""
        import os

        os.environ.pop("GEMINI_API_KEY", None)
        payload = {**self.VALID_PAYLOAD, "query": "xyzzy frobnicate quux 99999999 gibberish"}
        resp = client.post("/api/v1/generate", payload, format="json")
        assert resp.status_code == 200
        data = resp.json()
        assert data["output"]["requires_human_review"] is True
        # Must mention lack of evidence
        combined = data["output"]["summary"] + " ".join(data["output"]["uncertainties"])
        assert any(
            kw in combined.lower()
            for kw in ("insufficient", "no relevant", "offline", "no policy", "no passages")
        )

    def test_invalid_request_body_returns_400(self, client):
        """Missing required fields → 400, not 500."""
        resp = client.post("/api/v1/generate", {"instruction": "hi"}, format="json")
        assert resp.status_code == 400
        data = resp.json()
        assert data["error"]["code"] == "invalid_request"

    def test_invalid_model_json_returns_422_not_500(self, client):
        """If model returns invalid JSON after retries → 422, never 500."""
        import os

        os.environ["GEMINI_API_KEY"] = "fake-key-for-test"
        with patch("carepath.generation.service._call_gemini", return_value="NOT VALID JSON !!!"):
            resp = client.post("/api/v1/generate", self.VALID_PAYLOAD, format="json")
        os.environ.pop("GEMINI_API_KEY", None)
        assert resp.status_code == 422
        data = resp.json()
        assert data["error"]["code"] == "generation_failed"

    def test_hallucinated_citation_rejected(self, client):
        """Model returning a citation not in retrieved context → 422."""
        import os

        os.environ["GEMINI_API_KEY"] = "fake-key-for-test"
        bad_output = json.dumps(
            {
                "summary": "Patient ready for discharge.",
                "recommended_actions": [
                    {
                        "action": "Do something.",
                        "reason": "Because policy says so.",
                        "citations": ["[HVHS-FAKE-9999 §99.99]"],  # not in context
                    }
                ],
                "uncertainties": [],
                "requires_human_review": True,
            }
        )
        with patch("carepath.generation.service._call_gemini", return_value=bad_output):
            resp = client.post("/api/v1/generate", self.VALID_PAYLOAD, format="json")
        os.environ.pop("GEMINI_API_KEY", None)
        assert resp.status_code == 422
        data = resp.json()
        assert data["error"]["code"] == "generation_failed"
