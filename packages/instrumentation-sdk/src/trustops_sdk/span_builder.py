"""Span envelope builder linked to TraceContext."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .identifiers import generate_span_id


@dataclass(frozen=True)
class SpanEnvelope:
    """Span timing and parent-child linkage metadata for a trace event."""

    span_id: str
    parent_span_id: str | None
    latency_ms: int | None = None


@dataclass
class SpanBuilder:
    """Tracks monotonic duration for a single span linked to a parent span."""

    parent_span_id: str | None = None
    span_id: str = field(default_factory=generate_span_id)
    _start_ns: int = field(default_factory=time.monotonic_ns)

    def finish(self, *, latency_ms: int | None = None) -> SpanEnvelope:
        """Close the span and return an immutable SpanEnvelope."""
        if latency_ms is not None and (
            not isinstance(latency_ms, int) or isinstance(latency_ms, bool) or latency_ms < 0
        ):
            raise ValueError("latency_ms must be a non-negative integer.")
        computed_ms = (
            latency_ms
            if latency_ms is not None
            else max(0, (time.monotonic_ns() - self._start_ns) // 1_000_000)
        )
        return SpanEnvelope(
            span_id=self.span_id,
            parent_span_id=self.parent_span_id,
            latency_ms=computed_ms,
        )
