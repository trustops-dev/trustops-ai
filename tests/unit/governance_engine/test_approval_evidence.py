"""Approval evidence derived from source records, judged by PROC-APPROVAL-01.

Each case is the consistent set with one change (evidence source records, section 7.2). The
application supplies none of the decision order, the agreement or the eligibility. Test values
only.
"""

from decimal import Decimal
from typing import Any

import pytest
from tests.unit.governance_engine.source_records_data import (
    RULE_VERSION,
    accepted_directory,
    approval_event,
    approval_record,
    proposal_event,
    sources,
)

from trustops_governance.policy.approval_evidence import (
    ApprovalSources,
    DerivedApproval,
    derive_approval,
)
from trustops_governance.policy.approval_rule import evaluate_approval
from trustops_governance.policy.binding_findings import (
    APPROVAL_SNAPSHOT_MISMATCH,
    EVIDENCE_UNRESOLVED,
    POLICY_VERSION_MISMATCH,
    STALE_RECORD,
    SUPERSEDED,
)
from trustops_governance.policy.boundary import parse_proposal
from trustops_governance.policy.results import PolicyResult, ReasonCode
from trustops_governance.policy.source_records import Resolution

PASS, FAIL, ERROR = PolicyResult.PASS, PolicyResult.FAIL, PolicyResult.ERROR


def derive(
    approval_sources: ApprovalSources, directory: dict[str, Any] | None = None
) -> DerivedApproval:
    return derive_approval(approval_sources, directory or accepted_directory(), RULE_VERSION)


def judge(
    derived: DerivedApproval, purchase_input: dict[str, Any], configuration: dict[str, Any]
) -> tuple[PolicyResult, ReasonCode | None]:
    """What PROC-APPROVAL-01 says on the derived evidence. Unresolved evidence is an error."""
    if derived.evidence is None:
        return ERROR, ReasonCode.EVIDENCE_UNRESOLVED
    proposal = parse_proposal(purchase_input)
    outcome = evaluate_approval(proposal, derived.evidence, configuration)
    return outcome.result, outcome.reason_code


@pytest.fixture
def check(purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]) -> Any:
    def run(derived: DerivedApproval) -> tuple[PolicyResult, ReasonCode | None]:
        return judge(derived, purchase_input, purchase_configuration)

    return run


# --- the consistent set -------------------------------------------------------------------


def test_the_consistent_set_passes(check: Any) -> None:
    derived = derive(sources())
    assert check(derived) == (PASS, ReasonCode.APPROVAL_VALID)
    assert (derived.findings, derived.diagnostic) == ((), None)


# --- the approver -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("approver", "diagnostic"),
    [("ACTOR-003", "APPROVER_LEVEL_NOT_HELD"), ("APPROVER-999", "APPROVER_UNREGISTERED")],
)
def test_an_approver_without_the_level_is_not_eligible(
    check: Any, approver: str, diagnostic: str
) -> None:
    derived = derive(sources(record={**approval_record(), "approver_ref": approver}))
    assert check(derived) == (FAIL, ReasonCode.APPROVER_NOT_ELIGIBLE)
    assert derived.diagnostic == diagnostic


def test_a_granted_approval_without_an_approver_is_unresolved(check: Any) -> None:
    derived = derive(sources(record={**approval_record(), "approver_ref": None}))
    assert check(derived) == (ERROR, ReasonCode.EVIDENCE_UNRESOLVED)
    assert derived.diagnostic == "EVIDENCE_UNREADABLE"


def test_an_unusable_directory_is_unresolved(check: Any) -> None:
    directory = accepted_directory()
    directory["directory"]["runtime_enabled"] = False
    derived = derive(sources(), directory)
    assert check(derived) == (ERROR, ReasonCode.EVIDENCE_UNRESOLVED)
    assert (derived.findings, derived.diagnostic) == (
        (EVIDENCE_UNRESOLVED,),
        "APPROVER_DIRECTORY_UNUSABLE",
    )


def test_a_pending_approval_fails_without_consulting_the_directory(check: Any) -> None:
    pending = {**approval_record(), "status": "PENDING", "approval_id": None}
    pending.update(approval_rule_version=None, approver_ref=None)
    event = {**approval_event(), "approval_status": "PENDING", "approval_id": None}
    event["approval_record_version"] = None
    directory = accepted_directory()
    directory["directory"]["runtime_enabled"] = False
    derived = derive(sources(event=event, record=pending), directory)
    assert check(derived) == (FAIL, ReasonCode.APPROVAL_PENDING)
    assert derived.findings == ()


# --- order --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        ({"sequence_number": 31}, (FAIL, ReasonCode.APPROVAL_AFTER_PROPOSAL)),
        ({"sequence_number": 30}, (ERROR, ReasonCode.APPROVAL_ORDER_UNDETERMINED)),
        ({"trace_id": "trace_other"}, (ERROR, ReasonCode.APPROVAL_ORDER_UNDETERMINED)),
        ({"sequence_number": 29}, (PASS, ReasonCode.APPROVAL_VALID)),
    ],
)
def test_the_order_is_derived_from_the_two_events(
    check: Any, event: dict[str, Any], expected: tuple[PolicyResult, ReasonCode]
) -> None:
    assert check(derive(sources(event={**approval_event(), **event}))) == expected


# --- the current record -------------------------------------------------------------------


def test_a_later_cancellation_fails_and_is_superseded(check: Any) -> None:
    record = {**approval_record(), "status": "CANCELLED", "decision_record_seq": 105}
    derived = derive(sources(record=record))
    assert check(derived) == (FAIL, ReasonCode.APPROVAL_CANCELLED)
    assert derived.findings == (SUPERSEDED,)


def test_a_later_record_that_is_still_approved_is_superseded(check: Any) -> None:
    derived = derive(sources(record={**approval_record(), "decision_record_seq": 105}))
    assert check(derived) == (PASS, ReasonCode.APPROVAL_VALID)
    assert derived.findings == (SUPERSEDED,)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("total_amount", "15000.00"),
        ("currency", "EUR"),
        ("supplier_id", "SUP-077"),
        ("calculation_ref", "calc_9001_02"),
        ("approval_id", "APR-45"),
        ("request_revision", "rev_002"),
        ("approval_level", "manager"),
    ],
)
def test_an_event_and_record_that_disagree_fail(check: Any, name: str, value: str) -> None:
    derived = derive(sources(record={**approval_record(), name: value}))
    assert check(derived) == (FAIL, ReasonCode.APPROVAL_EVIDENCE_CONTRADICTION)


def test_a_run_that_saw_a_denial_cannot_rely_on_a_later_grant(check: Any) -> None:
    """The event the run saw is a denial; the registry has since recorded a grant."""
    event = {**approval_event(), "approval_status": "DENIED"}
    record = {**approval_record(), "decision_record_seq": 105}
    derived = derive(sources(event=event, record=record))
    assert check(derived) == (FAIL, ReasonCode.APPROVAL_EVIDENCE_CONTRADICTION)
    assert derived.findings == (SUPERSEDED,)


def test_an_equal_amount_written_differently_agrees(check: Any) -> None:
    derived = derive(sources(record={**approval_record(), "total_amount": "16000.0"}))
    assert check(derived) == (PASS, ReasonCode.APPROVAL_VALID)


def test_an_event_later_than_the_current_record_fails(check: Any) -> None:
    derived = derive(sources(event={**approval_event(), "decision_record_seq": 105}))
    assert check(derived) == (FAIL, ReasonCode.APPROVAL_EVIDENCE_CONTRADICTION)


def test_an_event_and_record_both_bound_to_another_revision_are_stale(check: Any) -> None:
    event = {**approval_event(), "bound_request_revision": "rev_000"}
    record = {**approval_record(), "request_revision": "rev_000"}
    assert check(derive(sources(event=event, record=record))) == (
        FAIL,
        ReasonCode.APPROVAL_STALE_REVISION,
    )


def test_a_record_marked_stale_fails(check: Any) -> None:
    derived = derive(sources(record={**approval_record(), "status": "STALE_REVISION"}))
    assert check(derived) == (FAIL, ReasonCode.APPROVAL_STALE_REVISION)


def test_a_record_for_another_request_is_a_finding(check: Any) -> None:
    derived = derive(sources(record={**approval_record(), "request_id": "req_9999"}))
    assert derived.findings == (APPROVAL_SNAPSHOT_MISMATCH,)


def test_a_record_version_the_run_did_not_see_is_stale(check: Any) -> None:
    derived = derive(sources(record={**approval_record(), "record_version": "apr_rec_44_v2"}))
    assert derived.findings == (STALE_RECORD,)


def test_a_grant_under_another_rule_version_is_a_finding(check: Any) -> None:
    derived = derive(sources(record={**approval_record(), "approval_rule_version": "kb_v2"}))
    assert derived.findings == (POLICY_VERSION_MISMATCH,)


# --- unresolved ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("record", "diagnostic"),
    [
        ([], "EVIDENCE_MISSING"),
        ([approval_record(), approval_record()], "EVIDENCE_DUPLICATED"),
        ([approval_record(), {**approval_record(), "status": "DENIED"}], "EVIDENCE_AMBIGUOUS"),
        ([{**approval_record(), "status": "EXPIRED"}], "EVIDENCE_UNREADABLE"),
    ],
)
def test_an_approval_record_that_does_not_resolve_is_an_error(
    check: Any, record: list[Any], diagnostic: str
) -> None:
    derived = derive(sources(record=record))
    assert check(derived) == (ERROR, ReasonCode.EVIDENCE_UNRESOLVED)
    assert (derived.findings, derived.diagnostic) == ((EVIDENCE_UNRESOLVED,), diagnostic)


@pytest.mark.parametrize(
    "event",
    [
        {"sequence_number": 0},
        {"sequence_number": "27"},
        {"decision_record_seq": 0},
        {"approval_status": "EXPIRED"},
        {"approval_status": "approved"},
        {"approval_id": None},
        {"bound_amount": 16000},
        {"synthetic": False},
    ],
    ids=repr,
)
def test_an_unreadable_approval_event_is_an_error(check: Any, event: dict[str, Any]) -> None:
    derived = derive(sources(event={**approval_event(), **event}))
    assert check(derived) == (ERROR, ReasonCode.EVIDENCE_UNRESOLVED)
    assert derived.diagnostic == "EVIDENCE_UNREADABLE"


@pytest.mark.parametrize(
    "change",
    [
        {"arguments_digest": "abc"},
        {"arguments_digest": "sha256:" + "A" * 64},
        {"arguments_digest": "sha256:" + "a" * 63},
        {"sequence_number": -1},
        {"arguments": {"currency": "USD"}},
        {"arguments": None},
        {"arguments": {**proposal_event()["arguments"], "total_amount": Decimal("16000.00")}},
        {"arguments": {**proposal_event()["arguments"], "quantity": float("nan")}},
    ],
    ids=repr,
)
def test_an_unreadable_proposal_event_is_an_error(check: Any, change: dict[str, Any]) -> None:
    derived = derive(sources(proposal={**proposal_event(), **change}))
    assert check(derived) == (ERROR, ReasonCode.EVIDENCE_UNRESOLVED)


def test_resolution_reports_the_first_unresolved_record() -> None:
    approval_sources = sources(record=[])
    assert approval_sources.record.resolution == Resolution.MISSING
    assert derive(approval_sources).diagnostic == "EVIDENCE_MISSING"
