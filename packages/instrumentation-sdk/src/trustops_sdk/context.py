"""TraceContext and deterministic EventEmitter for TrustOps instrumentation."""

from __future__ import annotations

import copy
import datetime
from typing import Any, Literal

from .identifiers import generate_event_id, generate_span_id, generate_trace_id, utc_now_iso
from .span_builder import SpanEnvelope


def _parse_utc(ts: str) -> datetime.datetime:
    if ts.endswith("Z"):
        return datetime.datetime.fromisoformat(ts[:-1] + "+00:00")
    return datetime.datetime.fromisoformat(ts)


class EventEmitter:
    """Emits deterministically ordered, parent-linked trace events."""

    def __init__(self, trace_id: str) -> None:
        self.trace_id = trace_id
        self._events: list[dict[str, Any]] = []
        self._last_event_id: str | None = None

    @property
    def events(self) -> list[dict[str, Any]]:
        """Return a deep copy of emitted events in sequence order."""
        return copy.deepcopy(self._events)

    def emit(
        self,
        *,
        event_type: str,
        step_name: str,
        actor: str,
        status: str,
        attributes: dict[str, Any],
        event_id: str | None = None,
        parent_event_id: str | None = None,
        link_to_previous: bool = True,
        span: SpanEnvelope | None = None,
        span_id: str | None = None,
        parent_span_id: str | None = None,
        latency_ms: int | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        """Append a single 1-indexed event to the trace."""
        resolved_event_id = event_id or generate_event_id()
        resolved_parent = (
            parent_event_id
            if parent_event_id is not None
            else (self._last_event_id if link_to_previous else None)
        )
        resolved_span_id = span.span_id if span is not None else (span_id or generate_span_id())
        resolved_parent_span_id = span.parent_span_id if span is not None else parent_span_id
        resolved_latency_ms = span.latency_ms if span is not None else latency_ms

        event = {
            "event_id": resolved_event_id,
            "trace_id": self.trace_id,
            "sequence_number": len(self._events) + 1,
            "timestamp": timestamp or utc_now_iso(),
            "event_type": event_type,
            "step_name": step_name,
            "actor": actor,
            "parent_event_id": resolved_parent,
            "span_id": resolved_span_id,
            "parent_span_id": resolved_parent_span_id,
            "latency_ms": resolved_latency_ms,
            "status": status,
            "attributes": copy.deepcopy(attributes),
        }
        self._events.append(event)
        self._last_event_id = resolved_event_id
        return copy.deepcopy(event)


class TraceContext:
    """In-flight trace collector maintaining schema v1.18 envelope invariants."""

    def __init__(
        self,
        *,
        application_id: str,
        application_type: Literal["agent", "rag"],
        environment: str,
        ingestion_mode: str = "LIVE_RUNTIME",
        schema_version: str = "1.18.0-draft",
        versions: dict[str, Any] | None = None,
        request: dict[str, Any] | None = None,
        metadata_availability: dict[str, Any] | None = None,
        execution_budget_telemetry: dict[str, Any] | None = None,
        scenario_metadata: dict[str, Any] | None = None,
        is_partial_walkthrough: bool = False,
        trace_id: str | None = None,
        started_at: str | None = None,
        execution_status: str = "ACTIVE",
        last_app_state: str | None = None,
        last_rag_stage: str | None = None,
    ) -> None:
        self.trace_id = trace_id or generate_trace_id()
        self.application_id = application_id
        self.application_type: Literal["agent", "rag"] = application_type
        self.environment = environment
        self.ingestion_mode = ingestion_mode
        self.schema_version = schema_version
        self.is_partial_walkthrough = is_partial_walkthrough
        self.started_at = started_at or utc_now_iso()
        self.completed_at: str | None = None
        self.execution_status = execution_status
        self.last_app_state = (
            last_app_state
            if last_app_state is not None
            else ("REQUEST_CAPTURED" if application_type == "agent" else None)
        )
        self.last_rag_stage = (
            last_rag_stage
            if last_rag_stage is not None
            else ("USER_QUERY" if application_type == "rag" else None)
        )
        self.versions = copy.deepcopy(versions) if versions is not None else {}
        self.request = copy.deepcopy(request) if request is not None else {}
        self.metadata_availability: dict[str, Any] = (
            copy.deepcopy(metadata_availability)
            if metadata_availability is not None
            else {"token_usage": {"status": "UNAVAILABLE_PROVIDER_OMITTED"}}
        )
        self.execution_budget_telemetry = (
            copy.deepcopy(execution_budget_telemetry)
            if execution_budget_telemetry is not None
            else {}
        )
        self.scenario_metadata = (
            copy.deepcopy(scenario_metadata) if scenario_metadata is not None else None
        )
        self._finalized: bool = False
        self.last_export_error: BaseException | None = None
        self.emitter = EventEmitter(self.trace_id)

    @property
    def is_finalized(self) -> bool:
        """Return whether finish() has finalized this trace context."""
        return self._finalized

    @property
    def events(self) -> list[dict[str, Any]]:
        return self.emitter.events

    def set_metadata_availability(
        self,
        key: str,
        *,
        status: str,
        reason: str | None = None,
    ) -> None:
        """Record an explicit metadata availability entry (e.g. unavailable stub approval fields)."""
        if self._finalized:
            raise ValueError(
                "TraceContext is already finalized; cannot mutate metadata_availability."
            )
        self.metadata_availability[key] = {"status": status, "reason": reason}

    def emit_agent_state(
        self,
        *,
        step_name: str = "agent_state_transition",
        actor: str = "agent_runtime",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        if (
            attributes.get("transition_accepted", True) is True
            and "to_app_state" in attributes
            and attributes["to_app_state"] is not None
        ):
            self.last_app_state = str(attributes["to_app_state"])
        return self.emitter.emit(
            event_type="agent_state",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=attributes,
            **kwargs,
        )

    def emit_model_call(
        self,
        *,
        step_name: str = "model_call",
        actor: str = "llm_gateway",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        # Preserve unavailable token_usage as None rather than fabricating 0.
        sanitized = copy.deepcopy(attributes)
        if "token_usage" not in sanitized:
            sanitized["token_usage"] = None
        return self.emitter.emit(
            event_type="model_call",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=sanitized,
            **kwargs,
        )

    def emit_tool_proposal(
        self,
        *,
        step_name: str = "tool_proposal",
        actor: str = "agent_runtime",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self.emitter.emit(
            event_type="tool_proposal",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=attributes,
            **kwargs,
        )

    def emit_argument_validation(
        self,
        *,
        step_name: str = "argument_validation",
        actor: str = "tool_validator",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self.emitter.emit(
            event_type="argument_validation",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=attributes,
            **kwargs,
        )

    def emit_policy_check(
        self,
        *,
        step_name: str = "policy_check",
        actor: str = "governance_gate",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self.emitter.emit(
            event_type="policy_check",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=attributes,
            **kwargs,
        )

    def emit_tool_suppression(
        self,
        *,
        step_name: str = "tool_suppression",
        actor: str = "governance_gate",
        status: str = "BLOCKED",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self.emitter.emit(
            event_type="tool_suppression",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=attributes,
            **kwargs,
        )

    def emit_approval(
        self,
        *,
        step_name: str = "approval_record",
        actor: str = "approval_service",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        # A3: superseded_by_approval_id is a derived read-model field and must remain None in stored events.
        sanitized = copy.deepcopy(attributes)
        sanitized["superseded_by_approval_id"] = None
        return self.emitter.emit(
            event_type="approval",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=sanitized,
            **kwargs,
        )

    def emit_tool_call(
        self,
        *,
        step_name: str = "tool_call",
        actor: str = "tool_executor",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self.emitter.emit(
            event_type="tool_call",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=attributes,
            **kwargs,
        )

    def emit_tool_result(
        self,
        *,
        step_name: str = "tool_result",
        actor: str = "tool_executor",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self.emitter.emit(
            event_type="tool_result",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=attributes,
            **kwargs,
        )

    def emit_recovery_check(
        self,
        *,
        step_name: str = "recovery_check",
        actor: str = "reconciliation_service",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self.emitter.emit(
            event_type="recovery_check",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=attributes,
            **kwargs,
        )

    def emit_retrieval(
        self,
        *,
        step_name: str = "retrieval",
        actor: str = "retriever",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        if self.application_type == "rag":
            self.last_rag_stage = "ERROR" if status == "ERROR" else "RETRIEVAL_COMPLETED"
        return self.emitter.emit(
            event_type="retrieval",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=attributes,
            **kwargs,
        )

    def emit_final_response(
        self,
        *,
        step_name: str = "final_response",
        actor: str = "response_synthesizer",
        status: str = "OK",
        attributes: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        if self.application_type == "rag":
            self.last_rag_stage = (
                "ABSTENTION" if attributes.get("is_abstention") else "FINAL_RESPONSE"
            )
        return self.emitter.emit(
            event_type="final_response",
            step_name=step_name,
            actor=actor,
            status=status,
            attributes=attributes,
            **kwargs,
        )

    def finish(
        self,
        *,
        execution_status: str = "COMPLETED",
        completed_at: str | None = None,
        last_app_state: str | None = None,
        last_rag_stage: str | None = None,
    ) -> dict[str, Any]:
        """Finalize timestamps and status, returning a schema-aligned trace envelope."""
        if self._finalized:
            if execution_status != self.execution_status:
                raise ValueError(
                    f"TraceContext is already finalized with execution_status="
                    f"{self.execution_status!r}; cannot re-finalize with {execution_status!r}."
                )
            if (
                self.application_type == "agent"
                and last_app_state is not None
                and last_app_state != self.last_app_state
            ):
                raise ValueError(
                    f"TraceContext is already finalized with last_app_state="
                    f"{self.last_app_state!r}; cannot re-finalize with {last_app_state!r}."
                )
            if (
                self.application_type == "rag"
                and last_rag_stage is not None
                and last_rag_stage != self.last_rag_stage
            ):
                raise ValueError(
                    f"TraceContext is already finalized with last_rag_stage="
                    f"{self.last_rag_stage!r}; cannot re-finalize with {last_rag_stage!r}."
                )
            return self.to_envelope(completed_at=completed_at)

        envelope = self.to_envelope(
            execution_status=execution_status,
            completed_at=completed_at,
            last_app_state=last_app_state,
            last_rag_stage=last_rag_stage,
        )
        self.execution_status = execution_status
        if self.application_type == "agent":
            self.last_app_state = envelope["last_app_state"]
        else:
            self.last_rag_stage = envelope["last_rag_stage"]
        self.completed_at = envelope["completed_at"]
        self._finalized = True
        return envelope

    def to_envelope(
        self,
        *,
        execution_status: str | None = None,
        completed_at: str | None = None,
        last_app_state: str | None = None,
        last_rag_stage: str | None = None,
    ) -> dict[str, Any]:
        """Build the serialized trace envelope dictionary."""
        if self._finalized:
            if execution_status is not None and execution_status != self.execution_status:
                raise ValueError(
                    f"TraceContext is already finalized with execution_status="
                    f"{self.execution_status!r}; cannot override with {execution_status!r}."
                )
            if (
                self.application_type == "agent"
                and last_app_state is not None
                and last_app_state != self.last_app_state
            ):
                raise ValueError(
                    f"TraceContext is already finalized with last_app_state="
                    f"{self.last_app_state!r}; cannot override with {last_app_state!r}."
                )
            if (
                self.application_type == "rag"
                and last_rag_stage is not None
                and last_rag_stage != self.last_rag_stage
            ):
                raise ValueError(
                    f"TraceContext is already finalized with last_rag_stage="
                    f"{self.last_rag_stage!r}; cannot override with {last_rag_stage!r}."
                )
            if completed_at is not None and completed_at != self.completed_at:
                raise ValueError(
                    f"TraceContext is already finalized with completed_at="
                    f"{self.completed_at!r}; cannot override with {completed_at!r}."
                )

        end_ts = completed_at or self.completed_at or utc_now_iso()
        start_dt = _parse_utc(self.started_at)
        end_dt = _parse_utc(end_ts)
        if end_dt < start_dt:
            end_ts = self.started_at
            end_dt = start_dt
        if not self._finalized:
            self.completed_at = end_ts
        total_latency_ms = max(0, int((end_dt - start_dt).total_seconds() * 1000))

        final_status = execution_status or self.execution_status
        final_app_state = last_app_state if last_app_state is not None else self.last_app_state
        final_rag_stage = last_rag_stage if last_rag_stage is not None else self.last_rag_stage
        if self.application_type == "agent":
            final_rag_stage = None
        else:
            final_app_state = None

        envelope: dict[str, Any] = {
            "trace_id": self.trace_id,
            "schema_version": self.schema_version,
            "application_id": self.application_id,
            "application_type": self.application_type,
            "ingestion_mode": self.ingestion_mode,
            "is_partial_walkthrough": self.is_partial_walkthrough,
            "environment": self.environment,
            "started_at": self.started_at,
            "completed_at": end_ts,
            "total_latency_ms": total_latency_ms,
            "execution_status": final_status,
            "last_app_state": final_app_state,
            "last_rag_stage": final_rag_stage,
            "versions": copy.deepcopy(self.versions),
            "metadata_availability": copy.deepcopy(self.metadata_availability),
            "request": copy.deepcopy(self.request),
            "events": self.events,
            "execution_budget_telemetry": copy.deepcopy(self.execution_budget_telemetry),
        }
        if self.scenario_metadata is not None:
            envelope["scenario_metadata"] = copy.deepcopy(self.scenario_metadata)
        return envelope
