"""Round 2 controls over retained mock ownership and independent evidence."""

from dataclasses import replace
from itertools import combinations
from unittest.mock import Mock

import pytest

from trustops_procurement_agent import offline
from trustops_procurement_agent.history import Origin, SyntheticHistory
from trustops_procurement_agent.producer_observations import Observation, Recovery
from trustops_procurement_agent.trace import RecordingSink
from trustops_procurement_agent.workflow import Workflow

from .test_procurement_proposal import REQUEST

INDEXES = ("_root_keys", "_ledger", "_dispatch_sources")
LOSS = [subset for count in range(4) for subset in combinations(INDEXES, count)]


@pytest.mark.parametrize("removed", LOSS)
@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("outcome", ["direct", "uncertain", "commit", "abort", "interrupted"])
def test_n01_retained_session(removed: tuple[str, ...], explicit: bool, outcome: str) -> None:
    tools = offline._tools_for(REQUEST, "approved" if outcome == "direct" else "unknown-outcome")
    port = Mock(wraps=tools)
    sink = Mock(wraps=RecordingSink())
    if outcome == "interrupted":

        def fail_at_call(event: object) -> None:
            if getattr(event, "kind", None) == "tool_call":
                raise OSError()

        sink.emit.side_effect = fail_at_call
    first = Workflow(port, sink, history=SyntheticHistory() if explicit else None)
    first.run(REQUEST, idempotency_key="prior")
    if outcome in ("commit", "abort"):
        tools.record_mock_resolution("prior", aborted=outcome == "abort")
        result = first.run(REQUEST, idempotency_key="prior", recovery_only=True)
        assert result.status == ("FAILED" if outcome == "abort" else "SUCCEEDED")
    h = first.history
    settlement = h.settlements.get("prior")
    original_claim = h.claims["prior"]
    for index in removed:
        getattr(tools, index).clear()
    before = (tools.dispatch_count, tools.check_count, port.create_purchase_order.call_count)
    data: list[Observation] = []
    history = h if explicit else None
    for workflow in (first, Workflow(port, history=history, observations=data)):
        for key in ("prior", "replacement"):
            for only in (True, False, False, True):
                result = workflow.run(REQUEST, idempotency_key=key, recovery_only=only)
                can_settle = (
                    key == "prior"
                    and "_ledger" not in removed
                    and "_dispatch_sources" not in removed
                    and (workflow is first or explicit)
                    and settlement is not None
                )
                if can_settle:
                    assert settlement is not None and result == settlement.result
                else:
                    assert result.status in ("RECOVERY_PENDING", "BLOCKED")
    assert before == (
        tools.dispatch_count,
        tools.check_count,
        port.create_purchase_order.call_count,
    )
    assert tools._sessions["prior"] is h and h.claims["prior"] is original_claim
    assert h.settlements.get("prior") is settlement


@pytest.mark.parametrize(
    "fault",
    [
        "revision",
        "basis",
        "root",
        "reservation",
        "observed-origin",
        "nested-origin",
        "outage",
        "exact",
    ],
)
def test_n02_n03_n04_independent_evidence(fault: str) -> None:
    tools = offline._tools_for(REQUEST, "unknown-outcome")
    obs: list[Observation] = []
    sink = RecordingSink()
    w = Workflow(tools, sink, observations=obs)
    w.run(REQUEST, idempotency_key="key")
    tools.record_mock_resolution("key", aborted=False)
    original = w.history.records[0]
    if fault in ("revision", "basis"):
        request, stored = tools._ledger["key"]
        wrong = (
            replace(stored, request_revision="wrong")
            if fault == "revision"
            else replace(stored, total_amount="1.00")
        )
        tools._ledger["key"] = request, replace(wrong, status="CREATED", po_id="other")
    elif fault == "root":
        w.history.roots["foreign"] = "key"
    elif fault == "reservation":
        owner = w.history.reservations["key"]
        w.history.reservations["key"] = replace(
            owner, request=replace(REQUEST, request_revision="other")
        )
    elif fault == "observed-origin":
        captured = next(o.fact for o in obs if isinstance(o.fact, Origin))
        object.__setattr__(captured, "result_id", "substituted")
    elif fault == "nested-origin":
        assert w.run(REQUEST, idempotency_key="key").status == "SUCCEEDED"
        linked = next(o.fact.origin for o in obs if isinstance(o.fact, Recovery) and o.fact.origin)
        object.__setattr__(linked, "result_id", "substituted")
    elif fault == "outage":
        tools._ledger.clear()
    sink.events.clear()
    result = Workflow(tools, sink, history=w.history).run(
        REQUEST, idempotency_key="key", recovery_only=True
    )
    if fault in ("observed-origin", "nested-origin", "exact"):
        assert result.status == "SUCCEEDED"
        assert sink.events[-1].details["supporting_result_id"] == original.result_id
    else:
        assert result.status in ("BLOCKED", "RECOVERY_PENDING") and result.po_id is None
        assert all(e.kind != "final_response" for e in sink.events)
    assert tools.check_count == tools.dispatch_count == 1


@pytest.mark.parametrize("mode", ["own", "same-port", "copied-id"])
def test_n05_approval_owner(mode: str) -> None:
    first = offline._tools_for(REQUEST, "approved")
    w = Workflow(first)
    assert w.run(REQUEST, idempotency_key="key").status == "SUCCEEDED"
    other = replace(REQUEST, request_id="other", quantity=2, item_description="Synthetic paper")
    tools = first if mode == "same-port" else offline._tools_for(other, "approved")
    if mode == "copied-id":
        tools.submission = replace(
            tools.submission, approval_request_id=first.submission.approval_request_id
        )
        tools.observation = replace(
            tools.observation, approval_request_id=first.observation.approval_request_id
        )
    before = tools.check_count, tools.dispatch_count
    result = Workflow(tools, history=w.history).run(other, idempotency_key="other")
    assert result.status == ("SUCCEEDED" if mode == "own" else "BLOCKED")
    assert (tools.check_count - before[0], tools.dispatch_count - before[1]) == (
        (1, 1) if mode == "own" else (0, 0)
    )


@pytest.mark.parametrize("bad", ["recovery_of_trace_id", "resolution_basis"])
def test_n06_recovery_support(bad: str) -> None:
    tools = offline._tools_for(REQUEST, "unknown-outcome")
    sink = RecordingSink()
    w = Workflow(tools, sink)
    w.run(REQUEST, idempotency_key="key")
    tools.record_mock_resolution("key", aborted=False)
    sink.events.clear()
    result = w.run(REQUEST, idempotency_key="key")
    lookup, response = sink.events
    assert "CONFIRMED_RECOVERY" in offline._local_evidence(result, sink.events, "key")
    value = None if bad == "recovery_of_trace_id" else "EXPLICIT_ABORT_TOMBSTONE_FOUND"
    with pytest.raises(ValueError, match="matching result"):
        offline._local_evidence(
            result, [replace(lookup, details={**lookup.details, bad: value}), response], "key"
        )
