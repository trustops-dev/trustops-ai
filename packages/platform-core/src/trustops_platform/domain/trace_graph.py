"""Deterministic Week-4 parent/order execution graph derived from trace events.

Scope boundary (Mohab.md Week 4):
- Derives structural `parent_event` and `sequence_next` relationships directly from
  stored trace events without any dedicated graph database.
- Semantic/RCA/governance edges and full interactive graph UX remain deferred to
  Weeks 11-12 (Malak owns graph rendering).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from .trace_aggregate import TraceRecord

GRAPH_SCHEMA_VERSION = "week4-parent-order-v1"

EdgeKind = Literal["parent_event", "sequence_next"]
ActionState = Literal["PROPOSED", "BLOCKED", "FAILED", "SUCCEEDED"]

_FAILED_TOOL_STATUSES = frozenset({"FAILED", "ERROR", "TIMED_OUT", "TIMEOUT"})
_SUCCEEDED_TOOL_STATUSES = frozenset({"COMPLETED", "SUCCEEDED", "SUCCESS", "CREATED"})


@dataclass(frozen=True)
class ParentOrderGraphNode:
    """Single event node in the derived parent/order execution graph."""

    node_id: str
    event_id: str
    sequence_number: int
    event_type: str
    step_name: str | None
    actor: str | None
    status: str | None
    parent_event_id: str | None
    timestamp: str | None
    latency_ms: int | None
    action_state: ActionState | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "event_id": self.event_id,
            "sequence_number": self.sequence_number,
            "event_type": self.event_type,
            "step_name": self.step_name,
            "actor": self.actor,
            "status": self.status,
            "parent_event_id": self.parent_event_id,
            "timestamp": self.timestamp,
            "latency_ms": self.latency_ms,
            "action_state": self.action_state,
        }


@dataclass(frozen=True)
class ParentOrderGraphEdge:
    """Directed edge representing either parent_event linkage or sequence_next order."""

    edge_id: str
    source_node_id: str
    target_node_id: str
    edge_kind: EdgeKind
    sequence_gap_between: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "edge_id": self.edge_id,
            "source_node_id": self.source_node_id,
            "target_node_id": self.target_node_id,
            "edge_kind": self.edge_kind,
            "sequence_gap_between": self.sequence_gap_between,
        }


@dataclass(frozen=True)
class ParentOrderGraph:
    """Derived parent/order execution graph for a trace."""

    graph_schema_version: str
    trace_id: str
    application_id: str
    application_type: Literal["agent", "rag"]
    application_version: str | None
    execution_status: str
    root_node_ids: tuple[str, ...]
    nodes: tuple[ParentOrderGraphNode, ...]
    edges: tuple[ParentOrderGraphEdge, ...]
    sequence_gaps: tuple[int, ...]
    has_unresolved_parents: bool
    unresolved_parent_references: tuple[dict[str, str], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "graph_schema_version": self.graph_schema_version,
            "trace_id": self.trace_id,
            "application_id": self.application_id,
            "application_type": self.application_type,
            "application_version": self.application_version,
            "execution_status": self.execution_status,
            "root_node_ids": list(self.root_node_ids),
            "node_count": len(self.nodes),
            "edge_count": len(self.edges),
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "sequence_gaps": list(self.sequence_gaps),
            "has_unresolved_parents": self.has_unresolved_parents,
            "unresolved_parent_references": list(self.unresolved_parent_references),
        }


def _derive_action_state(event_type: str, attributes: dict[str, Any]) -> ActionState | None:
    """Derive action state strictly from served event status per trace-explorer-contract.md."""
    if event_type == "tool_proposal":
        return "PROPOSED"
    if event_type == "tool_suppression":
        return "BLOCKED"
    if event_type == "policy_check":
        if attributes.get("action_verdict") == "BLOCK":
            return "BLOCKED"
        return None
    if event_type == "tool_result":
        exec_status = attributes.get("execution_status")
        result_payload = attributes.get("result_payload")
        payload_status = result_payload.get("status") if isinstance(result_payload, dict) else None
        if exec_status in _FAILED_TOOL_STATUSES or payload_status in _FAILED_TOOL_STATUSES:
            return "FAILED"
        if exec_status in _SUCCEEDED_TOOL_STATUSES:
            return "SUCCEEDED"
        return None
    return None


def _format_ts(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, str) and value.strip():
        return value
    return None


def _normalize_event_items(trace: TraceRecord | dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(trace, TraceRecord):
        return [
            {
                "event_id": ev.event_id,
                "sequence_number": ev.sequence_number,
                "event_type": ev.event_type,
                "step_name": ev.step_name,
                "actor": ev.actor,
                "status": ev.status,
                "parent_event_id": ev.parent_event_id,
                "timestamp": _format_ts(ev.timestamp),
                "latency_ms": ev.latency_ms,
                "attributes": ev.attributes,
            }
            for ev in trace.events
        ]

    raw_events = trace.get("events", [])
    if not isinstance(raw_events, list):
        return []
    normalized: list[dict[str, Any]] = []
    for ev in raw_events:
        if not isinstance(ev, dict):
            continue
        attrs = ev.get("attributes")
        normalized.append(
            {
                "event_id": str(ev["event_id"]),
                "sequence_number": int(ev["sequence_number"]),
                "event_type": str(ev["event_type"]),
                "step_name": str(ev["step_name"]) if ev.get("step_name") is not None else None,
                "actor": str(ev["actor"]) if ev.get("actor") is not None else None,
                "status": str(ev["status"]) if ev.get("status") is not None else None,
                "parent_event_id": (
                    str(ev["parent_event_id"]) if ev.get("parent_event_id") is not None else None
                ),
                "timestamp": _format_ts(ev.get("timestamp")),
                "latency_ms": (
                    int(ev["latency_ms"])
                    if isinstance(ev.get("latency_ms"), int)
                    and not isinstance(ev.get("latency_ms"), bool)
                    else None
                ),
                "attributes": attrs if isinstance(attrs, dict) else {},
            }
        )
    return normalized


def build_parent_order_graph(trace: TraceRecord | dict[str, Any]) -> ParentOrderGraph:
    """Build a deterministic Week-4 parent/order execution graph from a trace record or dict."""
    if isinstance(trace, TraceRecord):
        trace_id = trace.trace_id
        application_id = trace.application_id
        application_type: Literal["agent", "rag"] = trace.application_type
        versions = trace.versions
        execution_status = trace.execution_status
    else:
        trace_id = str(trace["trace_id"])
        application_id = str(trace["application_id"])
        app_type_raw = str(trace["application_type"])
        if app_type_raw not in ("agent", "rag"):
            raise ValueError(f"Unsupported application_type: {app_type_raw!r}")
        application_type = "agent" if app_type_raw == "agent" else "rag"
        raw_versions = trace.get("versions")
        versions = raw_versions if isinstance(raw_versions, dict) else {}
        execution_status = str(trace["execution_status"])

    raw_app_ver = versions.get("application_version")
    application_version = (
        raw_app_ver if isinstance(raw_app_ver, str) and raw_app_ver.strip() else None
    )

    events = sorted(_normalize_event_items(trace), key=lambda item: int(item["sequence_number"]))
    nodes: list[ParentOrderGraphNode] = []
    node_ids: set[str] = set()
    root_node_ids: list[str] = []

    for ev in events:
        event_id = str(ev["event_id"])
        parent_id = ev["parent_event_id"]
        node = ParentOrderGraphNode(
            node_id=event_id,
            event_id=event_id,
            sequence_number=int(ev["sequence_number"]),
            event_type=str(ev["event_type"]),
            step_name=ev["step_name"],
            actor=ev["actor"],
            status=ev["status"],
            parent_event_id=parent_id,
            timestamp=ev["timestamp"],
            latency_ms=ev["latency_ms"],
            action_state=_derive_action_state(str(ev["event_type"]), ev["attributes"]),
        )
        nodes.append(node)
        node_ids.add(event_id)
        if parent_id is None:
            root_node_ids.append(event_id)

    edges: list[ParentOrderGraphEdge] = []
    unresolved_parents: list[dict[str, str]] = []

    for node in nodes:
        if node.parent_event_id is None:
            continue
        if node.parent_event_id in node_ids and node.parent_event_id != node.node_id:
            edges.append(
                ParentOrderGraphEdge(
                    edge_id=f"parent:{node.parent_event_id}->{node.node_id}",
                    source_node_id=node.parent_event_id,
                    target_node_id=node.node_id,
                    edge_kind="parent_event",
                    sequence_gap_between=False,
                )
            )
        else:
            unresolved_parents.append(
                {
                    "event_id": node.event_id,
                    "parent_event_id": node.parent_event_id,
                }
            )

    for prev_node, next_node in zip(nodes, nodes[1:], strict=False):
        has_gap = (next_node.sequence_number - prev_node.sequence_number) > 1
        edges.append(
            ParentOrderGraphEdge(
                edge_id=f"seq:{prev_node.node_id}->{next_node.node_id}",
                source_node_id=prev_node.node_id,
                target_node_id=next_node.node_id,
                edge_kind="sequence_next",
                sequence_gap_between=has_gap,
            )
        )

    observed_seqs = {n.sequence_number for n in nodes}
    highest_seq = max(observed_seqs) if observed_seqs else 0
    sequence_gaps = tuple(seq for seq in range(1, highest_seq + 1) if seq not in observed_seqs)

    return ParentOrderGraph(
        graph_schema_version=GRAPH_SCHEMA_VERSION,
        trace_id=trace_id,
        application_id=application_id,
        application_type=application_type,
        application_version=application_version,
        execution_status=execution_status,
        root_node_ids=tuple(root_node_ids),
        nodes=tuple(nodes),
        edges=tuple(edges),
        sequence_gaps=sequence_gaps,
        has_unresolved_parents=len(unresolved_parents) > 0,
        unresolved_parent_references=tuple(unresolved_parents),
    )
