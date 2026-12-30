"""Pinned OpenTelemetry GenAI attribute mapper for TrustOps SDK."""

from __future__ import annotations

from typing import Any

from ..trustops_sdk import OTelGenAIMapper


class OTelSpanMapper:
    """Maps TrustOps trace envelopes and events to pinned OTel GenAI span attributes."""

    @staticmethod
    def map_event(trace_envelope: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        """Map one TrustOps event to pinned OTel GenAI semantic attributes."""
        mapped = OTelGenAIMapper.to_otel_span_attributes(trace_envelope, event)
        if event.get("span_id") is not None:
            mapped["trustops.span_id"] = event.get("span_id")
        if event.get("parent_span_id") is not None:
            mapped["trustops.parent_span_id"] = event.get("parent_span_id")
        return mapped

    @classmethod
    def map_trace(cls, trace_envelope: dict[str, Any]) -> list[dict[str, Any]]:
        """Map every event in a trace envelope into ordered OTel attribute payloads."""
        events = trace_envelope.get("events", [])
        return [cls.map_event(trace_envelope, ev) for ev in events if isinstance(ev, dict)]
