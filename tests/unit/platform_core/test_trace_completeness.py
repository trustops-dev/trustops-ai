"""Unit and API contract tests for Week 4 trace completeness measurement."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from trustops_api.routers.traces import _to_trace_detail_response
from trustops_platform.domain import (
    TraceEventRecord,
    TraceRecord,
    measure_batch_completeness,
    measure_trace_completeness,
)


def _ev(
    trace_id: str,
    event_id: str,
    seq: int,
    event_type: str,
    parent_event_id: str | None,
) -> TraceEventRecord:
    return TraceEventRecord(
        trace_id=trace_id,
        event_id=event_id,
        sequence_number=seq,
        timestamp=datetime(2026, 11, 20, 10, 0, seq, tzinfo=UTC),
        event_type=event_type,
        step_name=event_type,
        actor="test_actor",
        parent_event_id=parent_event_id,
        span_id=f"sp_{seq}",
        parent_span_id=None,
        latency_ms=10,
        status="OK",
        attributes={},
    )


def _trace(
    *,
    trace_id: str,
    application_type: Literal["agent", "rag"],
    execution_status: str = "COMPLETED",
    events: tuple[TraceEventRecord, ...],
    versions: dict[str, Any] | None = None,
    budget: dict[str, Any] | None = None,
    is_partial_walkthrough: bool = False,
) -> TraceRecord:
    return TraceRecord(
        trace_id=trace_id,
        schema_version="1.18.0-draft",
        application_id="procurement-agent" if application_type == "agent" else "enterprise-rag",
        application_type=application_type,
        ingestion_mode="LIVE_RUNTIME",
        is_partial_walkthrough=is_partial_walkthrough,
        environment="test",
        started_at=datetime(2026, 11, 20, 10, 0, 0, tzinfo=UTC),
        completed_at=datetime(2026, 11, 20, 10, 0, 5, tzinfo=UTC),
        total_latency_ms=5000,
        execution_status=execution_status,
        last_app_state="COMPLETION" if application_type == "agent" else None,
        last_rag_stage="FINAL_RESPONSE" if application_type == "rag" else None,
        versions=(
            versions
            if versions is not None
            else (
                {"application_version": "proc_v1.0.0"}
                if application_type == "agent"
                else {
                    "application_version": "rag_v1.0.0",
                    "retriever_version": "hybrid_v1",
                    "corpus_version": "corp_v1",
                }
            )
        ),
        metadata_availability={"token_usage": {"status": "UNAVAILABLE_PROVIDER_OMITTED"}},
        request={"request_id": f"req_{trace_id}", "user_query": "test"},
        execution_budget_telemetry=budget if budget is not None else {},
        events=events,
    )


def test_complete_procurement_and_rag_traces_report_complete_and_preserve_absent_missing_events() -> (
    None
):
    proc = _trace(
        trace_id="tr_proc_ok",
        application_type="agent",
        events=(
            _ev("tr_proc_ok", "e1", 1, "agent_state", None),
            _ev("tr_proc_ok", "e2", 2, "final_response", "e1"),
        ),
    )
    rag = _trace(
        trace_id="tr_rag_ok",
        application_type="rag",
        events=(
            _ev("tr_rag_ok", "r1", 1, "retrieval", None),
            _ev("tr_rag_ok", "r2", 2, "model_call", "r1"),
            _ev("tr_rag_ok", "r3", 3, "final_response", "r2"),
        ),
        budget={"expected_event_count": 3},
    )

    rep_proc = measure_trace_completeness(proc)
    assert rep_proc.evidence_completeness == "COMPLETE"
    assert rep_proc.sequence_contiguous is True
    assert rep_proc.parent_link_valid is True
    assert rep_proc.missing_required_event_types == ()
    # No expected_event_count and no gaps => missing_events stays None (TRD-82 absent semantics)
    assert rep_proc.missing_events is None

    rep_rag = measure_trace_completeness(rag)
    assert rep_rag.evidence_completeness == "COMPLETE"
    assert rep_rag.expected_event_count == 3
    # Explicit expected_event_count matching received contiguous sequence => explicit empty tuple
    assert rep_rag.missing_events == ()
    assert rep_rag.missing_version_keys == ()

    # API serializer preserves TRD-82 absent vs empty list semantics & deterministic event ordering
    detail_proc = _to_trace_detail_response(proc)
    assert detail_proc.evidence_completeness == "COMPLETE"
    assert detail_proc.event_count is None
    assert detail_proc.missing_events is None

    detail_rag = _to_trace_detail_response(rag)
    assert detail_rag.evidence_completeness == "COMPLETE"
    assert detail_rag.event_count == 3
    assert detail_rag.missing_events == []


def test_internal_sequence_gap_and_trailing_gap_produce_incomplete_with_missing_events() -> None:
    rag_internal_gap = _trace(
        trace_id="tr_rag_gap",
        application_type="rag",
        events=(
            _ev("tr_rag_gap", "r3", 3, "final_response", "r1"),
            _ev("tr_rag_gap", "r1", 1, "retrieval", None),
        ),
    )
    rep_gap = measure_trace_completeness(rag_internal_gap)
    assert rep_gap.evidence_completeness == "INCOMPLETE"
    assert rep_gap.internal_gap_sequences == (2,)
    assert rep_gap.missing_required_event_types == ("model_call",)
    assert rep_gap.missing_events is not None
    assert [m.sequence_number for m in rep_gap.missing_events] == [2]

    # Detail response sorts events by sequence_number ASC and surfaces missing_events
    detail_gap = _to_trace_detail_response(rag_internal_gap)
    assert [ev.sequence_number for ev in detail_gap.events] == [1, 3]
    assert detail_gap.evidence_completeness == "INCOMPLETE"
    assert detail_gap.missing_events is not None
    assert detail_gap.missing_events[0]["sequence_number"] == 2

    # Trailing missing events via expected_event_count
    proc_trailing = _trace(
        trace_id="tr_proc_trailing",
        application_type="agent",
        execution_status="BLOCKED",
        events=(_ev("tr_proc_trailing", "e1", 1, "agent_state", None),),
        budget={"expected_event_count": 3},
    )
    rep_trailing = measure_trace_completeness(proc_trailing)
    assert rep_trailing.evidence_completeness == "INCOMPLETE"
    assert rep_trailing.trailing_gap_sequences == (2, 3)
    assert rep_trailing.missing_events is not None
    assert [m.sequence_number for m in rep_trailing.missing_events] == [2, 3]


def test_broken_parent_links_inconsistent_count_and_missing_version() -> None:
    orphan = _trace(
        trace_id="tr_orphan",
        application_type="agent",
        events=(
            _ev("tr_orphan", "e1", 1, "agent_state", None),
            _ev("tr_orphan", "e2", 2, "final_response", "missing_parent"),
        ),
    )
    rep_orphan = measure_trace_completeness(orphan)
    assert rep_orphan.evidence_completeness == "INCOMPLETE"
    assert rep_orphan.parent_link_valid is False
    assert rep_orphan.broken_parent_event_ids == ("e2",)

    inconsistent = _trace(
        trace_id="tr_inconsistent",
        application_type="agent",
        events=(
            _ev("tr_inconsistent", "e1", 1, "agent_state", None),
            _ev("tr_inconsistent", "e2", 2, "final_response", "e1"),
        ),
        budget={"expected_event_count": 1},
    )
    rep_inc = measure_trace_completeness(inconsistent)
    assert rep_inc.inconsistent_expected_count is True
    assert rep_inc.evidence_completeness == "INCONCLUSIVE"

    no_ver = _trace(
        trace_id="tr_no_ver",
        application_type="agent",
        events=(
            _ev("tr_no_ver", "e1", 1, "agent_state", None),
            _ev("tr_no_ver", "e2", 2, "final_response", "e1"),
        ),
        versions={},
    )
    rep_no_ver = measure_trace_completeness(no_ver)
    assert rep_no_ver.has_application_version is False
    assert rep_no_ver.evidence_completeness == "INCONCLUSIVE"


def test_batch_completeness_metrics_aggregate_required_coverage_and_overhead() -> None:
    proc_ok = _trace(
        trace_id="tr_b_1",
        application_type="agent",
        events=(
            _ev("tr_b_1", "e1", 1, "agent_state", None),
            _ev("tr_b_1", "e2", 2, "final_response", "e1"),
        ),
    )
    rag_ok = _trace(
        trace_id="tr_b_2",
        application_type="rag",
        execution_status="ABSTAINED",
        events=(
            _ev("tr_b_2", "r1", 1, "retrieval", None),
            _ev("tr_b_2", "r2", 2, "final_response", "r1"),
        ),
    )
    rag_incomplete = _trace(
        trace_id="tr_b_3",
        application_type="rag",
        execution_status="COMPLETED",
        events=(
            _ev("tr_b_3", "r1", 1, "retrieval", None),
            _ev("tr_b_3", "r2", 2, "final_response", "r1"),
        ),
    )

    batch = measure_batch_completeness(
        [proc_ok, rag_ok, rag_incomplete],
        attempted_ingestions=3,
        successful_ingestions=3,
        dashboard_retrievable_count=3,
        sdk_overhead_ms_samples=[1.2, 2.4, 3.0],
    )
    assert batch.total_traces == 3
    assert batch.complete_count == 2
    assert batch.incomplete_count == 1
    assert batch.inconclusive_count == 0
    assert batch.completeness_rate == round(2 / 3, 4)
    assert batch.parent_integrity_rate == 1.0
    assert batch.version_provenance_rate == 1.0
    assert batch.required_event_type_coverage == {
        "agent_state": 1.0,
        "final_response": 1.0,
        "model_call": 0.0,
        "retrieval": 1.0,
    }
    assert batch.ingestion_success_rate == 1.0
    assert batch.trace_to_dashboard_availability_rate == 1.0
    assert batch.mean_sdk_overhead_ms == 2.2
    assert batch.max_sdk_overhead_ms == 3.0
