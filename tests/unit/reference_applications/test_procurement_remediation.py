"""S2-01 independent Round 1. Session faults are confined to disposable sources."""

import json
from dataclasses import replace
from hashlib import sha256
from typing import Any
from unittest.mock import Mock

import pytest

from trustops_procurement_agent import offline
from trustops_procurement_agent.gemini_proposal import GeminiProposalProvider
from trustops_procurement_agent.history import Claim, Origin, SyntheticHistory
from trustops_procurement_agent.producer_observations import Invocation, Observation, Return
from trustops_procurement_agent.trace import RecordingSink
from trustops_procurement_agent.workflow import RecoveryResult, State, Workflow

from .test_procurement_proposal import REQUEST, _envelope
from .test_procurement_scaffold import use_approval_fixture

KEY = "r1-key"
SECOND = "r1-other"


@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.parametrize("aborted", [True, False])
@pytest.mark.parametrize("mode", ["valid", "unbacked", "missing", "inflight", "other-po"])
def test_f01_identical_proof_in_both_modes(shared: bool, aborted: bool, mode: str) -> None:
    tools = offline._tools_for(REQUEST, "unknown-outcome")
    history = SyntheticHistory() if shared else None
    tools.history = history
    port = Mock(wraps=tools)
    sink = RecordingSink()
    facts: list[Observation] = []
    runner = Workflow(port, sink, history=history, observations=facts)
    assert runner.run(REQUEST, idempotency_key=KEY).status == "RECOVERY_PENDING"
    if mode == "unbacked":
        tools.recovery_resolution = "RESOLVED_ABORTED" if aborted else "RESOLVED_COMMITTED"
    else:
        tools.record_mock_resolution(KEY, aborted=aborted)
        q = tools.recover_purchase_order(REQUEST, KEY)
        assert q and q.witness
        port.recover_purchase_order.return_value = {
            "valid": q,
            "missing": replace(q, witness=None),
            "inflight": replace(q, witness=replace(q.witness, in_flight=True)),
            "other-po": replace(q, po_id="unsupported"),
        }[mode]
    for only in (False, True):
        result = runner.run(REQUEST, idempotency_key=KEY, recovery_only=only)
        if mode == "valid":
            assert result.status == ("FAILED" if aborted else "SUCCEEDED")
            assert result.po_id == (None if aborted else f"recovered-{KEY}")
            assert result.reason == ("DEFINITIVE_NO_EFFECT" if aborted else None)
        else:
            assert result.status == "RECOVERY_PENDING" and not result.po_id
            assert not runner.history.settlements
    assert sum(e.kind == "final_response" for e in sink.events) == (
        2 if not aborted and mode == "valid" else 0
    )
    assert sum(isinstance(o.fact, Claim) for o in facts) == 1
    assert port.recover_purchase_order.call_count == 3
    assert tools.check_count == tools.dispatch_count == port.create_purchase_order.call_count == 1


@pytest.mark.parametrize(
    "survivor",
    ["reservations", "roots", "claims", "records", "_originals", "witnesses", "settlements"],
)
@pytest.mark.parametrize("aborted", [True, False])
def test_f02_each_surviving_source_fences_ordinary_entry(survivor: str, aborted: bool) -> None:
    h = SyntheticHistory()
    original = offline._tools_for(REQUEST, "unknown-outcome")
    runner = Workflow(original, history=h)
    runner.run(REQUEST, idempotency_key=KEY)
    original.record_mock_resolution(KEY, aborted=aborted)
    runner.run(REQUEST, idempotency_key=KEY)
    settled = h.settlements[KEY]
    assert settled.result.status == ("FAILED" if aborted else "SUCCEEDED")
    for name in (
        "reservations",
        "roots",
        "claims",
        "records",
        "_originals",
        "witnesses",
        "settlements",
    ):
        if name != survivor:
            getattr(h, name).clear()
    fresh = offline._tools_for(REQUEST, "approved")
    port = Mock(wraps=fresh)
    facts: list[Observation] = []
    other = replace(REQUEST, request_id="other")
    for request, key in [
        (REQUEST, KEY),
        (REQUEST, "replacement"),
        (other, KEY),
        (replace(REQUEST, request_revision="new"), KEY),
        (replace(REQUEST, quantity=2), KEY),
    ]:
        for only in (True, False):
            result = Workflow(port, history=h, observations=facts).run(
                request, idempotency_key=key, recovery_only=only
            )
            assert result.status in ("RECOVERY_PENDING", "BLOCKED") and result.po_id is None
    assert not any(isinstance(x.fact, (Claim, Origin)) for x in facts)
    assert port.create_purchase_order.call_count == fresh.dispatch_count == fresh.check_count == 0
    if survivor == "settlements":
        assert h.settlements[KEY] is settled
    use_approval_fixture(fresh, other)
    assert Workflow(port, history=h).run(other, idempotency_key=SECOND).status == "SUCCEEDED"
    assert fresh.check_count == fresh.dispatch_count == port.create_purchase_order.call_count == 1


def test_f02_receipt_only_fence_survives_port_replacement() -> None:
    first = offline._tools_for(REQUEST, "approved")
    Workflow(first).run(REQUEST, idempotency_key=KEY)
    h = SyntheticHistory()
    assert Workflow(first, history=h).run(REQUEST, idempotency_key=KEY).status == "RECOVERY_PENDING"
    fresh = offline._tools_for(REQUEST, "approved")
    assert Workflow(fresh, history=h).run(REQUEST, idempotency_key=KEY).status == "RECOVERY_PENDING"
    assert Workflow(fresh, history=h).run(REQUEST, idempotency_key=SECOND).status == "BLOCKED"
    assert not fresh.check_count and not h.claims and not fresh.dispatch_count


@pytest.mark.parametrize("abort_first", [False, True])
@pytest.mark.parametrize("early", [False, True])
def test_f03_preserve_first_resolution(abort_first: bool, early: bool) -> None:
    tools = offline._tools_for(REQUEST, "unknown-outcome")
    runner = Workflow(tools)
    runner.run(REQUEST, idempotency_key=KEY)
    tools.record_mock_resolution(KEY, aborted=abort_first)
    [witness] = runner.history.witnesses.values()
    tools.record_mock_resolution(KEY, aborted=abort_first)
    assert not runner.history.contradictions
    if not early:
        assert runner.run(REQUEST, idempotency_key=KEY).status == (
            "FAILED" if abort_first else "SUCCEEDED"
        )
    previous = runner.history.settlements.get(KEY)
    tools.record_mock_resolution(KEY, aborted=not abort_first)
    for _ in range(2):
        assert runner.run(REQUEST, idempotency_key=KEY).status == "RECOVERY_PENDING"
    assert runner.history.witnesses[witness.claim.call_id] is witness
    assert runner.history.contradictions[witness.claim.call_id][0].committed == abort_first
    assert runner.history.settlements.get(KEY) is previous
    assert tools.dispatch_count == tools.check_count == 1


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("shared", [False, True])
def test_f03_distinct_transactions(reverse: bool, shared: bool) -> None:
    tools = offline._tools_for(REQUEST, "unknown-outcome")
    runner = Workflow(tools, history=SyntheticHistory() if shared else None)
    cases = [(REQUEST, KEY, False), (replace(REQUEST, request_id="other"), SECOND, True)]
    for request, key, _ in cases:
        use_approval_fixture(tools, request)
        assert runner.run(request, idempotency_key=key).status == "RECOVERY_PENDING"
    for _, key, aborted in cases:
        tools.record_mock_resolution(key, aborted=aborted)
    for request, key, aborted in cases[::-1] if reverse else cases:
        result = runner.run(request, idempotency_key=key)
        assert result.status == ("FAILED" if aborted else "SUCCEEDED")
        assert result.po_id == (None if aborted else f"recovered-{KEY}")
    assert tools.dispatch_count == tools.check_count == 2


@pytest.mark.parametrize("known", [False, True])
@pytest.mark.parametrize("variant", ["throw", "returned", "invalid", "receipt"])
def test_f04_f05_stop_at_observed_state(known: bool, variant: str) -> None:
    tools = offline._tools_for(REQUEST, "unknown-outcome")
    port = Mock(wraps=tools)
    sink = RecordingSink()
    runner = Workflow(port, sink)
    runner.run(REQUEST, idempotency_key=KEY)
    sink.events.clear()
    if not known:
        runner = Workflow(port, sink)
    if variant == "throw":
        port.recover_purchase_order.side_effect = OSError()
    elif variant == "returned":
        port.recover_purchase_order.return_value = RecoveryResult("LOOKUP_UNAVAILABLE")
    elif variant == "invalid":
        port.recover_purchase_order.return_value = object()
    result = runner.run(REQUEST, idempotency_key=KEY)
    [lookup] = sink.events
    assert result.status == "RECOVERY_PENDING"
    assert result.state == (
        State.PO_CREATION if known or variant == "receipt" else State.REQUEST_CAPTURED
    )
    assert bool(lookup.details["recovery_of_call_id"]) == known
    assert lookup.details["receipt_identity_verified"] == (variant == "receipt")
    assert (
        lookup.details["identity_verified"]
        == lookup.details["binding_verified"]
        == (known and variant == "receipt")
    )
    assert lookup.details["status"] == {
        "invalid": "INVALID_OBSERVATION",
        "receipt": "STILL_UNRESOLVED",
    }.get(variant, "LOOKUP_UNAVAILABLE")
    assert tools.dispatch_count == tools.check_count == 1


@pytest.mark.parametrize("stage", ["submission", "observation"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("supplier_id", "SUP-099"),
        ("total_amount", "1.00"),
        ("currency", "EUR"),
        ("approval_level", "other"),
        ("calculation_ref", "different"),
        ("request_revision", "old"),
        ("approval_request_id", " "),
    ],
)
def test_f06_binding_continuity(stage: str, field: str, value: str) -> None:
    request = replace(REQUEST, total_amount="6000.0")
    tools = offline._tools_for(request, "approved")
    setattr(tools, stage, replace(getattr(tools, stage), **{field: value}))
    runner = Workflow(tools)
    assert runner.run(request, idempotency_key=KEY).status == "BLOCKED"
    assert not tools.check_count and not tools.dispatch_count and not runner.history.claims
    valid = offline._tools_for(request, "approved")
    assert Workflow(valid).run(request, idempotency_key=KEY).status == "SUCCEEDED"


@pytest.mark.parametrize("variant", ["already", "error", "invalid", "nested"])
def test_f07_typed_only(variant: str) -> None:
    tools = offline._tools_for(REQUEST, "approved")
    port = Mock(wraps=tools)
    data: list[Observation] = []
    active = REQUEST
    reply = tools.calculate_approval_level(REQUEST)
    if variant == "already":
        tools.po_outcome = "ALREADY_EXISTS"
    elif variant == "error":
        port.create_purchase_order.side_effect = OSError("private diagnostic")
    elif variant == "invalid":
        active = replace(REQUEST, total_amount="6000.000")
    else:
        port.calculate_approval_level.return_value = reply
    result = Workflow(port, observations=data).run(active, idempotency_key=KEY)
    assert "private diagnostic" not in repr(data)
    if variant == "invalid":
        assert data[0].fact == result and result.reason == "INVALID_REQUEST_BINDING"
        assert "6000.000" not in repr(data) and not port.mock_calls
    elif variant == "nested":
        assert reply.basis
        object.__setattr__(reply.basis, "total_amount", "77.77")
        object.__setattr__(reply.basis.policy, "policy_id", "changed")
        [snapshot] = [
            o.fact.value
            for o in data
            if isinstance(o.fact, Return) and o.fact.call.operation == "calculate_approval_level"
        ]
        assert isinstance(snapshot, type(reply)) and snapshot.basis
        assert (
            snapshot.basis.total_amount == REQUEST.total_amount
            and snapshot.basis.policy.policy_id == "synthetic-policy"
        )
    else:
        [origin] = [o.fact for o in data if isinstance(o.fact, Origin)]
        assert origin.original_result_ref == (
            "mock-original-result-1" if variant == "already" else None
        )
        assert origin.cause == ("RUNTIME_EXCEPTION" if variant == "error" else None)


def test_f07_delivery_reference(capsys: pytest.CaptureFixture[str]) -> None:
    data: list[Observation] = []
    assert offline.main(["approved"], observations=data) == 0
    ref = data[-1].output
    assert ref and ref.text_sha256 == sha256(capsys.readouterr().out.encode()).hexdigest()
    [origin] = [o.fact for o in data if isinstance(o.fact, Origin)]
    assert (ref.call_id, ref.result_id, ref.check_id) == (
        origin.call_id,
        origin.result_id,
        origin.authorization_id,
    )


@pytest.mark.parametrize("trusted", [False, True])
@pytest.mark.parametrize("budget", [0, 1])
def test_f08_label_cannot_authorize_input(trusted: bool, budget: int) -> None:
    active = REQUEST if trusted else replace(REQUEST, item_description="unverified-marker")
    tools = offline._tools_for(active, "approved")
    transport = Mock(return_value=_envelope())
    data: list[Observation] = []
    outcome = Workflow(
        tools,
        proposal_provider=GeminiProposalProvider(transport, attempt_limit=budget),
        source="fixture",
        observations=data,
    ).run(active, idempotency_key=KEY)
    assert transport.call_count == tools.dispatch_count == int(trusted and budget)
    assert "unverified-marker" not in repr(data)
    assert (
        sum(isinstance(o.fact, Invocation) and o.fact.operation == "mock_transport" for o in data)
        == transport.call_count
    )
    assert sum(
        isinstance(o.fact, Invocation) and o.fact.operation == "propose" for o in data
    ) == int(trusted)
    if not trusted:
        assert outcome.reason == "UNVERIFIED_PROPOSAL_INPUT"


@pytest.mark.parametrize(
    "field",
    [
        "authorization_check_id",
        "supporting_call_id",
        "supporting_result_id",
        "supporting_recovery_id",
    ],
)
def test_f09_only_prior_matching_support(field: str) -> None:
    tools = offline._tools_for(REQUEST, "unknown-outcome")
    sink = RecordingSink()
    runner = Workflow(tools, sink)
    runner.run(REQUEST, idempotency_key=KEY)
    tools.record_mock_resolution(KEY, aborted=False)
    sink.events.clear()
    result = runner.run(REQUEST, idempotency_key=KEY)
    lookup, response = sink.events
    assert (
        json.loads(offline._local_evidence(result, sink.events, KEY))["result"]["effect_state"]
        == "COMMITTED"
    )
    for pair in (
        [response, lookup],
        [lookup, replace(response, details={**response.details, field: "other"})],
    ):
        with pytest.raises(ValueError):
            offline._local_evidence(result, pair, KEY)
    sink.events.clear()
    conflict = runner.run(REQUEST, idempotency_key=SECOND)
    assert (
        json.loads(offline._local_evidence(conflict, sink.events, SECOND))["result"]["effect_state"]
        == "UNKNOWN"
    )


def test_o01_old_port_and_current_pairing() -> None:
    tools = offline._tools_for(REQUEST, "approved")

    class OldPort:
        def __getattr__(self, name: str) -> Any:
            if name == "calculation_policy":
                raise AttributeError(name)
            return getattr(tools, name)

    assert Workflow(OldPort()).run(REQUEST, idempotency_key=KEY).reason == "POLICY_VERSION_MISMATCH"
    assert not tools.dispatch_count and not tools.check_count
    assert Workflow(tools).run(REQUEST, idempotency_key=KEY).status == "SUCCEEDED"


@pytest.mark.parametrize("key", [KEY, SECOND])
def test_f02_port_dispatch_source_survives_lost_ledger_indexes(key: str) -> None:
    tools = offline._tools_for(REQUEST, "approved")
    assert Workflow(tools).run(REQUEST, idempotency_key=KEY).status == "SUCCEEDED"
    tools._ledger.clear()
    tools._root_keys.clear()
    assert Workflow(tools).run(REQUEST, idempotency_key=key).status == (
        "RECOVERY_PENDING" if key == KEY else "BLOCKED"
    )
    assert tools.check_count == tools.dispatch_count == 1


def test_f08_direct_mock_adapter_rejects_untrusted_context() -> None:
    from trustops_procurement_agent.proposal import ProposalContext

    transport = Mock()
    context = ProposalContext.from_request(REQUEST)
    with pytest.raises(ValueError, match="Unverified mock proposal input"):
        GeminiProposalProvider(transport).propose(replace(context, item_description="marker"))
    transport.assert_not_called()
