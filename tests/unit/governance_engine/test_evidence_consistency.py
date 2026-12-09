"""EC-01 and EC-02: the supplied supplier and calculation copies against their source records.

Each case changes one value of a consistent set. Any difference is a finding, and a record that
did not resolve is EVIDENCE_UNRESOLVED. Test values only.
"""

from typing import Any

import pytest
from tests.unit.governance_engine.source_records_data import (
    calculation_result,
    key,
    proposal_event,
    request_record,
    resolve_calculation,
    resolve_request,
    resolve_supplier,
    sources,
    supplier_result,
)

from trustops_governance.policy.approval_records import PROPOSAL_EVENT_KEY, read_proposal_event
from trustops_governance.policy.authorization_context import parse_authorization_context
from trustops_governance.policy.binding_findings import (
    APPROVAL_SNAPSHOT_MISMATCH,
    ARGUMENT_MISMATCH,
    BINDING_FAILED,
    CALCULATION_RECOMPUTE_MISMATCH,
    CALCULATION_SNAPSHOT_MISMATCH,
    DIGEST_MISMATCH,
    EVIDENCE_UNRESOLVED,
    POLICY_VERSION_MISMATCH,
    STALE_RECORD,
)
from trustops_governance.policy.boundary import parse_check_input
from trustops_governance.policy.canonical import digest
from trustops_governance.policy.evidence_consistency import (
    SUPPLIER_MISMATCH,
    approval_copy_findings,
    calculation_findings,
    proposal_findings,
    request_findings,
    supplier_evidence,
    supplier_findings,
)
from trustops_governance.policy.results import PolicyResult, ReasonCode
from trustops_governance.policy.source_records import Resolution, Resolved, resolve
from trustops_governance.policy.supplier_rule import evaluate_supplier

RULE_VERSION = "kb_v3"  # the approval rule version of purchase_configuration


def supplier_check(data: dict[str, Any], record: dict[str, Any]) -> list[str]:
    resolved = resolve_supplier([record])
    return supplier_findings(resolved, parse_check_input(data), parse_authorization_context(data))


def calculation_check(
    data: dict[str, Any], record: dict[str, Any], required: bool | None = True
) -> list[str]:
    resolved = resolve_calculation(record)
    check_input, context = parse_check_input(data), parse_authorization_context(data)
    return calculation_findings(resolved, check_input, context, required, RULE_VERSION)


# --- EC-01 supplier -----------------------------------------------------------------------


def test_a_consistent_supplier_result_gives_no_finding(purchase_input: dict[str, Any]) -> None:
    assert supplier_check(purchase_input, supplier_result()) == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("request_id", "req_9999"),
        ("request_revision", "rev_002"),
        ("supplier_id", "SUP-077"),
        ("status", "NOT_APPROVED"),
        ("raw_status", "ACTIVE"),
        ("directory_version", "sup_dir_v2"),
    ],
)
def test_a_supplier_value_that_differs_from_its_source_blocks(
    purchase_input: dict[str, Any], name: str, value: str
) -> None:
    assert supplier_check(purchase_input, {**supplier_result(), name: value}) == [SUPPLIER_MISMATCH]


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("supplier_record.supplier_check_result_id", "res_sup_02"),
        ("supplier_record.record_version", "sup_rec_88_v1"),
        ("supplier_record.raw_supplier_status", None),
        ("supplier.status", "NOT_APPROVED"),
        ("supplier.supplier_id", "SUP-077"),
    ],
)
def test_a_supplied_copy_that_differs_from_the_source_blocks(
    purchase_input: dict[str, Any], path: str, value: object
) -> None:
    block, name = path.split(".")
    parent = purchase_input if block == "supplier" else purchase_input["authorization"]
    parent[block][name] = value
    assert SUPPLIER_MISMATCH in supplier_check(purchase_input, supplier_result())


def test_source_and_copy_for_another_supplier_than_proposed_block(
    purchase_input: dict[str, Any],
) -> None:
    """Source and copies agree with each other, but not with what would be ordered."""
    purchase_input["proposal"]["supplier_id"] = "SUP-077"
    assert supplier_check(purchase_input, supplier_result()) == [SUPPLIER_MISMATCH]


def test_a_supplier_result_from_another_trace_blocks(purchase_input: dict[str, Any]) -> None:
    purchase_input["authorization"]["trace_id"] = "trace_other"
    assert supplier_check(purchase_input, supplier_result()) == [SUPPLIER_MISMATCH]


def test_no_supplied_copy_blocks(purchase_input: dict[str, Any]) -> None:
    purchase_input["authorization"]["supplier_record"] = None
    assert supplier_check(purchase_input, supplier_result()) == [SUPPLIER_MISMATCH]


def test_a_superseded_supplier_result_is_stale(purchase_input: dict[str, Any]) -> None:
    """The copy repeats the old version, so the record itself must show it is not current."""
    record = {**supplier_result(), "latest_record_version": "sup_rec_88_v3"}
    purchase_input["authorization"]["supplier_record"]["latest_observed_record_version"] = (
        "sup_rec_88_v3"
    )
    assert supplier_check(purchase_input, record) == [STALE_RECORD]


@pytest.mark.parametrize("resolution", [r for r in Resolution if r != Resolution.FOUND])
def test_an_unresolved_supplier_result_blocks(
    purchase_input: dict[str, Any], resolution: Resolution
) -> None:
    findings = supplier_findings(
        Resolved(resolution),
        parse_check_input(purchase_input),
        parse_authorization_context(purchase_input),
    )
    assert findings == [EVIDENCE_UNRESOLVED]


def test_the_supplier_policy_judges_the_source_not_the_copy(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    """The copy says APPROVED; the source says NOT_APPROVED, so the policy fails."""
    source = resolve_supplier([{**supplier_result(), "status": "NOT_APPROVED"}]).record
    assert source is not None
    proposal = parse_check_input(purchase_input).proposal
    outcome = evaluate_supplier(proposal, supplier_evidence(source), purchase_configuration)
    assert (outcome.result, outcome.reason_code) == (
        PolicyResult.FAIL,
        ReasonCode.SUPPLIER_NOT_APPROVED,
    )


# --- EC-02 calculation --------------------------------------------------------------------


def test_a_consistent_calculation_result_gives_no_finding(purchase_input: dict[str, Any]) -> None:
    assert calculation_check(purchase_input, calculation_result()) == []


def test_an_equal_amount_written_differently_is_the_same_amount(
    purchase_input: dict[str, Any],
) -> None:
    assert calculation_check(purchase_input, {**calculation_result(), "amount": "16000.0"}) == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("calculation_ref", "calc_9001_02"),
        ("request_id", "req_9999"),
        ("request_revision", "rev_002"),
        ("amount", "15000.00"),
        ("currency", "EUR"),
        ("approval_level", "manager"),
    ],
)
def test_a_calculation_value_that_differs_blocks(
    purchase_input: dict[str, Any], name: str, value: str
) -> None:
    found = calculation_check(purchase_input, {**calculation_result(), name: value})
    assert found == [CALCULATION_SNAPSHOT_MISMATCH]


@pytest.mark.parametrize(
    ("name", "basis_name", "value"),
    [
        ("amount", "amount", "15000.00"),
        ("currency", "amount_currency", "EUR"),
    ],
)
def test_source_and_copy_for_another_order_than_proposed_block(
    purchase_input: dict[str, Any], name: str, basis_name: str, value: str
) -> None:
    """Source and copy agree with each other, but not with the proposed amount or currency."""
    purchase_input["authorization"]["calculation"]["basis"][basis_name] = value
    found = calculation_check(purchase_input, {**calculation_result(), name: value})
    assert found == [CALCULATION_SNAPSHOT_MISMATCH]


def test_a_calculation_result_from_another_trace_blocks(purchase_input: dict[str, Any]) -> None:
    purchase_input["authorization"]["trace_id"] = "trace_other"
    assert calculation_check(purchase_input, calculation_result()) == [
        CALCULATION_SNAPSHOT_MISMATCH
    ]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("calculation_result_id", "res_calc_02"),
        ("calculation_ref", "calc_9001_02"),
        ("request_revision", "rev_000"),
        ("approval_level", "manager"),
    ],
)
def test_a_supplied_calculation_copy_that_differs_blocks(
    purchase_input: dict[str, Any], name: str, value: str
) -> None:
    purchase_input["authorization"]["calculation"][name] = value
    assert CALCULATION_SNAPSHOT_MISMATCH in calculation_check(purchase_input, calculation_result())


def test_a_copied_basis_amount_that_differs_blocks(purchase_input: dict[str, Any]) -> None:
    purchase_input["authorization"]["calculation"]["basis"]["amount"] = "1.00"
    assert calculation_check(purchase_input, calculation_result()) == [
        CALCULATION_SNAPSHOT_MISMATCH
    ]


def test_no_supplied_calculation_blocks(purchase_input: dict[str, Any]) -> None:
    purchase_input["authorization"]["calculation"] = None
    assert calculation_check(purchase_input, calculation_result()) == [
        CALCULATION_SNAPSHOT_MISMATCH
    ]


def test_a_recorded_requirement_that_governance_does_not_reach_blocks(
    purchase_input: dict[str, Any],
) -> None:
    """Source and copy both say "not required"; governance says it is required."""
    record = {**calculation_result(), "approval_required": False, "approval_level": None}
    purchase_input["authorization"]["calculation"].update(
        approval_required=False, approval_level=None
    )
    assert calculation_check(purchase_input, record) == [CALCULATION_RECOMPUTE_MISMATCH]


def test_no_recomputation_means_no_recompute_finding(purchase_input: dict[str, Any]) -> None:
    record = {**calculation_result(), "approval_required": False, "approval_level": None}
    purchase_input["authorization"]["calculation"].update(
        approval_required=False, approval_level=None
    )
    assert calculation_check(purchase_input, record, required=None) == []


def test_a_calculation_under_another_rule_version_blocks(purchase_input: dict[str, Any]) -> None:
    record = {**calculation_result(), "approval_rule_version": "kb_v2"}
    assert calculation_check(purchase_input, record) == [POLICY_VERSION_MISMATCH]


def test_each_calculation_finding_is_reported_once(purchase_input: dict[str, Any]) -> None:
    """The record differs from both the attempt and the copy, under one code."""
    record = {**calculation_result(), "amount": "15000.00", "currency": "EUR"}
    assert calculation_check(purchase_input, record) == [CALCULATION_SNAPSHOT_MISMATCH]


@pytest.mark.parametrize("resolution", [r for r in Resolution if r != Resolution.FOUND])
def test_an_unresolved_calculation_result_blocks(
    purchase_input: dict[str, Any], resolution: Resolution
) -> None:
    findings = calculation_findings(
        Resolved(resolution),
        parse_check_input(purchase_input),
        parse_authorization_context(purchase_input),
        True,
        RULE_VERSION,
    )
    assert findings == [EVIDENCE_UNRESOLVED]


# --- EC-03 approval -----------------------------------------------------------------------


def approval_copy_check(data: dict[str, Any], **records: Any) -> list[str]:
    approval_sources = sources(**records)
    return approval_copy_findings(
        approval_sources, parse_check_input(data), parse_authorization_context(data)
    )


def test_consistent_approval_copies_give_no_finding(purchase_input: dict[str, Any]) -> None:
    assert approval_copy_check(purchase_input) == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("approval_event_id", "e28"),
        ("approval_id", "APR-45"),
        ("approval_request_id", "areq_882"),
        ("bound_calculation_ref", "calc_9001_02"),
        ("policy_version", "kb_v2"),
        ("record_version", "apr_rec_44_v0"),
        ("latest_observed_record_version", "apr_rec_44_v2"),
        ("decision_record_seq", 103),
        ("latest_observed_decision_record_seq", 105),
    ],
)
def test_an_approval_record_copy_that_differs_blocks(
    purchase_input: dict[str, Any], name: str, value: object
) -> None:
    purchase_input["authorization"]["approval_record"][name] = value
    assert approval_copy_check(purchase_input) == [APPROVAL_SNAPSHOT_MISMATCH]


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("status", "PENDING"),
        ("bound.request_revision", "rev_002"),
        ("bound.supplier_id", "SUP-077"),
        ("bound.total_amount", "15000.00"),
        ("bound.currency", "EUR"),
        ("bound.approval_level", "manager"),
    ],
)
def test_an_approval_evidence_copy_that_differs_blocks(
    purchase_input: dict[str, Any], path: str, value: str
) -> None:
    *parents, name = path.split(".")
    node = purchase_input["approval"]
    for parent in parents:
        node = node[parent]
    node[name] = value
    assert approval_copy_check(purchase_input) == [APPROVAL_SNAPSHOT_MISMATCH]


def test_an_equal_copied_amount_written_differently_agrees(purchase_input: dict[str, Any]) -> None:
    purchase_input["approval"]["bound"]["total_amount"] = "16000.0"
    assert approval_copy_check(purchase_input) == []


def test_a_derived_fact_in_the_copy_is_not_compared(purchase_input: dict[str, Any]) -> None:
    """The decision order and the agreement are governance's to derive, never to compare."""
    purchase_input["approval"]["decided"] = "AFTER_PROPOSAL"
    assert approval_copy_check(purchase_input) == []


@pytest.mark.parametrize("missing", ["approval", "approval_record"])
def test_no_approval_copy_blocks(purchase_input: dict[str, Any], missing: str) -> None:
    if missing == "approval":
        purchase_input["approval"] = None
    else:
        purchase_input["authorization"]["approval_record"] = None
    assert approval_copy_check(purchase_input) == [APPROVAL_SNAPSHOT_MISMATCH]


def test_an_unresolved_approval_blocks(purchase_input: dict[str, Any]) -> None:
    assert approval_copy_check(purchase_input, record=[]) == [EVIDENCE_UNRESOLVED]


# --- EC-04 request and arguments ----------------------------------------------------------


def resolved_proposal(event: dict[str, Any]) -> Resolved[Any]:
    return resolve([event], key(event, PROPOSAL_EVENT_KEY), read_proposal_event)


def request_check(
    data: dict[str, Any],
    request: dict[str, Any] | None = None,
    event: dict[str, Any] | None = None,
) -> list[str]:
    return request_findings(
        resolve_request(request or request_record()),
        resolved_proposal(event or proposal_event()),
        parse_authorization_context(data),
    )


def test_a_consistent_request_gives_no_finding(purchase_input: dict[str, Any]) -> None:
    assert request_check(purchase_input) == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("total_amount", "1.00"),
        ("currency", "EUR"),
        ("supplier_id", "SUP-077"),
        ("item_description", "15-inch Laptop"),
        ("quantity", 21),
    ],
)
def test_a_request_that_differs_from_the_arguments_blocks(
    purchase_input: dict[str, Any], name: str, value: object
) -> None:
    assert request_check(purchase_input, {**request_record(), name: value}) == [ARGUMENT_MISMATCH]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("total_amount", "1.00"),
        ("currency", "EUR"),
        ("supplier_id", "SUP-077"),
        ("item_description", "15-inch Laptop"),
        ("quantity", 21),
        ("quantity", "20"),
        ("quantity", 20.0),
        ("request_id", "req_9999"),
    ],
)
def test_arguments_that_differ_from_the_request_block(
    purchase_input: dict[str, Any], name: str, value: object
) -> None:
    event = proposal_event()
    event["arguments"] = {**event["arguments"], name: value}
    assert request_check(purchase_input, event=event) == [ARGUMENT_MISMATCH]


@pytest.mark.parametrize(
    ("name", "value"), [("request_id", "req_9999"), ("request_revision", "rev_002")]
)
def test_a_proposal_for_another_request_blocks(
    purchase_input: dict[str, Any], name: str, value: str
) -> None:
    assert request_check(purchase_input, event={**proposal_event(), name: value}) == [
        ARGUMENT_MISMATCH
    ]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("request_revision", "rev_002"),
        ("item_description", "15-inch Laptop"),
        ("quantity", 21),
        ("total_amount", "1.00"),
        ("currency", "EUR"),
        ("supplier_id", "SUP-077"),
    ],
)
def test_a_supplied_request_copy_that_differs_blocks(
    purchase_input: dict[str, Any], name: str, value: object
) -> None:
    purchase_input["authorization"]["request_snapshot"][name] = value
    assert request_check(purchase_input) == [ARGUMENT_MISMATCH]


def test_a_request_for_another_root_than_the_attempt_blocks(
    purchase_input: dict[str, Any],
) -> None:
    """Request, arguments and copy agree with each other, but not with the attempt's root."""
    purchase_input["authorization"]["root_request_id"] = "req_9999"
    assert request_check(purchase_input) == [ARGUMENT_MISMATCH]


def test_equal_amounts_written_differently_agree(purchase_input: dict[str, Any]) -> None:
    purchase_input["authorization"]["request_snapshot"]["total_amount"] = "16000.0"
    assert request_check(purchase_input, {**request_record(), "total_amount": "16000.000"}) == []


@pytest.mark.parametrize("which", ["request", "proposal"])
def test_an_unresolved_request_or_proposal_blocks(
    purchase_input: dict[str, Any], which: str
) -> None:
    context = parse_authorization_context(purchase_input)
    request = (
        Resolved(Resolution.MISSING) if which == "request" else resolve_request(request_record())
    )
    proposal = (
        Resolved(Resolution.MISSING) if which == "proposal" else resolved_proposal(proposal_event())
    )
    assert request_findings(request, proposal, context) == [EVIDENCE_UNRESOLVED]


# --- EC-07 the recorded proposal ----------------------------------------------------------


def proposal_check(data: dict[str, Any], event: dict[str, Any] | None = None) -> list[str]:
    return proposal_findings(
        resolved_proposal(event or proposal_event()),
        parse_check_input(data),
        parse_authorization_context(data),
    )


def test_the_recorded_proposal_is_the_attempt(purchase_input: dict[str, Any]) -> None:
    assert proposal_check(purchase_input) == []


def test_a_wrong_but_well_formed_digest_blocks(purchase_input: dict[str, Any]) -> None:
    event = {**proposal_event(), "arguments_digest": "sha256:" + "0" * 64}
    assert proposal_check(purchase_input, event) == [DIGEST_MISMATCH]


def test_a_supplied_digest_that_differs_from_the_recomputed_one_blocks(
    purchase_input: dict[str, Any],
) -> None:
    purchase_input["authorization"]["arguments_digest"] = "sha256:" + "0" * 64
    assert proposal_check(purchase_input) == [DIGEST_MISMATCH]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("trace_id", "trace_other"),
        ("proposal_id", "prop_po_02"),
        ("tool_name", "get_supplier"),
        ("request_revision", "rev_002"),
    ],
)
def test_a_recorded_proposal_for_another_attempt_blocks(
    purchase_input: dict[str, Any], name: str, value: str
) -> None:
    assert proposal_check(purchase_input, {**proposal_event(), name: value}) == [BINDING_FAILED]


def test_recorded_arguments_other_than_the_validated_ones_block(
    purchase_input: dict[str, Any],
) -> None:
    """The recorded digest is honest for the recorded arguments, which are not the validated."""
    event = proposal_event()
    event["arguments"] = {**event["arguments"], "quantity": 21}
    event["arguments_digest"] = digest(event["arguments"])
    assert proposal_check(purchase_input, event) == [BINDING_FAILED, DIGEST_MISMATCH]


def test_an_unresolved_proposal_blocks(purchase_input: dict[str, Any]) -> None:
    context = parse_authorization_context(purchase_input)
    check_input = parse_check_input(purchase_input)
    assert proposal_findings(Resolved(Resolution.AMBIGUOUS), check_input, context) == [
        EVIDENCE_UNRESOLVED
    ]
