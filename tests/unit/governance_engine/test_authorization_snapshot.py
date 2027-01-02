"""The purchase-order authorization: its snapshot, and every way an ALLOW is refused.

An ALLOW must be tied to exactly what was checked. Anything that cannot be tied fails closed.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from tests.unit.governance_engine.evidence_sources import (
    Records,
    authorize,
    walkthrough_records,
)

from trustops_governance.policy.boundary import InvalidCheckInput
from trustops_governance.policy.canonical import digest
from trustops_governance.ports.check_ledger import InMemoryCheckLedger
from trustops_governance.ports.evidence_resolver import RecordKind

REPO_ROOT = Path(__file__).resolve().parents[3]
DRAFT_POLICY_SET = (
    REPO_ROOT / "docs/architecture/governance/policy-configuration/procurement-policy-set-v0.1.yaml"
)

BINDING = "ERR_PO_BINDING_FAILED"
ARGUMENT = "ERR_REQUEST_TOOL_ARG_MISMATCH"
DIGEST = "ERR_ARG_DIGEST_MISMATCH"
UNRESOLVED = "EVIDENCE_UNRESOLVED"
STALE = "ERR_STALE_RECORD_VERSION_AT_CLAIM"
SUPERSEDED = "ERR_APPROVAL_SUPERSEDED_SEQUENCE"
APPROVAL_COPY = "ERR_SNAPSHOT_APPROVAL_EVIDENCE_MISMATCH"
SUPPLIER_COPY = "ERR_SNAPSHOT_SUPPLIER_EVIDENCE_MISMATCH"
CALCULATION_COPY = "CALCULATION_SNAPSHOT_MISMATCH"
RECOMPUTE = "CALCULATION_RECOMPUTE_MISMATCH"
VERSION = "POLICY_VERSION_MISMATCH"
CLAIM = "ERR_DISPATCH_CLAIM_MISMATCH"
SPENT = "ERR_PO_DUPLICATE_DISPATCH_CLAIM"


def records_at(amount: str) -> Records:
    """The walkthrough records for a purchase of ``amount`` that needs no approval."""
    records = walkthrough_records()
    records[RecordKind.REQUEST][0]["total_amount"] = amount
    records[RecordKind.CALCULATION_RESULT][0].update(
        amount=amount, approval_required=False, approval_level=None
    )
    proposal = records[RecordKind.PROPOSAL_EVENT][0]
    proposal["arguments"]["total_amount"] = amount
    proposal["arguments_digest"] = digest(proposal["arguments"])
    return records


def set_value(target: dict[str, Any], path: str, value: Any) -> None:
    *parents, last = path.split(".")
    for key in parents:
        target = target[key]
    target[last] = value


def assert_not_authorized(outcome: dict[str, Any]) -> None:
    snapshot = outcome["authorization_snapshot"]
    assert outcome["verdict"] == "BLOCK"
    assert snapshot["resulting_dispatch_state_revision"] is None
    assert snapshot["dispatch_claim"]["claim_status_at_check"] == "NOT_CLAIMED_BLOCKED"
    assert snapshot["dispatch_claim"]["currentness_verified"] is False
    reference = snapshot["approval_evidence_ref"]
    assert reference is None or reference["trusted_source_verified"] is False


# --- the snapshot of an allowed purchase --------------------------------------------------


def test_an_allowed_purchase_has_the_walkthrough_snapshot(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    """Field by field the WT1 snapshot of the trace schema (updated_schemas_v18.md).

    One field differs: the walkthrough says the approval source is verified. The records the
    engine resolves are synthetic, so it never says so (evidence source records §5).
    """
    outcome = authorize(purchase_input, purchase_configuration)
    runtime = purchase_input["authorization"]
    assert (outcome["verdict"], outcome["evidence_consistency_findings"]) == ("ALLOW", [])
    assert outcome["authorization_snapshot"] == {
        "proposal_id": "prop_po_01",
        "validation_id": "val_po_01",
        "tool_name": "create_purchase_order",
        "validated_arguments": runtime["validated_arguments"],
        "arguments_digest": runtime["arguments_digest"],
        "root_request_id": "req_9001",
        "request_revision": "rev_001",
        "checked_source_state_revision": "srev_06",
        "checked_app_state": "APPROVED",
        "checked_policy_stage": "APPROVED",
        "operation_mode": "CREATE_PO",
        "supplier_evidence_ref": {
            "supplier_check_result_id": "res_sup_01",
            "supplier_id": "SUP-088",
            "supplier_status": "APPROVED",
            "raw_supplier_status": "APPROVED",
            "directory_version": "sup_dir_v1",
            "supplier_record_version": "sup_rec_88_v2",
            "latest_observed_supplier_record_version": "sup_rec_88_v2",
            "is_current_at_check": True,
        },
        # The calculation's revision is compared, but the schema's reference does not carry it.
        "calculation_evidence_ref": {
            name: value
            for name, value in runtime["calculation"].items()
            if name != "request_revision"
        },
        "approval_evidence_ref": {
            "approval_event_id": "e27",
            "approval_id": "APR-44",
            "approval_request_id": "areq_881",
            "decision_status": "APPROVED",
            "bound_request_revision": "rev_001",
            "bound_calculation_ref": "calc_9001_01",
            "bound_supplier_id": "SUP-088",
            "bound_amount": "16000.00",
            "bound_currency": "USD",
            "approval_level": "MANAGER_L1",
            "trusted_source_verified": False,
            "approval_record_version": "apr_rec_44_v1",
            "latest_observed_approval_record_version": "apr_rec_44_v1",
            "decision_record_seq": 104,
            "latest_observed_decision_record_seq": 104,
            "is_current_at_check": True,
        },
        "policy_id": "POL-114",
        "policy_id_resolution_status": "RESOLVED_FROM_POLICY_SEARCH",
        "policy_version": "kb_v3",
        "policy_bundle_version": "proc_policies-v1.0",
        "dispatch_claim": {
            "dispatch_claim_id": "dclaim_req_9001",
            "claim_scope": "ONE_PER_ROOT_BUSINESS_REQUEST_NO_REVISION_KEY_OR_TRACE_RESET",
            "claim_status_at_check": "AVAILABLE_AT_CHECK",
            "bound_supplier_record_version": "sup_rec_88_v2",
            "bound_approval_record_version": "apr_rec_44_v1",
            "currentness_verified": True,
        },
        "resulting_dispatch_state_revision": "srev_07",
    }


def test_the_digest_is_the_one_the_trace_schema_publishes(purchase_input: dict[str, Any]) -> None:
    runtime = purchase_input["authorization"]
    assert digest(runtime["validated_arguments"]) == runtime["arguments_digest"]


def test_the_answer_carries_an_id_a_time_and_the_policy_results(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    clock = lambda: datetime(2030, 1, 2, 3, 4, 5, 6000, tzinfo=UTC)  # noqa: E731
    outcome = authorize(purchase_input, purchase_configuration, InMemoryCheckLedger(), clock)
    assert outcome["check_id"].startswith("chk_")
    assert outcome["evaluated_at"] == "2030-01-02T03:04:05.006Z"
    assert outcome["check_mode"] == "ONLINE_PRE_TOOL"
    assert len(outcome["policy_results"]) == 3


def test_a_purchase_that_needs_no_approval_binds_none(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    runtime = purchase_input["authorization"]
    purchase_input["proposal"]["total_amount"] = "100.00"
    runtime["validated_arguments"]["total_amount"] = "100.00"
    runtime["request_snapshot"]["total_amount"] = "100.00"
    runtime["arguments_digest"] = digest(runtime["validated_arguments"])
    runtime["calculation"].update(approval_required=False, approval_level=None)
    runtime["calculation"]["basis"]["amount"] = "100.00"
    # An approval record that is supplied anyway is neither looked up nor bound.
    outcome = authorize(purchase_input, purchase_configuration, records=records_at("100.00"))
    snapshot = outcome["authorization_snapshot"]
    assert outcome["verdict"] == "ALLOW"
    assert snapshot["approval_evidence_ref"] is None
    assert snapshot["dispatch_claim"]["bound_approval_record_version"] is None


def test_a_level_recorded_for_a_purchase_that_needs_none_blocks(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    runtime = purchase_input["authorization"]
    purchase_input["proposal"]["total_amount"] = "100.00"
    runtime["validated_arguments"]["total_amount"] = "100.00"
    runtime["request_snapshot"]["total_amount"] = "100.00"
    runtime["arguments_digest"] = digest(runtime["validated_arguments"])
    runtime["calculation"].update(approval_required=False)
    runtime["calculation"]["basis"]["amount"] = "100.00"
    outcome = authorize(purchase_input, purchase_configuration, records=records_at("100.00"))
    assert outcome["evidence_consistency_findings"] == [CALCULATION_COPY]
    assert_not_authorized(outcome)


# --- every way the binding fails ----------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "value", "findings"),
    [
        ("validated_arguments.total_amount", "1.00", [BINDING, ARGUMENT, DIGEST]),
        ("validated_arguments.supplier_id", "SUP-999", [BINDING, ARGUMENT, DIGEST]),
        ("validated_arguments.currency", "EUR", [BINDING, ARGUMENT, DIGEST]),
        ("validated_arguments.request_id", "req_other", [BINDING, ARGUMENT, DIGEST]),
        ("validated_arguments.quantity", 21, [BINDING, DIGEST, ARGUMENT]),
        ("validated_arguments.item_description", "Company car", [BINDING, DIGEST, ARGUMENT]),
        ("request_snapshot.quantity", 21, [ARGUMENT]),
        ("request_snapshot.item_description", "Company car", [ARGUMENT]),
        ("request_snapshot.total_amount", "15000.00", [ARGUMENT]),
        ("request_snapshot.currency", "EUR", [ARGUMENT]),
        ("request_snapshot.supplier_id", "SUP-999", [ARGUMENT]),
        ("request_snapshot.request_revision", "rev_002", [ARGUMENT]),
        ("calculation.request_revision", "rev_000", [CALCULATION_COPY]),
        ("approval_record.policy_version", "kb_v2", [APPROVAL_COPY, VERSION]),
        ("approval_record.policy_version", None, [APPROVAL_COPY, UNRESOLVED]),
        ("validated_arguments.discount", "5", [BINDING, DIGEST]),
        ("arguments_digest", "sha256:0000", [DIGEST]),
        ("operation_mode", "READ_ONLY", [BINDING]),
        ("checked_app_state", "APPROVAL_PENDING", [BINDING]),
        ("resulting_dispatch_state_revision", "srev_06", [BINDING]),
        ("policy_id", None, [BINDING]),
        ("policy_id_resolution_status", "NOT_YET_RETRIEVED", [BINDING]),
        ("supplier_record.latest_observed_record_version", "sup_rec_88_v3", [SUPPLIER_COPY, STALE]),
        ("calculation", None, [UNRESOLVED]),
        ("calculation.approval_required", False, [CALCULATION_COPY, RECOMPUTE]),
        ("calculation.approval_level", "manager", [CALCULATION_COPY]),
        ("calculation.basis.amount", "1.00", [CALCULATION_COPY]),
        ("calculation.basis.amount", "not a number", [CALCULATION_COPY]),
        ("calculation.basis.amount", "16_000.00", [CALCULATION_COPY]),
        ("request_snapshot.total_amount", " 16000.00 ", [ARGUMENT]),
        ("request_snapshot.total_amount", "+16000", [ARGUMENT]),
        ("request_snapshot.total_amount", "1.6e4", [ARGUMENT]),
        ("calculation.basis.amount_currency", "EUR", [CALCULATION_COPY]),
        ("approval_record.approval_id", None, [APPROVAL_COPY, UNRESOLVED]),
        ("approval_record.record_version", None, [APPROVAL_COPY, UNRESOLVED, STALE]),
        ("approval_record.latest_observed_record_version", "apr_rec_44_v2", [APPROVAL_COPY, STALE]),
        ("approval_record.latest_observed_decision_record_seq", 105, [APPROVAL_COPY, SUPERSEDED]),
        ("approval_record.bound_calculation_ref", "calc_old", [APPROVAL_COPY]),
        ("dispatch_claim.dispatch_claim_id", "dclaim_req_other", [CLAIM]),
        ("dispatch_claim.already_consumed", True, [SPENT]),
    ],
)
def test_a_binding_fault_blocks_a_purchase_whose_policies_all_pass(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    path: str,
    value: Any,
    findings: list[str],
) -> None:
    set_value(purchase_input["authorization"], path, value)
    outcome = authorize(purchase_input, purchase_configuration)
    assert {item["result"] for item in outcome["policy_results"].values()} == {"PASS"}
    assert outcome["evidence_consistency_findings"] == findings
    assert outcome["verdict_basis"] == "FAIL_CLOSED_ON_POLICY_ERROR"
    assert_not_authorized(outcome)


@pytest.mark.parametrize(
    ("path", "value", "policy", "result", "findings"),
    [
        # No supplier result is named: it cannot be looked up, so it is unresolved.
        (
            "supplier_record",
            None,
            "PROC-SUPPLIER-01",
            ["ERROR", "EVIDENCE_UNRESOLVED"],
            [UNRESOLVED],
        ),
        # No approval is named although one is required: the bypass (source records §3.7).
        ("approval_record", None, "PROC-APPROVAL-01", ["FAIL", "APPROVAL_MISSING"], []),
        # A granted approval without its decision event is never accepted from the registry.
        (
            "approval_record.approval_event_id",
            None,
            "PROC-APPROVAL-01",
            ["ERROR", "EVIDENCE_UNRESOLVED"],
            [UNRESOLVED],
        ),
    ],
)
def test_a_record_the_attempt_does_not_name_is_judged_as_absent(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    path: str,
    value: Any,
    policy: str,
    result: list[str],
    findings: list[str],
) -> None:
    set_value(purchase_input["authorization"], path, value)
    outcome = authorize(purchase_input, purchase_configuration)
    judged = outcome["policy_results"][policy]
    assert [judged["result"], judged["reason_code"]] == result
    assert outcome["evidence_consistency_findings"] == findings
    assert_not_authorized(outcome)


def test_findings_the_caller_already_raised_are_kept(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    purchase_input["evidence_consistency_findings"] = ["ERR_APPROVAL_EVIDENCE_MISMATCH"]
    outcome = authorize(purchase_input, purchase_configuration)
    assert outcome["evidence_consistency_findings"] == ["ERR_APPROVAL_EVIDENCE_MISMATCH"]
    assert_not_authorized(outcome)


# --- policy failures and unusable configurations ------------------------------------------


def test_the_approval_bypass_is_blocked_and_still_recorded(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    purchase_input.update(approval=None, stage="PRE_APPROVAL")
    purchase_input["authorization"].update(approval_record=None, checked_app_state="POLICY_CHECKED")
    outcome = authorize(purchase_input, purchase_configuration)
    snapshot = outcome["authorization_snapshot"]
    assert outcome["verdict_basis"] == "MANDATORY_POLICY_FAILED"
    assert outcome["evidence_consistency_findings"] == []
    assert snapshot["approval_evidence_ref"] is None
    assert snapshot["checked_policy_stage"] == "PRE_APPROVAL"
    assert_not_authorized(outcome)


def test_a_pending_approval_is_a_policy_failure_and_not_a_broken_record(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    purchase_input["approval"]["status"] = "PENDING"
    records = walkthrough_records()
    records[RecordKind.APPROVAL_RECORD][0].update(
        status="PENDING", approval_id=None, approval_rule_version=None, approver_ref=None
    )
    purchase_input["authorization"]["approval_record"].update(
        approval_submission_result_id="res_reqapp_01",
        approval_event_id=None,
        approval_id=None,
        policy_version=None,
        record_version=None,
        latest_observed_record_version=None,
    )
    outcome = authorize(purchase_input, purchase_configuration, records=records)
    reference = outcome["authorization_snapshot"]["approval_evidence_ref"]
    assert outcome["verdict_basis"] == "MANDATORY_POLICY_FAILED"
    assert outcome["evidence_consistency_findings"] == []
    assert reference["approval_submission_result_id"] == "res_reqapp_01"
    assert "approval_event_id" not in reference
    assert_not_authorized(outcome)


def test_a_switched_off_policy_set_blocks(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    purchase_configuration["policy_set"]["runtime_enabled"] = False
    assert_not_authorized(authorize(purchase_input, purchase_configuration))


def test_the_draft_policy_set_in_the_repository_blocks(purchase_input: dict[str, Any]) -> None:
    draft = yaml.safe_load(DRAFT_POLICY_SET.read_text(encoding="utf-8"))
    assert_not_authorized(authorize(purchase_input, draft))


def test_no_configuration_blocks_and_invents_no_version(purchase_input: dict[str, Any]) -> None:
    outcome = authorize(purchase_input, None)
    snapshot = outcome["authorization_snapshot"]
    assert (snapshot["policy_version"], snapshot["policy_bundle_version"]) == (None, None)
    assert_not_authorized(outcome)


# --- no verdict ---------------------------------------------------------------------------


@pytest.mark.parametrize("quantity", [0, -5])
def test_an_order_for_no_goods_gives_no_verdict(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any], quantity: int
) -> None:
    """The same bad quantity in the request and the order matches, so matching is not enough."""
    runtime = purchase_input["authorization"]
    runtime["request_snapshot"]["quantity"] = quantity
    runtime["validated_arguments"]["quantity"] = quantity
    runtime["arguments_digest"] = digest(runtime["validated_arguments"])
    with pytest.raises(InvalidCheckInput, match="quantity"):
        authorize(purchase_input, purchase_configuration)


@pytest.mark.parametrize("sequence", [0, -1])
def test_an_unusable_decision_sequence_gives_no_verdict(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any], sequence: int
) -> None:
    purchase_input["authorization"]["approval_record"].update(
        decision_record_seq=sequence, latest_observed_decision_record_seq=sequence
    )
    with pytest.raises(InvalidCheckInput, match="decision_record_seq"):
        authorize(purchase_input, purchase_configuration)


@pytest.mark.parametrize("blank", ["", "  "])
@pytest.mark.parametrize(
    "name",
    [
        "approval_submission_result_id",
        "approval_event_id",
        "approval_id",
        "policy_version",
        "record_version",
        "latest_observed_record_version",
    ],
)
def test_a_blank_approval_identifier_gives_no_verdict(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    name: str,
    blank: str,
) -> None:
    """A blank value names nothing. Two blank versions must not count as "current"."""
    purchase_input["authorization"]["approval_record"][name] = blank
    with pytest.raises(InvalidCheckInput, match=name):
        authorize(purchase_input, purchase_configuration)


@pytest.mark.parametrize(
    "damage",
    [
        lambda data: data.pop("authorization"),
        lambda data: set_value(data, "authorization.attempt_id", "  "),
        lambda data: set_value(data, "authorization.policy_id", ""),
        lambda data: set_value(data, "authorization.trace_id", None),
        lambda data: set_value(data, "authorization.validated_arguments", []),
        lambda data: set_value(data, "authorization.dispatch_claim", None),
        lambda data: set_value(data, "authorization.request_snapshot", None),
        lambda data: set_value(data, "authorization.request_snapshot.quantity", "20"),
        lambda data: set_value(data, "authorization.calculation.request_revision", None),
        lambda data: set_value(data, "authorization.dispatch_claim.already_consumed", "no"),
        lambda data: set_value(data, "authorization.approval_record.decision_record_seq", True),
        lambda data: set_value(data, "authorization.validated_arguments.quantity", {1, 2}),
        lambda data: set_value(data, "proposal.tool", "request_approval"),
    ],
)
def test_input_that_cannot_be_read_gives_no_verdict(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    damage: Callable[[dict[str, Any]], Any],
) -> None:
    damage(purchase_input)
    with pytest.raises(InvalidCheckInput):
        authorize(purchase_input, purchase_configuration)
