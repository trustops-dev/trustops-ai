"""Resolving one synthetic source record, and reading the supplier and calculation results.

Anything but exactly one readable record is unresolved. A record that breaks the contract is
UNREADABLE, never repaired. Test values only.
"""

import json
import re
from pathlib import Path

import pytest
from tests.unit.governance_engine.source_records_data import (
    calculation_result,
    key,
    request_record,
    resolve_calculation,
    resolve_request,
    resolve_supplier,
    supplier_result,
)

from trustops_governance.policy.approval_records import (
    APPROVAL_EVENT_KEY,
    APPROVAL_RECORD_KEY,
    PROPOSAL_EVENT_KEY,
    read_approval_event,
    read_approval_record,
    read_proposal_event,
)
from trustops_governance.policy.canonical import digest
from trustops_governance.policy.evidence import SupplierLookup
from trustops_governance.policy.source_records import (
    CALCULATION_RESULT_KEY,
    REQUEST_KEY,
    SUPPLIER_RESULT_KEY,
    Resolution,
    read_calculation_result,
    read_request,
    read_supplier_result,
    resolve,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
CONTRACT = REPO_ROOT / "docs/architecture/governance/evidence-source-records.md"


# --- resolution ---------------------------------------------------------------------------


def test_exactly_one_readable_record_is_found() -> None:
    resolved = resolve_supplier([supplier_result()])
    assert resolved.resolution == Resolution.FOUND
    assert resolved.record is not None and resolved.diagnostic is None
    assert resolved.record.provenance.record_version == "sup_rec_88_v2"
    assert resolved.record.lookup_outcome == SupplierLookup.FOUND


@pytest.mark.parametrize(
    ("matches", "resolution", "diagnostic"),
    [
        ([], Resolution.MISSING, "EVIDENCE_MISSING"),
        ([supplier_result(), supplier_result()], Resolution.DUPLICATED, "EVIDENCE_DUPLICATED"),
        (
            [supplier_result(), {**supplier_result(), "status": "NOT_APPROVED"}],
            Resolution.AMBIGUOUS,
            "EVIDENCE_AMBIGUOUS",
        ),
        (None, Resolution.UNREADABLE, "EVIDENCE_UNREADABLE"),
        ("not a list", Resolution.UNREADABLE, "EVIDENCE_UNREADABLE"),
        (supplier_result(), Resolution.UNREADABLE, "EVIDENCE_UNREADABLE"),
        (["not a record"], Resolution.UNREADABLE, "EVIDENCE_UNREADABLE"),
    ],
)
def test_anything_but_one_readable_record_is_unresolved(
    matches: object, resolution: Resolution, diagnostic: str
) -> None:
    """Governance never picks one of several records, not even of identical ones."""
    resolved = resolve_supplier(matches)
    assert (resolved.resolution, resolved.diagnostic) == (resolution, diagnostic)
    assert resolved.record is None


@pytest.mark.parametrize(("name", "value"), [("trace_id", "trace_other"), ("trace_id", None)])
def test_a_record_filed_under_another_reference_is_unreadable(name: str, value: object) -> None:
    resolved = resolve_supplier([{**supplier_result(), name: value}])
    assert resolved.resolution == Resolution.UNREADABLE


# --- supplier result ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "source_id",
        "record_version",
        "request_id",
        "request_revision",
        "supplier_id",
        "directory_version",
        "status",
        "latest_record_version",
    ],
)
@pytest.mark.parametrize("value", [None, "", "  ", 7])
def test_a_found_supplier_needs_every_identifier(name: str, value: object) -> None:
    assert resolve_supplier([{**supplier_result(), name: value}]).resolution == "UNREADABLE"


@pytest.mark.parametrize("outcome", ["NOT_FOUND", "ERROR"])
def test_a_supplier_that_was_not_found_has_no_status_or_latest_version(outcome: str) -> None:
    record = {**supplier_result(), "lookup_outcome": outcome, "status": None}
    record.update(latest_record_version=None, raw_status=None)
    resolved = resolve_supplier([record])
    assert resolved.record is not None
    assert (resolved.record.status, resolved.record.record_version_is_stale) == (None, False)


@pytest.mark.parametrize("outcome", ["found", "MISSING", None, ""])
def test_an_unknown_lookup_outcome_is_unreadable(outcome: object) -> None:
    resolved = resolve_supplier([{**supplier_result(), "lookup_outcome": outcome}])
    assert resolved.resolution == Resolution.UNREADABLE


@pytest.mark.parametrize("synthetic", [False, None, "true", 1])
def test_only_synthetic_records_are_read(synthetic: object) -> None:
    """Part A has no authoritative source, so a record claiming to be one is refused."""
    resolved = resolve_supplier([{**supplier_result(), "synthetic": synthetic}])
    assert resolved.resolution == Resolution.UNREADABLE


def test_a_missing_raw_status_is_allowed() -> None:
    record = supplier_result()
    del record["raw_status"]
    assert resolve_supplier([record]).resolution == Resolution.FOUND


def test_a_result_that_is_no_longer_the_latest_version_is_stale() -> None:
    resolved = resolve_supplier([{**supplier_result(), "latest_record_version": "sup_rec_88_v3"}])
    assert resolved.record is not None and resolved.record.record_version_is_stale


# --- calculation result -------------------------------------------------------------------


def test_a_consistent_calculation_result_is_found() -> None:
    resolved = resolve_calculation(calculation_result())
    assert resolved.record is not None
    assert (resolved.record.amount, resolved.record.approval_level) == ("16000.00", "MANAGER_L1")


@pytest.mark.parametrize("amount", [16000, 16000.0, "16,000.00", "16_000.00", "1.6e4", "+16000"])
def test_an_amount_that_is_not_plain_decimal_text_is_unreadable(amount: object) -> None:
    resolved = resolve_calculation({**calculation_result(), "amount": amount})
    assert resolved.resolution == Resolution.UNREADABLE


@pytest.mark.parametrize("amount", ["0", "0.00", "-5.00", " 16000.00"])
def test_an_amount_that_is_not_positive_is_unreadable(amount: str) -> None:
    resolved = resolve_calculation({**calculation_result(), "amount": amount})
    assert resolved.resolution == Resolution.UNREADABLE


@pytest.mark.parametrize("required", ["true", 1, None])
def test_the_requirement_must_be_true_or_false(required: object) -> None:
    resolved = resolve_calculation({**calculation_result(), "approval_required": required})
    assert resolved.resolution == Resolution.UNREADABLE


@pytest.mark.parametrize("level", [None, "", "  "])
def test_a_required_approval_needs_a_level(level: object) -> None:
    resolved = resolve_calculation({**calculation_result(), "approval_level": level})
    assert resolved.resolution == Resolution.UNREADABLE


def test_approval_not_required_carries_no_level() -> None:
    record = {**calculation_result(), "approval_required": False, "approval_level": None}
    assert resolve_calculation(record).resolution == Resolution.FOUND
    record["approval_level"] = "MANAGER_L1"
    assert resolve_calculation(record).resolution == Resolution.UNREADABLE


@pytest.mark.parametrize(
    "name",
    ["calculation_ref", "request_id", "request_revision", "approval_rule_version", "currency"],
)
def test_a_calculation_needs_every_field(name: str) -> None:
    record = calculation_result()
    del record[name]
    assert resolve_calculation(record).resolution == Resolution.UNREADABLE


# --- the contract's own example -----------------------------------------------------------


def test_the_contract_example_records_are_readable() -> None:
    """Keeps section 7.1 of the contract and the readers in step, digest included."""
    example = json.loads(re.findall(r"```json\n(.*?)\n```", CONTRACT.read_text("utf-8"), re.S)[0])
    readers = {
        "request": (REQUEST_KEY, read_request),
        "supplier_result": (SUPPLIER_RESULT_KEY, read_supplier_result),
        "calculation_result": (CALCULATION_RESULT_KEY, read_calculation_result),
        "approval_event": (APPROVAL_EVENT_KEY, read_approval_event),
        "approval_record": (APPROVAL_RECORD_KEY, read_approval_record),
        "proposal_event": (PROPOSAL_EVENT_KEY, read_proposal_event),
    }
    assert set(example) == set(readers)
    for kind, (names, read) in readers.items():
        record = example[kind]
        assert resolve([record], key(record, names), read).resolution == Resolution.FOUND, kind
    proposal = example["proposal_event"]
    assert digest(proposal["arguments"]) == proposal["arguments_digest"]


# --- request ------------------------------------------------------------------------------


def test_a_consistent_request_is_found() -> None:
    resolved = resolve_request(request_record())
    assert resolved.record is not None
    assert (resolved.record.quantity, resolved.record.total_amount) == (20, "16000.00")


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("total_amount", 16000),
        ("total_amount", "16,000.00"),
        ("total_amount", "0.00"),
        ("quantity", "20"),
        ("quantity", 0),
        ("quantity", -1),
        ("quantity", 20.0),
        ("quantity", True),
        ("item_description", None),
        ("currency", 840),
        ("supplier_id", " "),
        ("synthetic", False),
    ],
    ids=repr,
)
def test_a_request_that_breaks_the_contract_is_unreadable(name: str, value: object) -> None:
    resolved = resolve_request({**request_record(), name: value})
    assert resolved.resolution == Resolution.UNREADABLE


def test_a_request_filed_under_another_revision_is_unreadable() -> None:
    resolved = resolve_request({**request_record(), "request_revision": "rev_002"})
    assert resolved.resolution == Resolution.UNREADABLE
