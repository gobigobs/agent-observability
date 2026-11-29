"""OpenTelemetry setup.

Spans go to three places:
  1. ConsoleSpanExporter — every span printed to stdout (visible in logs).
  2. InMemorySpanExporter — kept in process for inspection.
  3. SQLiteSpanExporter — writes every finished span into the store's
     `spans` table. THIS is what the dashboard aggregates from.
  4. OTLP HTTP exporter — only if OTEL_EXPORTER_OTLP_ENDPOINT is set
     (e.g. a local collector on :4318). The demo works with zero external
     services; Jaeger/collector is optional, see README.
"""
import logging
import os
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor,
    SpanExporter, SpanExportResult,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

log = logging.getLogger("agent-observability.tracing")


class SQLiteSpanExporter(SpanExporter):
    """A real OTel exporter that persists finished spans to SQLite."""

    def __init__(self, store):
        self.store = store

    def export(self, spans):
        try:
            for s in spans:
                ctx = s.get_span_context()
                attrs = dict(s.attributes or {})
                # Flatten event-free, JSON-safe attributes.
                self.store.insert_span(
                    trace_id=format(ctx.trace_id, "032x"),
                    span_id=format(ctx.span_id, "016x"),
                    parent_span_id=(format(s.parent.span_id, "016x")
                                    if s.parent else None),
                    name=s.name,
                    start_ms=s.start_time / 1e6,
                    duration_ms=(s.end_time - s.start_time) / 1e6,
                    status=s.status.status_code.name,
                    attributes=attrs,
                )
        except Exception:
            log.exception("SQLiteSpanExporter failed")
            return SpanExportResult.FAILURE
        return SpanExportResult.SUCCESS

    def shutdown(self):
        pass

    def force_flush(self, timeout_millis=30000):
        return True


def setup_tracing(store, service_name="agent-observability"):
    provider = TracerProvider(
        resource=Resource.create({"service.name": service_name}))
    memory_exporter = InMemorySpanExporter()

    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    provider.add_span_processor(SimpleSpanProcessor(memory_exporter))
    # Simple (synchronous) processor for SQLite so the dashboard sees each
    # finished span immediately, with no batching delay.
    provider.add_span_processor(
        SimpleSpanProcessor(SQLiteSpanExporter(store)))

    otlp_endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if otlp_endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter)
            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint)))
            log.info("OTLP exporter enabled -> %s", otlp_endpoint)
        except Exception:
            log.exception("OTLP exporter unavailable; continuing without it")
    else:
        log.info("No OTEL_EXPORTER_OTLP_ENDPOINT set; "
                 "spans go to console + in-memory + SQLite only.")

    trace.set_tracer_provider(provider)
    return trace.get_tracer("agent-observability"), memory_exporter
