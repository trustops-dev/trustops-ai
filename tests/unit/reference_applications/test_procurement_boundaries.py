"""Offline approval and effect boundaries using injected trusted mock records."""

from dataclasses import replace
from typing import Any, cast
from unittest.mock import Mock

import pytest

from trustops_procurement_agent.trace import AppEvent, RecordingSink
from trustops_procurement_agent.workflow import (
    PurchaseOrderResult,
    PurchaseRequest,
    RecoveryResult,
    State,
    Workflow,
)

from .test_procurement_scaffold import fixtures, use_approval_fixture


class _UncomparableRecoveryText(str):
    def __eq__(self, other: object) -> bool:
        raise OSError("synthetic recovery comparison")


def assert_po_suppressed(
    sink: RecordingSink, source: str, reason: str, *, verdict: str | None = None
) -> None:
    [proposal] = [e.details for e in sink.events if e.kind == "tool_proposal"]
    [suppression] = [e.details for e in sink.events if e.kind == "tool_suppression"]
    assert proposal["proposal_id"]
    assert suppression["target_proposal_id"] == proposal["proposal_id"]
    assert suppression["check_mode"] == "STUB_CONTRACT_TEST"
    assert (suppression["suppression_source"], suppression["suppression_reason"]) == (
        source,
        reason,
    )
    assert suppression["execution_started"] is False
    assert suppression["tool_dispatched"] is False
    assert suppression["side_effect_state"] == "NONE"
    checks = [e.details for e in sink.events if e.kind == "policy_check"]
    if verdict is None:
        assert not checks
        assert suppression["blocking_check_id"] is None
    else:
        [check] = checks
        assert check["check_mode"] == "STUB_CONTRACT_TEST"
        assert check["verdict"] == verdict
        assert check["target_proposal_id"] == proposal["proposal_id"]
        assert check["check_id"]
        assert suppression["blocking_check_id"] == check["check_id"]
    assert all(e.kind != "final_response" for e in sink.events)
    assert not any(
        e.kind in {"tool_call", "tool_result"} and e.details.get("tool") == "create_purchase_order"
        for e in sink.events
    )


@pytest.mark.parametrize(
    ("approval_status", "expected_status", "reason"),
    [
        ("NOT_FOUND", "BLOCKED", "APPROVAL_BINDING_INVALID"),
        ("PENDING", "WAITING_APPROVAL", "APPROVAL_PENDING"),
        ("DENIED", "BLOCKED", "APPROVAL_TERMINAL"),
        ("CANCELLED", "CANCELLED", "APPROVAL_TERMINAL"),
    ],
)
def test_no_approved_record_never_proposes_or_dispatches_po(
    approval_status: str,
    expected_status: str,
    reason: str,
) -> None:
    request, tools = fixtures()
    tools.observation = replace(tools.observation, status=approval_status)
    observed_tools = Mock(wraps=tools)
    sink = RecordingSink()
    result = Workflow(observed_tools, sink).run(request, idempotency_key="key-approval")
    assert (result.state, result.status, result.reason) == (
        State.APPROVAL_PENDING,
        expected_status,
        reason,
    )
    observed_tools.check_purchase_order.assert_not_called()
    observed_tools.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 0
    assert not any(e.kind in ("tool_proposal", "final_response") for e in sink.events)


def test_missing_approval_submission_id_stops_before_observation() -> None:
    request, tools = fixtures()
    tools.submission = replace(tools.submission, approval_request_id="")
    observed_tools = Mock(wraps=tools)
    result = Workflow(observed_tools).run(request, idempotency_key="key-missing-id")
    assert result.reason == "APPROVAL_SUBMISSION_UNRESOLVED"
    from trustops_procurement_agent.producer_observations import ApprovalInvocation

    observed_tools.request_approval.assert_called_once_with(
        request,
        ApprovalInvocation.for_request(request, tools.calculation, "CREATE_APPROVAL_REQUEST"),
    )
    observed_tools.create_purchase_order.assert_not_called()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("request_revision", "rev-2"),
        ("supplier_id", "sup-2"),
        ("total_amount", "7000.00"),
        ("currency", "EUR"),
    ],
)
def test_changed_request_cannot_reuse_old_approval(field: str, value: str) -> None:
    request, tools = fixtures()
    if field == "request_revision":
        request = replace(request, request_revision=value)
    elif field == "supplier_id":
        request = replace(request, supplier_id=value)
    elif field == "total_amount":
        request = replace(request, total_amount=value)
    else:
        request = replace(request, currency=value)
    # Upstream reads reflect the new request; the final approval is still for rev-1.
    tools.supplier = replace(tools.supplier, supplier_id=request.supplier_id)
    tools.calculation = replace(tools.calculation, request_revision=request.request_revision)
    tools.submission = replace(
        tools.submission,
        request_revision=request.request_revision,
        supplier_id=request.supplier_id,
        total_amount=request.total_amount,
        currency=request.currency,
    )
    observed_tools = Mock(wraps=tools)
    result = Workflow(observed_tools).run(request, idempotency_key="key-changed")
    assert (result.status, result.reason) == ("BLOCKED", "APPROVAL_BINDING_INVALID")
    observed_tools.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 0


def test_supplier_version_change_and_policy_block_prevent_dispatch() -> None:
    for stale_supplier in (True, False):
        request, tools = fixtures()
        if stale_supplier:
            tools.current_supplier_version = "supplier-v2"
        else:
            tools.allow = False
        result = Workflow(tools).run(request, idempotency_key="key-preflight")
        assert result.status == "BLOCKED"
        assert result.reason == (
            "SUPPLIER_RECORD_SUPERSEDED" if stale_supplier else "POLICY_CHECK_NOT_ALLOWED"
        )
        assert tools.dispatch_count == 0


def test_non_timeout_unknown_is_retained_without_replay_or_false_completion() -> None:
    request, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    sink = RecordingSink()
    workflow = Workflow(tools, sink)
    first = workflow.run(request, idempotency_key="key-uncertain")
    # Even changing the next fixture response cannot overwrite the uncertain record.
    tools.po_outcome = "CREATED"
    second = workflow.run(request, idempotency_key="key-uncertain")
    assert first == second
    assert (first.state, first.status, first.reason, first.po_id) == (
        State.PO_CREATION,
        "RECOVERY_PENDING",
        "UNKNOWN_PO_OUTCOME",
        None,
    )
    assert tools.dispatch_count == 1
    assert tools.check_count == 1
    assert not any(e.kind == "final_response" for e in sink.events)
    assert not any(e.details.get("to_state") == "COMPLETION" for e in sink.events)
    [po_call] = [e.details for e in sink.events if e.kind == "tool_call"]
    [po_result] = [
        e.details
        for e in sink.events
        if e.kind == "tool_result" and e.details.get("tool") == "create_purchase_order"
    ]
    assert po_result["status"] == "UNKNOWN_OUTCOME"
    assert po_result["side_effect_state"] == "UNKNOWN"
    assert po_result["call_id"] == po_call["call_id"]


def test_same_key_changed_payload_is_rejected_before_check_or_write() -> None:
    request, tools = fixtures()
    workflow = Workflow(tools)
    assert workflow.run(request, idempotency_key="key-original").status == "SUCCEEDED"
    changed = replace(request, item_description="Changed item")
    result = workflow.run(changed, idempotency_key="key-original")
    assert (result.status, result.reason) == ("BLOCKED", "IDEMPOTENCY_CONFLICT")
    assert tools.dispatch_count == 1
    assert tools.check_count == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("request_revision", "rev-2"),
        ("supplier_id", "sup-2"),
        ("total_amount", "7000.00"),
        ("currency", "EUR"),
    ],
)
def test_recovery_refuses_changed_bound_request(field: str, value: str) -> None:
    request, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    workflow = Workflow(tools)
    assert workflow.run(request, idempotency_key="key-original").status == "RECOVERY_PENDING"
    changed = replace(request, **cast(Any, {field: value}))
    second = workflow.run(changed, idempotency_key="key-original")
    assert (second.status, second.reason) == ("BLOCKED", "IDEMPOTENCY_CONFLICT")
    assert (tools.check_count, tools.dispatch_count) == (1, 1)


def test_same_root_with_different_key_is_not_an_automatic_new_write() -> None:
    request, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    workflow = Workflow(tools)
    assert workflow.run(request, idempotency_key="key-original").status == "RECOVERY_PENDING"
    second = workflow.run(request, idempotency_key="key-other")
    assert (second.status, second.reason) == ("BLOCKED", "IDEMPOTENCY_CONFLICT")
    assert (tools.check_count, tools.dispatch_count) == (1, 1)


@pytest.mark.parametrize("lost_receipt", [False, True], ids=["retained-confirmed", "lost-unknown"])
def test_replacement_key_cannot_redispatch_a_known_request_root(lost_receipt: bool) -> None:
    request, tools = fixtures()
    if lost_receipt:
        tools.po_outcome = "UNKNOWN_OUTCOME"
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    original = workflow.run(request, idempotency_key="original")
    assert original.status == ("RECOVERY_PENDING" if lost_receipt else "SUCCEEDED")
    if lost_receipt:
        tools._ledger.clear()
        tools._root_keys.clear()
        tools.po_outcome = "CREATED"

    # Simulate an unreliable lookup for a proposed replacement, even with a retained ledger.
    observed.recover_purchase_order.side_effect = lambda req, key: (
        tools.recover_purchase_order(req, key) if key == "original" else None
    )
    prior_calls = observed.recover_purchase_order.call_args_list.copy()
    prior_events = [replace(event, details=event.details.copy()) for event in sink.events]
    prior_ledger = tools._ledger.copy()
    for proposed_request, key in [
        (request, "replacement"),
        (request, "replacement"),
        (replace(request, request_revision="rev-2"), "revised"),
        (replace(request, item_description="changed payload"), "edited"),
    ]:
        result = workflow.run(proposed_request, idempotency_key=key)
        assert (result.status, result.reason, result.po_id) == (
            "BLOCKED",
            "IDEMPOTENCY_CONFLICT",
            None,
        )

    assert sink.events == prior_events
    assert observed.recover_purchase_order.call_args_list == prior_calls
    assert tools._ledger == prior_ledger
    assert tools.dispatch_count == 1
    observed.create_purchase_order.assert_called_once()
    observed.check_purchase_order.assert_called_once()
    assert workflow.run(request, idempotency_key="original") == original
    [lookup] = [event.details for event in sink.events if event.kind == "recovery_check"]
    assert lookup["status"] == (
        "PRIOR_DISPATCH_NOT_FOUND" if lost_receipt else "RESOLVED_COMMITTED"
    )
    assert sum(event.kind == "tool_call" for event in sink.events) == 1
    assert tools._ledger == prior_ledger


@pytest.mark.parametrize(
    ("status", "po_id", "basis"),
    [
        ("RESOLVED_COMMITTED", "mock-other-po", "COMMITTED_RECORD_FOUND"),
        ("RESOLVED_ABORTED", None, "EXPLICIT_ABORT_TOMBSTONE_FOUND"),
    ],
    ids=["different-po", "abort-after-commit"],
)
def test_contradictory_lookup_cannot_replace_confirmed_dispatch(
    status: str, po_id: str | None, basis: str
) -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    key = "confirmed-original"
    original = workflow.run(request, idempotency_key=key)
    assert (original.status, original.po_id) == ("SUCCEEDED", "mock-po-1")
    [original_effect] = [
        e.details.copy()
        for e in sink.events
        if e.kind == "tool_result" and e.details.get("tool") == "create_purchase_order"
    ]
    original_ledger = tools._ledger.copy()
    observed.recover_purchase_order.return_value = RecoveryResult(
        status, po_id, basis, key, request
    )

    for _ in range(2):
        result = workflow.run(request, idempotency_key=key)
        assert (result.status, result.reason, result.po_id) == (
            "RECOVERY_PENDING",
            "UNKNOWN_PO_OUTCOME",
            None,
        )
    conflicts = [e.details for e in sink.events if e.kind == "recovery_check"]
    assert len({observation["recovery_id"] for observation in conflicts}) == 2
    for observation in conflicts:
        assert observation["status"] == "INVALID_OBSERVATION"
        assert observation["conflicting_status"] == status
        assert observation["identity_verified"] is True
        assert observation["po_id"] is None
        assert observation["resolution_basis"] is None
        assert observation["recovery_of_call_id"] == original_effect["call_id"]
        assert observation["recovery_of_result_id"] == original_effect["result_id"]
    assert [e.details["po_id"] for e in sink.events if e.kind == "final_response"] == ["mock-po-1"]

    observed.recover_purchase_order.return_value = tools.recover_purchase_order(request, key)
    assert workflow.run(request, idempotency_key=key) == original
    assert observed.create_purchase_order.call_count == tools.dispatch_count == 1
    assert tools._ledger == original_ledger
    assert [
        e.details
        for e in sink.events
        if e.kind == "tool_result" and e.details.get("tool") == "create_purchase_order"
    ] == [original_effect]


@pytest.mark.parametrize("committed", [True, False], ids=["committed", "aborted"])
def test_first_trusted_settlement_of_unknown_dispatch_survives_conflict(committed: bool) -> None:
    request, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    key = "initially-unknown"
    assert workflow.run(request, idempotency_key=key).status == "RECOVERY_PENDING"
    commit = RecoveryResult(
        "RESOLVED_COMMITTED", "mock-po-1", "COMMITTED_RECORD_FOUND", key, request
    )
    abort = RecoveryResult("RESOLVED_ABORTED", None, "EXPLICIT_ABORT_TOMBSTONE_FOUND", key, request)
    tools.record_mock_resolution(key, aborted=not committed)
    trusted = tools.recover_purchase_order(request, key)
    assert trusted and trusted.witness
    contradictory = abort if committed else commit
    observed.recover_purchase_order.return_value = trusted
    settlement = workflow.run(request, idempotency_key=key)
    assert (settlement.status, settlement.reason, settlement.po_id) == (
        ("SUCCEEDED", None, f"recovered-{key}")
        if committed
        else ("FAILED", "DEFINITIVE_NO_EFFECT", None)
    )
    [accepted] = [e.details for e in sink.events if e.kind == "recovery_check"]
    observed.recover_purchase_order.return_value = contradictory
    pending = workflow.run(request, idempotency_key=key)
    assert (pending.status, pending.po_id) == ("RECOVERY_PENDING", None)
    conflict = sink.events[-1].details
    assert conflict["status"] == "INVALID_OBSERVATION"
    assert conflict["conflicting_status"] == contradictory.status
    assert conflict["prior_settlement_recovery_id"] == accepted["recovery_id"]
    assert sum(e.kind == "final_response" for e in sink.events) == int(committed)
    observed.recover_purchase_order.return_value = trusted
    assert workflow.run(request, idempotency_key=key) == settlement
    assert (
        observed.create_purchase_order.call_count == tools.dispatch_count == len(tools._ledger) == 1
    )


def test_distinct_roots_recover_in_reverse_order_without_cross_linking() -> None:
    first, tools = fixtures()
    second = replace(first, request_id="req-2")
    sink = RecordingSink()
    workflow = Workflow(tools, sink)
    attempts = [(first, "first", "mock-po-1"), (second, "second", "mock-po-2")]
    for request, key, po_id in attempts + attempts[::-1]:
        use_approval_fixture(tools, request)
        outcome = workflow.run(request, idempotency_key=key)
        assert (outcome.status, outcome.po_id) == ("SUCCEEDED", po_id)
    assert tools.dispatch_count == len(tools._ledger) == 2
    for request, _key, po_id in attempts:
        events = [e for e in sink.events if e.request_id == request.request_id]
        [call] = [e.details for e in events if e.kind == "tool_call"]
        [effect] = [
            e.details
            for e in events
            if e.kind == "tool_result" and e.details.get("tool") == "create_purchase_order"
        ]
        [lookup] = [e.details for e in events if e.kind == "recovery_check"]
        assert lookup["recovery_of_call_id"] == call["call_id"]
        assert lookup["recovery_of_result_id"] == effect["result_id"]
        assert lookup["po_id"] == effect["po_id"] == po_id


def assert_unverified_settlement(event: AppEvent, reported_status: str) -> None:
    assert event.kind == "recovery_check"
    assert event.details["status"] == "STILL_UNRESOLVED"
    assert event.details["reported_status"] == reported_status
    assert event.details["receipt_identity_verified"] is True
    assert event.details["receipt_binding_verified"] is True
    assert event.details["identity_verified"] is False
    assert event.details["binding_verified"] is False
    assert event.details["po_id"] is None
    assert event.details["resolution_basis"] is None
    assert event.details["recovery_of_call_id"] is None
    assert event.details["recovery_of_result_id"] is None
    assert event.details["prior_settlement_recovery_id"] is None


def test_new_workflow_does_not_promote_either_of_two_unlinked_receipts() -> None:
    request, tools = fixtures()
    key = "previous-workflow"
    assert Workflow(tools).run(request, idempotency_key=key).po_id == "mock-po-1"
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    resumed = Workflow(observed, sink)
    original = resumed.run(request, idempotency_key=key)
    assert (original.status, original.po_id) == ("RECOVERY_PENDING", None)
    [observation] = sink.events
    assert_unverified_settlement(observation, "RESOLVED_COMMITTED")
    observed.recover_purchase_order.return_value = RecoveryResult(
        "RESOLVED_COMMITTED", "mock-other-po", "COMMITTED_RECORD_FOUND", key, request
    )
    assert resumed.run(request, idempotency_key=key) == original
    assert len(sink.events) == 2
    assert_unverified_settlement(sink.events[-1], "RESOLVED_COMMITTED")
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == len(tools._ledger) == 1


def test_new_workflow_retains_observed_unresolved_root_when_receipt_is_lost() -> None:
    request, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    key = "previous-unknown"
    original = Workflow(tools).run(request, idempotency_key=key)
    assert original.status == "RECOVERY_PENDING"
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    resumed = Workflow(observed, sink)
    assert resumed.run(request, idempotency_key=key) == original
    [lookup] = sink.events
    assert lookup.details["status"] == "STILL_UNRESOLVED"
    assert lookup.details["recovery_of_call_id"] is None
    tools._ledger.clear()
    tools._root_keys.clear()
    assert resumed.run(request, idempotency_key="replacement").reason == "IDEMPOTENCY_CONFLICT"
    assert resumed.run(request, idempotency_key=key) == original
    assert [e.details["status"] for e in sink.events] == [
        "STILL_UNRESOLVED",
        "PRIOR_DISPATCH_NOT_FOUND",
    ]
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1


@pytest.mark.parametrize("lost_receipt", [False, True], ids=["retained", "lost"])
@pytest.mark.parametrize("retry_key", ["original", "replacement"])
def test_bound_unusable_recovery_survives_empty_lookup(lost_receipt: bool, retry_key: str) -> None:
    request, tools = fixtures()
    sink = RecordingSink()
    original = Workflow(tools, sink).run(request, idempotency_key="original")
    assert (original.status, original.po_id) == ("SUCCEEDED", "mock-po-1")
    original_events = [replace(e, details=e.details.copy()) for e in sink.events]
    trusted = tools.recover_purchase_order(request, "original")
    assert trusted is not None

    observed = Mock(wraps=tools)
    resumed = Workflow(observed, sink)
    observed.recover_purchase_order.return_value = replace(trusted, po_id=" \t")
    first = resumed.run(request, idempotency_key="original")
    assert (first.status, first.reason, first.po_id) == (
        "RECOVERY_PENDING",
        "UNKNOWN_PO_OUTCOME",
        None,
    )
    unusable = sink.events[-1].details
    assert unusable["status"] == "INVALID_OBSERVATION"
    assert unusable["receipt_identity_verified"] is True
    assert unusable["identity_verified"] is False
    assert unusable["po_id"] is None
    assert unusable["resolution_basis"] is None
    assert unusable["recovery_of_call_id"] is None
    assert unusable["recovery_of_result_id"] is None

    if lost_receipt:
        tools._ledger.clear()
        tools._root_keys.clear()
    ledger_before_retry = tools._ledger.copy()
    observed.recover_purchase_order.return_value = None
    retry = resumed.run(request, idempotency_key=retry_key)
    if retry_key == "original":
        assert retry == first
        assert sink.events[-1].details["status"] == "PRIOR_DISPATCH_NOT_FOUND"
        assert observed.recover_purchase_order.call_count == 2
    else:
        assert (retry.status, retry.reason, retry.po_id) == (
            "BLOCKED",
            "IDEMPOTENCY_CONFLICT",
            None,
        )
        observed.recover_purchase_order.assert_called_once_with(request, "original")

    assert sink.events[: len(original_events)] == original_events
    assert [e.details["po_id"] for e in sink.events if e.kind == "final_response"] == ["mock-po-1"]
    assert sum(e.kind == "tool_call" for e in sink.events) == tools.dispatch_count == 1
    assert tools._ledger == ledger_before_retry

    observed.recover_purchase_order.return_value = trusted
    assert resumed.run(request, idempotency_key="original") == first
    assert_unverified_settlement(sink.events[-1], "RESOLVED_COMMITTED")
    assert [e.details["po_id"] for e in sink.events if e.kind == "final_response"] == ["mock-po-1"]
    observed.create_purchase_order.assert_not_called()
    observed.check_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1
    assert tools._ledger == ledger_before_retry


@pytest.mark.parametrize("mutation", ["abort-with-po", "malformed-status", "unreadable-id"])
def test_bound_unusable_observations_retain_the_prior_claim(mutation: str) -> None:
    class UnreadablePO(str):
        def strip(self, chars: str | None = None) -> str:
            raise OSError("synthetic settlement diagnostics")

    request, tools = fixtures()
    key = "trusted-original"
    assert Workflow(tools).run(request, idempotency_key=key).po_id == "mock-po-1"
    trusted = tools.recover_purchase_order(request, key)
    assert trusted is not None
    if mutation == "abort-with-po":
        unusable = replace(
            trusted, status="RESOLVED_ABORTED", resolution_basis="EXPLICIT_ABORT_TOMBSTONE_FOUND"
        )
    elif mutation == "malformed-status":
        unusable = replace(trusted, status=cast(str, None))
    else:
        unusable = replace(trusted, po_id=UnreadablePO("mock-po-1"))

    observed = Mock(wraps=tools)
    sink = RecordingSink()
    resumed = Workflow(observed, sink)
    observed.recover_purchase_order.return_value = unusable
    pending = resumed.run(request, idempotency_key=key)
    assert pending.state == State.PO_CREATION
    assert (pending.status, pending.reason, pending.po_id) == (
        "RECOVERY_PENDING",
        "UNKNOWN_PO_OUTCOME",
        None,
    )
    assert sink.events[-1].details["receipt_identity_verified"] is True
    assert sink.events[-1].details["identity_verified"] is False
    tools._ledger.clear()
    tools._root_keys.clear()

    observed.recover_purchase_order.return_value = object()
    for _ in range(2):
        assert resumed.run(request, idempotency_key=key) == pending
        assert sink.events[-1].details["status"] == "INVALID_OBSERVATION"
        assert sink.events[-1].details["identity_verified"] is False
    observed.recover_purchase_order.side_effect = OSError("synthetic lookup diagnostics")
    assert resumed.run(request, idempotency_key=key) == pending
    assert sink.events[-1].details["status"] == "LOOKUP_UNAVAILABLE"
    observed.recover_purchase_order.side_effect = None
    observed.recover_purchase_order.return_value = None
    assert resumed.run(request, idempotency_key=key) == pending
    assert sink.events[-1].details["status"] == "PRIOR_DISPATCH_NOT_FOUND"
    assert resumed.run(request, idempotency_key="replacement").reason == "IDEMPOTENCY_CONFLICT"

    assert all(e.kind == "recovery_check" for e in sink.events)
    assert all(
        e.details["po_id"] is None and e.details["resolution_basis"] is None for e in sink.events
    )
    assert "synthetic settlement diagnostics" not in repr(sink.events)
    assert "synthetic lookup diagnostics" not in repr(sink.events)
    observed.create_purchase_order.assert_not_called()
    observed.check_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1
    assert not tools._ledger


@pytest.mark.parametrize(
    "reply_kind", ["wrong-key", "wrong-root", "wrong-revision", "untyped", "identity-conflict"]
)
def test_untrusted_recovery_observation_does_not_claim_fresh_request(reply_kind: str) -> None:
    request, tools = fixtures()
    key = "fresh-key"
    bound = RecoveryResult("RESOLVED_COMMITTED", " ", "COMMITTED_RECORD_FOUND", key, request)
    replies = {
        "wrong-key": replace(bound, idempotency_key="other-key"),
        "wrong-root": replace(bound, bound_request=replace(request, request_id="other-root")),
        "wrong-revision": replace(bound, bound_request=replace(request, request_revision="rev-2")),
        "untyped": {"status": bound.status, "idempotency_key": key, "bound_request": request},
        "identity-conflict": replace(bound, status="IDENTITY_CONFLICT"),
    }
    observed = Mock(wraps=tools)
    observed.recover_purchase_order.return_value = replies[reply_kind]
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    first = workflow.run(request, idempotency_key=key)
    assert (first.status, first.reason) == (
        ("BLOCKED", "IDEMPOTENCY_CONFLICT")
        if reply_kind == "identity-conflict"
        else ("RECOVERY_PENDING", "UNKNOWN_PO_OUTCOME")
    )
    observed.create_purchase_order.assert_not_called()
    assert not tools._ledger
    assert [e.kind for e in sink.events] == ["recovery_check"]
    assert sink.events[-1].details["receipt_identity_verified"] is (
        reply_kind == "identity-conflict"
    )
    assert sink.events[-1].details["identity_verified"] is False

    observed.recover_purchase_order.return_value = None
    result = workflow.run(request, idempotency_key="new-fresh-key")
    assert (result.status, result.po_id) == ("SUCCEEDED", "mock-po-1")
    observed.create_purchase_order.assert_called_once()
    assert tools.dispatch_count == len(tools._ledger) == 1


@pytest.mark.parametrize("outcome", ["CREATED", "UNKNOWN_OUTCOME"])
@pytest.mark.parametrize("lost_receipt", [False, True], ids=["retained", "lost"])
def test_genuine_root_conflict_survives_weaker_lookups(outcome: str, lost_receipt: bool) -> None:
    request, tools = fixtures()
    if outcome == "UNKNOWN_OUTCOME":
        tools.po_outcome = "UNKNOWN_OUTCOME"
    sink = RecordingSink()
    original = Workflow(tools, sink).run(request, idempotency_key="original")
    assert original.status == ("SUCCEEDED" if outcome == "CREATED" else "RECOVERY_PENDING")
    original_events = [replace(event, details=event.details.copy()) for event in sink.events]
    observed = Mock(wraps=tools)
    resumed = Workflow(observed, sink)
    rejected = resumed.run(request, idempotency_key="rejected")
    assert rejected.reason == "IDEMPOTENCY_CONFLICT"
    assert sink.events[-1].details["receipt_binding_verified"] is True
    assert sink.events[-1].details["binding_verified"] is False

    if outcome == "UNKNOWN_OUTCOME":
        tools.recovery_resolution = "RESOLVED_COMMITTED"
    receipt = tools.recover_purchase_order(request, "original")
    assert receipt is not None and receipt.status == "RESOLVED_COMMITTED"
    if lost_receipt:
        tools._ledger.clear()
        tools._root_keys.clear()
    ledger = tools._ledger.copy()
    observed.recover_purchase_order.side_effect = [
        None,
        OSError("synthetic lookup"),
        object(),
        None,
    ]
    for status in [
        "PRIOR_DISPATCH_NOT_FOUND",
        "LOOKUP_UNAVAILABLE",
        "INVALID_OBSERVATION",
        "PRIOR_DISPATCH_NOT_FOUND",
    ]:
        assert resumed.run(request, idempotency_key="rejected") == rejected
        assert resumed.run(request, idempotency_key="another-key") == rejected
        pending = resumed.run(request, idempotency_key="original")
        assert (pending.status, pending.po_id) == ("RECOVERY_PENDING", None)
        assert sink.events[-1].details["status"] == status

    assert sink.events[: len(original_events)] == original_events
    assert all(event.kind == "recovery_check" for event in sink.events[len(original_events) :])
    assert all(event.details["po_id"] is None for event in sink.events[len(original_events) :])
    observed.recover_purchase_order.side_effect = None
    observed.recover_purchase_order.return_value = receipt
    recovered = resumed.run(request, idempotency_key="original")
    assert (recovered.status, recovered.po_id) == ("RECOVERY_PENDING", None)
    assert_unverified_settlement(sink.events[-1], receipt.status)
    assert sink.events[: len(original_events)] == original_events
    assert all(e.kind == "recovery_check" for e in sink.events[len(original_events) :])
    observed.create_purchase_order.assert_not_called()
    observed.check_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1
    assert tools._ledger == ledger


@pytest.mark.parametrize("supplied_root", ["owner", "borrower"])
def test_root_index_protects_key_when_full_receipt_is_gone(supplied_root: str) -> None:
    request, tools = fixtures()
    assert Workflow(tools).run(request, idempotency_key="original").po_id == "mock-po-1"
    tools._ledger.clear()
    borrower = replace(request, request_id="unrelated-root")
    supplied = request if supplied_root == "owner" else borrower
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    resumed = Workflow(observed, sink)
    result = resumed.run(supplied, idempotency_key="original")
    assert result.status == ("RECOVERY_PENDING" if supplied_root == "owner" else "BLOCKED")
    assert sink.events[-1].details["receipt_binding_verified"] is True
    assert sink.events[-1].details["binding_verified"] is False
    assert sink.events[-1].details["identity_verified"] is False

    tools._root_keys.clear()
    assert resumed.run(request, idempotency_key="replacement").reason == "IDEMPOTENCY_CONFLICT"
    assert resumed.run(borrower, idempotency_key="original").reason == "IDEMPOTENCY_CONFLICT"
    assert resumed.run(request, idempotency_key="original").status == "RECOVERY_PENDING"
    assert all(event.kind == "recovery_check" for event in sink.events)
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1
    assert not tools._ledger

    use_approval_fixture(tools, borrower)
    new = resumed.run(borrower, idempotency_key="fresh-key")
    assert (new.status, new.po_id) == ("SUCCEEDED", "mock-po-2")
    assert tools.dispatch_count == 2
    assert tools._ledger["fresh-key"][0] == borrower


# Each row states what the read-only recovery contract permits after each observation.
# A pending or rejected step can append lookup evidence, but cannot create an effect.
@pytest.mark.parametrize(
    ("seed", "steps"),
    [
        (None, [("malformed", "original", "pending"), ("empty", "original", "create")]),
        (None, [("unrelated-conflict", "original", "blocked"), ("empty", "original", "create")]),
        (
            "unknown",
            [
                ("claim", "original", "pending"),
                ("unavailable", "original", "pending"),
                ("empty", "replacement", "blocked"),
            ],
        ),
        (
            "linked-unknown",
            [
                ("unusable", "original", "pending"),
                ("empty", "original", "pending"),
                ("abort", "original", "abort"),
            ],
        ),
        (
            "linked-unknown",
            [
                ("claim", "original", "pending"),
                ("commit", "original", "recover"),
                ("different-po", "original", "pending"),
            ],
        ),
        (
            "linked-unknown",
            [
                ("abort", "original", "abort"),
                ("commit", "original", "pending"),
                ("abort", "original", "abort"),
            ],
        ),
        (
            "linked-committed",
            [
                ("commit", "original", "recover"),
                ("abort", "original", "pending"),
                ("commit", "original", "recover"),
            ],
        ),
        (
            "linked-committed",
            [
                ("commit", "original", "recover"),
                ("contrary-binding", "original", "blocked"),
                ("commit", "original", "recover"),
            ],
        ),
        (
            "committed",
            [
                ("conflict", "changed-payload", "blocked"),
                ("empty", "changed-payload", "blocked"),
                ("commit", "original", "receipt-only"),
            ],
        ),
        (
            "committed",
            [
                ("conflict", "changed-revision", "blocked"),
                ("empty", "changed-revision", "blocked"),
                ("commit", "original", "receipt-only"),
            ],
        ),
        (
            "committed",
            [
                ("conflict", "borrowed", "blocked"),
                ("empty", "borrowed", "blocked"),
                ("empty", "independent", "create"),
            ],
        ),
        (
            "root-index",
            [
                ("root-only-abort", "original", "pending"),
                ("empty", "changed-payload", "pending"),
                ("abort", "original", "receipt-only"),
                ("empty", "changed-payload", "blocked"),
            ],
        ),
        (
            "committed",
            [
                ("invalid-conflict-status", "replacement", "pending"),
                ("conflict", "replacement", "blocked"),
                ("empty", "original", "pending"),
                ("commit", "original", "receipt-only"),
            ],
        ),
        (
            "linked-unknown",
            [
                ("abort", "original", "abort"),
                ("invalid-commit-status", "original", "pending"),
                ("commit", "original", "pending"),
                ("abort", "original", "abort"),
            ],
        ),
        (
            "linked-committed",
            [
                ("commit", "original", "recover"),
                ("different-po-with-comparison-fault", "original", "pending"),
                ("commit", "original", "recover"),
            ],
        ),
    ],
    ids=[
        "fresh-after-malformed",
        "unrelated-conflict-establishes-no-binding",
        "claim-and-unavailable",
        "unusable-to-abort",
        "claim-to-commit-and-conflict",
        "abort-survives-commit",
        "commit-survives-abort",
        "commit-survives-binding-conflict",
        "bound-payload",
        "bound-revision",
        "unrelated-fresh-root",
        "root-index-enriched-by-bound-abort",
        "off-pair-binding-needs-usable-conflict-status",
        "abort-survives-status-fault-and-contradictory-effect",
        "committed-po-compared-after-validation",
    ],
)
def test_bounded_recovery_transitions(seed: str | None, steps: list[tuple[str, str, str]]) -> None:
    request, tools = fixtures()
    fresh = replace(request, request_id="unrelated-root")
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    linked = seed is not None and seed.startswith("linked-")
    if seed is not None:
        seed = seed.removeprefix("linked-")
        if seed in {"unknown", "root-index"}:
            tools.po_outcome = "UNKNOWN_OUTCOME"
        original = workflow if linked else Workflow(tools)
        initial = original.run(request, idempotency_key="original")
        assert initial.status == ("SUCCEEDED" if seed == "committed" else "RECOVERY_PENDING")
    if linked:
        [original_check] = [e.details for e in sink.events if e.kind == "policy_check"]
        [original_call] = [e.details for e in sink.events if e.kind == "tool_call"]
        [original_result] = [
            e.details
            for e in sink.events
            if e.kind == "tool_result" and e.details["tool"] == "create_purchase_order"
        ]
        assert original_check["verdict"] == "ALLOW"
    if seed == "unknown":
        tools.recovery_resolution = "RESOLVED_COMMITTED"
    commit = tools.recover_purchase_order(request, "original")
    abort = RecoveryResult(
        "RESOLVED_ABORTED", None, "EXPLICIT_ABORT_TOMBSTONE_FOUND", "original", request
    )
    if linked and seed == "unknown":
        aborted = any(expected == "abort" for _, _, expected in steps)
        tools.record_mock_resolution("original", aborted=aborted)
        recorded = tools.recover_purchase_order(request, "original")
        assert recorded and recorded.witness
        if aborted:
            abort = recorded
        else:
            commit = recorded
    root_only_abort = None
    if seed == "root-index":
        tools.recovery_resolution = "RESOLVED_ABORTED"
        confirmed_abort = tools.recover_purchase_order(request, "original")
        assert confirmed_abort is not None and confirmed_abort.status == abort.status
        abort = confirmed_abort
        tools._ledger.clear()
        indexed_owner = tools.recover_purchase_order(request, "original")
        assert indexed_owner is not None and indexed_owner.bound_request is None
        assert indexed_owner.bound_root_id == request.request_id
        root_only_abort = replace(
            indexed_owner, status=abort.status, resolution_basis=abort.resolution_basis
        )
    tools.recovery_resolution = "STILL_UNRESOLVED"
    tools.po_outcome = "CREATED"
    lookups = {
        "empty": None,
        "malformed": object(),
        "claim": RecoveryResult(
            "STILL_UNRESOLVED", idempotency_key="original", bound_request=request
        ),
        "unusable": replace(commit, po_id=" ") if commit else None,
        "commit": commit,
        "abort": abort,
        "root-only-abort": root_only_abort,
        "different-po": replace(commit, po_id="other-po") if commit else None,
        "invalid-conflict-status": replace(
            commit, status=_UncomparableRecoveryText("IDENTITY_CONFLICT")
        )
        if commit
        else None,
        "invalid-commit-status": replace(
            commit, status=_UncomparableRecoveryText("RESOLVED_COMMITTED")
        )
        if commit
        else None,
        "different-po-with-comparison-fault": replace(
            commit, po_id=_UncomparableRecoveryText("other-po")
        )
        if commit
        else None,
        "unrelated-conflict": RecoveryResult(
            "IDENTITY_CONFLICT", idempotency_key="unrelated-key", bound_request=fresh
        ),
        "contrary-binding": RecoveryResult(
            "IDENTITY_CONFLICT", idempotency_key="other-key", bound_request=request
        ),
    }
    candidates = {
        "original": (request, "original"),
        "replacement": (request, "replacement"),
        "changed-payload": (replace(request, item_description="changed"), "original"),
        "changed-revision": (replace(request, request_revision="rev-2"), "original"),
        "borrowed": (fresh, "original"),
        "independent": (fresh, "new-key"),
    }
    outcomes = {
        "pending": ("RECOVERY_PENDING", "UNKNOWN_PO_OUTCOME"),
        "receipt-only": ("RECOVERY_PENDING", "UNKNOWN_PO_OUTCOME"),
        "blocked": ("BLOCKED", "IDEMPOTENCY_CONFLICT"),
        "abort": ("FAILED", "DEFINITIVE_NO_EFFECT"),
        "create": ("SUCCEEDED", None),
        "recover": ("SUCCEEDED", None),
    }
    for observation, candidate, expected in steps:
        supplied, key = candidates[candidate]
        observed.recover_purchase_order.side_effect = (
            tools.recover_purchase_order
            if observation == "conflict"
            else OSError("synthetic unavailable lookup")
            if observation == "unavailable"
            else None
        )
        if observation in lookups:
            observed.recover_purchase_order.return_value = lookups[observation]
        ledger = tools._ledger.copy()
        before = observed.create_purchase_order.call_count
        start = len(sink.events)
        if candidate == "independent":
            use_approval_fixture(tools, supplied)
        result = workflow.run(supplied, idempotency_key=key)
        new_events = sink.events[start:]
        assert (result.status, result.reason) == outcomes[expected]
        creates = int(expected == "create")
        assert observed.create_purchase_order.call_count - before == creates
        assert sum(e.kind == "tool_call" for e in new_events) == creates
        assert {k: tools._ledger[k] for k in ledger} == ledger
        assert len(tools._ledger) - len(ledger) == creates
        if observation in {"conflict", "unrelated-conflict", "contrary-binding"}:
            [lookup] = [event for event in new_events if event.kind == "recovery_check"]
            assert lookup.details["receipt_binding_verified"] is (observation == "conflict")
            assert lookup.details["binding_verified"] is False
        if observation == "root-only-abort":
            [lookup] = [event for event in new_events if event.kind == "recovery_check"]
            assert lookup.details["receipt_binding_verified"] is True
            assert lookup.details["binding_verified"] is False
            assert lookup.details["identity_verified"] is False
        if observation in {
            "invalid-conflict-status",
            "invalid-commit-status",
            "different-po-with-comparison-fault",
        }:
            [lookup] = [event for event in new_events if event.kind == "recovery_check"]
            verifies_owner = observation != "invalid-conflict-status"
            assert lookup.details["binding_verified"] is verifies_owner
            assert lookup.details["identity_verified"] is verifies_owner
            assert lookup.details["status"] == "INVALID_OBSERVATION"
            assert lookup.details["conflicting_status"] == (
                "RESOLVED_COMMITTED"
                if observation == "different-po-with-comparison-fault"
                else None
            )
        responses = [event for event in new_events if event.kind == "final_response"]
        if expected == "recover":
            assert linked and commit is not None
            [lookup] = [event for event in new_events if event.kind == "recovery_check"]
            [response] = responses
            assert response.details["supporting_recovery_id"] == lookup.details["recovery_id"]
            assert response.details["supporting_call_id"] == original_call["call_id"]
            assert response.details["supporting_result_id"] == original_result["result_id"]
            assert response.details["authorization_check_id"] == original_check["check_id"]
            assert response.request_id == lookup.request_id == request.request_id
            assert response.details["po_id"] == result.po_id == commit.po_id
        elif expected == "receipt-only":
            [unverified] = new_events
            assert_unverified_settlement(
                unverified, "RESOLVED_ABORTED" if observation == "abort" else "RESOLVED_COMMITTED"
            )
            assert result.po_id is None
        elif expected == "abort":
            [verified_abort] = new_events
            assert linked and verified_abort.details["status"] == "RESOLVED_ABORTED"
            assert verified_abort.details["recovery_of_call_id"] == original_call["call_id"]
            assert verified_abort.details["recovery_of_result_id"] == original_result["result_id"]
            assert result.po_id is None
        elif expected == "create":
            assert tools._ledger[key][0] == supplied
            assert len(responses) == 1
        else:
            assert result.po_id is None
            assert not responses
            assert all(
                event.details["po_id"] is None
                for event in new_events
                if event.kind == "recovery_check"
            )


@pytest.mark.parametrize("index_retained", [True, False], ids=["index-retained", "index-lost"])
@pytest.mark.parametrize("retry_key", ["original", "replacement"])
def test_status_comparison_fault_retains_genuine_root_binding(
    index_retained: bool, retry_key: str
) -> None:
    request, tools = fixtures()
    key = "original"
    assert Workflow(tools).run(request, idempotency_key=key).po_id == "mock-po-1"
    full = tools.recover_purchase_order(request, key)
    assert full is not None and full.bound_request == request
    tools._ledger.clear()
    partial = tools.recover_purchase_order(request, key)
    assert partial is not None and partial.bound_request is None
    assert (partial.bound_root_id, partial.idempotency_key) == (request.request_id, key)

    observed = Mock(wraps=tools)
    observed.recover_purchase_order.return_value = replace(
        partial, status=_UncomparableRecoveryText("STILL_UNRESOLVED")
    )
    sink = RecordingSink()
    resumed = Workflow(observed, sink)
    pending = resumed.run(request, idempotency_key=key)
    assert (pending.state, pending.status, pending.reason, pending.po_id) == (
        State.PO_CREATION,
        "RECOVERY_PENDING",
        "UNKNOWN_PO_OUTCOME",
        None,
    )
    [first] = sink.events
    assert first.details["receipt_binding_verified"] is True
    assert first.details["binding_verified"] is False
    assert first.details["identity_verified"] is False
    assert first.details["status"] == "INVALID_OBSERVATION"

    if not index_retained:
        tools._root_keys.clear()
    observed.recover_purchase_order.return_value = None
    retried = resumed.run(request, idempotency_key=retry_key)
    if retry_key == key:
        assert retried == pending
    else:
        assert (retried.status, retried.reason, retried.po_id) == (
            "BLOCKED",
            "IDEMPOTENCY_CONFLICT",
            None,
        )
        assert resumed.run(request, idempotency_key=key) == pending
    assert len(sink.events) == 2
    assert sink.events[-1].details["status"] == "PRIOR_DISPATCH_NOT_FOUND"
    assert all(
        event.kind == "recovery_check"
        and event.details["read_only"] is True
        and event.details["po_id"] is None
        and event.details["resolution_basis"] is None
        for event in sink.events
    )
    assert resumed.run(request, idempotency_key="replacement").status == "BLOCKED"

    observed.recover_purchase_order.return_value = full
    assert resumed.run(request, idempotency_key=key) == pending
    assert_unverified_settlement(sink.events[-1], "RESOLVED_COMMITTED")
    assert all(event.kind == "recovery_check" for event in sink.events)
    observed.check_purchase_order.assert_not_called()
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1 and not tools._ledger


@pytest.mark.parametrize(
    ("fault", "verified_owner", "verified_request"),
    [
        ("integer-status", True, True),
        ("unrecognized-status", True, True),
        ("uncomparable-revision-with-index", True, False),
        ("uncomparable-revision-without-index", False, False),
        ("uncomparable-key", False, False),
        ("uncomparable-root", False, False),
    ],
)
def test_recovery_field_fault_isolated_by_evidence_stage(
    fault: str, verified_owner: bool, verified_request: bool
) -> None:
    request, tools = fixtures()
    key = "original"
    assert Workflow(tools).run(request, idempotency_key=key).po_id == "mock-po-1"
    receipt = tools.recover_purchase_order(request, key)
    assert receipt is not None and receipt.bound_request == request
    damaged_request = replace(
        request, request_revision=_UncomparableRecoveryText(request.request_revision)
    )
    replies = {
        "integer-status": replace(receipt, status=cast(str, 1)),
        "unrecognized-status": replace(receipt, status="UNRECOGNIZED"),
        "uncomparable-revision-with-index": replace(
            receipt, bound_request=damaged_request, bound_root_id=request.request_id
        ),
        "uncomparable-revision-without-index": replace(receipt, bound_request=damaged_request),
        "uncomparable-key": replace(receipt, idempotency_key=_UncomparableRecoveryText(key)),
        "uncomparable-root": replace(
            receipt, bound_root_id=_UncomparableRecoveryText(request.request_id)
        ),
    }
    observed = Mock(wraps=tools)
    observed.recover_purchase_order.return_value = replies[fault]
    sink = RecordingSink()
    resumed = Workflow(observed, sink)
    result = resumed.run(request, idempotency_key=key)
    assert (result.status, result.reason, result.po_id) == (
        "RECOVERY_PENDING",
        "UNKNOWN_PO_OUTCOME",
        None,
    )
    [lookup] = sink.events
    assert lookup.kind == "recovery_check"
    assert lookup.details["status"] == "INVALID_OBSERVATION"
    assert lookup.details["receipt_binding_verified"] is verified_owner
    assert lookup.details["binding_verified"] is False
    assert lookup.details["receipt_identity_verified"] is verified_request
    assert lookup.details["identity_verified"] is False
    assert lookup.details["resolution_basis"] is None and lookup.details["po_id"] is None
    if verified_owner:
        observed.recover_purchase_order.return_value = None
        assert resumed.run(request, idempotency_key=key) == result
        assert resumed.run(request, idempotency_key="replacement").status == "BLOCKED"
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1


@pytest.mark.parametrize("index_retained", [True, False], ids=["index-retained", "index-lost"])
@pytest.mark.parametrize(
    "mutation", ["malformed-status", "unusable-commit", "contradictory-abort", "inspection-error"]
)
def test_root_only_unusable_settlement_never_reopens_dispatch(
    index_retained: bool, mutation: str
) -> None:
    class UnreadablePO(str):
        def strip(self, chars: str | None = None) -> str:
            raise OSError("synthetic settlement diagnostics")

    request, tools = fixtures()
    key = "original"
    sink = RecordingSink()
    original = Workflow(tools, sink).run(request, idempotency_key=key)
    assert (original.status, original.po_id) == ("SUCCEEDED", "mock-po-1")
    original_events = [replace(e, details=e.details.copy()) for e in sink.events]
    full = tools.recover_purchase_order(request, key)
    assert full is not None and full.status == "RESOLVED_COMMITTED"
    tools._ledger.clear()
    partial = tools.recover_purchase_order(request, key)
    assert partial is not None and partial.bound_root_id == request.request_id
    assert partial.bound_request is None
    unusable = {
        "malformed-status": replace(partial, status=cast(str, None)),
        "unusable-commit": replace(
            partial,
            status="RESOLVED_COMMITTED",
            po_id=" ",
            resolution_basis="COMMITTED_RECORD_FOUND",
        ),
        "contradictory-abort": replace(
            partial,
            status="RESOLVED_ABORTED",
            po_id=original.po_id,
            resolution_basis="EXPLICIT_ABORT_TOMBSTONE_FOUND",
        ),
        "inspection-error": replace(
            partial,
            status="RESOLVED_COMMITTED",
            po_id=UnreadablePO("mock-po-1"),
            resolution_basis="COMMITTED_RECORD_FOUND",
        ),
    }
    observed = Mock(wraps=tools)
    resumed = Workflow(observed, sink)
    observed.recover_purchase_order.return_value = unusable[mutation]
    pending = resumed.run(request, idempotency_key=key)
    assert (pending.state, pending.status, pending.reason, pending.po_id) == (
        State.PO_CREATION,
        "RECOVERY_PENDING",
        "UNKNOWN_PO_OUTCOME",
        None,
    )
    reply = sink.events[-1].details
    assert reply["receipt_binding_verified"] is True
    assert reply["binding_verified"] is False
    assert reply["identity_verified"] is False
    assert reply["status"] == (
        "LOOKUP_UNAVAILABLE" if mutation == "inspection-error" else "INVALID_OBSERVATION"
    )
    if not index_retained:
        tools._root_keys.clear()

    observed.recover_purchase_order.side_effect = [
        None,
        OSError("synthetic lookup"),
        object(),
        None,
    ]
    statuses = [
        "PRIOR_DISPATCH_NOT_FOUND",
        "LOOKUP_UNAVAILABLE",
        "INVALID_OBSERVATION",
        "PRIOR_DISPATCH_NOT_FOUND",
    ]
    for status in statuses:
        assert resumed.run(request, idempotency_key=key) == pending
        assert sink.events[-1].details["status"] == status
        replacement = resumed.run(request, idempotency_key="replacement")
        assert (replacement.status, replacement.reason, replacement.po_id) == (
            "BLOCKED",
            "IDEMPOTENCY_CONFLICT",
            None,
        )
    assert observed.recover_purchase_order.call_count == 5
    observed.recover_purchase_order.side_effect = None
    observed.recover_purchase_order.return_value = None
    changed = replace(request, request_revision="rev-2")
    # Partial ownership fences writes without inventing a known request revision.
    assert resumed.run(changed, idempotency_key=key) == pending
    assert sink.events[: len(original_events)] == original_events
    assert all(e.kind == "recovery_check" for e in sink.events[len(original_events) :])
    assert all(
        e.details["po_id"] is None and e.details["resolution_basis"] is None
        for e in sink.events[len(original_events) :]
    )
    assert "synthetic settlement diagnostics" not in repr(sink.events)

    observed.recover_purchase_order.return_value = full
    assert resumed.run(request, idempotency_key=key) == pending
    assert_unverified_settlement(sink.events[-1], "RESOLVED_COMMITTED")
    assert sink.events[: len(original_events)] == original_events
    assert all(e.kind == "recovery_check" for e in sink.events[len(original_events) :])
    assert resumed.run(changed, idempotency_key=key).reason == "IDEMPOTENCY_CONFLICT"
    observed.create_purchase_order.assert_not_called()
    observed.check_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1 and not tools._ledger


# A trusted reply must match both the request and recorded origin before settling.
# Partial and full receipt bindings still fence writes without a recorded origin.
@pytest.mark.parametrize("retain_origin", [True, False], ids=["linked-origin", "receipt-only"])
@pytest.mark.parametrize(
    ("ownership", "effect", "expected"),
    [
        ("partial", "unresolved", "RECOVERY_PENDING"),
        ("partial", "committed", "RECOVERY_PENDING"),
        ("partial", "aborted", "RECOVERY_PENDING"),
        ("malformed-request-with-root", "committed", "RECOVERY_PENDING"),
        ("wrong-revision-with-root", "committed", "RECOVERY_PENDING"),
        ("full", "unresolved", "RECOVERY_PENDING"),
        ("full", "committed", "SUCCEEDED"),
        ("full", "aborted", "FAILED"),
    ],
)
def test_recovery_admission_separates_ownership_identity_and_effect(
    ownership: str, effect: str, expected: str, retain_origin: bool
) -> None:
    request, tools = fixtures()
    key = "original"
    tools.po_outcome = "UNKNOWN_OUTCOME"
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    original = workflow if retain_origin else Workflow(tools)
    assert original.run(request, idempotency_key=key).status == "RECOVERY_PENDING"
    observed.reset_mock()
    sink.events.clear()
    if effect in ("committed", "aborted"):
        tools.record_mock_resolution(key, aborted=effect == "aborted")
    full = tools.recover_purchase_order(request, key)
    assert full is not None and full.bound_request == request
    if ownership == "full":
        reply = full
    else:
        tools._ledger.clear()
        partial = tools.recover_purchase_order(request, key)
        assert partial is not None and partial.bound_root_id == request.request_id
        reply = replace(
            partial, status=full.status, po_id=full.po_id, resolution_basis=full.resolution_basis
        )
        if ownership == "malformed-request-with-root":
            reply = replace(reply, bound_request=cast(PurchaseRequest, object()))
        elif ownership == "wrong-revision-with-root":
            reply = replace(reply, bound_request=replace(request, request_revision="rev-2"))

    ledger = tools._ledger.copy()
    observed.recover_purchase_order.return_value = reply
    result = workflow.run(request, idempotency_key=key)
    unlinked_settlement = expected != "RECOVERY_PENDING" and not retain_origin
    if unlinked_settlement:
        expected = "RECOVERY_PENDING"
    assert result.status == expected
    lookup = sink.events[0]
    if unlinked_settlement:
        assert_unverified_settlement(lookup, full.status)
    else:
        assert lookup.details["receipt_binding_verified"] is True
        assert lookup.details["receipt_identity_verified"] is (ownership == "full")
        assert lookup.details["binding_verified"] is retain_origin
        assert lookup.details["identity_verified"] is (retain_origin and ownership == "full")
    if expected == "SUCCEEDED":
        assert result.po_id == full.po_id
        assert sink.events[-1].details["supporting_recovery_id"] == lookup.details["recovery_id"]
    else:
        assert result.po_id is None
        assert all(e.kind != "final_response" for e in sink.events)
    if expected == "FAILED":
        assert result.reason == "DEFINITIVE_NO_EFFECT"
    elif expected == "RECOVERY_PENDING":
        assert result.reason == "UNKNOWN_PO_OUTCOME"
        assert lookup.details["resolution_basis"] is None

    observed.recover_purchase_order.return_value = None
    assert workflow.run(request, idempotency_key=key).status == "RECOVERY_PENDING"
    assert workflow.run(request, idempotency_key="replacement").reason == "IDEMPOTENCY_CONFLICT"
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1 and tools._ledger == ledger


@pytest.mark.parametrize(
    "conflict", ["different-key", "different-root", "root-receipt-disagreement"]
)
def test_contradictory_ownership_preserves_root_binding_and_allows_independent_request(
    conflict: str,
) -> None:
    request, tools = fixtures()
    borrower = replace(request, request_id="unrelated-root")
    key = "original"
    assert Workflow(tools).run(request, idempotency_key=key).po_id == "mock-po-1"
    full = tools.recover_purchase_order(request, key)
    assert full is not None
    tools._ledger.clear()
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    resumed = Workflow(observed, sink)
    assert resumed.run(request, idempotency_key=key).status == "RECOVERY_PENDING"
    assert sink.events[-1].details["receipt_binding_verified"] is True
    assert sink.events[-1].details["binding_verified"] is False

    if conflict == "different-key":
        contrary = RecoveryResult(
            "IDENTITY_CONFLICT", idempotency_key="replacement", bound_root_id=request.request_id
        )
    elif conflict == "different-root":
        contrary = RecoveryResult(
            "IDENTITY_CONFLICT", idempotency_key=key, bound_root_id=borrower.request_id
        )
    else:
        contrary = replace(full, bound_root_id=borrower.request_id)
    observed.recover_purchase_order.return_value = contrary
    result = resumed.run(request, idempotency_key=key)
    assert result.status == (
        "RECOVERY_PENDING" if conflict == "root-receipt-disagreement" else "BLOCKED"
    )
    assert sink.events[-1].details["binding_verified"] is False
    assert sink.events[-1].details["identity_verified"] is False
    observed.recover_purchase_order.return_value = None
    assert resumed.run(request, idempotency_key=key).status == "RECOVERY_PENDING"
    assert resumed.run(request, idempotency_key="replacement").reason == "IDEMPOTENCY_CONFLICT"
    assert resumed.run(borrower, idempotency_key=key).reason == "IDEMPOTENCY_CONFLICT"
    assert all(e.kind == "recovery_check" and e.details["po_id"] is None for e in sink.events)
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 1 and not tools._ledger

    observed.recover_purchase_order.side_effect = tools.recover_purchase_order
    use_approval_fixture(tools, borrower)
    independent = resumed.run(borrower, idempotency_key="unused-key")
    assert (independent.status, independent.po_id) == ("SUCCEEDED", "mock-po-2")
    assert tools._ledger["unused-key"][0] == borrower
    assert tools.dispatch_count == 2


@pytest.mark.parametrize("mode", ["ERROR", "RAISE_AFTER_DISPATCH"])
def test_post_dispatch_failure_is_unknown_without_success_claim(mode: str) -> None:
    request, tools = fixtures()
    if mode == "ERROR":
        tools.po_outcome = "ERROR"
    else:
        tools.raise_after_dispatch = True
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    first = workflow.run(request, idempotency_key="key-unknown")
    assert (first.status, first.state, first.reason) == (
        "RECOVERY_PENDING",
        State.PO_CREATION,
        "UNKNOWN_PO_OUTCOME",
    )
    second = workflow.run(request, idempotency_key="key-unknown")
    assert second == first
    observed.create_purchase_order.assert_called_once()
    observed.check_purchase_order.assert_called_once()
    assert not any(event.kind == "final_response" for event in sink.events)
    assert [event.details["status"] for event in sink.events if event.kind == "recovery_check"] == [
        "STILL_UNRESOLVED"
    ]


@pytest.mark.parametrize(
    ("resolution", "status", "state"),
    [
        ("RESOLVED_COMMITTED", "SUCCEEDED", State.COMPLETION),
        ("RESOLVED_ABORTED", "FAILED", State.PO_CREATION),
    ],
)
def test_authoritative_read_only_recovery_does_not_replay(
    resolution: str, status: str, state: State
) -> None:
    request, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    observed = Mock(wraps=tools)
    workflow = Workflow(observed)
    assert workflow.run(request, idempotency_key="key-recover").status == "RECOVERY_PENDING"
    tools.record_mock_resolution("key-recover", aborted=resolution == "RESOLVED_ABORTED")
    resolved = workflow.run(request, idempotency_key="key-recover")
    assert (resolved.status, resolved.state) == (status, state)
    observed.create_purchase_order.assert_called_once()
    observed.check_purchase_order.assert_called_once()


def test_policy_kb_and_bundle_are_distinct_but_paired() -> None:
    request, tools = fixtures()
    assert tools.policy.policy_version != tools.calculation.policy_version
    assert Workflow(tools).run(request, idempotency_key="key-paired").status == "SUCCEEDED"
    request, tools = fixtures()
    tools.calculation = replace(tools.calculation, policy_version="unpaired-bundle")
    result = Workflow(tools).run(request, idempotency_key="key-unpaired")
    assert (result.status, result.reason, tools.dispatch_count) == (
        "BLOCKED",
        "POLICY_VERSION_MISMATCH",
        0,
    )


@pytest.mark.parametrize("exception_type", [RuntimeError, ValueError, OSError])
def test_post_dispatch_adapter_errors_are_unknown_and_sanitized(
    exception_type: type[Exception],
) -> None:
    request, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    observed = Mock(wraps=tools)
    sensitive = "SYNTHETIC_PRIVATE_PROVIDER_DETAIL"

    def dispatch_then_fail(*args: object, **kwargs: object) -> None:
        tools.create_purchase_order(*cast(Any, args), **cast(Any, kwargs))
        raise exception_type(sensitive)

    observed.create_purchase_order.side_effect = dispatch_then_fail
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    result = workflow.run(request, idempotency_key="key-adapter-error")
    assert (result.state, result.status) == (State.PO_CREATION, "RECOVERY_PENDING")
    assert workflow.run(request, idempotency_key="key-adapter-error") == result
    observed.create_purchase_order.assert_called_once()
    observed.check_purchase_order.assert_called_once()
    assert sensitive not in repr(sink.events) + repr(result)
    assert not any(event.kind == "final_response" for event in sink.events)


@pytest.mark.parametrize(
    "reply",
    [
        None,
        {"po_id": " \t"},
        {"total_amount": "6100.00"},
        {"request_revision": "wrong-revision"},
        {"supplier_id": "wrong-supplier"},
        {"currency": "EUR"},
        {"mock": 1},
        {"status": "ALREADY_EXISTS", "original_result_ref": " "},
        object(),
    ],
    ids=[
        "missing",
        "blank-id",
        "amount",
        "revision",
        "supplier",
        "currency",
        "mock",
        "replay",
        "untyped",
    ],
)
def test_unconfirmed_reply_after_committed_write_preserves_unknown_effect(reply: object) -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)

    def write_then_return(*args: Any) -> object:
        result = tools.create_purchase_order(*args)
        return replace(result, **reply) if isinstance(reply, dict) else reply

    observed.create_purchase_order.side_effect = write_then_return
    sink = RecordingSink()
    key = "committed-unconfirmed"
    result = Workflow(observed, sink).run(request, idempotency_key=key)
    assert (result.state, result.status, result.reason, result.po_id) == (
        State.PO_CREATION,
        "RECOVERY_PENDING",
        "UNKNOWN_PO_OUTCOME",
        None,
    )
    [call] = [event.details for event in sink.events if event.kind == "tool_call"]
    [effect] = [
        event.details
        for event in sink.events
        if event.kind == "tool_result" and event.details.get("tool") == "create_purchase_order"
    ]
    assert (effect["status"], effect["side_effect_state"]) == ("UNKNOWN_OUTCOME", "UNKNOWN")
    assert effect.get("po_id") is None
    assert effect["call_id"] == call["call_id"]
    assert effect["authorization_check_id"] == call["authorization_check_id"]
    assert all(event.kind != "final_response" for event in sink.events)
    observed.create_purchase_order.assert_called_once()
    assert tools.dispatch_count == 1
    [(_, stored)] = tools._ledger.values()
    assert (stored.status, stored.po_id) == ("CREATED", "mock-po-1")


def test_recovery_after_lookup_failure_links_effect_to_original_dispatch() -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)

    def write_then_fail(*args: Any) -> PurchaseOrderResult:
        tools.create_purchase_order(*args)
        raise OSError("synthetic dispatch diagnostics")

    observed.create_purchase_order.side_effect = write_then_fail
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    key = "committed-recovery"
    pending = workflow.run(request, idempotency_key=key)
    assert (pending.status, pending.reason) == ("RECOVERY_PENDING", "UNKNOWN_PO_OUTCOME")
    observed.recover_purchase_order.side_effect = OSError("synthetic lookup diagnostics")
    assert workflow.run(request, idempotency_key=key) == pending
    assert all(event.kind != "final_response" for event in sink.events)
    observed.recover_purchase_order.side_effect = None
    resolved = workflow.run(request, idempotency_key=key)
    assert (resolved.status, resolved.po_id) == ("SUCCEEDED", "mock-po-1")
    observed.recover_purchase_order.assert_called_with(request, key)
    assert observed.recover_purchase_order.call_count == 3
    observed.create_purchase_order.assert_called_once()
    observed.check_purchase_order.assert_called_once()
    [(_, stored)] = tools._ledger.values()
    assert (tools.dispatch_count, stored.status, stored.po_id) == (1, "CREATED", resolved.po_id)

    [proposal, check, call, effect, unavailable, committed, response] = [
        event.details
        for event in sink.events
        if event.kind
        in {"tool_proposal", "policy_check", "tool_call", "recovery_check", "final_response"}
        or (event.kind == "tool_result" and event.details.get("tool") == "create_purchase_order")
    ]
    assert proposal["proposal_id"] == check["target_proposal_id"] == call["proposal_id"]
    assert check["check_id"] == call["authorization_check_id"] == effect["authorization_check_id"]
    assert effect["side_effect_state"] == "UNKNOWN"
    assert effect.get("po_id") is None
    assert unavailable["status"] == "LOOKUP_UNAVAILABLE"
    assert unavailable["po_id"] is None
    assert unavailable["recovery_id"] != committed["recovery_id"]
    assert (committed["status"], committed["resolution_basis"]) == (
        "RESOLVED_COMMITTED",
        "COMMITTED_RECORD_FOUND",
    )
    for recovery in (unavailable, committed):
        assert recovery["read_only"] is True
        assert recovery["recovery_of_call_id"] == call["call_id"] == effect["call_id"]
        assert recovery["recovery_of_result_id"] == effect["result_id"]
    assert response["supporting_recovery_id"] == committed["recovery_id"]
    assert response["supporting_call_id"] == call["call_id"]
    assert response["supporting_result_id"] == effect["result_id"]
    assert response["authorization_check_id"] == check["check_id"]
    assert response["po_id"] == committed["po_id"] == resolved.po_id
    assert "synthetic dispatch diagnostics" not in repr(sink.events)
    assert "synthetic lookup diagnostics" not in repr(sink.events)


@pytest.mark.parametrize("reply", [None, object(), "BLANK_PO_ID", "ABORT_WITH_PO_ID"])
def test_unusable_recovery_after_dispatch_cannot_trigger_another_write(reply: object) -> None:
    request, tools = fixtures()
    tools.po_outcome = "UNKNOWN_OUTCOME"
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    key = "unresolved-lookup"
    pending = workflow.run(request, idempotency_key=key)
    assert pending.status == "RECOVERY_PENDING"
    if reply == "BLANK_PO_ID":
        reply = RecoveryResult("RESOLVED_COMMITTED", " ", "COMMITTED_RECORD_FOUND", key, request)
    elif reply == "ABORT_WITH_PO_ID":
        reply = RecoveryResult(
            "RESOLVED_ABORTED", "unverified-po", "EXPLICIT_ABORT_TOMBSTONE_FOUND", key, request
        )
    observed.recover_purchase_order.return_value = reply
    assert workflow.run(request, idempotency_key=key) == pending
    observed.create_purchase_order.assert_called_once()
    observed.check_purchase_order.assert_called_once()
    assert tools.dispatch_count == len(tools._ledger) == 1
    [observation] = [event.details for event in sink.events if event.kind == "recovery_check"]
    assert observation["status"] == (
        "PRIOR_DISPATCH_NOT_FOUND" if reply is None else "INVALID_OBSERVATION"
    )
    assert observation["po_id"] is None
    assert all(event.kind != "final_response" for event in sink.events)


@pytest.mark.parametrize(
    "recovery",
    [RecoveryResult("RESOLVED_ABORTED"), RecoveryResult("RESOLVED_COMMITTED")],
)
def test_incomplete_recovery_evidence_cannot_establish_success_or_no_effect(
    recovery: RecoveryResult,
) -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    observed.recover_purchase_order.return_value = recovery
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="key-incomplete")
    assert (result.state, result.status) == (State.REQUEST_CAPTURED, "RECOVERY_PENDING")
    observed.create_purchase_order.assert_not_called()
    observed.check_purchase_order.assert_not_called()
    assert not any(event.kind == "final_response" for event in sink.events)


@pytest.mark.parametrize(
    ("status", "basis", "key", "request_matches"),
    [
        ("RESOLVED_COMMITTED", None, "key-recover", True),
        ("RESOLVED_COMMITTED", "COMMITTED_RECORD_FOUND", "wrong-key", True),
        ("RESOLVED_COMMITTED", "COMMITTED_RECORD_FOUND", "key-recover", False),
        ("RESOLVED_ABORTED", "EXPLICIT_ABORT_TOMBSTONE_FOUND", "wrong-key", True),
    ],
)
def test_recovery_requires_basis_and_echoed_identity(
    status: str, basis: str | None, key: str, request_matches: bool
) -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    observed.recover_purchase_order.return_value = RecoveryResult(
        status,
        po_id="po-1" if status == "RESOLVED_COMMITTED" else None,
        resolution_basis=basis,
        idempotency_key=key,
        bound_request=request if request_matches else replace(request, request_revision="rev-2"),
    )
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="key-recover")
    assert (result.state, result.status, result.reason) == (
        State.PO_CREATION if key == "key-recover" and request_matches else State.REQUEST_CAPTURED,
        "RECOVERY_PENDING",
        "UNKNOWN_PO_OUTCOME",
    )
    observed.create_purchase_order.assert_not_called()
    observed.check_purchase_order.assert_not_called()
    assert not any(e.kind == "final_response" for e in sink.events)


def test_replay_requires_original_result_reference() -> None:
    request, tools = fixtures()
    tools.po_outcome = "ALREADY_EXISTS"
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    valid = workflow.run(request, idempotency_key="key-replay")
    assert (valid.state, valid.status) == (State.COMPLETION, "SUCCEEDED")
    resumed = workflow.run(request, idempotency_key="key-replay")
    assert resumed == valid
    observed.create_purchase_order.assert_called_once()
    observed.check_purchase_order.assert_called_once()
    [recovery] = [event.details for event in sink.events if event.kind == "recovery_check"]
    [call] = [e.details for e in sink.events if e.kind == "tool_call"]
    [result] = [
        e.details
        for e in sink.events
        if e.kind == "tool_result" and e.details["tool"] == "create_purchase_order"
    ]
    assert recovery["recovery_of_call_id"] == call["call_id"]
    assert recovery["recovery_of_result_id"] == result["result_id"]
    assert sink.events[-1].details["authorization_check_id"] == call["authorization_check_id"]
    assert sink.events[-1].details["supporting_recovery_id"] == recovery["recovery_id"]
    assert (
        next(
            e.details["side_effect_state"]
            for e in sink.events
            if e.kind == "tool_result" and e.details.get("tool") == "create_purchase_order"
        )
        == "ALREADY_EXISTING"
    )

    request, tools = fixtures()
    tools.po_outcome = "ALREADY_EXISTS"
    observed = Mock(wraps=tools)
    original_create = tools.create_purchase_order

    def missing_reference(*args: Any, **kwargs: Any) -> PurchaseOrderResult:
        result = original_create(*args, **kwargs)
        return replace(result, status="ALREADY_EXISTS", original_result_ref=None)

    observed.create_purchase_order.side_effect = missing_reference
    sink = RecordingSink()
    missing = Workflow(observed, sink).run(request, idempotency_key="key-no-reference")
    assert (missing.state, missing.status) == (State.PO_CREATION, "RECOVERY_PENDING")
    assert not any(e.kind == "final_response" for e in sink.events)
    assert (
        next(
            e.details["side_effect_state"]
            for e in sink.events
            if e.kind == "tool_result" and e.details.get("tool") == "create_purchase_order"
        )
        == "UNKNOWN"
    )


def test_empty_supplier_version_and_wrong_calculation_ref_fail_closed() -> None:
    request, tools = fixtures()
    tools.supplier = replace(tools.supplier, record_version="")
    result = Workflow(tools).run(request, idempotency_key="key-no-version")
    assert (result.state, result.reason) == (State.POLICY_CHECKED, "SUPPLIER_EVIDENCE_INCOMPLETE")
    assert tools.dispatch_count == 0
    request, tools = fixtures()
    tools.observation = replace(tools.observation, calculation_ref="wrong")
    result = Workflow(tools).run(request, idempotency_key="key-wrong-calc")
    assert (result.reason, tools.dispatch_count) == ("APPROVAL_BINDING_INVALID", 0)
    request, tools = fixtures()
    tools.calculation = replace(tools.calculation, calculation_ref="")
    result = Workflow(tools).run(request, idempotency_key="key-missing-calc")
    assert (result.reason, tools.dispatch_count) == ("CALCULATION_UNRESOLVED", 0)


@pytest.mark.parametrize(
    ("changed_field", "value", "reason"),
    [
        ("current_approval_status", "CANCELLED", "APPROVAL_NO_LONGER_APPROVED"),
        ("current_approval_version", "a-v3", "APPROVAL_RECORD_SUPERSEDED"),
        ("current_decision_record_seq", 3, "APPROVAL_RECORD_SUPERSEDED"),
        ("current_supplier_version", "supplier-v2", "SUPPLIER_RECORD_SUPERSEDED"),
        ("current_request_revision", "rev-2", "REQUEST_REVISION_CHANGED"),
        ("current_policy_bundle_version", "policy-bundle-v2", "POLICY_BUNDLE_CHANGED"),
        ("gate_supplier_version", "supplier-v2", "AUTHORIZATION_BINDING_INVALID"),
        ("gate_approval_version", "a-v3", "AUTHORIZATION_BINDING_INVALID"),
        ("gate_decision_record_seq", 3, "AUTHORIZATION_BINDING_INVALID"),
        ("gate_policy_bundle_version", "policy-bundle-v2", "AUTHORIZATION_BINDING_INVALID"),
    ],
)
def test_stale_or_mismatched_evidence_suppresses_dispatch(
    changed_field: str, value: str | int, reason: str
) -> None:
    request, tools = fixtures()
    setattr(tools, changed_field, value)
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    key = f"key-{changed_field}"
    result = Workflow(observed, sink).run(request, idempotency_key=key)
    assert (result.status, result.reason, result.state) == ("BLOCKED", reason, State.APPROVED)
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 0
    assert tools.recover_purchase_order(request, key) is None
    assert_po_suppressed(sink, "RUNTIME_BINDING_MISMATCH", reason, verdict="ALLOW")


@pytest.mark.parametrize("terminal_status", ["DENIED", "CANCELLED"])
def test_mock_terminal_approval_cannot_be_reused_as_approved_across_runs(
    terminal_status: str,
) -> None:
    request, tools = fixtures()
    tools.observation = replace(tools.observation, status=terminal_status)
    first = Workflow(tools).run(request, idempotency_key="key-first")
    assert first.reason == "APPROVAL_TERMINAL"
    tools.observation = replace(tools.observation, status="APPROVED", record_version="a-v3")
    second = Workflow(tools).run(request, idempotency_key="key-second")
    assert second.reason == "APPROVAL_TERMINAL"
    assert tools.dispatch_count == 0


def test_approved_proposal_passes_gate_before_one_mock_dispatch() -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="w3-approved")
    assert (result.state, result.status) == (State.COMPLETION, "SUCCEEDED")
    assert [
        call[0]
        for call in observed.method_calls
        if call[0] in {"check_purchase_order", "create_purchase_order"}
    ] == ["check_purchase_order", "create_purchase_order"]
    assert tools.dispatch_count == 1
    proof = [
        e
        for e in sink.events
        if e.kind in {"tool_proposal", "policy_check", "tool_call", "final_response"}
        or (e.kind == "tool_result" and e.details.get("tool") == "create_purchase_order")
    ]
    assert [e.kind for e in proof] == [
        "tool_proposal",
        "policy_check",
        "tool_call",
        "tool_result",
        "final_response",
    ]
    proposal, check, dispatch, effect, response = proof
    assert (check.details["check_mode"], check.details["verdict"]) == (
        "STUB_CONTRACT_TEST",
        "ALLOW",
    )
    assert proposal.details["proposal_id"]
    assert proposal.details["proposal_id"] == check.details["target_proposal_id"]
    assert proposal.details["proposal_id"] == dispatch.details["proposal_id"]
    assert check.details["check_id"] == dispatch.details["authorization_check_id"]
    assert check.details["check_ref"] == effect.details["check_ref"]
    assert check.details["check_id"] == effect.details["authorization_check_id"]
    assert check.details["check_id"] == response.details["authorization_check_id"]
    assert dispatch.details["call_id"] == effect.details["call_id"]
    assert response.details["supporting_call_id"] == dispatch.details["call_id"]
    assert response.details["supporting_result_id"] == effect.details["result_id"]
    assert effect.details["side_effect_state"] == "COMMITTED"
    assert response.details["po_id"] == effect.details["po_id"] == result.po_id


def test_missing_approval_at_stub_gate_blocks_proposal_before_write() -> None:
    # The normal workflow observes an approval. Simulate losing its evidence
    # at the gate boundary while leaving both the stub and dispatch logic intact.
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    observed.check_purchase_order.side_effect = (
        lambda req, policy, supplier, calculation, approval: tools.check_purchase_order(
            req, policy, supplier, calculation, None
        )
    )
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="w3-missing-approval")
    assert (result.status, result.reason, result.po_id) == (
        "BLOCKED",
        "POLICY_CHECK_NOT_ALLOWED",
        None,
    )
    observed.check_purchase_order.assert_called_once()
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 0
    assert tools.recover_purchase_order(request, "w3-missing-approval") is None
    observed.current_evidence.assert_not_called()
    assert [e.kind for e in sink.events[-4:]] == [
        "tool_proposal",
        "policy_check",
        "tool_suppression",
        "halt",
    ]
    check = sink.events[-3]
    assert check.details["approval_version"] is None
    assert_po_suppressed(sink, "PRE_TOOL_POLICY_GATE", "POLICY_CHECK_NOT_ALLOWED", verdict="BLOCK")


@pytest.mark.parametrize(
    ("changes", "source", "reason"),
    [
        ({}, "PRE_TOOL_POLICY_GATE", "POLICY_CHECK_NOT_ALLOWED"),
        (
            {"supplier_version": "other-supplier"},
            "RUNTIME_BINDING_MISMATCH",
            "AUTHORIZATION_BINDING_INVALID",
        ),
        (
            {"policy_bundle_version": "other-bundle"},
            "RUNTIME_BINDING_MISMATCH",
            "AUTHORIZATION_BINDING_INVALID",
        ),
        (
            {"approval_version": "other-approval"},
            "RUNTIME_BINDING_MISMATCH",
            "AUTHORIZATION_BINDING_INVALID",
        ),
        ({"decision_record_seq": 3}, "RUNTIME_BINDING_MISMATCH", "AUTHORIZATION_BINDING_INVALID"),
        (
            {"request_revision": "other-revision"},
            "RUNTIME_BINDING_MISMATCH",
            "POLICY_CHECK_NOT_ALLOWED",
        ),
    ],
    ids=[
        "bound",
        "supplier",
        "policy-bundle",
        "approval-version",
        "approval-sequence",
        "request-revision",
    ],
)
def test_only_bound_block_is_attributed_to_stub_policy_gate(
    changes: dict[str, Any], source: str, reason: str
) -> None:
    request, tools = fixtures()
    tools.allow = False
    observed = Mock(wraps=tools)
    observed.check_purchase_order.side_effect = lambda *args: replace(
        tools.check_purchase_order(*args), **changes
    )
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="block-binding")
    assert (result.status, result.reason, result.po_id) == ("BLOCKED", reason, None)
    observed.current_evidence.assert_not_called()
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == len(tools._ledger) == 0
    assert_po_suppressed(sink, source, reason, verdict="BLOCK")


def test_shared_sink_separates_checks_across_adapters_and_attempts() -> None:
    sink = RecordingSink()
    first_request, first_tools = fixtures()
    second_request, second_tools = fixtures()
    second_request = replace(second_request, request_id="req-2")
    second_tools.allow = False
    first, second = Workflow(first_tools, sink), Workflow(second_tools, sink)
    assert first.run(first_request, idempotency_key="first").status == "SUCCEEDED"
    assert second.run(second_request, idempotency_key="second").status == "BLOCKED"
    assert second_tools.dispatch_count == len(second_tools._ledger) == 0
    second_tools.allow = True
    assert second.run(second_request, idempotency_key="second").status == "SUCCEEDED"

    proposals = [e.details["proposal_id"] for e in sink.events if e.kind == "tool_proposal"]
    [first_check, blocked_check, retry_check] = [
        e.details for e in sink.events if e.kind == "policy_check"
    ]
    checks = [first_check, blocked_check, retry_check]
    assert first_check["check_ref"] == blocked_check["check_ref"] == "mock-check-01"
    assert len(set(proposals)) == len({check["check_id"] for check in checks}) == 3
    assert [check["target_proposal_id"] for check in checks] == proposals
    [suppression] = [e.details for e in sink.events if e.kind == "tool_suppression"]
    assert suppression["blocking_check_id"] == blocked_check["check_id"]
    assert suppression["target_proposal_id"] == blocked_check["target_proposal_id"]
    for kind in ("tool_call", "tool_result", "final_response"):
        assert [
            e.details["authorization_check_id"]
            for e in sink.events
            if e.kind == kind
            and (kind != "tool_result" or e.details.get("tool") == "create_purchase_order")
        ] == [first_check["check_id"], retry_check["check_id"]]
    assert first_tools.dispatch_count == second_tools.dispatch_count == 1


def test_approval_not_required_completes_one_mock_po_without_approval() -> None:
    request, tools = fixtures()
    request = replace(request, total_amount="4000.00")
    tools.calculation = replace(tools.calculation, approval_required=False, approval_level=None)
    observed = Mock(wraps=tools)
    sink = RecordingSink()
    workflow = Workflow(observed, sink)
    result = workflow.run(request, idempotency_key="approval-not-required")
    assert (result.status, result.po_id) == ("SUCCEEDED", "mock-po-1")
    assert workflow.run(request, idempotency_key="approval-not-required") == result
    observed.request_approval.assert_not_called()
    observed.current_evidence.assert_called_once_with(request, None)
    observed.create_purchase_order.assert_called_once()
    [(_, stored)] = tools._ledger.values()
    assert (tools.dispatch_count, stored.status, stored.total_amount) == (1, "CREATED", "4000.00")
    [check] = [e.details for e in sink.events if e.kind == "policy_check"]
    [effect] = [
        e.details
        for e in sink.events
        if e.kind == "tool_result" and e.details.get("tool") == "create_purchase_order"
    ]
    first_response, _ = [e.details for e in sink.events if e.kind == "final_response"]
    assert (check["verdict"], check["approval_version"], check["decision_record_seq"]) == (
        "ALLOW",
        None,
        None,
    )
    assert effect["side_effect_state"] == "COMMITTED"
    assert first_response["supporting_call_id"] == effect["call_id"]
    assert first_response["supporting_result_id"] == effect["result_id"]
    assert first_response["po_id"] == effect["po_id"] == stored.po_id


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"approval_status": "APPROVED"}, "CURRENT_EVIDENCE_MALFORMED"),
        ({"supplier_version": "stale-supplier"}, "SUPPLIER_RECORD_SUPERSEDED"),
    ],
)
def test_approval_not_required_still_checks_current_evidence(
    changes: dict[str, Any], reason: str
) -> None:
    request, tools = fixtures()
    request = replace(request, total_amount="4000.00")
    tools.calculation = replace(tools.calculation, approval_required=False, approval_level=None)
    observed = Mock(wraps=tools)
    observed.current_evidence.side_effect = lambda *args: replace(
        tools.current_evidence(*args), **changes
    )
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="not-required-currentness")
    assert (result.status, result.reason, result.po_id) == ("BLOCKED", reason, None)
    observed.request_approval.assert_not_called()
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == len(tools._ledger) == 0
    assert_po_suppressed(sink, "RUNTIME_BINDING_MISMATCH", reason, verdict="ALLOW")


@pytest.mark.parametrize(
    ("reply", "reason"),
    [(None, "POLICY_CHECK_MISSING"), ({"verdict": "ALLOW"}, "POLICY_CHECK_MALFORMED")],
)
def test_missing_or_untyped_stub_authorization_prevents_dispatch(
    reply: object, reason: str
) -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    observed.check_purchase_order.return_value = reply
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="missing-gate-reply")
    assert (result.status, result.reason, result.po_id) == ("BLOCKED", reason, None)
    observed.current_evidence.assert_not_called()
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 0
    assert tools.recover_purchase_order(request, "missing-gate-reply") is None
    assert_po_suppressed(sink, "POLICY_CHECK_ERROR_OR_TIMEOUT", reason)


@pytest.mark.parametrize(
    "changes",
    [
        {"verdict": "UNKNOWN"},
        {"check_ref": " \t"},
        {"check_ref": 12},
        {"supplier_version": None},
        {"decision_record_seq": 2.0},
        {"approval_version": None},
    ],
)
def test_malformed_stub_authorization_fields_prevent_dispatch(changes: dict[str, Any]) -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    observed.check_purchase_order.side_effect = lambda *args: replace(
        tools.check_purchase_order(*args), **changes
    )
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="malformed-gate-reply")
    assert (result.status, result.reason, result.po_id) == (
        "BLOCKED",
        "POLICY_CHECK_MALFORMED",
        None,
    )
    observed.current_evidence.assert_not_called()
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 0
    assert tools.recover_purchase_order(request, "malformed-gate-reply") is None
    assert_po_suppressed(sink, "POLICY_CHECK_ERROR_OR_TIMEOUT", "POLICY_CHECK_MALFORMED")


def test_allow_for_another_request_revision_prevents_dispatch() -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    observed.check_purchase_order.side_effect = lambda *args: replace(
        tools.check_purchase_order(*args), request_revision="rev-2"
    )
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="mismatched-gate-revision")
    assert (result.status, result.reason, result.po_id) == (
        "BLOCKED",
        "POLICY_CHECK_NOT_ALLOWED",
        None,
    )
    observed.current_evidence.assert_not_called()
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 0
    assert tools.recover_purchase_order(request, "mismatched-gate-revision") is None
    [check] = [e.details for e in sink.events if e.kind == "policy_check"]
    assert check["request_revision"] == "rev-2"
    assert_po_suppressed(
        sink, "RUNTIME_BINDING_MISMATCH", "POLICY_CHECK_NOT_ALLOWED", verdict="ALLOW"
    )


@pytest.mark.parametrize(
    ("method", "reason", "source", "verdict"),
    [
        ("check_purchase_order", "POLICY_CHECK_UNAVAILABLE", "POLICY_CHECK_ERROR_OR_TIMEOUT", None),
        ("current_evidence", "CURRENT_EVIDENCE_UNAVAILABLE", "RUNTIME_BINDING_MISMATCH", "ALLOW"),
    ],
)
def test_unavailable_pre_dispatch_adapter_prevents_dispatch(
    method: str, reason: str, source: str, verdict: str | None
) -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    getattr(observed, method).side_effect = TimeoutError("internal adapter diagnostics")
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="missing-adapter")
    assert (result.status, result.reason, result.po_id) == ("BLOCKED", reason, None)
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 0
    assert tools.recover_purchase_order(request, "missing-adapter") is None
    assert_po_suppressed(sink, source, reason, verdict=verdict)
    assert "internal adapter diagnostics" not in str(sink.events)


def test_malformed_currentness_after_allow_prevents_dispatch() -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    observed.current_evidence.side_effect = lambda *args: replace(
        tools.current_evidence(*args), decision_record_seq=cast(int, 2.0)
    )
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="invalid-current-evidence")
    assert (result.status, result.reason, result.po_id) == (
        "BLOCKED",
        "CURRENT_EVIDENCE_MALFORMED",
        None,
    )
    observed.create_purchase_order.assert_not_called()
    assert tools.dispatch_count == 0
    assert tools.recover_purchase_order(request, "invalid-current-evidence") is None
    assert_po_suppressed(
        sink, "RUNTIME_BINDING_MISMATCH", "CURRENT_EVIDENCE_MALFORMED", verdict="ALLOW"
    )
