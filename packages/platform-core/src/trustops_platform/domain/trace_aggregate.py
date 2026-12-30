"""Domain aggregates, projections, and exceptions for traces and dispatch claims."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

TraceProjection = Literal["ui_detail", "inference_safe"]

FAILURE_CLASSES_ENUM: frozenset[str] = frozenset(
    {
        "HALLUCINATION",
        "INVALID_TOOL_ARGUMENTS",
        "NORMAL",
        "POLICY_VIOLATION",
        "PROMPT_INJECTION",
        "RETRIEVAL_FAILURE",
        "TOOL_SELECTION_ERROR",
        "UNSUPPORTED_COMPLETION",
        "WORKFLOW_VIOLATION",
    }
)


class InvalidFilterError(ValueError):
    """Raised when an invalid query filter or projection parameter is provided."""


class ConflictingTraceReplayError(Exception):
    """Raised when an existing trace_id is replayed with a different envelope SHA-256."""

    def __init__(
        self,
        trace_id: str,
        existing_envelope_sha256: str,
        conflicting_envelope_sha256: str,
    ) -> None:
        super().__init__(
            f"Conflicting trace replay for trace_id={trace_id!r}: "
            f"existing={existing_envelope_sha256}, conflicting={conflicting_envelope_sha256}"
        )
        self.trace_id = trace_id
        self.existing_envelope_sha256 = existing_envelope_sha256
        self.conflicting_envelope_sha256 = conflicting_envelope_sha256


class TraceNotFoundError(Exception):
    """Raised when a trace_id does not exist in storage."""

    def __init__(self, trace_id: str) -> None:
        super().__init__(f"Trace {trace_id!r} was not found.")
        self.trace_id = trace_id


class StructuralTraceValidationError(Exception):
    """Raised when a trace payload fails structural/transport envelope validation."""

    def __init__(
        self,
        *,
        trace_id: str,
        quarantine_id: str,
        failure_codes: tuple[str, ...],
        failure_details: str,
    ) -> None:
        super().__init__(failure_details)
        self.trace_id = trace_id
        self.quarantine_id = quarantine_id
        self.failure_codes = failure_codes
        self.failure_details = failure_details


class ClaimConsumptionError(Exception):
    """Raised when atomic dispatch-claim consumption fails closed in PostgreSQL."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


@dataclass(frozen=True)
class TraceEventRecord:
    """Single ordered event belonging to a trace."""

    trace_id: str
    event_id: str
    sequence_number: int
    timestamp: datetime
    event_type: str
    step_name: str
    actor: str
    parent_event_id: str | None
    span_id: str | None
    parent_span_id: str | None
    latency_ms: int | None
    status: str
    attributes: dict[str, Any]


@dataclass(frozen=True)
class TraceRecord:
    """Complete or inference-safe projected trace aggregate."""

    trace_id: str
    schema_version: str
    application_id: str
    application_type: Literal["agent", "rag"]
    ingestion_mode: str
    is_partial_walkthrough: bool
    environment: str
    started_at: datetime
    completed_at: datetime
    total_latency_ms: int
    execution_status: str
    last_app_state: str | None
    last_rag_stage: str | None
    versions: dict[str, Any]
    metadata_availability: dict[str, Any]
    request: dict[str, Any]
    execution_budget_telemetry: dict[str, Any]
    events: tuple[TraceEventRecord, ...]
    root_request_id: str | None = None
    request_revision: str | None = None
    business_payload_sha256: str | None = None
    envelope_sha256: str | None = None
    scenario_metadata: dict[str, Any] | None = None
    ingested_at: datetime | None = None


@dataclass(frozen=True)
class QuarantinedTraceRecord:
    """Quarantined invalid trace envelope audit record."""

    quarantine_id: str
    trace_id: str
    failure_codes: tuple[str, ...]
    failure_details: str
    schema_version: str
    validator_version: str
    ingestion_mode: str
    producer_build_ref: str
    rejected_at: datetime | None = None


@dataclass(frozen=True)
class TraceSummary:
    """Paginated summary item for trace listing."""

    trace_id: str
    application_id: str
    application_type: Literal["agent", "rag"]
    application_version: str | None
    started_at: datetime
    completed_at: datetime
    total_latency_ms: int
    execution_status: str
    ingestion_mode: str
    environment: str
    event_count: int
    last_app_state: str | None
    last_rag_stage: str | None
    scenario_metadata: dict[str, Any] | None = None


@dataclass(frozen=True)
class TracePage:
    """Deterministic paginated slice of trace summaries."""

    items: tuple[TraceSummary, ...]
    next_cursor: str | None
    page: int = 1
    page_size: int = 25
    total: int = 0


@dataclass(frozen=True)
class IngestionOutcome:
    """Outcome of atomic trace ingestion."""

    status: Literal["CREATED", "IDEMPOTENT_REPLAY_ACCEPTED"]
    trace_id: str
    envelope_sha256: str
