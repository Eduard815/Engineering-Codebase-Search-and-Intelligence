import re
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from codesearch import telemetry
from codesearch.api.app import create_app, report_timings
from codesearch.config import Settings
from codesearch.telemetry import configure_tracing, server_timing, stage, start_recording


def test_a_stage_is_added_to_the_timings_being_recorded() -> None:
    timings = start_recording()

    with stage("rerank"):
        time.sleep(0.01)

    assert [name for name, _ in timings] == ["rerank"]
    assert timings[0][1] >= 5  # milliseconds


def test_a_stage_is_timed_even_when_it_fails() -> None:
    timings = start_recording()

    with pytest.raises(ValueError), stage("llm"):
        raise ValueError("model is down")

    assert [name for name, _ in timings] == ["llm"]


def test_a_stage_outside_a_request_records_nothing() -> None:
    telemetry._recording.set(None)

    with stage("index.parse"):
        pass  # must simply not fail: the command line has no request to report to


def test_server_timing_sums_a_stage_that_ran_several_times() -> None:
    header = server_timing([("symbol_lookup", 1.5), ("rerank", 20.0), ("symbol_lookup", 2.25)])

    assert header == "symbol_lookup;dur=3.8, rerank;dur=20.0"


def test_a_stage_becomes_a_span_with_its_attributes(monkeypatch: pytest.MonkeyPatch) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", provider.get_tracer)

    with stage("llm", sources=3):
        pass

    (span,) = exporter.get_finished_spans()
    assert span.name == "llm"
    assert dict(span.attributes or {}) == {"sources": 3}


def test_tracing_stays_off_without_an_endpoint() -> None:
    assert configure_tracing(Settings(otlp_endpoint=None), service="test") is False


def test_api_reports_the_stages_of_a_request_in_server_timing() -> None:
    app = FastAPI()

    @app.get("/work")
    def work() -> dict[str, bool]:
        # A plain function: FastAPI runs it in a worker thread, as it does the real routes.
        with stage("vector_search"):
            pass
        with stage("rerank"):
            pass
        return {"done": True}

    app.middleware("http")(report_timings)

    response = TestClient(app).get("/work")

    assert re.fullmatch(
        r"vector_search;dur=\d+\.\d, rerank;dur=\d+\.\d", response.headers["Server-Timing"]
    )


def test_api_sends_no_server_timing_when_nothing_was_timed() -> None:
    response = TestClient(create_app()).get("/health")

    assert "Server-Timing" not in response.headers
