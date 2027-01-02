"""Synthetic admission, performed operations and outcome observations."""

import json
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest

from trustops_procurement_agent import offline
from trustops_procurement_agent.gemini_proposal import GeminiProposalProvider
from trustops_procurement_agent.history import Claim, Origin
from trustops_procurement_agent.producer_observations import (
    Admission,
    Allocation,
    Check,
    Delivery,
    Invocation,
    Observation,
    Proposal,
    Recovery,
    Return,
    Suppression,
)
from trustops_procurement_agent.workflow import RunResult, Workflow, canonical_money

from .test_procurement_proposal import REQUEST, _envelope
from .test_procurement_scaffold import fixtures


@pytest.mark.parametrize("scenario", offline.SCENARIOS)
def test_actual_offline_operations(scenario: str, capsys: pytest.CaptureFixture[str]) -> None:
    observations: list[Observation] = []
    code = offline.main([scenario], observations=observations)
    body = json.loads(capsys.readouterr().out)
    facts = [o.fact for o in observations]
    assert [o.sequence for o in observations] == list(range(1, len(facts) + 1))
    assert {o.scope for o in observations} == {"STUB_CONTRACT_TEST"}
    assert len({(o.trace_id, o.execution_id, o.request_id, o.revision) for o in observations}) == 1
    assert isinstance(facts[0], Admission) and facts[0].source == "fixture"
    assert isinstance(facts[-2], RunResult) and facts[-2].status == body["result"]["status"]
    assert facts[-1] == Delivery(True)
    assert not any(isinstance(f, Proposal) for f in facts)
    actions = [f.operation for f in facts if isinstance(f, Invocation)]
    expected = ["recover_purchase_order", "search_policy", "get_supplier"]
    if scenario != "ineligible":
        expected += [
            "calculation_policy",
            "calculate_approval_level",
            "CREATE_APPROVAL_REQUEST",
            "OBSERVE_APPROVAL",
        ]
    if scenario not in ("pending", "ineligible"):
        expected += ["check_purchase_order"]
    dispatch = scenario in ("approved", "unknown-outcome")
    if dispatch:
        expected += ["current_evidence", "create_purchase_order"]
    assert actions == expected
    assert code == (0 if scenario == "approved" else 4 if scenario == "unknown-outcome" else 3)
    assert sum(isinstance(f, Suppression) for f in facts) == int(scenario == "approval-bypass")
    assert (
        sum(isinstance(f, Claim) for f in facts)
        == sum(isinstance(f, Origin) for f in facts)
        == int(dispatch)
    )
    for fact in facts:
        if isinstance(fact, Return):
            assert fact.elapsed_ns >= 0 and fact.call in facts[: facts.index(fact)]
            assert fact.fault is None
    if dispatch:
        [claim] = [f for f in facts if isinstance(f, Claim)]
        [allocation] = [f for f in facts if isinstance(f, Allocation)]
        [check] = [f for f in facts if isinstance(f, Check)]
        [origin] = [f for f in facts if isinstance(f, Origin)]
        assert claim.check_id == check.check_id and claim.proposal_id == allocation.proposal_id
        assert allocation.claim_id == claim.claim_id
        assert claim.checked_revision < claim.dispatch_revision
        assert not claim.currentness_verified and not claim.currentness_verified_at_consumption
        assert claim.verification == "STUB_UNVERIFIED"
        call = Invocation("create_purchase_order", claim.call_id)
        assert (
            facts.index(allocation)
            < facts.index(check)
            < facts.index(claim)
            < facts.index(call)
            < facts.index(origin)
        )
        assert origin.claim == claim and origin.result_of == call.call_id


@pytest.mark.parametrize("amount", ["6000", "6000.0", "6000.00", "7500.0"])
def test_exact_structured_input(tmp_path: Path, amount: str) -> None:
    raw = {
        "item_description": "Office equipment",
        "supplier_id": "SUP-088",
        "currency": "USD",
        "quantity": 7,
        "total_amount": amount,
        "justification": "Replace worn fixture equipment.",
    }
    path = tmp_path / "example.json"
    path.write_text(json.dumps(raw))
    data: list[Observation] = []
    assert offline.main(["--request", str(path)], observations=data) == 3
    admission = data[0].fact
    assert isinstance(admission, Admission) and admission.source == "json"
    assert {f.path: f.admitted for f in admission.fields} == {
        "/" + k: v for k, v in raw.items() if k != "justification"
    }
    assert admission.approval_justification == raw["justification"]
    for field in admission.fields:
        if field.path == "/total_amount":
            assert Decimal(field.canonical) == Decimal(
                amount
            ) and field.canonical == canonical_money(amount)
        else:
            assert field.admitted == field.canonical and type(field.canonical) is type(
                field.admitted
            )
    assert str(tmp_path) not in repr(data)


@pytest.mark.parametrize("quantity", [True, False, 0, -1, 1.0, "2", None])
def test_non_integer_or_non_positive_quantity_never_reaches_lookup(quantity: object) -> None:
    request, tools = fixtures()
    with pytest.raises(ValueError):
        replace(request, quantity=cast(int, quantity))
    object.__setattr__(request, "quantity", quantity)
    observed = Mock(wraps=tools)
    assert Workflow(observed).run(request, idempotency_key="bad").status == "FAILED"
    assert not observed.mock_calls


@pytest.mark.parametrize(
    "reply", [_envelope(), _envelope(quantity=True), "opaque-sensitive-synthetic-marker", None]
)
def test_observe_provider_without_serialized_candidate(reply: str | None) -> None:
    observations: list[Observation] = []
    provider = GeminiProposalProvider(Mock(return_value=reply))
    tools = offline._tools_for(REQUEST, "approved")
    Workflow(tools, proposal_provider=provider, observations=observations).run(
        REQUEST, idempotency_key="provider"
    )
    [model] = [o.fact for o in observations if isinstance(o.fact, Proposal)]
    assert "opaque-sensitive-synthetic-marker" not in repr(observations)
    assert model.validation == (
        "VALIDATED" if reply == _envelope() else None if reply is None else "REJECTED"
    )
    assert bool(model.accepted) == bool(tools.dispatch_count) == (reply == _envelope())


def test_failed_read_has_no_invented_check() -> None:
    request, tools = fixtures()
    observed = Mock(wraps=tools)
    observed.search_policy.side_effect = OSError("synthetic diagnostic")
    data: list[Observation] = []
    outcome = Workflow(observed, observations=data).run(request, idempotency_key="read-failure")
    assert outcome.reason == "POLICY_UNAVAILABLE"
    assert "synthetic diagnostic" not in repr(data)
    assert any(isinstance(o.fact, Return) and o.fact.fault == "exception" for o in data)
    assert not any(isinstance(o.fact, (Claim, Check, Origin)) for o in data)


def test_unperformed_creation_after_stale_snapshot_and_recovery() -> None:
    request, tools = fixtures()
    tools.current_supplier_version = "changed"
    data: list[Observation] = []
    workflow = Workflow(tools, observations=data)
    assert workflow.run(request, idempotency_key="key").status == "BLOCKED"
    assert any(isinstance(o.fact, Check) for o in data)
    assert not any(isinstance(o.fact, Claim) for o in data)
    tools.current_supplier_version = None
    tools.po_outcome = "UNKNOWN_OUTCOME"
    workflow.run(request, idempotency_key="key")
    tools.record_mock_resolution("key", aborted=False)
    before = len(data)
    assert workflow.run(request, idempotency_key="key").status == "SUCCEEDED"
    after = [o.fact for o in data[before:]]
    assert [f.operation for f in after if isinstance(f, Invocation)] == ["recover_purchase_order"]
    [lookup] = [f for f in after if isinstance(f, Recovery)]
    assert lookup.origin == workflow.history.records[0]
    assert not any(isinstance(f, (Claim, Check, Origin)) for f in after)


def test_delivery_failure_keeps_completed_result(monkeypatch: pytest.MonkeyPatch) -> None:
    data: list[Observation] = []
    output = Mock()
    output.write.side_effect = OSError()
    monkeypatch.setattr(sys, "stdout", output)
    assert offline.main(["approved"], observations=data) == 1
    assert data[-1].fact == Delivery(False)
    outcome = data[-2].fact
    assert isinstance(outcome, RunResult) and outcome.status == "SUCCEEDED"
    assert sum(isinstance(o.fact, Origin) for o in data) == 1


def test_unsupported_supplier_never_admitted(tmp_path: Path) -> None:
    path = tmp_path / "untrusted.json"
    path.write_text(
        json.dumps(
            {
                "item_description": "Office equipment",
                "quantity": 1,
                "currency": "USD",
                "total_amount": "6000",
                "supplier_id": "outside-fixture",
            }
        )
    )
    data: list[Observation] = []
    with pytest.raises(SystemExit):
        offline.main(["--request", str(path)], observations=data)
    assert not data


def test_capture_preserves_returned_values_and_no_model_on_deterministic_path() -> None:
    request, tools = fixtures()
    data: list[Observation] = []
    Workflow(tools, observations=data).run(request, idempotency_key="snapshot")
    original = tools.policy
    [lookup] = [
        f for o in data if isinstance(f := o.fact, Return) and f.call.operation == "search_policy"
    ]
    assert lookup.value == original and lookup.value is not original
    assert not any(isinstance(o.fact, Proposal) for o in data)
