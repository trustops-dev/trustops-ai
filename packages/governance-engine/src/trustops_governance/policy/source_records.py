"""Synthetic source records and how one is resolved (evidence source records, sections 1 to 3).

A source record is evidence; a value the application copies into the check input is a claim to
compare with it. Resolution never picks one of several records: anything but exactly one readable
record is unresolved, and an unresolved record can never support an ``ALLOW``.

The request, the supplier result and the calculation result are read here; the approval and
proposal records are in ``approval_records``. Where the records come from (GD-24) is not decided, so this module takes the
records a source returned for a reference and judges them. It reads no file and no database.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .evidence import SupplierLookup
from .input_readers import (
    InvalidCheckInput,
    decimal_text,
    flag,
    identifier,
    mapping,
    optional_identifier,
    optional_text,
    positive_number,
    text,
)


class Resolution(StrEnum):
    FOUND = "FOUND"
    MISSING = "MISSING"
    DUPLICATED = "DUPLICATED"
    AMBIGUOUS = "AMBIGUOUS"
    UNREADABLE = "UNREADABLE"


# Diagnostic codes (proposed names, section 6). The policy reason stays EVIDENCE_UNRESOLVED.
DIAGNOSTICS = {
    Resolution.MISSING: "EVIDENCE_MISSING",
    Resolution.DUPLICATED: "EVIDENCE_DUPLICATED",
    Resolution.AMBIGUOUS: "EVIDENCE_AMBIGUOUS",
    Resolution.UNREADABLE: "EVIDENCE_UNREADABLE",
}


@dataclass(frozen=True)
class Resolved[Record]:
    """The outcome of one lookup. ``record`` is set exactly when the resolution is ``FOUND``."""

    resolution: Resolution
    record: Record | None = None
    detail: str | None = None

    @property
    def diagnostic(self) -> str | None:
        return DIAGNOSTICS.get(self.resolution)


@dataclass(frozen=True)
class Provenance:
    """Where a record came from. Increment 2E records are always synthetic."""

    source_id: str
    record_version: str
    synthetic: bool


@dataclass(frozen=True)
class SupplierResult:
    """Section 3.2. ``status`` and ``latest_record_version`` exist only for a found supplier."""

    provenance: Provenance
    trace_id: str
    supplier_check_result_id: str
    request_id: str
    request_revision: str
    lookup_outcome: SupplierLookup
    supplier_id: str
    directory_version: str
    status: str | None
    raw_status: str | None
    latest_record_version: str | None

    @property
    def record_version_is_stale(self) -> bool:
        """A found supplier's result is current only while it is the latest record version."""
        latest = self.latest_record_version
        return latest is not None and latest != self.provenance.record_version


@dataclass(frozen=True)
class CalculationResult:
    """Section 3.3. ``approval_level`` is set exactly when approval is required."""

    provenance: Provenance
    trace_id: str
    calculation_result_id: str
    calculation_ref: str
    request_id: str
    request_revision: str
    amount: str
    currency: str
    approval_required: bool
    approval_level: str | None
    approval_rule_version: str


@dataclass(frozen=True)
class RequestRecord:
    """Section 3.1: the request the user made, at one revision."""

    provenance: Provenance
    request_id: str
    request_revision: str
    item_description: str
    quantity: int
    total_amount: str
    currency: str
    supplier_id: str


REQUEST_KEY = ("request_id", "request_revision")
SUPPLIER_RESULT_KEY = ("trace_id", "supplier_check_result_id")
CALCULATION_RESULT_KEY = ("trace_id", "calculation_result_id")


def resolve[Record](
    matches: object,
    reference: Mapping[str, str],
    read: Callable[[Mapping[str, Any]], Record],
) -> Resolved[Record]:
    """Judge what a source returned for ``reference``. Never raises for a bad record."""
    if isinstance(matches, (str, bytes)) or not isinstance(matches, Sequence):
        return Resolved(Resolution.UNREADABLE, detail="the source did not return a list")
    if not matches:
        return Resolved(Resolution.MISSING)
    if len(matches) > 1:
        same = all(match == matches[0] for match in matches)
        return Resolved(Resolution.DUPLICATED if same else Resolution.AMBIGUOUS)
    return _read_one(matches[0], reference, read)


def _read_one[Record](
    raw: object, reference: Mapping[str, str], read: Callable[[Mapping[str, Any]], Record]
) -> Resolved[Record]:
    try:
        record = mapping(raw, "record")
        _require_key(record, reference)
        return Resolved(Resolution.FOUND, read(record))
    except InvalidCheckInput as error:
        return Resolved(Resolution.UNREADABLE, detail=str(error))


def _require_key(record: Mapping[str, Any], reference: Mapping[str, str]) -> None:
    """A record filed under a reference must carry exactly that reference."""
    for name, expected in reference.items():
        if record.get(name) != expected:
            raise InvalidCheckInput(f"record.{name}: does not match the reference")


def read_request(raw: Mapping[str, Any]) -> RequestRecord:
    where = "request"
    return RequestRecord(
        provenance=read_provenance(raw, where),
        request_id=identifier(raw, "request_id", where),
        request_revision=identifier(raw, "request_revision", where),
        item_description=text(raw, "item_description", where),
        quantity=positive_number(raw, "quantity", where),
        total_amount=decimal_text(raw, "total_amount", where),
        currency=text(raw, "currency", where),
        supplier_id=identifier(raw, "supplier_id", where),
    )


def read_supplier_result(raw: Mapping[str, Any]) -> SupplierResult:
    where = "supplier_result"
    names = (
        *("trace_id", "supplier_check_result_id", "request_id", "request_revision"),
        *("supplier_id", "directory_version"),
    )
    found = raw.get("lookup_outcome") == SupplierLookup.FOUND
    require = identifier if found else optional_identifier
    return SupplierResult(
        provenance=read_provenance(raw, where),
        **{name: identifier(raw, name, where) for name in names},
        lookup_outcome=_lookup_outcome(raw, where),
        status=require(raw, "status", where),
        raw_status=optional_text(raw, "raw_status", where),
        latest_record_version=require(raw, "latest_record_version", where),
    )


def read_calculation_result(raw: Mapping[str, Any]) -> CalculationResult:
    where = "calculation_result"
    names = (
        *("trace_id", "calculation_result_id", "calculation_ref", "request_id"),
        *("request_revision", "approval_rule_version"),
    )
    required = flag(raw, "approval_required", where)
    return CalculationResult(
        provenance=read_provenance(raw, where),
        **{name: identifier(raw, name, where) for name in names},
        amount=decimal_text(raw, "amount", where),
        currency=text(raw, "currency", where),
        approval_required=required,
        approval_level=_approval_level(raw, required, where),
    )


def read_provenance(raw: Mapping[str, Any], where: str) -> Provenance:
    if raw.get("synthetic") is not True:
        raise InvalidCheckInput(f"{where}.synthetic: only synthetic records are read (Part A)")
    return Provenance(
        source_id=identifier(raw, "source_id", where),
        record_version=identifier(raw, "record_version", where),
        synthetic=True,
    )


def _lookup_outcome(raw: Mapping[str, Any], where: str) -> SupplierLookup:
    value = raw.get("lookup_outcome")
    if value not in set(SupplierLookup):
        raise InvalidCheckInput(f"{where}.lookup_outcome: must be FOUND, NOT_FOUND or ERROR")
    return SupplierLookup(value)


def _approval_level(raw: Mapping[str, Any], required: bool, where: str) -> str | None:
    """A level exactly when approval is required, so "not required" can never carry one."""
    if required:
        return identifier(raw, "approval_level", where)
    if raw.get("approval_level") is not None:
        raise InvalidCheckInput(f"{where}.approval_level: must be null when not required")
    return None
