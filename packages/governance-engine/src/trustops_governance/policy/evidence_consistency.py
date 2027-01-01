"""Supplied copies against their source records (evidence consistency rules EC-01 to EC-04, EC-07).

The application copies a supplier result and a calculation result into the check input. Those
copies are claims. Each one is compared, field by field, with the record resolved from source,
and the source record is compared with the attempt itself. Any difference is a finding, and any
finding makes the check fail closed. A record that did not resolve is ``EVIDENCE_UNRESOLVED``.

``authorize`` runs them through ``attempt_findings`` on the records ``evidence_resolution`` looked
up through the platform's resolver (GD-24).
"""

from .approval_evidence import ApprovalSources, DerivedApproval
from .approval_records import ApprovalEvent, ApprovalSource, ProposalEvent
from .authorization_context import (
    ApprovalRecord,
    AuthorizationContext,
    Calculation,
    RequestSnapshot,
    SupplierRecord,
)
from .binding_findings import (
    APPROVAL_SNAPSHOT_MISMATCH,
    ARGUMENT_MISMATCH,
    BINDING_FAILED,
    CALCULATION_RECOMPUTE_MISMATCH,
    CALCULATION_SNAPSHOT_MISMATCH,
    DIGEST_MISMATCH,
    EVIDENCE_UNRESOLVED,
    POLICY_VERSION_MISMATCH,
    STALE_RECORD,
    same_amount,
)
from .canonical import digest
from .evidence import ApprovalEvidence, SupplierEvidence
from .evidence_resolution import AttemptEvidence
from .pre_tool_check import CheckInput
from .source_records import CalculationResult, RequestRecord, Resolved, SupplierResult

SUPPLIER_MISMATCH = "ERR_SNAPSHOT_SUPPLIER_EVIDENCE_MISMATCH"


def attempt_findings(
    evidence: AttemptEvidence,
    derived: DerivedApproval | None,
    check_input: CheckInput,
    context: AuthorizationContext,
    required: bool | None,
    active_rule_version: str | None,
) -> tuple[str, ...]:
    """EC-01 to EC-04 and EC-07 for one attempt, each code once, in a fixed order.

    ``check_input`` holds the application's copies, not the source evidence. ``derived`` is
    None exactly when no approval was looked up; its own findings are included. EC-03 needs the
    decision event, so an undecided approval (no event) is judged by the policy alone.
    """
    found = [
        *supplier_findings(evidence.supplier.resolved, check_input, context),
        *calculation_findings(
            evidence.calculation.resolved, check_input, context, required, active_rule_version
        ),
    ]
    sources = evidence.approval_sources
    if sources is not None:
        found += approval_copy_findings(sources, check_input, context)
    if derived is not None:
        found += derived.findings
    found += request_findings(evidence.request.resolved, evidence.proposal.resolved, context)
    found += proposal_findings(evidence.proposal.resolved, check_input, context)
    return tuple(dict.fromkeys(found))


def supplier_evidence(source: SupplierResult) -> SupplierEvidence:
    """What PROC-SUPPLIER-01 judges: the source record, never the application's copy."""
    return SupplierEvidence(
        lookup_outcome=source.lookup_outcome.value,
        supplier_id=source.supplier_id,
        status=source.status,
    )


def supplier_findings(
    resolved: Resolved[SupplierResult], check_input: CheckInput, context: AuthorizationContext
) -> list[str]:
    """EC-01. Each code once, in a fixed order."""
    source = resolved.record
    if source is None:
        return [EVIDENCE_UNRESOLVED]
    agrees = (
        _supplier_belongs_to_attempt(source, check_input, context)
        and _supplier_copy_agrees(source, context.supplier_record)
        and _supplier_evidence_agrees(source, check_input.supplier)
    )
    found = [] if agrees else [SUPPLIER_MISMATCH]
    if source.record_version_is_stale:
        found.append(STALE_RECORD)
    return found


def _supplier_belongs_to_attempt(
    source: SupplierResult, check_input: CheckInput, context: AuthorizationContext
) -> bool:
    proposal = check_input.proposal
    return (
        source.trace_id == context.trace_id
        and source.request_id == context.root_request_id
        and source.request_revision == proposal.request_revision
        and source.supplier_id == proposal.supplier_id
    )


def _supplier_copy_agrees(source: SupplierResult, copy: SupplierRecord | None) -> bool:
    if copy is None:
        return False
    return (
        copy.supplier_check_result_id == source.supplier_check_result_id
        and copy.raw_supplier_status == source.raw_status
        and copy.directory_version == source.directory_version
        and copy.record_version == source.provenance.record_version
        and copy.latest_observed_record_version == source.latest_record_version
    )


def _supplier_evidence_agrees(source: SupplierResult, copy: SupplierEvidence | None) -> bool:
    return copy == supplier_evidence(source)


def calculation_findings(
    resolved: Resolved[CalculationResult],
    check_input: CheckInput,
    context: AuthorizationContext,
    required: bool | None,
    active_rule_version: str | None,
) -> list[str]:
    """EC-02. ``required`` is governance's own recomputation, None when it could not decide."""
    source = resolved.record
    if source is None:
        return [EVIDENCE_UNRESOLVED]
    found = []
    if not _calculation_belongs_to_attempt(source, check_input, context):
        found.append(CALCULATION_SNAPSHOT_MISMATCH)
    if not _calculation_copy_agrees(source, context.calculation):
        found.append(CALCULATION_SNAPSHOT_MISMATCH)
    if required is not None and source.approval_required != required:
        found.append(CALCULATION_RECOMPUTE_MISMATCH)
    if active_rule_version is not None and source.approval_rule_version != active_rule_version:
        found.append(POLICY_VERSION_MISMATCH)
    return list(dict.fromkeys(found))


def _calculation_belongs_to_attempt(
    source: CalculationResult, check_input: CheckInput, context: AuthorizationContext
) -> bool:
    proposal = check_input.proposal
    return (
        source.trace_id == context.trace_id
        and source.request_id == context.root_request_id
        and source.request_revision == proposal.request_revision
        and same_amount(source.amount, proposal.total_amount)
        and source.currency == proposal.currency
    )


def _calculation_copy_agrees(source: CalculationResult, copy: Calculation | None) -> bool:
    if copy is None:
        return False
    return (
        copy.calculation_result_id == source.calculation_result_id
        and copy.calculation_ref == source.calculation_ref
        and copy.request_revision == source.request_revision
        and copy.approval_required == source.approval_required
        and copy.approval_level == source.approval_level
        and same_amount(copy.basis.get("amount"), source.amount)
        and copy.basis.get("amount_currency") == source.currency
    )


def approval_copy_findings(
    sources: ApprovalSources, check_input: CheckInput, context: AuthorizationContext
) -> list[str]:
    """EC-03: the application's approval copies against the event and record they name."""
    event, record = sources.event.record, sources.record.record
    if event is None or record is None:
        return [EVIDENCE_UNRESOLVED]
    agrees = _approval_copy_agrees(
        event, record, context.approval_record
    ) and _approval_evidence_agrees(record, check_input.approval)
    return [] if agrees else [APPROVAL_SNAPSHOT_MISMATCH]


def _approval_copy_agrees(
    event: ApprovalEvent, record: ApprovalSource, copy: ApprovalRecord | None
) -> bool:
    """The copy names the event the run saw, and the record as the registry now holds it."""
    if copy is None:
        return False
    return (
        copy.approval_event_id == event.event_id
        and copy.approval_id == record.approval_id
        and copy.approval_request_id == record.approval_request_id
        and copy.bound_calculation_ref == record.calculation_ref
        and copy.policy_version == record.approval_rule_version
        and copy.record_version == event.approval_record_version
        and copy.latest_observed_record_version == record.provenance.record_version
        and copy.decision_record_seq == event.decision_record_seq
        and copy.latest_observed_decision_record_seq == record.decision_record_seq
    )


def _approval_evidence_agrees(record: ApprovalSource, copy: ApprovalEvidence | None) -> bool:
    """The status and binding the application reports. What governance derives is not compared."""
    if copy is None:
        return False
    bound = copy.bound
    return (
        copy.status == record.status
        and bound.request_revision == record.request_revision
        and bound.supplier_id == record.supplier_id
        and same_amount(bound.total_amount, record.total_amount)
        and bound.currency == record.currency
        and bound.approval_level == record.approval_level
    )


def request_findings(
    request: Resolved[RequestRecord],
    proposal: Resolved[ProposalEvent],
    context: AuthorizationContext,
) -> list[str]:
    """EC-04: the request the user made, against the proposed arguments and the supplied copy."""
    source, event = request.record, proposal.record
    if source is None or event is None:
        return [EVIDENCE_UNRESOLVED]
    agrees = _arguments_follow_request(source, event) and _request_copy_agrees(
        source, context.request_snapshot
    )
    return [] if agrees and source.request_id == context.root_request_id else [ARGUMENT_MISMATCH]


def _arguments_follow_request(source: RequestRecord, event: ProposalEvent) -> bool:
    arguments, quantity = event.arguments, event.arguments.get("quantity")
    return (
        event.request_id == source.request_id
        and event.request_revision == source.request_revision
        and arguments.get("request_id") == source.request_id
        and arguments.get("item_description") == source.item_description
        and type(quantity) is int
        and quantity == source.quantity
        and arguments.get("supplier_id") == source.supplier_id
        and same_amount(arguments.get("total_amount"), source.total_amount)
        and arguments.get("currency") == source.currency
    )


def _request_copy_agrees(source: RequestRecord, copy: RequestSnapshot) -> bool:
    return (
        copy.request_revision == source.request_revision
        and copy.item_description == source.item_description
        and copy.quantity == source.quantity
        and same_amount(copy.total_amount, source.total_amount)
        and copy.currency == source.currency
        and copy.supplier_id == source.supplier_id
    )


def proposal_findings(
    proposal: Resolved[ProposalEvent], check_input: CheckInput, context: AuthorizationContext
) -> list[str]:
    """EC-07: the recorded proposal is the attempt being checked, with an honest digest."""
    event = proposal.record
    if event is None:
        return [EVIDENCE_UNRESOLVED]
    found = [] if _proposal_is_the_attempt(event, check_input, context) else [BINDING_FAILED]
    recomputed = digest(dict(event.arguments))
    if recomputed != event.arguments_digest or recomputed != context.arguments_digest:
        found.append(DIGEST_MISMATCH)
    return found


def _proposal_is_the_attempt(
    event: ProposalEvent, check_input: CheckInput, context: AuthorizationContext
) -> bool:
    return (
        event.trace_id == context.trace_id
        and event.proposal_id == context.proposal_id
        and event.tool_name == check_input.proposal.tool
        and event.request_revision == check_input.proposal.request_revision
        and dict(event.arguments) == dict(context.validated_arguments)
    )
