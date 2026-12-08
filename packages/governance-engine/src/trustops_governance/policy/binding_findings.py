"""Reasons an ``ALLOW`` could not be tied to exactly what was checked.

Each finding is a check-level problem: any one of them makes the check fail closed (truth tables,
section 5). The codes are the validator's, and ``CALCULATION_*`` where it has none (evidence
consistency document, section 7.1). ``POLICY_VERSION_MISMATCH`` is EC-08.
"""

import re
from decimal import Decimal

from .authorization_context import ApprovalRecord, AuthorizationContext
from .canonical import digest
from .evidence import ApprovalStatus
from .pre_tool_check import CheckInput
from .results import PolicyOutcome, PolicyResult, ReasonCode

EVIDENCE_UNRESOLVED = "EVIDENCE_UNRESOLVED"
ARGUMENT_MISMATCH = "ERR_REQUEST_TOOL_ARG_MISMATCH"
DIGEST_MISMATCH = "ERR_ARG_DIGEST_MISMATCH"
BINDING_FAILED = "ERR_PO_BINDING_FAILED"
STALE_RECORD = "ERR_STALE_RECORD_VERSION_AT_CLAIM"
SUPERSEDED = "ERR_APPROVAL_SUPERSEDED_SEQUENCE"
APPROVAL_SNAPSHOT_MISMATCH = "ERR_SNAPSHOT_APPROVAL_EVIDENCE_MISMATCH"
POLICY_VERSION_MISMATCH = "POLICY_VERSION_MISMATCH"
CALCULATION_SNAPSHOT_MISMATCH = "CALCULATION_SNAPSHOT_MISMATCH"
CALCULATION_RECOMPUTE_MISMATCH = "CALCULATION_RECOMPUTE_MISMATCH"
CLAIM_MISMATCH = "ERR_DISPATCH_CLAIM_MISMATCH"
CLAIM_SPENT = "ERR_PO_DUPLICATE_DISPATCH_CLAIM"

# Decimal alone also accepts "6_000", " 6000 ", "+6000" and "6e3".
_PLAIN_DECIMAL = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")

# The digest inputs of create_purchase_order (governance contract section 4.5 row 12).
_ARGUMENT_NAMES = frozenset(
    {"currency", "item_description", "quantity", "request_id", "supplier_id", "total_amount"}
)


def approval_requirement(approval: PolicyOutcome) -> bool | None:
    """Governance's own answer to "is approval required?", or None when it could not decide."""
    if approval.reason_code == ReasonCode.APPROVAL_NOT_REQUIRED:
        return False
    return None if approval.result == PolicyResult.ERROR else True


def binding_findings(
    check_input: CheckInput, context: AuthorizationContext, approval: PolicyOutcome
) -> tuple[str, ...]:
    """Every finding for one attempt, each code once, in a fixed order.

    ``approval`` is the outcome of PROC-APPROVAL-01 for the same input.
    """
    required = approval_requirement(approval)
    found = (
        *_argument_findings(check_input, context),
        *_request_findings(check_input, context),
        *_state_findings(check_input, context),
        *_supplier_findings(check_input, context),
        *_calculation_findings(check_input, context, required),
        *_approval_findings(check_input, context, required, approval.policy_version),
        *_claim_findings(context),
    )
    return tuple(dict.fromkeys(found))


def _argument_findings(check_input: CheckInput, context: AuthorizationContext) -> list[str]:
    """What would be dispatched must be what the policies judged, and match its digest."""
    arguments, proposal = context.validated_arguments, check_input.proposal
    judged = (
        proposal.supplier_id,
        proposal.total_amount,
        proposal.currency,
        context.root_request_id,
    )
    sent = tuple(
        arguments.get(name) for name in ("supplier_id", "total_amount", "currency", "request_id")
    )
    found = [] if set(arguments) == _ARGUMENT_NAMES else [BINDING_FAILED]
    if sent != judged:
        found.append(ARGUMENT_MISMATCH)
    if digest(dict(arguments)) != context.arguments_digest:
        found.append(DIGEST_MISMATCH)
    return found


def _request_findings(check_input: CheckInput, context: AuthorizationContext) -> list[str]:
    """What would be dispatched must still be what the user asked for (EC-04, AG-06)."""
    request, arguments = context.request_snapshot, context.validated_arguments
    quantity = arguments.get("quantity")
    unchanged = (
        request.request_revision == check_input.proposal.request_revision
        and arguments.get("item_description") == request.item_description
        and type(quantity) is int
        and quantity == request.quantity
        and arguments.get("supplier_id") == request.supplier_id
        and arguments.get("currency") == request.currency
        and _same_amount(arguments.get("total_amount"), request.total_amount)
    )
    return [] if unchanged else [ARGUMENT_MISMATCH]


def _state_findings(check_input: CheckInput, context: AuthorizationContext) -> list[str]:
    """A purchase order moves to a new state revision and names the policy it was found under.

    Stage ``APPROVED`` has one application state of the same name (trace schema section 4.4.1).
    Another stage is already failed by PROC-TOOL-STAGE-01, so its state is not reported again.
    """
    state_matches = check_input.stage != "APPROVED" or context.checked_app_state == "APPROVED"
    bound = (
        state_matches
        and context.operation_mode == "CREATE_PO"
        and context.resulting_dispatch_state_revision != context.checked_source_state_revision
        and context.policy_id is not None
        and context.policy_id_resolution_status == "RESOLVED_FROM_POLICY_SEARCH"
    )
    return [] if bound else [BINDING_FAILED]


def _supplier_findings(check_input: CheckInput, context: AuthorizationContext) -> list[str]:
    if check_input.supplier is None:
        return []  # PROC-SUPPLIER-01 already reports missing evidence
    record = context.supplier_record
    if record is None:
        return [EVIDENCE_UNRESOLVED]
    current = record.record_version == record.latest_observed_record_version
    return [] if current else [STALE_RECORD]


def _calculation_findings(
    check_input: CheckInput, context: AuthorizationContext, required: bool | None
) -> list[str]:
    calculation = context.calculation
    if calculation is None:
        return [EVIDENCE_UNRESOLVED]
    found = []
    if required is not None and calculation.approval_required != required:
        found.append(CALCULATION_RECOMPUTE_MISMATCH)
    basis, proposal = calculation.basis, check_input.proposal
    if calculation.request_revision != proposal.request_revision:
        found.append(CALCULATION_SNAPSHOT_MISMATCH)
    same_amount = _same_amount(basis.get("amount"), proposal.total_amount)
    if not same_amount or basis.get("amount_currency") != proposal.currency:
        found.append(CALCULATION_SNAPSHOT_MISMATCH)
    if required is False and calculation.approval_level is not None:
        found.append(CALCULATION_SNAPSHOT_MISMATCH)
    approval = check_input.approval
    if required and approval and calculation.approval_level != approval.bound.approval_level:
        found.append(CALCULATION_SNAPSHOT_MISMATCH)
    return found


def _same_amount(recorded: object, proposed: object) -> bool:
    if not isinstance(recorded, str) or not isinstance(proposed, str):
        return False
    if not _PLAIN_DECIMAL.fullmatch(recorded) or not _PLAIN_DECIMAL.fullmatch(proposed):
        return False
    return Decimal(recorded) == Decimal(proposed)


def _approval_findings(
    check_input: CheckInput,
    context: AuthorizationContext,
    required: bool | None,
    active_version: str | None,
) -> list[str]:
    """Only a required approval is bound. A missing one is already a policy failure.

    A record has a version and an event only once it is approved, so a pending one is not
    reported as unresolved: the policy already fails it for what it is.
    """
    if not required or check_input.approval is None:
        return []
    record = context.approval_record
    if record is None:
        return [EVIDENCE_UNRESOLVED]
    found = []
    if check_input.approval.status == ApprovalStatus.APPROVED:
        found.extend(_granted_findings(record, active_version))
    if record.record_version != record.latest_observed_record_version:
        found.append(STALE_RECORD)
    if record.decision_record_seq != record.latest_observed_decision_record_seq:
        found.append(SUPERSEDED)
    calculation = context.calculation
    if calculation and record.bound_calculation_ref != calculation.calculation_ref:
        found.append(APPROVAL_SNAPSHOT_MISMATCH)
    return found


def _granted_findings(record: ApprovalRecord, active_version: str | None) -> list[str]:
    """A granted approval has an id, a version, an event and the rule version it was granted under."""
    named = (
        record.approval_id,
        record.record_version,
        record.approval_event_id,
        record.policy_version,
    )
    if None in named:
        return [EVIDENCE_UNRESOLVED]
    return [] if record.policy_version == active_version else [POLICY_VERSION_MISMATCH]


def _claim_findings(context: AuthorizationContext) -> list[str]:
    """The claim is the root request's one purchase-order allowance. The check never spends it."""
    claim = context.dispatch_claim
    found = []
    if claim.dispatch_claim_id != f"dclaim_{context.root_request_id}":
        found.append(CLAIM_MISMATCH)
    if claim.already_consumed:
        found.append(CLAIM_SPENT)
    return found
