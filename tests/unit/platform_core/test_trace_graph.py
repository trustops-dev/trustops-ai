"""Unit tests for Week 4 parent/order execution graph derivation."""

from __future__ import annotations

from datetime import UTC, datetime

from trustops_platform.domain import (
    GRAPH_SCHEMA_VERSION,
    TraceEventRecord,
    TraceRecord,
    build_parent_order_graph,
)


def _make_event(
    *,
    event_id: str,
    seq: int,
    event_type: str,
    parent_event_id: str | None,
    attributes: dict[str, object] | None = None,
    latency_ms: int | None = None,
) -> TraceEventRecord:
    return TraceEventRecord(
        trace_id="tr_graph_unit",
        event_id=event_id,
        sequence_number=seq,
        timestamp=datetime(2026, 11, 20, 12, 0, seq, tzinfo=UTC),
        event_type=event_type,
        step_name=event_type,
        actor="procurement_agent",
        parent_event_id=parent_event_id,
        span_id=f"sp_{seq}",
        parent_span_id=None,
        latency_ms=latency_ms,
        status="OK",
        attributes=dict(attributes or {}),
    )


def test_build_parent_order_graph_sorts_events_preserves_null_latency_and_action_states() -> None:
    events = (
        _make_event(
            event_id="e4",
            seq=4,
            event_type="tool_result",
            parent_event_id="e3",
            attributes={"execution_status": "FAILED", "result_payload": {"status": "ERROR"}},
            latency_ms=None,
        ),
        _make_event(
            event_id="e1",
            seq=1,
            event_type="tool_proposal",
            parent_event_id=None,
            latency_ms=5,
        ),
        _make_event(
            event_id="e3",
            seq=3,
            event_type="tool_suppression",
            parent_event_id="e2",
            latency_ms=0,
        ),
        _make_event(
            event_id="e2",
            seq=2,
            event_type="policy_check",
            parent_event_id="e1",
            attributes={"action_verdict": "BLOCK"},
            latency_ms=12,
        ),
    )
    record = TraceRecord(
        trace_id="tr_graph_unit",
        schema_version="1.18.0-draft",
        application_id="procurement-agent",
        application_type="agent",
        ingestion_mode="LIVE_RUNTIME",
        is_partial_walkthrough=False,
        environment="test",
        started_at=datetime(2026, 11, 20, 12, 0, 0, tzinfo=UTC),
        completed_at=datetime(2026, 11, 20, 12, 0, 5, tzinfo=UTC),
        total_latency_ms=5000,
        execution_status="BLOCKED",
        last_app_state="APPROVAL_PENDING",
        last_rag_stage=None,
        versions={"application_version": "proc_v1.0.0"},
        metadata_availability={},
        request={"request_id": "req_g1"},
        execution_budget_telemetry={},
        events=events,
    )

    graph = build_parent_order_graph(record)
    assert graph.graph_schema_version == GRAPH_SCHEMA_VERSION
    assert graph.root_node_ids == ("e1",)
    assert [n.event_id for n in graph.nodes] == ["e1", "e2", "e3", "e4"]
    assert [n.sequence_number for n in graph.nodes] == [1, 2, 3, 4]
    assert [n.action_state for n in graph.nodes] == ["PROPOSED", "BLOCKED", "BLOCKED", "FAILED"]
    # Null latency stays None; recorded 0 stays 0
    assert graph.nodes[2].latency_ms == 0
    assert graph.nodes[3].latency_ms is None
    assert graph.sequence_gaps == ()
    assert graph.has_unresolved_parents is False

    parent_edges = [e for e in graph.edges if e.edge_kind == "parent_event"]
    seq_edges = [e for e in graph.edges if e.edge_kind == "sequence_next"]
    assert [(e.source_node_id, e.target_node_id) for e in parent_edges] == [
        ("e1", "e2"),
        ("e2", "e3"),
        ("e3", "e4"),
    ]
    assert [(e.source_node_id, e.target_node_id, e.sequence_gap_between) for e in seq_edges] == [
        ("e1", "e2", False),
        ("e2", "e3", False),
        ("e3", "e4", False),
    ]


def test_build_parent_order_graph_flags_sequence_gaps_and_unresolved_parents() -> None:
    payload = {
        "trace_id": "tr_graph_gap",
        "application_id": "enterprise-rag",
        "application_type": "rag",
        "execution_status": "COMPLETED",
        "versions": {"application_version": "rag_v1.0.0"},
        "events": [
            {
                "event_id": "r1",
                "sequence_number": 1,
                "event_type": "retrieval",
                "parent_event_id": None,
                "attributes": {},
            },
            {
                "event_id": "r3",
                "sequence_number": 3,
                "event_type": "final_response",
                "parent_event_id": "r2_missing",
                "attributes": {},
            },
        ],
    }

    graph = build_parent_order_graph(payload)
    assert graph.sequence_gaps == (2,)
    assert graph.has_unresolved_parents is True
    assert graph.unresolved_parent_references == (
        {"event_id": "r3", "parent_event_id": "r2_missing"},
    )
    seq_edges = [e for e in graph.edges if e.edge_kind == "sequence_next"]
    assert len(seq_edges) == 1
    assert seq_edges[0].sequence_gap_between is True
