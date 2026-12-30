"""OpenTelemetry-compatible span recording with optional Langfuse export note."""

from __future__ import annotations

import time
from collections import deque
from contextlib import contextmanager
from typing import Any, Generator

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider

_provider = TracerProvider()
trace.set_tracer_provider(_provider)
_tracer = trace.get_tracer("cognira-ai")

# Bounded ring buffer for local Observability dashboard (real runtime spans).
_RECENT_SPANS: deque[dict[str, Any]] = deque(maxlen=400)


@contextmanager
def record_span(name: str, attributes: dict[str, Any] | None = None) -> Generator[dict[str, Any], None, None]:
    start = time.perf_counter()
    span_info: dict[str, Any] = {
        "name": name,
        "attributes": dict(attributes or {}),
        "status": "ok",
        "error": "",
    }
    with _tracer.start_as_current_span(name) as otel_span:
        for k, v in (attributes or {}).items():
            if isinstance(v, (str, int, float, bool)):
                otel_span.set_attribute(k, v)
        try:
            yield span_info
        except Exception as exc:
            span_info["status"] = "error"
            span_info["error"] = f"{type(exc).__name__}: {exc}"
            otel_span.record_exception(exc)
            raise
        finally:
            span_info["duration_ms"] = round((time.perf_counter() - start) * 1000.0, 2)
            span_info["timestamp"] = time.time()
            _RECENT_SPANS.append(span_info)


def recent_spans(limit: int = 100) -> list[dict[str, Any]]:
    items = list(_RECENT_SPANS)
    items.reverse()
    return items[:limit]
