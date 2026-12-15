"""The approval event, the approval record and the proposal event (source records, 3.4 to 3.6).

Readers only: each one turns one raw record into a typed record or raises ``InvalidCheckInput``,
which ``source_records.resolve`` reports as ``UNREADABLE``. A pending approval has no id, version,
rule version or approver yet; every other status must carry them.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .canonical import canonical_bytes
from .evidence import ApprovalStatus
from .input_readers import (
    InvalidCheckInput,
    decimal_text,
    identifier,
    mapping,
    optional_identifier,
    positive_number,
    text,
)
from .source_records import Provenance, read_provenance

APPROVAL_EVENT_KEY = ("trace_id", "event_id")
APPROVAL_RECORD_KEY = ("approval_request_id",)
PROPOSAL_EVENT_KEY = ("trace_id", "event_id")

# EXPIRED is reserved and unused (section 3.5), so a record that claims it is unreadable.
_STATUSES = frozenset(ApprovalStatus) - {ApprovalStatus.EXPIRED}
_Reader = Callable[[Mapping[str, Any], str, str], str | None]
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_ORDER_ARGUMENTS = frozenset(
    {"currency", "item_description", "quantity", "request_id", "supplier_id", "total_amount"}
)


@dataclass(frozen=True)
class ApprovalEvent:
    """Section 3.4: what the run observed."""

    provenance: Provenance
    trace_id: str
    event_id: str
    sequence_number: int
    approval_request_id: str
    approval_status: ApprovalStatus
    bound_request_revision: str
    bound_calculation_ref: str
    bound_supplier_id: str
    bound_amount: str
    bound_currency: str
    approval_level: str
    approval_id: str | None
    approval_record_version: str | None
    decision_record_seq: int


@dataclass(frozen=True)
class ApprovalSource:
    """Section 3.5: the registry's current record for one approval request."""

    provenance: Provenance
    approval_request_id: str
    request_id: str
    request_revision: str
    calculation_ref: str
    supplier_id: str
    status: ApprovalStatus
    total_amount: str
    currency: str
    approval_level: str
    decision_record_seq: int
    approval_id: str | None
    approval_rule_version: str | None
    approver_ref: str | None
    superseded_by_approval_id: str | None


@dataclass(frozen=True)
class ProposalEvent:
    """Section 3.6: the proposal the check is about."""

    provenance: Provenance
    trace_id: str
    event_id: str
    proposal_id: str
    request_id: str
    request_revision: str
    sequence_number: int
    tool_name: str
    arguments: Mapping[str, Any]
    arguments_digest: str


def read_approval_event(raw: Mapping[str, Any]) -> ApprovalEvent:
    where = "approval_event"
    status = _status(raw, "approval_status", where)
    decided = _decided_reader(status)
    names = (
        *("trace_id", "event_id", "approval_request_id", "bound_request_revision"),
        *("bound_calculation_ref", "bound_supplier_id", "approval_level"),
    )
    return ApprovalEvent(
        provenance=read_provenance(raw, where),
        **{name: identifier(raw, name, where) for name in names},
        sequence_number=positive_number(raw, "sequence_number", where),
        approval_status=status,
        bound_amount=decimal_text(raw, "bound_amount", where),
        bound_currency=text(raw, "bound_currency", where),
        approval_id=decided(raw, "approval_id", where),
        approval_record_version=decided(raw, "approval_record_version", where),
        decision_record_seq=positive_number(raw, "decision_record_seq", where),
    )


def read_approval_record(raw: Mapping[str, Any]) -> ApprovalSource:
    where = "approval_record"
    status = _status(raw, "status", where)
    decided = _decided_reader(status)
    names = (
        *("approval_request_id", "request_id", "request_revision", "calculation_ref"),
        *("supplier_id", "approval_level"),
    )
    return ApprovalSource(
        provenance=read_provenance(raw, where),
        **{name: identifier(raw, name, where) for name in names},
        status=status,
        total_amount=decimal_text(raw, "total_amount", where),
        currency=text(raw, "currency", where),
        decision_record_seq=positive_number(raw, "decision_record_seq", where),
        approval_id=decided(raw, "approval_id", where),
        approval_rule_version=decided(raw, "approval_rule_version", where),
        approver_ref=decided(raw, "approver_ref", where),
        superseded_by_approval_id=optional_identifier(raw, "superseded_by_approval_id", where),
    )


def read_proposal_event(raw: Mapping[str, Any]) -> ProposalEvent:
    where = "proposal_event"
    names = ("trace_id", "event_id", "proposal_id", "request_id", "request_revision")
    return ProposalEvent(
        provenance=read_provenance(raw, where),
        **{name: identifier(raw, name, where) for name in names},
        sequence_number=positive_number(raw, "sequence_number", where),
        tool_name=text(raw, "tool_name", where),
        arguments=_order_arguments(raw.get("arguments"), where),
        arguments_digest=_digest(raw, where),
    )


def _status(raw: Mapping[str, Any], key: str, where: str) -> ApprovalStatus:
    value = raw.get(key)
    if value not in _STATUSES:
        raise InvalidCheckInput(f"{where}.{key}: not a recognised approval status")
    return ApprovalStatus(value)


def _decided_reader(status: ApprovalStatus) -> _Reader:
    """A pending approval may leave the decision fields empty; any other status may not."""
    return optional_identifier if status == ApprovalStatus.PENDING else identifier


def _order_arguments(value: object, where: str) -> Mapping[str, Any]:
    arguments = mapping(value, f"{where}.arguments")
    if set(arguments) != _ORDER_ARGUMENTS:
        raise InvalidCheckInput(f"{where}.arguments: must be exactly the six order arguments")
    try:
        canonical_bytes(arguments)
    except (TypeError, ValueError):
        raise InvalidCheckInput(f"{where}.arguments: cannot be digested") from None
    return arguments


def _digest(raw: Mapping[str, Any], where: str) -> str:
    value = text(raw, "arguments_digest", where)
    if _DIGEST.fullmatch(value) is None:
        raise InvalidCheckInput(f"{where}.arguments_digest: must be sha256: and 64 lowercase hex")
    return value
