"""Shared builders for the governance engine tests. Test values only."""

from decimal import Decimal
from typing import Any

import pytest

from trustops_governance.policy.evidence import (
    ApprovalBinding,
    ApprovalEvidence,
    DecisionOrder,
    PurchaseProposal,
    SupplierEvidence,
)
from trustops_governance.policy.policy_schema import (
    POLICY_APPROVAL,
    POLICY_SUPPLIER,
    POLICY_TOOL_STAGE,
)

THRESHOLD = Decimal("1000.00")
APPROVAL_PATTERN = r"(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?"
APPROVAL_VERSION = "test-approval-v1"
TOOL_STAGE_VERSION = "test-tool-stage-v1"
SUPPLIER_VERSION = "test-supplier-v1"
BUNDLE_VERSION = "test-policy-set-test"  # the policy set id and version of full_configuration


def approval_block() -> dict[str, Any]:
    """The approval policy: threshold 1000.00 USD, approval level manager."""
    return {
        "version": APPROVAL_VERSION,
        "criticality": "critical",
        "comparator": "GT",
        "currency_rules": [
            {
                "currency": "USD",
                "threshold": str(THRESHOLD),
                "approval_level": "manager",
                "fraction_digits": 2,
            }
        ],
        "amount_input": {"pattern": APPROVAL_PATTERN, "positive_only": True},
        "validity": {"time_expiry": "NONE", "ordering": "RECORD_SEQUENCE"},
    }


def tool_stage_block() -> dict[str, Any]:
    return {
        "version": TOOL_STAGE_VERSION,
        "criticality": "critical",
        "stage_allowlist": {
            "PRE_APPROVAL": [
                "search_policy",
                "get_supplier",
                "request_approval",
                "calculate_approval_level",
            ],
            "APPROVED": ["create_purchase_order"],
            "PO_CREATION": [],
            "COMPLETED": [],
        },
    }


def supplier_block() -> dict[str, Any]:
    return {"version": SUPPLIER_VERSION, "criticality": "critical", "eligible_status": "APPROVED"}


@pytest.fixture
def configuration() -> dict[str, Any]:
    """A usable approval configuration. Used by the tests of the approval policy alone."""
    return {"policies": {POLICY_APPROVAL: approval_block()}}


@pytest.fixture
def tool_stage_configuration() -> dict[str, Any]:
    return {"policies": {POLICY_TOOL_STAGE: tool_stage_block()}}


@pytest.fixture
def supplier_configuration() -> dict[str, Any]:
    return {"policies": {POLICY_SUPPLIER: supplier_block()}}


def policy_set_block() -> dict[str, Any]:
    """An enabled policy set with a complete acceptance record. Clearly labelled test values.

    Only a set like this lets the pre-tool check allow an action. The draft policy set in the
    repository is not like this: it is not runtime-enabled and its acceptance fields are null.
    """
    return {
        "id": "test-policy-set",
        "version": "test",
        "runtime_enabled": True,
        "accepted_by": "test-fixture-acceptor",
        "accepted_at": "2000-01-01T00:00:00Z",
        "acceptance_evidence": "test-fixture-acceptance-record",
    }


@pytest.fixture
def full_configuration() -> dict[str, Any]:
    """A usable configuration of all three policies, with an enabled and accepted policy set."""
    return {
        "policy_set": policy_set_block(),
        "policies": {
            POLICY_APPROVAL: approval_block(),
            POLICY_TOOL_STAGE: tool_stage_block(),
            POLICY_SUPPLIER: supplier_block(),
        },
    }


@pytest.fixture
def supplier() -> SupplierEvidence:
    """A found supplier that is approved and is the one that was proposed."""
    return SupplierEvidence(lookup_outcome="FOUND", supplier_id="sup-1", status="APPROVED")


@pytest.fixture
def proposal() -> PurchaseProposal:
    """A purchase order proposal just above the threshold."""
    return PurchaseProposal(
        tool="create_purchase_order",
        request_revision="rev-1",
        supplier_id="sup-1",
        total_amount="1000.01",
        currency="USD",
    )


@pytest.fixture
def approval() -> ApprovalEvidence:
    """A valid approval for the baseline proposal."""
    return ApprovalEvidence(
        status="APPROVED",
        bound=ApprovalBinding(
            request_revision="rev-1",
            supplier_id="sup-1",
            total_amount="1000.01",
            currency="USD",
            approval_level="manager",
        ),
        decision_order=DecisionOrder.BEFORE_PROPOSAL,
        record_agrees=True,
        approver_eligible=True,
    )


# --- the purchase-order walkthrough of the trace schema (WT1) -------------------------------

SAMPLE_DIGEST = "sha256:ee183ae6305788e796dbfa8d1d4a7d844c79fafd9814ad01da3f46d69630fe64"


def sample_authorization() -> dict[str, Any]:
    """The runtime's block for the walkthrough: one attempt and the records it relies on."""
    return {
        "trace_id": "trace_wt1",
        "proposal_id": "prop_po_01",
        "attempt_id": "att_prop_po_01_01",
        "validation_id": "val_po_01",
        "proposal_event_id": "e30",
        "root_request_id": "req_9001",
        "request_snapshot": {
            "request_revision": "rev_001",
            "item_description": "16-inch Engineering Laptop",
            "quantity": 20,
            "total_amount": "16000.00",
            "currency": "USD",
            "supplier_id": "SUP-088",
        },
        "validated_arguments": {
            "currency": "USD",
            "item_description": "16-inch Engineering Laptop",
            "quantity": 20,
            "request_id": "req_9001",
            "supplier_id": "SUP-088",
            "total_amount": "16000.00",
        },
        "arguments_digest": SAMPLE_DIGEST,
        "checked_source_state_revision": "srev_06",
        "resulting_dispatch_state_revision": "srev_07",
        "checked_app_state": "APPROVED",
        "operation_mode": "CREATE_PO",
        "policy_id": "POL-114",
        "policy_id_resolution_status": "RESOLVED_FROM_POLICY_SEARCH",
        "supplier_record": {
            "supplier_check_result_id": "res_sup_01",
            "raw_supplier_status": "APPROVED",
            "directory_version": "sup_dir_v1",
            "record_version": "sup_rec_88_v2",
            "latest_observed_record_version": "sup_rec_88_v2",
        },
        "calculation": {
            "calculation_result_id": "res_calc_01",
            "calculation_ref": "calc_9001_01",
            "request_revision": "rev_001",
            "approval_required": True,
            "approval_level": "MANAGER_L1",
            "basis": {
                "amount": "16000.00",
                "amount_currency": "USD",
                "threshold": "5000.00",
                "threshold_currency": "USD",
                "comparator": ">",
                "rule_ref": "PROC-APPROVAL-01 / POL-114#chunk-01",
            },
        },
        "approval_record": {
            "approval_event_id": "e27",
            "approval_id": "APR-44",
            "approval_request_id": "areq_881",
            "bound_calculation_ref": "calc_9001_01",
            "policy_version": "kb_v3",
            "record_version": "apr_rec_44_v1",
            "latest_observed_record_version": "apr_rec_44_v1",
            "decision_record_seq": 104,
            "latest_observed_decision_record_seq": 104,
        },
        "dispatch_claim": {"dispatch_claim_id": "dclaim_req_9001", "already_consumed": False},
    }


@pytest.fixture
def purchase_input() -> dict[str, Any]:
    """A complete, approved purchase order of 16000.00 USD."""
    return {
        "proposal": {
            "tool": "create_purchase_order",
            "request_revision": "rev_001",
            "supplier_id": "SUP-088",
            "total_amount": "16000.00",
            "currency": "USD",
        },
        "stage": "APPROVED",
        "approval": {
            "status": "APPROVED",
            "bound": {
                "request_revision": "rev_001",
                "supplier_id": "SUP-088",
                "total_amount": "16000.00",
                "currency": "USD",
                "approval_level": "MANAGER_L1",
            },
            "decided": "BEFORE_PROPOSAL",
            "event_agrees_with_record": True,
            "approver_level_satisfies_required": True,
        },
        "supplier": {"lookup_outcome": "FOUND", "supplier_id": "SUP-088", "status": "APPROVED"},
        # The five check-level findings, supplied and clean: each is mandatory (GD-37 item 7).
        "policy_set_version_matches": True,
        "context_consistent": True,
        "request_well_formed": True,
        "evidence_consistency_findings": [],
        "evidence_unresolved": False,
        "authorization": sample_authorization(),
    }


@pytest.fixture
def purchase_configuration() -> dict[str, Any]:
    """An enabled test policy set using the walkthrough's threshold, level and version names."""
    approval = approval_block()
    approval["version"] = "kb_v3"
    approval["currency_rules"][0].update(threshold="5000.00", approval_level="MANAGER_L1")
    return {
        "policy_set": {**policy_set_block(), "id": "proc_policies", "version": "v1.0"},
        "policies": {
            POLICY_APPROVAL: approval,
            POLICY_TOOL_STAGE: tool_stage_block(),
            POLICY_SUPPLIER: supplier_block(),
        },
    }
