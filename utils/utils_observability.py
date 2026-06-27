"""
LLM Observability Module
========================
Initializes OpenTelemetry-based tracing for all LLM, embedding, and retrieval calls
using Arize Phoenix OpenInference auto-instrumentors.

Dual export:
  - Phoenix collector (sidecar in staging/prod, localhost in local dev) for real-time UI
  - Azure Monitor / Application Insights for persistent storage and KQL queries

Singleton pattern: init_observability() is safe to call multiple times; only the first
call performs initialization. Subsequent calls are no-ops.

Environment variables:
  - PHOENIX_COLLECTOR_ENDPOINT: OTLP endpoint for Phoenix (default: http://localhost:6006)
  - APPLICATIONINSIGHTS_CONNECTION_STRING: App Insights connection string (optional)
  - OTEL_SERVICE_NAME: Service name for trace attributes (default: ama-function-app)
  - PHOENIX_PROJECT_NAME: Project name for Phoenix UI grouping (default: ama-llm-observability)
"""

import os
import logging
import threading
from contextlib import contextmanager

logger = logging.getLogger(__name__)

_initialized = False
_init_lock = threading.Lock()
_tracer = None


def init_observability() -> None:
    """
    Initialize LLM observability with OpenTelemetry tracing.

    Sets up:
    1. TracerProvider with BatchSpanProcessors (async, no request latency impact)
    2. OTLPSpanExporter → Phoenix collector for real-time trace UI
    3. AzureMonitorTraceExporter → Application Insights for persistent storage (if configured)
    4. OpenAI SDK auto-instrumentation (covers NativeAzureOpenAI + LlamaIndex internal calls)
    5. LlamaIndex auto-instrumentation (covers query engines, retrievers, TreeSummarize, etc.)

    Thread-safe singleton — only initializes once regardless of how many times it's called.
    Gracefully degrades if Phoenix collector is unreachable (traces silently dropped).
    """
    global _initialized
    if _initialized:
        return

    with _init_lock:
        if _initialized:
            return

        try:
            _setup_tracing()
            _initialized = True
            logger.info("[Observability] LLM observability initialized successfully")
        except Exception as e:
            logger.warning(f"[Observability] Failed to initialize LLM observability: {e}. "
                           "Application will continue without LLM tracing.")


def _setup_tracing() -> None:
    """Configure TracerProvider, exporters, and instrumentors."""
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    service_name = os.environ.get("OTEL_SERVICE_NAME", "ama-function-app")
    project_name = os.environ.get("PHOENIX_PROJECT_NAME", "ama-llm-observability")
    phoenix_endpoint = os.environ.get("PHOENIX_COLLECTOR_ENDPOINT", "http://localhost:6006")
    appinsights_conn_str = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING")

    resource = Resource.create({
        "service.name": service_name,
        "deployment.environment": os.environ.get("AZURE_FUNCTIONS_ENVIRONMENT", "Development"),
        "phoenix.project.name": project_name,
    })

    provider = TracerProvider(resource=resource)

    # Exporter 1: Phoenix collector (sidecar or local)
    otlp_endpoint = f"{phoenix_endpoint.rstrip('/')}/v1/traces"
    phoenix_exporter = OTLPSpanExporter(endpoint=otlp_endpoint)
    provider.add_span_processor(BatchSpanProcessor(phoenix_exporter))
    logger.info(f"[Observability] Phoenix OTLP exporter → {otlp_endpoint}")

    # Exporter 2: Azure Monitor / Application Insights (if configured)
    if appinsights_conn_str:
        try:
            from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter
            az_exporter = AzureMonitorTraceExporter(connection_string=appinsights_conn_str)
            provider.add_span_processor(BatchSpanProcessor(az_exporter))
            logger.info("[Observability] Azure Monitor exporter → Application Insights")
        except ImportError:
            logger.warning("[Observability] azure-monitor-opentelemetry-exporter not installed. "
                           "Skipping App Insights export.")
        except Exception as e:
            logger.warning(f"[Observability] Failed to configure Azure Monitor exporter: {e}")

    # Register the provider globally
    from opentelemetry import trace
    trace.set_tracer_provider(provider)

    # Auto-instrument OpenAI SDK (covers NativeAzureOpenAI, beta.chat.completions.parse, etc.)
    try:
        from openinference.instrumentation.openai import OpenAIInstrumentor
        OpenAIInstrumentor().instrument(tracer_provider=provider)
        logger.info("[Observability] OpenAI SDK auto-instrumentation enabled")
    except Exception as e:
        logger.warning(f"[Observability] OpenAI instrumentation failed: {e}")

    # Auto-instrument LlamaIndex (covers llm.complete, TreeSummarize, retrievers, embeddings)
    try:
        from openinference.instrumentation.llama_index import LlamaIndexInstrumentor
        LlamaIndexInstrumentor().instrument(tracer_provider=provider)
        logger.info("[Observability] LlamaIndex auto-instrumentation enabled")
    except Exception as e:
        logger.warning(f"[Observability] LlamaIndex instrumentation failed: {e}")


def get_tracer():
    """Return the application tracer for creating custom spans.

    Returns a no-op tracer if observability is not initialized.
    """
    global _tracer
    if _tracer is None:
        from opentelemetry import trace
        _tracer = trace.get_tracer("ama-function-app")
    return _tracer


@contextmanager
def trace_operation(name, attributes=None):
    """Context manager to create a root/parent span wrapping an operation.

    All auto-instrumented LLM/embedding/retrieval calls made inside this context
    will appear as children of this span in Phoenix, creating the tree view.

    Args:
        name: Span name (e.g., "promptflow", "followup_generation")
        attributes: Optional dict of span attributes (e.g., audience, query)

    Usage:
        with trace_operation("promptflow", {"query": query, "audience": audience}):
            # all LLM calls here become children
            result = execute_query(...)
    """
    tracer = get_tracer()
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for key, value in attributes.items():
                if value is not None:
                    span.set_attribute(key, str(value) if not isinstance(value, (str, int, float, bool)) else value)
        try:
            yield span
        except Exception as e:
            span.set_attribute("error", True)
            span.set_attribute("error.message", str(e))
            raise
