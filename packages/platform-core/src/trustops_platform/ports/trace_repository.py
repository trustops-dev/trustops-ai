"""Port interface for trace ingestion, projection queries, quarantine, and claim consumption."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from trustops_platform.domain.trace_aggregate import (
    IngestionOutcome,
    QuarantinedTraceRecord,
    TracePage,
    TraceProjection,
    TraceRecord,
)


class TraceRepository(Protocol):
    """Persistence contract for traces, events, quarantine rejects, and dispatch claims."""

    def ingest_trace_atomic(self, trace: TraceRecord) -> IngestionOutcome:
        """Persist a trace and all events atomically, enforcing replay/conflict semantics."""
        ...

    def get_trace(
        self,
        trace_id: str,
        *,
        projection: TraceProjection = "ui_detail",
    ) -> TraceRecord | None:
        """Retrieve a trace and its ordered events under the requested projection."""
        ...

    def list_traces(
        self,
        *,
        application_id: str | None = None,
        application_type: str | None = None,
        application_version: str | None = None,
        execution_status: str | None = None,
        failure_class: str | None = None,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
        limit: int = 25,
        cursor: str | None = None,
        page: int | None = None,
        page_size: int | None = None,
        projection: TraceProjection = "inference_safe",
    ) -> TracePage:
        """List traces ordered deterministically by (started_at DESC, trace_id ASC)."""
        ...

    def record_quarantine_reject(self, reject: QuarantinedTraceRecord) -> None:
        """Persist a structural validation failure record into quarantined_trace_rejects."""
        ...

    def consume_dispatch_claim_atomic(
        self,
        *,
        consumption_record_id: str,
        dispatch_claim_id: str,
        root_request_id: str,
        request_revision: str,
        trace_id: str,
        preallocated_at_proposal_id: str,
        bound_authorization_check_id: str,
        transition_state_event_id: str,
        resulting_state_revision_id: str,
        consumed_by_call_id: str,
        supplier_id: str,
        bound_supplier_version: str,
        bound_policy_version: str,
        bound_policy_bundle_version: str,
        approval_id: str | None = None,
        bound_approval_version: str | None = None,
        bound_decision_seq: int | None = None,
        consumed_at: datetime | None = None,
    ) -> bool:
        """Atomically verify live policy/supplier/approval state and consume a single-use claim."""
        ...
