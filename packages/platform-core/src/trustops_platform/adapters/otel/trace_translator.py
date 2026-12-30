"""Lightweight translator normalizing pinned OTel GenAI spans into TraceEventRecords."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from trustops_platform.domain.trace_aggregate import TraceEventRecord


class OtelTraceTranslator:
    """Translates pinned OTel GenAI span dictionaries into canonical TraceEventRecord objects."""

    @staticmethod
    def to_trace_event(
        *,
        trace_id: str,
        otel_attributes: dict[str, Any],
        sequence_number: int,
        timestamp: datetime | None = None,
        step_name: str | None = None,
        actor: str = "otel_span_translator",
        parent_event_id: str | None = None,
        latency_ms: int | None = None,
        status: str = "OK",
    ) -> TraceEventRecord:
        """Convert a pinned OTel span attribute map into a TraceEventRecord."""
        event_type = str(otel_attributes.get("trustops.event_type") or "model_call")
        event_id = str(otel_attributes.get("trustops.event_id") or f"evt_{sequence_number}")
        span_id = (
            str(otel_attributes["trustops.span_id"])
            if otel_attributes.get("trustops.span_id") is not None
            else None
        )
        parent_span_id = (
            str(otel_attributes["trustops.parent_span_id"])
            if otel_attributes.get("trustops.parent_span_id") is not None
            else None
        )
        normalized_attrs: dict[str, Any] = {}
        if event_type == "model_call":
            normalized_attrs = {
                "provider": otel_attributes.get("gen_ai.system"),
                "model_id": otel_attributes.get("gen_ai.request.model"),
                "returned_model_version": otel_attributes.get("gen_ai.response.model"),
                "step_purpose": otel_attributes.get("gen_ai.operation.name"),
                "operation_profile_id": otel_attributes.get(
                    "trustops.model_call.operation_profile_id"
                ),
                "effective_config_ref": otel_attributes.get(
                    "trustops.model_call.effective_config_ref"
                ),
                "token_usage": (
                    {
                        "prompt_tokens": otel_attributes.get("gen_ai.usage.input_tokens"),
                        "completion_tokens": otel_attributes.get("gen_ai.usage.output_tokens"),
                    }
                    if otel_attributes.get("gen_ai.usage.input_tokens") is not None
                    or otel_attributes.get("gen_ai.usage.output_tokens") is not None
                    else None
                ),
            }
        elif event_type == "policy_check":
            normalized_attrs = {
                "check_id": otel_attributes.get("trustops.governance.check_id"),
                "check_mode": otel_attributes.get("trustops.governance.check_mode"),
                "action_verdict": otel_attributes.get("trustops.governance.action_verdict"),
                "verdict_basis": otel_attributes.get("trustops.governance.verdict_basis"),
                "policy_bundle_version": otel_attributes.get(
                    "trustops.governance.policy_bundle_version"
                ),
            }
        elif event_type in {"tool_proposal", "tool_call", "tool_result", "tool_suppression"}:
            normalized_attrs = {
                "tool_name": otel_attributes.get("gen_ai.tool.name"),
                "call_id": otel_attributes.get("gen_ai.tool.call.id"),
                "arguments_digest": otel_attributes.get("trustops.tool.arguments_digest"),
                "side_effect_state": otel_attributes.get("trustops.tool.side_effect_state"),
            }

        return TraceEventRecord(
            trace_id=trace_id,
            event_id=event_id,
            sequence_number=sequence_number,
            timestamp=timestamp or datetime.now(UTC),
            event_type=event_type,
            step_name=step_name or event_type,
            actor=actor,
            parent_event_id=parent_event_id,
            span_id=span_id,
            parent_span_id=parent_span_id,
            latency_ms=latency_ms,
            status=status,
            attributes=normalized_attrs,
        )
