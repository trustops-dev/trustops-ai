"""Contract tests for Week 4 parent/order execution-graph fixtures."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from trustops_platform import GRAPH_SCHEMA_VERSION, build_parent_order_graph

REPO_ROOT = Path(__file__).resolve().parents[2]
GRAPH_DIR = REPO_ROOT / "tests" / "fixtures" / "traces" / "week4-graph"

FIXTURE_PAIRS = [
    (
        REPO_ROOT / "tests" / "fixtures" / "traces" / "week2-v1" / "01-procurement-success.json",
        GRAPH_DIR / "01-procurement-success.graph.json",
    ),
    (
        REPO_ROOT
        / "tests"
        / "fixtures"
        / "traces"
        / "dashboard-states"
        / "blocked-approval-bypass.json",
        GRAPH_DIR / "02-procurement-approval-bypass.graph.json",
    ),
    (
        REPO_ROOT / "tests" / "fixtures" / "traces" / "week2-v1" / "03-rag-grounded.json",
        GRAPH_DIR / "03-rag-grounded.graph.json",
    ),
]


@pytest.mark.parametrize(("trace_path", "graph_path"), FIXTURE_PAIRS)
def test_week4_parent_order_graph_fixture_matches_deterministic_builder(
    trace_path: Path,
    graph_path: Path,
) -> None:
    assert trace_path.is_file(), f"Missing source trace fixture: {trace_path}"
    assert graph_path.is_file(), f"Missing Week 4 graph fixture: {graph_path}"

    trace_payload = json.loads(trace_path.read_text(encoding="utf-8"))
    committed_graph = json.loads(graph_path.read_text(encoding="utf-8"))
    derived_graph = build_parent_order_graph(trace_payload).to_dict()

    assert derived_graph == committed_graph
    assert committed_graph["graph_schema_version"] == GRAPH_SCHEMA_VERSION
    assert committed_graph["trace_id"] == trace_payload["trace_id"]
    assert committed_graph["node_count"] == len(trace_payload["events"])
    assert committed_graph["has_unresolved_parents"] is False
    assert committed_graph["sequence_gaps"] == []

    # Exact event_id, sequence_number, and parent_event_id preservation
    expected_ordered = sorted(trace_payload["events"], key=lambda e: int(e["sequence_number"]))
    assert [n["event_id"] for n in committed_graph["nodes"]] == [
        e["event_id"] for e in expected_ordered
    ]
    assert [n["sequence_number"] for n in committed_graph["nodes"]] == [
        e["sequence_number"] for e in expected_ordered
    ]
    assert [n["parent_event_id"] for n in committed_graph["nodes"]] == [
        e["parent_event_id"] for e in expected_ordered
    ]


def test_week4_approval_bypass_graph_shows_proposed_and_blocked_separately() -> None:
    bypass_graph = json.loads(
        (GRAPH_DIR / "02-procurement-approval-bypass.graph.json").read_text(encoding="utf-8")
    )
    action_states = {n["event_type"]: n["action_state"] for n in bypass_graph["nodes"]}
    assert action_states.get("tool_proposal") == "PROPOSED"
    assert action_states.get("policy_check") == "BLOCKED"
    assert action_states.get("tool_suppression") == "BLOCKED"
    assert "tool_call" not in action_states
