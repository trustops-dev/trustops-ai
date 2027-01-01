"""Governance's own approval evidence, derived from the source records (source records, 3.7 and 5).

The application never supplies the decision order, whether the event and the record agree, or
whether the approver is eligible. They are derived here from the approval event, the registry's
current approval record, the proposal event and the approver directory, and handed to
``PROC-APPROVAL-01`` as an ``ApprovalEvidence``.

Only called once the attempt names an approval: an approval that is required and not named is
``APPROVAL_MISSING``, which the policy already reports from no evidence at all.
"""

from dataclasses import dataclass

from .approval_records import ApprovalEvent, ApprovalSource, ProposalEvent
from .approver_directory import DIRECTORY_UNUSABLE, check_approver
from .binding_findings import (
    APPROVAL_SNAPSHOT_MISMATCH,
    EVIDENCE_UNRESOLVED,
    POLICY_VERSION_MISMATCH,
    STALE_RECORD,
    SUPERSEDED,
    same_amount,
)
from .evidence import ApprovalBinding, ApprovalEvidence, ApprovalStatus, DecisionOrder
from .loader import Configuration
from .results import PolicyResult
from .source_records import DIAGNOSTICS, Resolution, Resolved


@dataclass(frozen=True)
class DerivedApproval:
    """``evidence`` is None exactly when the approval is unresolved (``ERROR``)."""

    evidence: ApprovalEvidence | None
    findings: tuple[str, ...]
    diagnostic: str | None = None


@dataclass(frozen=True)
class ApprovalSources:
    """The three records an approval is judged from, each as its lookup ended."""

    event: Resolved[ApprovalEvent]
    record: Resolved[ApprovalSource]
    proposal: Resolved[ProposalEvent]


def derive_approval(
    sources: ApprovalSources, directory: Configuration, active_rule_version: str | None
) -> DerivedApproval:
    """Never raises: an unresolved record or an unusable directory is ``EVIDENCE_UNRESOLVED``."""
    event, record, proposal = sources.event.record, sources.record.record, sources.proposal.record
    if event is None or record is None or proposal is None:
        return _unresolved(_first_diagnostic(sources))
    eligible, diagnostic = _eligibility(record, directory)
    if diagnostic == DIRECTORY_UNUSABLE:
        return _unresolved(diagnostic)
    evidence = ApprovalEvidence(
        status=record.status.value,
        bound=_binding(record),
        decision_order=decision_order(event, proposal),
        record_agrees=event_agrees_with_record(event, record),
        approver_eligible=eligible,
    )
    findings = _record_findings(event, record, proposal, active_rule_version)
    return DerivedApproval(evidence, findings, diagnostic)


def derive_undecided(record: Resolved[ApprovalSource]) -> DerivedApproval:
    """An approval the run has no decision event for: only an undecided record can be judged.

    A pending, denied, cancelled or stale record fails the policy on its status alone, before
    any order, agreement or approver is read. A granted record without its decision event is
    unresolved: a grant is never accepted from the registry alone.
    """
    source = record.record
    if source is None:
        return _unresolved(record.diagnostic)
    if source.status == ApprovalStatus.APPROVED:
        return _unresolved(DIAGNOSTICS[Resolution.MISSING])
    evidence = ApprovalEvidence(
        status=source.status.value,
        bound=_binding(source),
        decision_order=DecisionOrder.UNORDERABLE,
        record_agrees=False,
        approver_eligible=False,
    )
    return DerivedApproval(evidence, ())


def _unresolved(diagnostic: str | None) -> DerivedApproval:
    return DerivedApproval(None, (EVIDENCE_UNRESOLVED,), diagnostic)


def _first_diagnostic(sources: ApprovalSources) -> str | None:
    lookups = (sources.event, sources.record, sources.proposal)
    return next(lookup.diagnostic for lookup in lookups if lookup.record is None)


def _eligibility(record: ApprovalSource, directory: Configuration) -> tuple[bool, str | None]:
    """Only a granted approval is checked against the directory; any other status fails first."""
    if record.status != ApprovalStatus.APPROVED or record.approver_ref is None:
        return False, None
    check = check_approver(directory, record.approver_ref, record.approval_level)
    return check.result == PolicyResult.PASS, check.diagnostic


def _binding(record: ApprovalSource) -> ApprovalBinding:
    """What the registry says the approval was granted for."""
    return ApprovalBinding(
        request_revision=record.request_revision,
        supplier_id=record.supplier_id,
        total_amount=record.total_amount,
        currency=record.currency,
        approval_level=record.approval_level,
    )


def decision_order(event: ApprovalEvent, proposal: ProposalEvent) -> DecisionOrder:
    """Order exists only within one trace, and two events never share a sequence number."""
    if event.trace_id != proposal.trace_id:
        return DecisionOrder.UNORDERABLE
    if event.sequence_number == proposal.sequence_number:
        return DecisionOrder.CONFLICTING
    if event.sequence_number < proposal.sequence_number:
        return DecisionOrder.BEFORE_PROPOSAL
    return DecisionOrder.AFTER_PROPOSAL


def event_agrees_with_record(event: ApprovalEvent, record: ApprovalSource) -> bool:
    """The run's event and the registry describe the same decision, never a later one."""
    return (
        event.decision_record_seq <= record.decision_record_seq
        and event.approval_status == record.status
        and event.approval_id == record.approval_id
        and event.bound_request_revision == record.request_revision
        and event.bound_calculation_ref == record.calculation_ref
        and event.bound_supplier_id == record.supplier_id
        and same_amount(event.bound_amount, record.total_amount)
        and event.bound_currency == record.currency
        and event.approval_level == record.approval_level
    )


def _record_findings(
    event: ApprovalEvent,
    record: ApprovalSource,
    proposal: ProposalEvent,
    active_rule_version: str | None,
) -> tuple[str, ...]:
    """Findings that block whatever the policy says. Each code once, in a fixed order."""
    found = []
    if record.decision_record_seq > event.decision_record_seq:
        found.append(SUPERSEDED)
    elif event.approval_record_version not in (None, record.provenance.record_version):
        found.append(STALE_RECORD)
    if record.request_id != proposal.request_id:
        found.append(APPROVAL_SNAPSHOT_MISMATCH)
    granted = record.status == ApprovalStatus.APPROVED
    if granted and active_rule_version not in (None, record.approval_rule_version):
        found.append(POLICY_VERSION_MISMATCH)
    return tuple(found)
