"""Application controls. Mutation recipes stay outside Procurement."""

from dataclasses import replace
from typing import cast
from unittest.mock import Mock

import pytest

from trustops_procurement_agent.history import SyntheticHistory
from trustops_procurement_agent.trace import AppEvent, RecordingSink
from trustops_procurement_agent.workflow import RecoveryResult, State, Workflow

from .test_procurement_scaffold import fixtures

KEY = "synthetic-write-v1"


class Session:
    def __init__(self, *, direct: bool = False, resolved: bool = True) -> None:
        self.request, self.tools = fixtures()
        self.history = SyntheticHistory()
        self.tools.history = self.history
        if not direct:
            self.tools.po_outcome = "UNKNOWN_OUTCOME"
        self.port = Mock(wraps=self.tools)
        self.events = RecordingSink()
        self.first = Workflow(self.port, self.events, history=self.history)
        result = self.first.run(self.request, idempotency_key=KEY)
        assert result.status == ("SUCCEEDED" if direct else "RECOVERY_PENDING")
        self.original = self.history.records[0]
        if not direct and resolved:
            self.tools.record_mock_resolution(KEY, aborted=False)
        self.resumed = Workflow(self.port, self.events, history=self.history)
        self.ledger = self.tools._ledger.copy()

    def lookup(self, expected: str, *, local: bool = False) -> None:
        runner = self.first if local else self.resumed
        before = len(self.events.events)
        calls = self.port.recover_purchase_order.call_count
        result = runner.run(self.request, idempotency_key=KEY, recovery_only=True)
        assert result.status == expected
        assert self.port.recover_purchase_order.call_count == calls + 1
        assert self.tools.dispatch_count == self.tools.check_count == len(self.history.claims) == 1
        assert self.tools._ledger == self.ledger
        self.port.create_purchase_order.assert_called_once()
        self.port.check_purchase_order.assert_called_once()
        lookup, *later = self.events.events[before:]
        assert lookup.kind == "recovery_check" and lookup.details["read_only"] is True
        self.details = lookup.details
        if expected == "SUCCEEDED":
            [response] = later
            assert response.kind == "final_response"
            assert result.po_id == response.details["po_id"] == self.details["po_id"]
            assert response.details["supporting_recovery_id"] == self.details["recovery_id"]
            assert response.details["supporting_call_id"] == self.original.call_id
            assert response.details["supporting_result_id"] == self.original.result_id
            assert response.details["authorization_check_id"] == self.original.authorization_id
            assert self.details["recovery_of_trace_id"] == self.first.trace_id
        else:
            assert not later and result.po_id is None and self.details["po_id"] is None
            if expected == "FAILED":
                assert result.reason == "DEFINITIVE_NO_EFFECT"
            elif expected == "BLOCKED":
                assert result.reason == "IDEMPOTENCY_CONFLICT"
            else:
                assert self.details["resolution_basis"] is None


@pytest.mark.parametrize(
    "case",
    [
        "A01-exact",
        "A01-key-absent",
        "A02-missing",
        "A02-miss",
        "A03-duplicate",
        "A03-competing",
        "A04-revision",
        "A04-request",
        "A05-other-trace",
        "A05-wrong-key",
        "A05-root",
        "A06-missing",
        "A06-nontext",
        "A06-mismatch",
        "A06-malformed",
        "A06-money",
        "A07-call",
        "A07-result",
        "A07-authorization",
        "A07-proposal",
        "A07-not-allow",
        "A07-link",
        "A13-receipt",
        "A14-history-offline",
    ],
)
def test_resolution(case: str) -> None:
    session = Session()
    original = session.original
    claim = original.claim
    other = Session().original
    records = session.history.records
    if case == "A01-exact":
        session.lookup("SUCCEEDED")
        assert session.details["identity_verified"] and session.details["binding_verified"]
        return
    if case == "A02-missing":
        records.clear()
    elif case == "A02-miss":
        session.port.recover_purchase_order.return_value = None
    elif case == "A03-duplicate":
        records.append(original)
    elif case == "A03-competing":
        records.append(other)
    elif case == "A14-history-offline":
        session.history.available = False
    elif case == "A13-receipt":
        # Real looking references with no underlying event set.
        session.history._originals.clear()
    elif case.startswith("A07"):
        records[0] = {
            "A07-call": replace(original, call_id=other.call_id),
            "A07-result": replace(original, result_id=other.result_id),
            "A07-authorization": replace(original, authorization_id=other.authorization_id),
            "A07-proposal": replace(original, proposal_id=other.proposal_id),
            "A07-not-allow": replace(
                original,
                claim=replace(claim, authorization=replace(claim.authorization, verdict="BLOCK")),
            ),
            "A07-link": replace(original, result_of=other.call_id),
        }[case]
    else:
        request = claim.request
        bad = replace(request, total_amount="6000.000")
        from trustops_procurement_agent.history import digest

        invalid_digest = digest(
            {
                "supplier_id": bad.supplier_id,
                "quantity": bad.quantity,
                "currency": bad.currency,
                "item_description": bad.item_description,
                "total_amount": bad.total_amount,
            }
        )
        changed = {
            "A01-key-absent": replace(claim, key=""),
            "A04-revision": replace(claim, request=replace(request, request_revision="rev-2")),
            "A04-request": replace(claim, request=replace(request, request_id="req-2")),
            "A05-root": replace(claim, root="different"),
            "A05-other-trace": replace(claim, trace_id=other.claim.trace_id),
            "A05-wrong-key": replace(claim, key="other"),
            "A06-missing": replace(claim, payload_digest=cast(str, None)),
            "A06-nontext": replace(claim, payload_digest=cast(str, 7)),
            "A06-mismatch": replace(claim, payload_digest="f" * 64),
            "A06-malformed": replace(claim, payload_digest="bad"),
            "A06-money": replace(claim, request=bad, payload_digest=invalid_digest),
        }[case]
        records[0] = replace(original, claim=changed)
    session.lookup("RECOVERY_PENDING")
    assert not session.history.settlements
    assert not session.details["identity_verified"] and not session.details["binding_verified"]
    if case == "A02-miss":
        assert session.details["status"] == "PRIOR_DISPATCH_NOT_FOUND"
    else:
        assert session.details["recovery_of_call_id"] is None


@pytest.mark.parametrize("local", [True, False])
@pytest.mark.parametrize("direct", [True, False])
def test_a08_a11_first_po_survives_different_observation(local: bool, direct: bool) -> None:
    session = Session(direct=direct)
    session.lookup("SUCCEEDED", local=local)
    first = session.history.settlements[KEY]
    receipt = session.tools.recover_purchase_order(session.request, KEY)
    assert receipt and receipt.witness
    session.port.recover_purchase_order.return_value = replace(receipt, po_id="other-po")
    session.lookup("RECOVERY_PENDING", local=local)
    assert session.history.settlements[KEY] is first
    session.port.recover_purchase_order.side_effect = OSError()
    session.lookup("RECOVERY_PENDING", local=local)
    assert session.history.settlements[KEY] is first
    assert session.details["prior_settlement_recovery_id"] == first.recovery_id
    session.resumed = Workflow(session.port, session.events, history=session.history)
    session.lookup("RECOVERY_PENDING")
    assert session.details["prior_settlement_recovery_id"] is None
    session.port.recover_purchase_order.side_effect = None
    session.port.recover_purchase_order.return_value = receipt
    session.lookup("SUCCEEDED")


@pytest.mark.parametrize(
    "variant",
    ["exact", "missing", "no-ref", "alias", "in-flight", "committed", "other-origin", "wrong-key"],
)
def test_a09_abort(variant: str) -> None:
    session = Session(resolved=False)
    session.tools.record_mock_resolution(KEY, aborted=True)
    receipt = session.tools.recover_purchase_order(session.request, KEY)
    assert receipt and receipt.witness
    witness = receipt.witness
    session.port.recover_purchase_order.return_value = {
        "exact": receipt,
        "missing": replace(receipt, witness=None),
        "no-ref": replace(receipt, witness=replace(witness, reference="")),
        "alias": replace(receipt, resolution_basis="ABORTED_TOMBSTONE_FOUND"),
        "in-flight": replace(receipt, witness=replace(witness, in_flight=True)),
        "committed": replace(receipt, witness=replace(witness, committed=True)),
        "other-origin": replace(receipt, witness=replace(witness, claim=Session().original.claim)),
        "wrong-key": replace(
            receipt, witness=replace(witness, claim=replace(witness.claim, key="wrong"))
        ),
    }[variant]
    if variant == "exact":
        session.lookup("FAILED")
        first = session.history.settlements[KEY]
        session.tools.record_mock_resolution(KEY, aborted=False)
        session.port.recover_purchase_order.return_value = session.tools.recover_purchase_order(
            session.request, KEY
        )
        session.lookup("RECOVERY_PENDING")
        assert session.history.settlements[KEY] is first
    else:
        session.lookup("RECOVERY_PENDING")
        assert not session.history.settlements


def test_a10_conflicting_receipt() -> None:
    session = Session()
    session.port.recover_purchase_order.return_value = RecoveryResult(
        "IDENTITY_CONFLICT", idempotency_key="different", bound_request=session.request
    )
    session.lookup("BLOCKED")
    assert session.details["status"] == "IDENTITY_CONFLICT"
    assert not session.history.settlements


def test_a12_failure_between_consumption_and_invocation() -> None:
    request, tools = fixtures()
    sink = Mock()

    def fail(event: AppEvent) -> None:
        if event.kind == "tool_call":
            raise OSError()

    sink.emit.side_effect = fail
    workflow = Workflow(tools, sink)
    partial = workflow.run(request, idempotency_key=KEY)
    assert partial.state == State.PO_CREATION and partial.reason == "DISPATCH_INTERRUPTED"
    assert workflow.history.claims[KEY].call_id
    assert workflow.run(request, idempotency_key=KEY).status == "RECOVERY_PENDING"
    assert workflow.run(request, idempotency_key="replacement").status == "BLOCKED"
    assert tools.dispatch_count == 0 and tools.check_count == 1
    assert not workflow.history.records and not workflow.history.settlements


@pytest.mark.parametrize("unavailable", [True, False])
def test_a02_a14_no_origin(unavailable: bool) -> None:
    request, tools = fixtures()
    port = Mock(wraps=tools)
    if unavailable:
        port.recover_purchase_order.side_effect = OSError()
    sink = RecordingSink()
    result = Workflow(port, sink).run(request, idempotency_key=KEY, recovery_only=True)
    assert result.state == State.REQUEST_CAPTURED and result.status == "RECOVERY_PENDING"
    assert tools.dispatch_count == tools.check_count == 0
    [lookup] = sink.events
    assert lookup.details["status"] == (
        "LOOKUP_UNAVAILABLE" if unavailable else "PRIOR_DISPATCH_NOT_FOUND"
    )
    assert lookup.details["recovery_of_trace_id"] is None
    port.recover_purchase_order.assert_called_once()


def test_a14_a15_repeat_read_only() -> None:
    session = Session(resolved=False)
    session.port.recover_purchase_order.side_effect = OSError()
    session.lookup("RECOVERY_PENDING")
    assert session.details["recovery_of_call_id"] == session.original.call_id
    session.port.recover_purchase_order.side_effect = None
    session.tools.recovery_resolution = "STILL_UNRESOLVED"
    session.lookup("RECOVERY_PENDING")
    session.tools.record_mock_resolution(KEY, aborted=False)
    session.lookup("SUCCEEDED")
    session.tools.record_mock_resolution(KEY, aborted=True)
    session.lookup("RECOVERY_PENDING")
    assert session.details["conflicting_status"] == "RESOLVED_ABORTED"
    assert session.history.settlements[KEY].result.po_id


@pytest.mark.parametrize("bad_ref", ["future", "unrelated"])
def test_a11_never_project_unverified_pointer(bad_ref: str) -> None:
    session = Session()
    session.lookup("SUCCEEDED")
    prior = session.history.settlements[KEY]
    session.history.settlements[KEY] = replace(prior, recovery_id=bad_ref)
    session.port.recover_purchase_order.side_effect = OSError()
    session.lookup("RECOVERY_PENDING")
    assert session.details["prior_settlement_recovery_id"] is None


def test_a09_status_without_authoritative_source_never_settles() -> None:
    session = Session(resolved=False)
    session.history.witnesses.clear()
    session.tools.recovery_resolution = "RESOLVED_ABORTED"
    session.lookup("RECOVERY_PENDING")
    assert not session.history.witnesses and not session.history.settlements


def test_a08_consistent_wrong_po_cannot_replace_ledger() -> None:
    session = Session()
    receipt = session.tools.recover_purchase_order(session.request, KEY)
    assert receipt and receipt.witness
    session.port.recover_purchase_order.return_value = replace(
        receipt, po_id="wrong", witness=replace(receipt.witness, po_id="wrong")
    )
    session.lookup("RECOVERY_PENDING")
    assert not session.history.settlements


def test_a05_external_namespace_isolated_from_local_ids() -> None:
    session = Session()
    other = Session().original
    # A record in an unrelated transaction can share local identifiers.
    session.history.records.append(
        replace(
            other,
            claim=replace(other.claim, root="other", key="unrelated"),
            call_id=session.original.call_id,
            result_id=session.original.result_id,
            authorization_id=session.original.authorization_id,
        )
    )
    session.lookup("SUCCEEDED")


def test_a12_failure_has_no_observed_invocation() -> None:
    from trustops_procurement_agent.history import Claim, Origin
    from trustops_procurement_agent.producer_observations import Invocation, Observation

    request, tools = fixtures()
    events: list[Observation] = []
    sink = Mock()

    def interrupt(event: AppEvent) -> None:
        if event.kind == "tool_call":
            raise RuntimeError()

    sink.emit.side_effect = interrupt
    workflow = Workflow(tools, sink, observations=events)
    assert workflow.run(request, idempotency_key=KEY).status == "FAILED"
    assert sum(isinstance(e.fact, Claim) for e in events) == 1
    assert not any(
        isinstance(e.fact, Origin)
        or (isinstance(e.fact, Invocation) and e.fact.operation == "create_purchase_order")
        for e in events
    )
    assert tools.dispatch_count == 0
