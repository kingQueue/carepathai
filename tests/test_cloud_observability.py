import json
import logging

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from carepath.observability import cloud
from carepath.observability.tracing import span


@pytest.fixture
def memory_trace(monkeypatch, settings):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(cloud, "_provider", lambda: provider)
    settings.CLOUD_TRACE_ENABLED = True
    settings.GCP_PROJECT_ID = "demo-project"
    return exporter


@pytest.mark.django_db
def test_local_defaults_export_nothing(settings, caplog):
    assert settings.CLOUD_TRACE_ENABLED is False
    assert settings.SPAN_LOG_EXPORT is False
    assert cloud.tracer() is None
    with caplog.at_level(logging.INFO, logger="carepath.spans"):
        with span("workflow"):
            pass
    assert not [r for r in caplog.records if r.name == "carepath.spans"]


@pytest.mark.django_db
def test_nested_spans_become_linked_cloud_trace_spans(memory_trace):
    with span("workflow") as root:
        with span("model call", run_type="llm") as model:
            model.set(model="gemini-3.1-flash-lite", input_tokens=120, estimated_cost_usd=0.0001)
        root.set(patient_id="synthetic-001", operation="create")

    finished = {item.name: item for item in memory_trace.get_finished_spans()}
    assert set(finished) == {"workflow", "model call"}
    assert finished["model call"].parent.span_id == finished["workflow"].context.span_id
    assert finished["model call"].attributes["carepath.input_tokens"] == 120
    assert finished["model call"].attributes["carepath.run_type"] == "llm"
    # Free-text and identifying metadata never leave the instance.
    assert "carepath.patient_id" not in finished["workflow"].attributes
    assert finished["workflow"].attributes["carepath.operation"] == "create"


@pytest.mark.django_db
def test_span_logs_carry_metrics_and_trace_link(memory_trace, settings, caplog):
    settings.SPAN_LOG_EXPORT = True
    with caplog.at_level(logging.INFO, logger="carepath.spans"):
        with span(
            "patient tool", run_type="tool", metadata={"tool_name": "get_patient_summary"}
        ) as tool:
            tool.set(ok=False, patient_id="synthetic-001", note="free text")
    entry = json.loads([r for r in caplog.records if r.name == "carepath.spans"][-1].getMessage())
    payload = entry["carepath_span"]
    assert payload["name"] == "patient tool"
    assert payload["tool_name"] == "get_patient_summary"
    assert payload["ok"] is False
    assert payload["duration_ms"] >= 0
    assert "patient_id" not in payload and "note" not in payload
    assert entry["logging.googleapis.com/trace"].startswith("projects/demo-project/traces/")


@pytest.mark.django_db
def test_failed_span_is_logged_as_error(settings, caplog):
    settings.SPAN_LOG_EXPORT = True
    with caplog.at_level(logging.INFO, logger="carepath.spans"):
        with pytest.raises(RuntimeError):
            with span("safety review"):
                raise RuntimeError("boom")
    entry = json.loads([r for r in caplog.records if r.name == "carepath.spans"][-1].getMessage())
    assert entry["severity"] == "ERROR"
    assert entry["carepath_span"]["error_type"] == "RuntimeError"
