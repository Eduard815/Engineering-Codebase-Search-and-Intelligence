"""See where the time of a request goes.

`stage("rerank")` marks one step of the work. Each stage becomes a span in an
OpenTelemetry trace, and is also added to the request's own timing breakdown,
which the API returns in the standard `Server-Timing` header. The header needs
no tracing backend: it shows in the browser's network panel and in the demo UI.

Traces are exported only when an OTLP endpoint is configured; without one the
spans cost next to nothing and go nowhere.
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from codesearch.config import Settings

# (stage name, milliseconds), in the order the stages finished.
Timings = list[tuple[str, float]]

_recording: ContextVar[Timings | None] = ContextVar("codesearch_timings", default=None)


def configure_tracing(settings: Settings, service: str) -> bool:
    """Send traces to the configured OTLP endpoint. Returns False when none is set."""
    if not settings.otlp_endpoint:
        return False
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    endpoint = settings.otlp_endpoint.rstrip("/") + "/v1/traces"
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    trace.set_tracer_provider(provider)
    return True


def start_recording() -> Timings:
    """Begin collecting the stages of the current request; returns the list they go into."""
    timings: Timings = []
    _recording.set(timings)
    return timings


@contextmanager
def stage(name: str, **attributes: str | int | float | bool) -> Iterator[None]:
    """One step of a request: a span in the trace and an entry in the timing breakdown."""
    started = time.perf_counter()
    with trace.get_tracer("codesearch").start_as_current_span(name, attributes=attributes):
        try:
            yield
        finally:
            timings = _recording.get()
            if timings is not None:
                timings.append((name, (time.perf_counter() - started) * 1000))


def server_timing(timings: Timings) -> str:
    """The `Server-Timing` header value. A stage that ran several times is summed."""
    totals: dict[str, float] = {}
    for name, milliseconds in timings:
        totals[name] = totals.get(name, 0.0) + milliseconds
    return ", ".join(f"{name};dur={duration:.1f}" for name, duration in totals.items())
