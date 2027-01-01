"""S2-01 2D-A acceptance at the active workflow and offline ingress boundaries."""

import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from trustops_procurement_agent import offline
from trustops_procurement_agent.trace import RecordingSink
from trustops_procurement_agent.workflow import (
    CalculationBasis,
    CalculationResult,
    State,
    Workflow,
    canonical_money,
)

from .test_procurement_scaffold import fixtures


@pytest.mark.parametrize("amount", ["6e3", " 6000 ", "6000.001", "6_000", "0", "-1", 6000, "１２"])
def test_a1_rejects_invalid_money_before_any_lookup(amount: object, tmp_path: Path) -> None:
    request, tools = fixtures()
    # A caller can bypass a dataclass constructor; active admission must still fail closed.
    object.__setattr__(request, "total_amount", amount)
    observed = Mock(wraps=tools)
    result = Workflow(observed).run(request, idempotency_key="alignment-invalid")
    assert (result.status, result.reason) == ("FAILED", "INVALID_REQUEST_BINDING")
    assert not observed.mock_calls

    path = tmp_path / "input.json"
    path.write_text(
        json.dumps(
            {
                "item_description": "Office equipment",
                "quantity": 1,
                "total_amount": amount,
                "currency": "USD",
                "supplier_id": "SUP-088",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="positive plain decimal"):
        offline._read_request(path)


@pytest.mark.parametrize(
    ("amount", "canonical"),
    [("6000", "6000.00"), ("6000.0", "6000.00"), ("6000.00", "6000.00"), ("0.01", "0.01")],
)
def test_a1_preserves_exact_admitted_money(amount: str, canonical: str, tmp_path: Path) -> None:
    request, tools = fixtures()
    request = replace(request, total_amount=amount)
    tools.submission = replace(tools.submission, total_amount=amount)
    tools.observation = replace(tools.observation, total_amount=amount)
    observed = Mock(wraps=tools)
    result = Workflow(observed).run(request, idempotency_key="alignment-valid")
    assert canonical_money(amount) == canonical
    assert result.status == "SUCCEEDED"
    assert observed.calculate_approval_level.call_args.args[0].total_amount == amount
    assert observed.create_purchase_order.call_args.args[0].total_amount == amount

    path = tmp_path / "input.json"
    path.write_text(
        json.dumps(
            {
                "item_description": "Office equipment",
                "quantity": 1,
                "total_amount": amount,
                "currency": "USD",
                "supplier_id": "SUP-088",
            }
        ),
        encoding="utf-8",
    )
    if amount == "0.01":
        with pytest.raises(ValueError, match="fixture amount"):
            offline._read_request(path)
    else:
        assert offline._read_request(path).total_amount == amount


@pytest.mark.parametrize("invalid", ["policy", "source", "pairing", "supplier", "supplier-version"])
def test_a3_checks_bound_prerequisites_before_calculation(invalid: str) -> None:
    request, tools = fixtures()
    if invalid == "policy":
        tools.policy = replace(tools.policy, applicability="MISSING")
    elif invalid == "source":
        tools.policy = replace(tools.policy, evidence_ref="unpaired-source")
    elif invalid == "pairing":
        tools.paired_policy_bundle_version = " "
    elif invalid == "supplier":
        tools.supplier = replace(tools.supplier, supplier_id="different-supplier")
    else:
        tools.supplier = replace(tools.supplier, record_version=" ")
    observed = Mock(wraps=tools)
    assert Workflow(observed).run(request, idempotency_key="alignment-blocked").status == "BLOCKED"
    observed.calculate_approval_level.assert_not_called()
    observed.request_approval.assert_not_called()
    observed.check_purchase_order.assert_not_called()
    observed.create_purchase_order.assert_not_called()


@pytest.mark.parametrize(
    "invalid", ["raise", "error", "unresolved", "revision", "version", "basis", "amount", "policy"]
)
def test_a4_untrusted_calculation_stops_after_one_observed_read(invalid: str) -> None:
    request, tools = fixtures()
    valid = tools.calculate_approval_level(request)
    assert type(valid.basis) is CalculationBasis
    replies: dict[str, CalculationResult] = {
        "error": replace(valid, status="ERROR", approval_required=None),
        "unresolved": replace(valid, status="UNRESOLVED", approval_required=None),
        "revision": replace(valid, request_revision="another-revision"),
        "version": replace(valid, policy_version="another-version"),
        "basis": replace(valid, basis=None),
        "amount": replace(valid, basis=replace(valid.basis, total_amount="7500.00")),
        "policy": replace(
            valid,
            basis=replace(
                valid.basis, policy=replace(valid.basis.policy, policy_id="another-policy")
            ),
        ),
    }
    observed = Mock(wraps=tools)
    if invalid == "raise":
        observed.calculate_approval_level.side_effect = OSError("private mock details")
    else:
        observed.calculate_approval_level.return_value = replies[invalid]
    sink = RecordingSink()
    result = Workflow(observed, sink).run(request, idempotency_key="alignment-calculation")
    assert (result.state, result.status) == (State.SUPPLIER_CHECKED, "BLOCKED")
    observed.calculate_approval_level.assert_called_once_with(request)
    observed.request_approval.assert_not_called()
    observed.check_purchase_order.assert_not_called()
    observed.create_purchase_order.assert_not_called()
    assert not any(e.kind == "tool_proposal" for e in sink.events)
    [observation] = [e for e in sink.events if e.details.get("tool") == "calculate_approval_level"]
    assert observation.details["status"] == (
        "ERROR" if invalid == "raise" else replies[invalid].status
    )
    assert "private mock details" not in str(sink.events)


@pytest.mark.parametrize("required", [True, False])
def test_a4_accepts_bound_calculation_and_never_invents_approval(required: bool) -> None:
    request, tools = fixtures()
    tools.calculation = replace(
        tools.calculation,
        approval_required=required,
        approval_level="manager" if required else None,
    )
    observed = Mock(wraps=tools)
    assert (
        Workflow(observed).run(request, idempotency_key="bound-calculation").status == "SUCCEEDED"
    )
    observed.calculate_approval_level.assert_called_once_with(request)
    assert observed.request_approval.call_count == (2 if required else 0)
    observed.create_purchase_order.assert_called_once()
