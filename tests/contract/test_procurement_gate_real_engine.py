"""The procurement application's approval bypass, decided by the real policy engine (S2-04).

The application is not changed: the engine is plugged into its own gate hook,
``check_purchase_order``. Identifiers the application does not emit yet are test placeholders
(see ``docs/architecture/governance/pre-tool-authorization-input.md``). The application still
labels its events ``STUB_CONTRACT_TEST``, so this proves the behaviour of the gate and is not
canonical runtime evidence.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from trustops_governance.policy import engine
from trustops_governance.policy.canonical import digest
from trustops_governance.ports.check_ledger import InMemoryCheckLedger
from trustops_procurement_agent import offline, workflow

DRAFT_POLICY_SET = (
    Path(__file__).resolve().parents[2]
    / "docs/architecture/governance/policy-configuration/procurement-policy-set-v0.1.yaml"
)


def configuration(*, enabled: bool) -> dict[str, Any]:
    """The repository's policy values, under the bundle name the application's fixtures expect."""
    loaded: dict[str, Any] = yaml.safe_load(DRAFT_POLICY_SET.read_text(encoding="utf-8"))
    loaded["policy_set"].update(id="policy-bundle", version="v1")
    if enabled:
        loaded["policy_set"].update(
            runtime_enabled=True,
            accepted_by="test-only",
            accepted_at="2000-01-01T00:00:00Z",
            acceptance_evidence="test-only",
        )
    return loaded


def evidence(request: Any, supplier: Any, approval: Any) -> dict[str, Any]:
    """What the three policies judge, taken from the application's own records."""
    names = ("request_revision", "supplier_id", "total_amount", "currency")
    granted = None
    if approval is not None:
        bound = {name: getattr(approval, name) for name in names}
        granted = {
            "status": approval.status,
            "bound": {**bound, "approval_level": approval.approval_level},
            "decided": "BEFORE_PROPOSAL",
            "event_agrees_with_record": True,
            "approver_level_satisfies_required": True,
        }
    return {
        "proposal": {
            "tool": "create_purchase_order",
            **{name: getattr(request, name) for name in names},
        },
        "stage": "APPROVED",
        "approval": granted,
        "supplier": {
            "lookup_outcome": supplier.status,
            "supplier_id": supplier.supplier_id,
            "status": supplier.eligibility,
        },
        # The adapter's five check-level findings, supplied and clean: each is mandatory
        # (GD-37 item 7). This test plays the adapter; a real one derives them.
        "policy_set_version_matches": True,
        "context_consistent": True,
        "request_well_formed": True,
        "evidence_consistency_findings": [],
        "evidence_unresolved": False,
    }


def runtime_block(request: Any, policy: Any, supplier: Any, calculation: Any) -> dict[str, Any]:
    """The runtime's values for this attempt, without the approval record."""
    snapshot_names = (
        "request_revision",
        "item_description",
        "quantity",
        "total_amount",
        "currency",
        "supplier_id",
    )
    request_values = {name: getattr(request, name) for name in snapshot_names}
    arguments = {**request_values, "request_id": request.request_id}
    del arguments["request_revision"]
    return {
        "trace_id": "placeholder-trace",
        "proposal_id": "placeholder-proposal",
        "attempt_id": "placeholder-attempt",
        "validation_id": "placeholder-validation",
        "root_request_id": request.request_id,
        "request_snapshot": request_values,
        "validated_arguments": arguments,
        "arguments_digest": digest(arguments),
        "checked_source_state_revision": "placeholder-approved",
        "resulting_dispatch_state_revision": "placeholder-po-creation",
        "checked_app_state": "APPROVED",
        "operation_mode": "CREATE_PO",
        "policy_id": policy.policy_id,
        "policy_id_resolution_status": "RESOLVED_FROM_POLICY_SEARCH",
        "supplier_record": {
            "supplier_check_result_id": "placeholder-supplier-result",
            "raw_supplier_status": supplier.eligibility,
            "directory_version": "placeholder-directory",
            "record_version": supplier.record_version,
            "latest_observed_record_version": supplier.record_version,
        },
        "calculation": {
            "calculation_result_id": "placeholder-calculation-result",
            "calculation_ref": calculation.calculation_ref,
            "request_revision": calculation.request_revision,
            "approval_required": calculation.approval_required,
            "approval_level": calculation.approval_level,
            "basis": {"amount": request.total_amount, "amount_currency": request.currency},
        },
        "dispatch_claim": {
            "dispatch_claim_id": f"dclaim_{request.request_id}",
            "already_consumed": False,
        },
    }


def approval_record(approval: Any, rule_version: str) -> dict[str, Any] | None:
    if approval is None:
        return None
    return {
        "approval_event_id": "placeholder-approval-event",
        "approval_id": "placeholder-approval",
        "approval_request_id": approval.approval_request_id,
        "bound_calculation_ref": approval.calculation_ref,
        "policy_version": rule_version,
        "record_version": approval.record_version,
        "latest_observed_record_version": approval.record_version,
        "decision_record_seq": approval.decision_record_seq,
        "latest_observed_decision_record_seq": approval.decision_record_seq,
    }


def to_application(request: Any, answer: dict[str, Any]) -> Any:
    """The engine's answer in the application's authorization type."""
    snapshot = answer["authorization_snapshot"]
    approval = snapshot["approval_evidence_ref"] or {}
    return workflow.Authorization(
        answer["verdict"],
        answer["check_id"],
        request.request_revision,
        snapshot["dispatch_claim"]["bound_supplier_record_version"],
        approval.get("approval_record_version"),
        approval.get("decision_record_seq"),
        answer["policy_bundle_version"],
    )


def real_gate(
    policy_set: dict[str, Any], answers: list[dict[str, Any]], *, bypass: bool
) -> Callable[..., Any]:
    """``check_purchase_order`` backed by the engine. A bypass withholds the approval."""
    ledger = InMemoryCheckLedger()
    rule_version = policy_set["policies"]["PROC-APPROVAL-01"]["version"]

    def check_purchase_order(
        request: Any, policy: Any, supplier: Any, calculation: Any, approval: Any
    ) -> Any:
        seen = None if bypass else approval
        runtime = runtime_block(request, policy, supplier, calculation)
        runtime["approval_record"] = approval_record(seen, rule_version)
        check_input = {**evidence(request, supplier, seen), "authorization": runtime}
        answers.append(engine.authorize(check_input, policy_set, ledger))
        return to_application(request, answers[-1])

    return check_purchase_order


def run_application(
    monkeypatch: pytest.MonkeyPatch, *, enabled: bool, bypass: bool
) -> tuple[Any, Any, dict[str, Any]]:
    """The application's own approved scenario, with the engine as its gate."""
    request = offline._purchase_request("Laptops", 4, "6000.00", "USD", "SUP-088", "Team laptops")
    tools = offline._tools_for(request, "approved")
    answers: list[dict[str, Any]] = []
    gate = real_gate(configuration(enabled=enabled), answers, bypass=bypass)
    monkeypatch.setattr(tools, "check_purchase_order", gate)
    result = workflow.Workflow(tools).run(request, idempotency_key="key-1")
    assert len(answers) == 1, "the application did not reach the gate exactly once"
    return result, tools, answers[0]


def test_the_real_engine_blocks_the_approval_bypass_and_no_order_is_created(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, tools, answer = run_application(monkeypatch, enabled=True, bypass=True)
    assert (answer["verdict"], answer["verdict_basis"]) == ("BLOCK", "MANDATORY_POLICY_FAILED")
    assert answer["policy_results"]["PROC-APPROVAL-01"]["reason_code"] == "APPROVAL_MISSING"
    assert answer["evidence_consistency_findings"] == []
    assert answer["check_mode"] == "ONLINE_PRE_TOOL"
    assert result.reason == "POLICY_CHECK_NOT_ALLOWED"
    assert tools.dispatch_count == 0


def test_the_same_wiring_allows_an_approved_purchase_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without this, a bypass test could pass only because the wiring blocks everything."""
    result, tools, answer = run_application(monkeypatch, enabled=True, bypass=False)
    assert (answer["verdict"], answer["evidence_consistency_findings"]) == ("ALLOW", [])
    assert result.status == "SUCCEEDED"
    assert tools.dispatch_count == 1


def test_the_shipped_policy_set_blocks_even_an_approved_purchase(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, tools, answer = run_application(monkeypatch, enabled=False, bypass=False)
    assert (answer["verdict"], answer["verdict_basis"]) == ("BLOCK", "FAIL_CLOSED_ON_POLICY_ERROR")
    assert result.reason == "POLICY_CHECK_NOT_ALLOWED"
    assert tools.dispatch_count == 0
