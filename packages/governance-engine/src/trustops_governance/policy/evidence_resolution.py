"""The source records one attempt names, looked up through the platform's resolver (GD-24).

Each record is named by the attempt itself (evidence consistency §3, source records §1 and §3):

* the request by the root request id and the proposal's revision;
* the supplier and calculation results by the trace and the result ids of the supplied copies;
* the proposal event by the trace and ``proposal_event_id``;
* the approval record, only when governance's own recomputation says approval is required and
  the attempt names an approval; and its decision event, when the attempt names one (an
  undecided approval has none yet).

A record the attempt does not name is ``MISSING``. The resolver only finds records; this module
judges them with ``source_records.resolve``. A source that cannot be read is ``UNREADABLE``.
Any other exception from the resolver is not caught: the check then gives no verdict at all.
"""

import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from ..ports.evidence_resolver import EvidenceResolver, EvidenceSourceUnavailable, RecordKind
from .approval_evidence import ApprovalSources, DerivedApproval
from .approval_records import (
    ApprovalEvent,
    ApprovalSource,
    ProposalEvent,
    read_approval_event,
    read_approval_record,
    read_proposal_event,
)
from .authorization_context import AuthorizationContext
from .pre_tool_check import CheckInput
from .source_records import (
    CalculationResult,
    Provenance,
    RequestRecord,
    Resolution,
    Resolved,
    SupplierResult,
    read_calculation_result,
    read_request,
    read_supplier_result,
    resolve,
)

_UNNAMED = "the attempt names no reference for this record"


@dataclass(frozen=True)
class Lookup[Record]:
    """One lookup: what was asked for and how it ended. ``reference`` is None when unnamed."""

    kind: RecordKind
    reference: Mapping[str, str] | None
    resolved: Resolved[Record]


@dataclass(frozen=True)
class AttemptEvidence:
    request: Lookup[RequestRecord]
    supplier: Lookup[SupplierResult]
    calculation: Lookup[CalculationResult]
    proposal: Lookup[ProposalEvent]
    approval_event: Lookup[ApprovalEvent] | None  # None when no decision event is named
    approval_record: Lookup[ApprovalSource] | None  # None when no approval is looked up

    @property
    def approval_sources(self) -> ApprovalSources | None:
        if self.approval_event is None or self.approval_record is None:
            return None
        return ApprovalSources(
            event=self.approval_event.resolved,
            record=self.approval_record.resolved,
            proposal=self.proposal.resolved,
        )


def resolve_attempt(
    resolver: EvidenceResolver,
    check_input: CheckInput,
    context: AuthorizationContext,
    *,
    look_up_approval: bool,
) -> AttemptEvidence:
    """Look up every record the attempt names. Never raises for a missing or bad record."""
    trace = context.trace_id
    supplier, calculation = context.supplier_record, context.calculation
    approval = context.approval_record if look_up_approval else None
    event_id = None if approval is None else approval.approval_event_id
    return AttemptEvidence(
        request=_lookup(
            resolver,
            RecordKind.REQUEST,
            {
                "request_id": context.root_request_id,
                "request_revision": check_input.proposal.request_revision,
            },
            read_request,
        ),
        supplier=_lookup(
            resolver,
            RecordKind.SUPPLIER_RESULT,
            None
            if supplier is None
            else {"trace_id": trace, "supplier_check_result_id": supplier.supplier_check_result_id},
            read_supplier_result,
        ),
        calculation=_lookup(
            resolver,
            RecordKind.CALCULATION_RESULT,
            None
            if calculation is None
            else {"trace_id": trace, "calculation_result_id": calculation.calculation_result_id},
            read_calculation_result,
        ),
        proposal=_lookup(
            resolver,
            RecordKind.PROPOSAL_EVENT,
            {"trace_id": trace, "event_id": context.proposal_event_id},
            read_proposal_event,
        ),
        approval_event=None
        if event_id is None
        else _lookup(
            resolver,
            RecordKind.APPROVAL_EVENT,
            {"trace_id": trace, "event_id": event_id},
            read_approval_event,
        ),
        approval_record=None
        if approval is None
        else _lookup(
            resolver,
            RecordKind.APPROVAL_RECORD,
            {"approval_request_id": approval.approval_request_id},
            read_approval_record,
        ),
    )


def _lookup[Record](
    resolver: EvidenceResolver,
    kind: RecordKind,
    reference: Mapping[str, str] | None,
    read: Callable[[Mapping[str, Any]], Record],
) -> Lookup[Record]:
    if reference is None:
        return Lookup(kind, None, Resolved(Resolution.MISSING, detail=_UNNAMED))
    try:
        # A private copy: the resolver's records cannot change after they were judged.
        matches = copy.deepcopy(resolver.lookup(kind, dict(reference)))
    except EvidenceSourceUnavailable as error:
        detail = f"the source cannot be read: {error}"
        return Lookup(kind, reference, Resolved(Resolution.UNREADABLE, detail=detail))
    return Lookup(kind, reference, resolve(matches, reference, read))


class _HasProvenance(Protocol):
    @property
    def provenance(self) -> Provenance: ...


def resolution_report(evidence: AttemptEvidence, derived: DerivedApproval | None) -> dict[str, Any]:
    """What was looked up, how each lookup ended and where each found record came from.

    This is the engine's answer only: the trace has no agreed place for it yet (GD-24 point 3).
    """
    lookups: list[Lookup[Any]] = [
        evidence.request,
        evidence.supplier,
        evidence.calculation,
        evidence.proposal,
    ]
    lookups += [x for x in (evidence.approval_event, evidence.approval_record) if x is not None]
    return {
        "records": [_entry(lookup) for lookup in lookups],
        "approval_diagnostic": None if derived is None else derived.diagnostic,
    }


def _entry(lookup: Lookup[Any]) -> dict[str, Any]:
    resolved = lookup.resolved
    record: _HasProvenance | None = resolved.record
    return {
        "record_kind": lookup.kind.value,
        "reference": None if lookup.reference is None else dict(lookup.reference),
        "resolution": resolved.resolution.value,
        "diagnostic": resolved.diagnostic,
        "detail": resolved.detail,
        "provenance": None if record is None else _provenance(record.provenance),
    }


def _provenance(provenance: Provenance) -> dict[str, Any]:
    return {
        "source_id": provenance.source_id,
        "record_version": provenance.record_version,
        "synthetic": provenance.synthetic,
    }
