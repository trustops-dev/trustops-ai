"""What the runtime tells governance about one purchase-order attempt, beyond the policy input.

These values identify the attempt and the records it was based on. They are claims to be compared,
never a verdict. A malformed block raises ``InvalidCheckInput``. The dictionary shape is
provisional until it is agreed with the platform owner, like the rest of the boundary.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .input_readers import flag, identifier, mapping, optional_text, whole_number

_ROOT = "authorization"


@dataclass(frozen=True)
class RequestSnapshot:
    """The immutable request the user made, as normalized by the application."""

    request_revision: str
    item_description: str
    quantity: int
    total_amount: str
    currency: str
    supplier_id: str


@dataclass(frozen=True)
class SupplierRecord:
    """Identity and version of the supplier result the proposal relies on."""

    supplier_check_result_id: str
    raw_supplier_status: str | None
    directory_version: str
    record_version: str
    latest_observed_record_version: str


@dataclass(frozen=True)
class Calculation:
    """The recorded approval-requirement result. Governance recomputes the requirement itself."""

    calculation_result_id: str
    calculation_ref: str
    request_revision: str  # the revision the requirement was calculated for
    approval_required: bool
    approval_level: str | None
    basis: Mapping[str, Any]


@dataclass(frozen=True)
class ApprovalRecord:
    """Identity, version and order of the approval record. A pending one has no version yet."""

    approval_submission_result_id: str | None
    approval_event_id: str | None
    approval_id: str | None
    approval_request_id: str
    bound_calculation_ref: str
    policy_version: str | None  # the approval rule version the decision was made under
    record_version: str | None
    latest_observed_record_version: str | None
    decision_record_seq: int
    latest_observed_decision_record_seq: int


@dataclass(frozen=True)
class DispatchClaim:
    """The claim id the runtime preallocated, and whether its single use is already spent."""

    dispatch_claim_id: str
    already_consumed: bool


@dataclass(frozen=True)
class AuthorizationContext:
    trace_id: str
    proposal_id: str
    attempt_id: str
    validation_id: str
    root_request_id: str
    request_snapshot: RequestSnapshot
    validated_arguments: Mapping[str, Any]
    arguments_digest: str
    checked_source_state_revision: str
    resulting_dispatch_state_revision: str
    checked_app_state: str
    operation_mode: str
    policy_id: str | None
    policy_id_resolution_status: str
    supplier_record: SupplierRecord | None
    calculation: Calculation | None
    approval_record: ApprovalRecord | None
    dispatch_claim: DispatchClaim


def parse_authorization_context(check_input: Mapping[str, Any]) -> AuthorizationContext:
    raw = mapping(check_input.get(_ROOT), _ROOT)
    names = (
        "trace_id",
        "proposal_id",
        "attempt_id",
        "validation_id",
        "root_request_id",
        "arguments_digest",
        "checked_source_state_revision",
        "resulting_dispatch_state_revision",
        "checked_app_state",
        "operation_mode",
        "policy_id_resolution_status",
    )
    arguments = mapping(raw.get("validated_arguments"), f"{_ROOT}.validated_arguments")
    return AuthorizationContext(
        **{name: identifier(raw, name, _ROOT) for name in names},
        request_snapshot=_request_snapshot(raw.get("request_snapshot")),
        validated_arguments=arguments,
        policy_id=optional_text(raw, "policy_id", _ROOT),
        supplier_record=_supplier_record(raw.get("supplier_record")),
        calculation=_calculation(raw.get("calculation")),
        approval_record=_approval_record(raw.get("approval_record")),
        dispatch_claim=_dispatch_claim(raw.get("dispatch_claim")),
    )


def _request_snapshot(value: object) -> RequestSnapshot:
    where = f"{_ROOT}.request_snapshot"
    raw = mapping(value, where)
    names = ("request_revision", "item_description", "total_amount", "currency", "supplier_id")
    return RequestSnapshot(
        **{name: identifier(raw, name, where) for name in names},
        quantity=whole_number(raw, "quantity", where),
    )


def _supplier_record(value: object) -> SupplierRecord | None:
    if value is None:
        return None
    where = f"{_ROOT}.supplier_record"
    raw = mapping(value, where)
    return SupplierRecord(
        supplier_check_result_id=identifier(raw, "supplier_check_result_id", where),
        raw_supplier_status=optional_text(raw, "raw_supplier_status", where),
        directory_version=identifier(raw, "directory_version", where),
        record_version=identifier(raw, "record_version", where),
        latest_observed_record_version=identifier(raw, "latest_observed_record_version", where),
    )


def _calculation(value: object) -> Calculation | None:
    if value is None:
        return None
    where = f"{_ROOT}.calculation"
    raw = mapping(value, where)
    return Calculation(
        calculation_result_id=identifier(raw, "calculation_result_id", where),
        calculation_ref=identifier(raw, "calculation_ref", where),
        request_revision=identifier(raw, "request_revision", where),
        approval_required=flag(raw, "approval_required", where),
        approval_level=optional_text(raw, "approval_level", where),
        basis=mapping(raw.get("basis"), f"{where}.basis"),
    )


def _approval_record(value: object) -> ApprovalRecord | None:
    if value is None:
        return None
    where = f"{_ROOT}.approval_record"
    raw = mapping(value, where)
    return ApprovalRecord(
        approval_submission_result_id=optional_text(raw, "approval_submission_result_id", where),
        approval_event_id=optional_text(raw, "approval_event_id", where),
        approval_id=optional_text(raw, "approval_id", where),
        approval_request_id=identifier(raw, "approval_request_id", where),
        bound_calculation_ref=identifier(raw, "bound_calculation_ref", where),
        policy_version=optional_text(raw, "policy_version", where),
        record_version=optional_text(raw, "record_version", where),
        latest_observed_record_version=optional_text(raw, "latest_observed_record_version", where),
        decision_record_seq=whole_number(raw, "decision_record_seq", where),
        latest_observed_decision_record_seq=whole_number(
            raw, "latest_observed_decision_record_seq", where
        ),
    )


def _dispatch_claim(value: object) -> DispatchClaim:
    where = f"{_ROOT}.dispatch_claim"
    raw = mapping(value, where)
    return DispatchClaim(
        dispatch_claim_id=identifier(raw, "dispatch_claim_id", where),
        already_consumed=flag(raw, "already_consumed", where),
    )
