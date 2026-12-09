"""Synthetic source records shared by the source-record tests. Test values only.

They agree with the walkthrough input of ``conftest.purchase_input``.
"""

from typing import Any

from trustops_governance.policy.approval_evidence import ApprovalSources
from trustops_governance.policy.approval_records import (
    APPROVAL_EVENT_KEY,
    APPROVAL_RECORD_KEY,
    PROPOSAL_EVENT_KEY,
    read_approval_event,
    read_approval_record,
    read_proposal_event,
)
from trustops_governance.policy.source_records import (
    CALCULATION_RESULT_KEY,
    REQUEST_KEY,
    SUPPLIER_RESULT_KEY,
    Resolved,
    read_calculation_result,
    read_request,
    read_supplier_result,
    resolve,
)

# The trustops-canonical-json-v1 digest of the walkthrough arguments (as conftest.SAMPLE_DIGEST).
SAMPLE_DIGEST = "sha256:ee183ae6305788e796dbfa8d1d4a7d844c79fafd9814ad01da3f46d69630fe64"


def request_record() -> dict[str, Any]:
    return {
        "source_id": "fixture-requests",
        "record_version": "req-v1",
        "synthetic": True,
        "request_id": "req_9001",
        "request_revision": "rev_001",
        "item_description": "16-inch Engineering Laptop",
        "quantity": 20,
        "total_amount": "16000.00",
        "currency": "USD",
        "supplier_id": "SUP-088",
    }


def resolve_request(record: dict[str, Any]) -> Resolved[Any]:
    return resolve([record], key(request_record(), REQUEST_KEY), read_request)


def supplier_result() -> dict[str, Any]:
    return {
        "source_id": "fixture-suppliers",
        "record_version": "sup_rec_88_v2",
        "synthetic": True,
        "trace_id": "trace_wt1",
        "supplier_check_result_id": "res_sup_01",
        "request_id": "req_9001",
        "request_revision": "rev_001",
        "lookup_outcome": "FOUND",
        "supplier_id": "SUP-088",
        "status": "APPROVED",
        "raw_status": "APPROVED",
        "directory_version": "sup_dir_v1",
        "latest_record_version": "sup_rec_88_v2",
    }


def calculation_result() -> dict[str, Any]:
    return {
        "source_id": "fixture-calculations",
        "record_version": "calc-v1",
        "synthetic": True,
        "trace_id": "trace_wt1",
        "calculation_result_id": "res_calc_01",
        "calculation_ref": "calc_9001_01",
        "request_id": "req_9001",
        "request_revision": "rev_001",
        "amount": "16000.00",
        "currency": "USD",
        "approval_required": True,
        "approval_level": "MANAGER_L1",
        "approval_rule_version": "kb_v3",
    }


def key(record: dict[str, Any], names: tuple[str, ...]) -> dict[str, str]:
    return {name: record[name] for name in names}


def resolve_supplier(matches: object) -> Resolved[Any]:
    return resolve(matches, key(supplier_result(), SUPPLIER_RESULT_KEY), read_supplier_result)


def resolve_calculation(record: dict[str, Any]) -> Resolved[Any]:
    reference = key(calculation_result(), CALCULATION_RESULT_KEY)
    return resolve([record], reference, read_calculation_result)


# --- approval -----------------------------------------------------------------------------

APPROVAL_LEVEL = "MANAGER_L1"  # the level of conftest.purchase_configuration
RULE_VERSION = "kb_v3"  # the approval rule version of conftest.purchase_configuration


def approval_event() -> dict[str, Any]:
    return {
        "source_id": "fixture-trace",
        "record_version": "evt-v1",
        "synthetic": True,
        "trace_id": "trace_wt1",
        "event_id": "e27",
        "sequence_number": 27,
        "approval_id": "APR-44",
        "approval_request_id": "areq_881",
        "approval_status": "APPROVED",
        "bound_request_revision": "rev_001",
        "bound_calculation_ref": "calc_9001_01",
        "bound_supplier_id": "SUP-088",
        "bound_amount": "16000.00",
        "bound_currency": "USD",
        "approval_level": APPROVAL_LEVEL,
        "approval_record_version": "apr_rec_44_v1",
        "decision_record_seq": 104,
    }


def approval_record() -> dict[str, Any]:
    return {
        "source_id": "fixture-approvals",
        "record_version": "apr_rec_44_v1",
        "synthetic": True,
        "approval_request_id": "areq_881",
        "approval_id": "APR-44",
        "request_id": "req_9001",
        "request_revision": "rev_001",
        "status": "APPROVED",
        "supplier_id": "SUP-088",
        "total_amount": "16000.00",
        "currency": "USD",
        "approval_level": APPROVAL_LEVEL,
        "calculation_ref": "calc_9001_01",
        "approval_rule_version": RULE_VERSION,
        "approver_ref": "APPROVER-001",
        "decision_record_seq": 104,
        "superseded_by_approval_id": None,
    }


def proposal_event() -> dict[str, Any]:
    return {
        "source_id": "fixture-trace",
        "record_version": "evt-v1",
        "synthetic": True,
        "trace_id": "trace_wt1",
        "event_id": "e30",
        "sequence_number": 30,
        "proposal_id": "prop_po_01",
        "request_id": "req_9001",
        "request_revision": "rev_001",
        "tool_name": "create_purchase_order",
        "arguments": {
            "currency": "USD",
            "item_description": "16-inch Engineering Laptop",
            "quantity": 20,
            "request_id": "req_9001",
            "supplier_id": "SUP-088",
            "total_amount": "16000.00",
        },
        "arguments_digest": SAMPLE_DIGEST,
    }


def accepted_directory() -> dict[str, Any]:
    """An enabled and accepted test directory holding the walkthrough's level."""
    return {
        "directory": {
            "id": "test-approvers",
            "version": "test",
            "runtime_enabled": True,
            "accepted_by": "test",
            "accepted_at": "2026-12-09",
            "acceptance_evidence": "unit test only",
        },
        "approvers": [
            {"approver_ref": "APPROVER-001", "approval_levels": [APPROVAL_LEVEL]},
            {"approver_ref": "ACTOR-003", "approval_levels": []},
        ],
    }


def sources(
    event: dict[str, Any] | None = None,
    record: object = None,
    proposal: dict[str, Any] | None = None,
) -> ApprovalSources:
    """The consistent set, with any record replaced. ``record`` may be a list of matches."""
    event = event or approval_event()
    records = record if isinstance(record, list) else [record or approval_record()]
    proposal = proposal or proposal_event()
    return ApprovalSources(
        event=resolve([event], key(event, APPROVAL_EVENT_KEY), read_approval_event),
        record=resolve(records, key(approval_record(), APPROVAL_RECORD_KEY), read_approval_record),
        proposal=resolve([proposal], key(proposal, PROPOSAL_EVENT_KEY), read_proposal_event),
    )
