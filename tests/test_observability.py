from __future__ import annotations

import uuid
from contextlib import contextmanager

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from carepath.models import ObservabilitySpan, WorkflowRun
from carepath.observability import correlation_context, span, workflow_context
from carepath.observability.diagnostics import diagnose_correlation
from carepath.observability.metrics import dashboard_summary, percentile

pytestmark = pytest.mark.django_db(transaction=True)


def test_nested_spans_share_correlation_and_parent_relationships():
    correlation_id = uuid.uuid4()
    workflow_id = uuid.uuid4()
    with correlation_context(correlation_id):
        with span("HTTP request"):
            with workflow_context(workflow_id):
                with span("workflow"):
                    with span("retrieve", run_type="retriever") as retrieval:
                        retrieval.set(cache_hit=True, result_count=3)

    spans = {item.name: item for item in ObservabilitySpan.objects.all()}
    assert set(spans) == {"HTTP request", "workflow", "retrieve"}
    assert {item.correlation_id for item in spans.values()} == {correlation_id}
    assert spans["workflow"].parent_span_id == spans["HTTP request"].id
    assert spans["retrieve"].parent_span_id == spans["workflow"].id
    assert spans["retrieve"].workflow_id == workflow_id
    assert spans["retrieve"].metadata["cache_hit"] is True


def test_http_middleware_returns_correlation_header_and_records_span():
    response = APIClient().get("/api/v1/health")
    assert response.status_code == 200
    correlation_id = uuid.UUID(response["X-Correlation-ID"])
    root = ObservabilitySpan.objects.get(correlation_id=correlation_id, name="HTTP request")
    assert root.status == ObservabilitySpan.Status.SUCCESS
    assert root.metadata["status_code"] == 200


def test_dashboard_metrics_cover_required_stage12_measures():
    correlation_id = uuid.uuid4()
    WorkflowRun.objects.create(
        thread_id=f"metrics-{uuid.uuid4()}",
        correlation_id=correlation_id,
        actor_id="metrics-user",
        patient_id="synthetic-001",
        request_text="Prepare a synthetic discharge plan for dashboard metrics.",
        status=WorkflowRun.Status.COMPLETED,
    )
    with correlation_context(correlation_id):
        with span("workflow"):
            with span("model call", run_type="llm") as model:
                model.set(total_tokens=500, estimated_cost_usd=0)
            with span("retrieve", run_type="retriever") as retrieval:
                retrieval.set(
                    cache_hit=True,
                    document_versions=[
                        {"document_id": "CLIN-CARD-005", "version": "2025.1", "score": 8.5}
                    ],
                )
            with span("medication tool", run_type="tool") as medication:
                medication.set(retry_count=2)
            try:
                with span("scheduling tool", run_type="tool"):
                    raise TimeoutError("synthetic timeout")
            except TimeoutError:
                pass

    summary = dashboard_summary()
    assert summary["successful_workflows"] == 1
    assert summary["tokens_per_workflow"]["average"] == 500
    assert summary["cost_per_successful_workflow_usd"] == 0
    assert summary["cache_hit_rate"] == 1
    assert summary["tool_retries"] == 2
    scheduling = next(
        item for item in summary["failure_rate_by_step"] if item["step"] == "scheduling tool"
    )
    assert scheduling["failure_rate"] == 1
    quality = summary["retrieval_quality_by_document_version"][0]
    assert quality == {
        "document_id": "CLIN-CARD-005",
        "version": "2025.1",
        "retrievals": 1,
        "average_score": 8.5,
    }


@override_settings(
    OBSERVABILITY_INJECT_DELAY_STEP="retrieve",
    OBSERVABILITY_INJECT_DELAY_SECONDS=2.0,
)
def test_two_second_delay_is_diagnosed_from_spans():
    with correlation_context() as correlation_id:
        with span("HTTP request"):
            with span("workflow"):
                with span("retrieve", run_type="retriever"):
                    pass
    diagnosis = diagnose_correlation(correlation_id, slow_threshold_ms=1000)
    assert diagnosis["diagnosis"] == "slow_span_identified"
    assert diagnosis["culprit"]["name"] == "retrieve"
    assert diagnosis["culprit"]["duration_ms"] >= 1900
    assert diagnosis["culprit"]["injected_delay_ms"] == 2000


def test_langsmith_span_contains_correlation_metadata(monkeypatch):
    captured = []

    class FakeRun:
        def __init__(self, metadata):
            self.metadata = dict(metadata)

        def end(self, outputs=None):
            captured.append({"metadata": self.metadata, "outputs": outputs})

    @contextmanager
    def fake_trace(name, **kwargs):
        captured.append({"name": name, "kwargs": kwargs})
        yield FakeRun(kwargs["metadata"])

    monkeypatch.setattr("carepath.observability.tracing.trace", fake_trace)
    correlation_id = uuid.uuid4()
    with override_settings(LANGSMITH_TRACING=True, LANGSMITH_API_KEY="test-key"):
        with correlation_context(correlation_id):
            with span("model call", run_type="llm") as model:
                model.set(total_tokens=12)
    call = next(item for item in captured if item.get("name") == "model call")
    assert call["kwargs"]["metadata"]["correlation_id"] == str(correlation_id)
    assert call["kwargs"]["project_name"] == "carepath-stage12"
    assert any(
        item.get("outputs", {}).get("metrics", {}).get("total_tokens") == 12
        for item in captured
    )


def test_dashboard_and_trace_api_are_human_readable():
    page = APIClient().get("/observability")
    assert page.status_code == 200
    assert b"Failure rate by step" in page.content
    assert b"Retrieval quality by document version" in page.content
    response = APIClient().get("/api/v1/observability/summary")
    assert response.status_code == 200
    assert "latency_by_step" in response.json()


def test_percentile_uses_linear_interpolation():
    assert percentile([10, 20, 30, 40], 0.50) == 25
    assert percentile([10, 20, 30, 40], 0.95) == pytest.approx(38.5)
