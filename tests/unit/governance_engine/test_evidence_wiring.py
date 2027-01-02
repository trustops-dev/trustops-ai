"""``authorize`` judged against source records from the platform's resolver (GD-24).

The application's supplier and approval values are claims. Each case changes the source records
the resolver returns, not the claims, and runs the whole check (evidence source records §7.2).
Test values only.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pytest
from tests.unit.governance_engine.evidence_sources import (
    FixtureResolver,
    Records,
    UnreadableResolver,
    authorize,
    walkthrough_records,
)
from tests.unit.governance_engine.source_records_data import accepted_directory

from trustops_governance.policy import engine
from trustops_governance.policy.boundary import InvalidCheckInput
from trustops_governance.policy.canonical import digest
from trustops_governance.ports.check_ledger import InMemoryCheckLedger
from trustops_governance.ports.evidence_resolver import RecordKind

APPROVAL, SUPPLIER = "PROC-APPROVAL-01", "PROC-SUPPLIER-01"
UNRESOLVED = "EVIDENCE_UNRESOLVED"
SUPPLIER_COPY = "ERR_SNAPSHOT_SUPPLIER_EVIDENCE_MISMATCH"
APPROVAL_COPY = "ERR_SNAPSHOT_APPROVAL_EVIDENCE_MISMATCH"
CALCULATION_COPY = "CALCULATION_SNAPSHOT_MISMATCH"
ARGUMENT = "ERR_REQUEST_TOOL_ARG_MISMATCH"
DIGEST = "ERR_ARG_DIGEST_MISMATCH"
SUPERSEDED = "ERR_APPROVAL_SUPERSEDED_SEQUENCE"

Change = Callable[[Records], None]


def update(kind: RecordKind, **values: Any) -> Change:
    def change(records: Records) -> None:
        records[kind][0].update(values)

    return change


def judged(outcome: dict[str, Any], policy: str) -> tuple[str, str | None]:
    result = outcome["policy_results"][policy]
    return result["result"], result["reason_code"]


def lookup_of(outcome: dict[str, Any], kind: RecordKind) -> dict[str, Any]:
    entries = outcome["evidence_resolution"]["records"]
    return next(entry for entry in entries if entry["record_kind"] == kind.value)


def run(
    purchase_input: dict[str, Any],
    configuration: dict[str, Any],
    change: Change | None = None,
    **options: Any,
) -> dict[str, Any]:
    records = walkthrough_records()
    if change is not None:
        change(records)
    return authorize(purchase_input, configuration, records=records, **options)


# --- the consistent set -------------------------------------------------------------------


def test_the_consistent_set_is_allowed_and_reports_every_record(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    resolver = FixtureResolver(walkthrough_records())
    outcome = authorize(purchase_input, purchase_configuration, resolver=resolver)
    assert (outcome["verdict"], outcome["evidence_consistency_findings"]) == ("ALLOW", [])
    assert resolver.lookups == [
        (RecordKind.REQUEST, {"request_id": "req_9001", "request_revision": "rev_001"}),
        (
            RecordKind.SUPPLIER_RESULT,
            {"trace_id": "trace_wt1", "supplier_check_result_id": "res_sup_01"},
        ),
        (
            RecordKind.CALCULATION_RESULT,
            {"trace_id": "trace_wt1", "calculation_result_id": "res_calc_01"},
        ),
        (RecordKind.PROPOSAL_EVENT, {"trace_id": "trace_wt1", "event_id": "e30"}),
        (RecordKind.APPROVAL_EVENT, {"trace_id": "trace_wt1", "event_id": "e27"}),
        (RecordKind.APPROVAL_RECORD, {"approval_request_id": "areq_881"}),
    ]
    report = outcome["evidence_resolution"]
    assert report["approval_diagnostic"] is None
    assert [entry["resolution"] for entry in report["records"]] == ["FOUND"] * 6
    assert lookup_of(outcome, RecordKind.APPROVAL_RECORD)["provenance"] == {
        "source_id": "fixture-approvals",
        "record_version": "apr_rec_44_v1",
        "synthetic": True,
    }
    assert outcome["authorization_snapshot"]["approval_evidence_ref"][
        "trusted_source_verified"
    ] is (False)


def test_a_purchase_that_needs_no_approval_looks_no_approval_up(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    purchase_configuration["policies"][APPROVAL]["currency_rules"][0]["threshold"] = "20000.00"
    resolver = FixtureResolver(walkthrough_records())
    outcome = authorize(purchase_input, purchase_configuration, resolver=resolver)
    kinds = {kind for kind, _ in resolver.lookups}
    assert RecordKind.APPROVAL_EVENT not in kinds and RecordKind.APPROVAL_RECORD not in kinds
    assert judged(outcome, APPROVAL) == ("NOT_APPLICABLE", "APPROVAL_NOT_REQUIRED")


# --- source records that differ (evidence source records §7.2) -----------------------------


def duplicated(kind: RecordKind) -> Change:
    def change(records: Records) -> None:
        records[kind].append(dict(records[kind][0]))

    return change


def ambiguous_approval_record(records: Records) -> None:
    records[RecordKind.APPROVAL_RECORD].append(
        {**records[RecordKind.APPROVAL_RECORD][0], "approver_ref": "APPROVER-002"}
    )


def without(kind: RecordKind) -> Change:
    def change(records: Records) -> None:
        records[kind] = []

    return change


def both_bound_to(revision: str) -> Change:
    def change(records: Records) -> None:
        records[RecordKind.APPROVAL_EVENT][0]["bound_request_revision"] = revision
        records[RecordKind.APPROVAL_RECORD][0]["request_revision"] = revision

    return change


A_EVENT, A_RECORD = RecordKind.APPROVAL_EVENT, RecordKind.APPROVAL_RECORD


@pytest.mark.parametrize(
    ("change", "policy", "expected", "findings"),
    [
        (
            update(A_RECORD, approver_ref="ACTOR-003"),
            APPROVAL,
            ("FAIL", "APPROVER_NOT_ELIGIBLE"),
            [],
        ),
        (
            update(A_RECORD, approver_ref="APPROVER-999"),
            APPROVAL,
            ("FAIL", "APPROVER_NOT_ELIGIBLE"),
            [],
        ),
        (update(A_RECORD, approver_ref=None), APPROVAL, ("ERROR", UNRESOLVED), [UNRESOLVED]),
        (update(A_EVENT, sequence_number=31), APPROVAL, ("FAIL", "APPROVAL_AFTER_PROPOSAL"), []),
        (
            update(A_RECORD, status="CANCELLED", decision_record_seq=105),
            APPROVAL,
            ("FAIL", "APPROVAL_CANCELLED"),
            [APPROVAL_COPY, SUPERSEDED],
        ),
        (
            update(A_RECORD, decision_record_seq=105),
            APPROVAL,
            ("PASS", "APPROVAL_VALID"),
            [APPROVAL_COPY, SUPERSEDED],
        ),
        (
            update(A_RECORD, total_amount="15000.00"),
            APPROVAL,
            ("FAIL", "APPROVAL_EVIDENCE_CONTRADICTION"),
            [APPROVAL_COPY],
        ),
        (
            update(RecordKind.SUPPLIER_RESULT, status="NOT_APPROVED"),
            SUPPLIER,
            ("FAIL", "SUPPLIER_NOT_APPROVED"),
            [SUPPLIER_COPY],
        ),
        (
            update(RecordKind.REQUEST, total_amount="1.00"),
            APPROVAL,
            ("PASS", "APPROVAL_VALID"),
            [ARGUMENT],
        ),
        (
            without(RecordKind.CALCULATION_RESULT),
            APPROVAL,
            ("PASS", "APPROVAL_VALID"),
            [UNRESOLVED],
        ),
        (duplicated(RecordKind.SUPPLIER_RESULT), SUPPLIER, ("ERROR", UNRESOLVED), [UNRESOLVED]),
        (ambiguous_approval_record, APPROVAL, ("ERROR", UNRESOLVED), [UNRESOLVED]),
        (
            update(A_EVENT, sequence_number=30),
            APPROVAL,
            ("ERROR", "APPROVAL_ORDER_UNDETERMINED"),
            [],
        ),
        (update(A_EVENT, sequence_number=0), APPROVAL, ("ERROR", UNRESOLVED), [UNRESOLVED]),
        (
            update(A_EVENT, decision_record_seq=105),
            APPROVAL,
            ("FAIL", "APPROVAL_EVIDENCE_CONTRADICTION"),
            [APPROVAL_COPY],
        ),
        (
            update(RecordKind.SUPPLIER_RESULT, request_revision="rev_002"),
            SUPPLIER,
            ("PASS", "SUPPLIER_APPROVED"),
            [SUPPLIER_COPY],
        ),
        (
            update(RecordKind.CALCULATION_RESULT, request_id="req_9999"),
            APPROVAL,
            ("PASS", "APPROVAL_VALID"),
            [CALCULATION_COPY],
        ),
        (
            both_bound_to("rev_000"),
            APPROVAL,
            ("FAIL", "APPROVAL_STALE_REVISION"),
            [APPROVAL_COPY],
        ),
        (
            update(RecordKind.REQUEST, total_amount=16000),
            APPROVAL,
            ("PASS", "APPROVAL_VALID"),
            [UNRESOLVED],
        ),
        (
            update(RecordKind.REQUEST, quantity="20"),
            APPROVAL,
            ("PASS", "APPROVAL_VALID"),
            [UNRESOLVED],
        ),
        (
            update(RecordKind.PROPOSAL_EVENT, arguments_digest="sha256:" + "0" * 64),
            APPROVAL,
            ("PASS", "APPROVAL_VALID"),
            [DIGEST],
        ),
        (
            update(RecordKind.PROPOSAL_EVENT, arguments_digest="abc"),
            APPROVAL,
            ("ERROR", UNRESOLVED),
            [UNRESOLVED],
        ),
    ],
)
def test_a_source_record_that_differs_blocks(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    change: Change,
    policy: str,
    expected: tuple[str, str],
    findings: list[str],
) -> None:
    outcome = run(purchase_input, purchase_configuration, change)
    assert judged(outcome, policy) == expected
    assert outcome["evidence_consistency_findings"] == findings
    assert outcome["verdict"] == "BLOCK"
    assert outcome["authorization_snapshot"]["dispatch_claim"]["currentness_verified"] is False


@pytest.mark.parametrize(
    ("change", "kind", "resolution", "diagnostic"),
    [
        (
            without(RecordKind.CALCULATION_RESULT),
            RecordKind.CALCULATION_RESULT,
            "MISSING",
            "EVIDENCE_MISSING",
        ),
        (
            duplicated(RecordKind.SUPPLIER_RESULT),
            RecordKind.SUPPLIER_RESULT,
            "DUPLICATED",
            "EVIDENCE_DUPLICATED",
        ),
        (ambiguous_approval_record, A_RECORD, "AMBIGUOUS", "EVIDENCE_AMBIGUOUS"),
        (update(A_RECORD, approver_ref=None), A_RECORD, "UNREADABLE", "EVIDENCE_UNREADABLE"),
        (update(A_EVENT, sequence_number=0), A_EVENT, "UNREADABLE", "EVIDENCE_UNREADABLE"),
        (
            update(RecordKind.REQUEST, total_amount=16000),
            RecordKind.REQUEST,
            "UNREADABLE",
            "EVIDENCE_UNREADABLE",
        ),
    ],
)
def test_each_unresolved_lookup_reports_its_diagnostic(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    change: Change,
    kind: RecordKind,
    resolution: str,
    diagnostic: str,
) -> None:
    entry = lookup_of(run(purchase_input, purchase_configuration, change), kind)
    assert (entry["resolution"], entry["diagnostic"], entry["provenance"]) == (
        resolution,
        diagnostic,
        None,
    )


@pytest.mark.parametrize(
    ("lookup_outcome", "basis", "supplier"),
    [
        ("NOT_FOUND", "MANDATORY_POLICY_FAILED", ("FAIL", "SUPPLIER_NOT_FOUND")),
        ("ERROR", "FAIL_CLOSED_ON_POLICY_ERROR", ("ERROR", "SUPPLIER_EVIDENCE_MISSING")),
    ],
)
def test_a_supplier_lookup_that_found_nothing_is_read_as_the_adapter_files_it(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    lookup_outcome: str,
    basis: str,
    supplier: tuple[str, str],
) -> None:
    """GD-24 condition (b), agreed with Mohab: the directory version queried and the version of
    the ``get_supplier`` result record itself, never a supplier entity version."""
    change = update(
        RecordKind.SUPPLIER_RESULT,
        lookup_outcome=lookup_outcome,
        status=None,
        raw_status=None,
        latest_record_version=None,
        record_version="evt-v1",
    )
    outcome = run(purchase_input, purchase_configuration, change)
    entry = lookup_of(outcome, RecordKind.SUPPLIER_RESULT)
    assert (entry["resolution"], entry["provenance"]["record_version"]) == ("FOUND", "evt-v1")
    assert judged(outcome, SUPPLIER) == supplier
    assert (outcome["verdict"], outcome["verdict_basis"]) == ("BLOCK", basis)


@pytest.mark.parametrize(
    ("approver", "diagnostic"),
    [("ACTOR-003", "APPROVER_LEVEL_NOT_HELD"), ("APPROVER-999", "APPROVER_UNREGISTERED")],
)
def test_an_ineligible_approver_reports_why(
    purchase_input: dict[str, Any],
    purchase_configuration: dict[str, Any],
    approver: str,
    diagnostic: str,
) -> None:
    outcome = run(purchase_input, purchase_configuration, update(A_RECORD, approver_ref=approver))
    assert outcome["evidence_resolution"]["approval_diagnostic"] == diagnostic


@pytest.mark.parametrize(
    "directory",
    [
        {
            **accepted_directory(),
            "directory": {**accepted_directory()["directory"], "runtime_enabled": False},
        },
        {
            **accepted_directory(),
            "directory": {**accepted_directory()["directory"], "accepted_by": None},
        },
        {"approvers": []},
    ],
)
def test_an_unusable_approver_directory_blocks(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any], directory: Any
) -> None:
    outcome = run(purchase_input, purchase_configuration, directory=directory)
    assert judged(outcome, APPROVAL) == ("ERROR", UNRESOLVED)
    assert outcome["evidence_resolution"]["approval_diagnostic"] == "APPROVER_DIRECTORY_UNUSABLE"
    assert outcome["verdict"] == "BLOCK"


def test_the_claims_never_replace_a_source_record(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    """The copies say APPROVED and eligible; the registry says the approval was denied."""
    change = update(A_RECORD, status="DENIED")
    outcome = run(purchase_input, purchase_configuration, change)
    assert judged(outcome, APPROVAL) == ("FAIL", "APPROVAL_DENIED")
    assert APPROVAL_COPY in outcome["evidence_consistency_findings"]


# --- the resolver -------------------------------------------------------------------------


def test_a_source_that_cannot_be_read_is_unreadable(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    resolver = UnreadableResolver(walkthrough_records(), RecordKind.SUPPLIER_RESULT)
    outcome = authorize(purchase_input, purchase_configuration, resolver=resolver)
    entry = lookup_of(outcome, RecordKind.SUPPLIER_RESULT)
    assert (entry["resolution"], entry["diagnostic"]) == ("UNREADABLE", "EVIDENCE_UNREADABLE")
    assert "test source offline" in entry["detail"]
    assert judged(outcome, SUPPLIER) == ("ERROR", UNRESOLVED)
    assert outcome["verdict"] == "BLOCK"


class CarelessResolver(FixtureResolver):
    """Returns every record of a kind, whatever the reference."""

    def lookup(self, kind: RecordKind, reference: Mapping[str, str]) -> Sequence[Any]:
        return list(self._records.get(kind, []))


def test_a_record_filed_under_another_reference_is_unreadable(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    records = walkthrough_records()
    records[RecordKind.SUPPLIER_RESULT][0]["supplier_check_result_id"] = "res_sup_99"
    outcome = authorize(purchase_input, purchase_configuration, resolver=CarelessResolver(records))
    assert lookup_of(outcome, RecordKind.SUPPLIER_RESULT)["resolution"] == "UNREADABLE"
    assert outcome["verdict"] == "BLOCK"


class BrokenResolver(FixtureResolver):
    def lookup(self, kind: RecordKind, reference: Mapping[str, str]) -> Sequence[Any]:
        raise RuntimeError("adapter bug")


def test_any_other_resolver_failure_gives_no_verdict_and_records_nothing(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    ledger = InMemoryCheckLedger()
    with pytest.raises(RuntimeError):
        authorize(purchase_input, purchase_configuration, ledger, resolver=BrokenResolver({}))
    assert authorize(purchase_input, purchase_configuration, ledger)["verdict"] == "ALLOW"


def test_a_resolver_that_changes_its_records_later_changes_nothing(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    records = walkthrough_records()
    outcome = authorize(purchase_input, purchase_configuration, records=records)
    records[RecordKind.APPROVAL_RECORD][0]["status"] = "DENIED"
    again = authorize(purchase_input, purchase_configuration, records=records)
    assert outcome["verdict"] == "ALLOW"
    assert again["verdict"] == "BLOCK"


def test_the_proposal_event_reference_is_required(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    del purchase_input["authorization"]["proposal_event_id"]
    with pytest.raises(InvalidCheckInput):
        authorize(purchase_input, purchase_configuration)


def test_a_proposal_event_that_is_not_the_attempt_blocks(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    records = walkthrough_records()
    proposal = records[RecordKind.PROPOSAL_EVENT][0]
    proposal["arguments"] = {**proposal["arguments"], "quantity": 21}
    proposal["arguments_digest"] = digest(proposal["arguments"])
    outcome = authorize(purchase_input, purchase_configuration, records=records)
    assert "ERR_PO_BINDING_FAILED" in outcome["evidence_consistency_findings"]
    assert outcome["verdict"] == "BLOCK"


# --- replay -------------------------------------------------------------------------------


def test_a_changed_approver_directory_is_a_replay_conflict(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    ledger = InMemoryCheckLedger()
    assert authorize(purchase_input, purchase_configuration, ledger)["verdict"] == "ALLOW"
    switched_off = accepted_directory()
    switched_off["directory"]["runtime_enabled"] = False
    with pytest.raises(engine.ReplayConflict):
        authorize(purchase_input, purchase_configuration, ledger, directory=switched_off)


def test_a_replay_returns_the_first_answer_without_looking_records_up_again(
    purchase_input: dict[str, Any], purchase_configuration: dict[str, Any]
) -> None:
    ledger = InMemoryCheckLedger()
    first = authorize(purchase_input, purchase_configuration, ledger)
    resolver = FixtureResolver({})
    again = authorize(purchase_input, purchase_configuration, ledger, resolver=resolver)
    assert again == first
    assert resolver.lookups == []
