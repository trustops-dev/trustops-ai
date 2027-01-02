"""Application-origin controls for receipt-only Procurement recovery."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from trustops_procurement_agent.trace import RecordingSink
from trustops_procurement_agent.workflow import (
    Authorization,
    PurchaseOrderResult,
    PurchaseRequest,
    State,
    Workflow,
)

from .test_procurement_scaffold import fixtures


@pytest.mark.parametrize("outcome", ["CREATED", "UNKNOWN_OUTCOME"])
def test_a13_receipt_only_withholds_completion_across_workflows(outcome: str) -> None:
    request, tools = fixtures()
    if outcome == "UNKNOWN_OUTCOME":
        tools.po_outcome = "UNKNOWN_OUTCOME"
    observed = Mock(wraps=tools)
    initial_events = RecordingSink()
    key = "a13-receipt-only"
    initial = Workflow(observed, initial_events).run(request, idempotency_key=key)
    assert initial.state is (State.COMPLETION if outcome == "CREATED" else State.PO_CREATION)
    [first_call] = [e for e in initial_events.events if e.kind == "tool_call"]
    assert first_call.details["tool"] == "create_purchase_order"
    if outcome == "UNKNOWN_OUTCOME":
        tools.recovery_resolution = "RESOLVED_COMMITTED"
    assert tools.recover_purchase_order(request, key) is not None
    before = tools._ledger.copy(), tools._root_keys.copy()
    observed.reset_mock()

    resumed_events = RecordingSink()
    resumed = Workflow(observed, resumed_events)
    for _ in range(2):
        pending = resumed.run(request, idempotency_key=key)
        assert (pending.state, pending.status, pending.po_id) == (
            State.PO_CREATION,
            "RECOVERY_PENDING",
            None,
        )

    assert resumed.run(request, idempotency_key="a13-replacement").status == "BLOCKED"
    assert [event.kind for event in resumed_events.events] == ["recovery_check", "recovery_check"]
    for event in resumed_events.events:
        assert event.details["status"] == "STILL_UNRESOLVED"
        assert event.details["reported_status"] == "RESOLVED_COMMITTED"
        assert event.details["read_only"] is True
        assert event.details["receipt_identity_verified"] is True
        assert event.details["identity_verified"] is False
        assert event.details["binding_verified"] is False
        assert event.details["po_id"] is None
        assert event.details["resolution_basis"] is None
        assert event.details["recovery_of_call_id"] is None
        assert event.details["recovery_of_result_id"] is None
        assert event.details["prior_settlement_recovery_id"] is None
    assert observed.recover_purchase_order.call_count == 2
    observed.create_purchase_order.assert_not_called()
    observed.check_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1
    assert (tools._ledger, tools._root_keys) == before


def test_a13_observed_invocation_can_settle_and_preserve_first_result() -> None:
    request, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    key = "a13-observed-origin"
    assert workflow.run(request, idempotency_key=key).status == "RECOVERY_PENDING"
    [check] = [e.details for e in sink.events if e.kind == "policy_check"]
    [call] = [e.details for e in sink.events if e.kind == "tool_call"]
    [unknown] = [
        e.details
        for e in sink.events
        if e.kind == "tool_result" and e.details["tool"] == "create_purchase_order"
    ]
    assert check["verdict"] == "ALLOW"
    assert call["authorization_check_id"] == unknown["authorization_check_id"] == check["check_id"]
    assert unknown["call_id"] == call["call_id"]
    assert unknown["side_effect_state"] == "UNKNOWN"
    original_events = tuple(sink.events)
    tools.record_mock_resolution(key, aborted=False)
    receipt = tools.recover_purchase_order(request, key)
    assert receipt is not None and receipt.po_id is not None
    before = tools._ledger.copy(), tools._root_keys.copy()

    settled = workflow.run(request, idempotency_key=key)
    assert (settled.state, settled.status, settled.po_id) == (
        State.COMPLETION,
        "SUCCEEDED",
        receipt.po_id,
    )
    lookup, response = sink.events[-2:]
    assert lookup.details["status"] == "RESOLVED_COMMITTED"
    assert response.kind == "final_response"
    assert response.details["supporting_call_id"] == call["call_id"]
    assert response.details["supporting_result_id"] == unknown["result_id"]
    assert response.details["authorization_check_id"] == check["check_id"]

    observed.recover_purchase_order.return_value = replace(receipt, po_id="contradictory-po")
    contradictory = workflow.run(request, idempotency_key=key)
    assert (contradictory.status, contradictory.po_id) == ("RECOVERY_PENDING", None)
    later = sink.events[-1]
    assert later.kind == "recovery_check"
    assert later.details["conflicting_status"] == "RESOLVED_COMMITTED"
    assert later.details["prior_settlement_recovery_id"] == lookup.details["recovery_id"]
    assert tuple(sink.events[: len(original_events)]) == original_events

    observed.recover_purchase_order.return_value = receipt
    assert workflow.run(request, idempotency_key=key) == settled
    assert sink.events[-1].details["po_id"] == receipt.po_id
    observed.create_purchase_order.assert_called_once()
    observed.check_purchase_order.assert_called_once()
    assert tools.dispatch_count == 1
    assert (tools._ledger, tools._root_keys) == before


def test_a13_reserved_result_id_cannot_verify_an_inflight_dispatch() -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    key = "a13-in-flight"

    def create(
        active: PurchaseRequest, authorization: Authorization, dispatch_key: str
    ) -> PurchaseOrderResult:
        result = tools.create_purchase_order(active, authorization, dispatch_key)
        pending = workflow.run(request, idempotency_key=key)
        assert (pending.status, pending.po_id) == ("RECOVERY_PENDING", None)
        [lookup] = [event.details for event in sink.events if event.kind == "recovery_check"]
        assert lookup["reported_status"] == "RESOLVED_COMMITTED"
        assert lookup["recovery_of_call_id"] is None
        assert lookup["recovery_of_result_id"] is None
        assert not any(event.kind == "final_response" for event in sink.events)
        return result

    observed.create_purchase_order.side_effect = create
    assert workflow.run(request, idempotency_key=key).status == "SUCCEEDED"
    observed.create_purchase_order.assert_called_once()
    assert tools.dispatch_count == 1
