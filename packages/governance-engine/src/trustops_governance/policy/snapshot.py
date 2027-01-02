"""The ``authorization_snapshot``: the record of exactly what one check looked at.

The keys are those of the trace schema (section 4.4.1). Values come from the same input the
policies judged, so a copy cannot differ from what was checked. Nothing is filled with a
placeholder: what was not given stays null. Currentness flags are derived, never accepted, and
compare the versions the caller supplied; ``authorize`` compares those copies with the source
records (GD-24) and any difference blocks. ``trusted_source_verified`` stays false because the
records are synthetic (evidence source records §5).
"""

from typing import Any

from .authorization_context import ApprovalRecord, AuthorizationContext
from .policy_schema import POLICY_APPROVAL
from .pre_tool_check import CheckInput
from .results import CheckOutcome, Verdict

CLAIM_SCOPE = "ONE_PER_ROOT_BUSINESS_REQUEST_NO_REVISION_KEY_OR_TRACE_RESET"

_Ref = dict[str, Any] | None


def build_snapshot(
    check_input: CheckInput,
    context: AuthorizationContext,
    outcome: CheckOutcome,
    required: bool | None,
) -> dict[str, Any]:
    allowed = outcome.aggregate.verdict == Verdict.ALLOW
    approval_outcome = next(o for o in outcome.outcomes if o.policy_id == POLICY_APPROVAL)
    supplier = _supplier_ref(check_input, context)
    approval = None if required is False else _approval_ref(check_input, context)
    return {
        **_request_fields(check_input, context),
        "supplier_evidence_ref": supplier,
        "calculation_evidence_ref": _calculation_ref(context),
        "approval_evidence_ref": approval,
        "policy_id": context.policy_id,
        "policy_id_resolution_status": context.policy_id_resolution_status,
        "policy_version": approval_outcome.policy_version,
        "policy_bundle_version": outcome.policy_bundle_version,
        "dispatch_claim": _claim(context, allowed, supplier, approval),
        "resulting_dispatch_state_revision": (
            context.resulting_dispatch_state_revision if allowed else None
        ),
    }


def _request_fields(check_input: CheckInput, context: AuthorizationContext) -> dict[str, Any]:
    return {
        "proposal_id": context.proposal_id,
        "validation_id": context.validation_id,
        "tool_name": check_input.proposal.tool,
        "validated_arguments": dict(context.validated_arguments),
        "arguments_digest": context.arguments_digest,
        "root_request_id": context.root_request_id,
        "request_revision": check_input.proposal.request_revision,
        "checked_source_state_revision": context.checked_source_state_revision,
        "checked_app_state": context.checked_app_state,
        "checked_policy_stage": check_input.stage,
        "operation_mode": context.operation_mode,
    }


def _supplier_ref(check_input: CheckInput, context: AuthorizationContext) -> _Ref:
    supplier, record = check_input.supplier, context.supplier_record
    if supplier is None or record is None:
        return None
    return {
        "supplier_check_result_id": record.supplier_check_result_id,
        "supplier_id": supplier.supplier_id,
        "supplier_status": supplier.status,
        "raw_supplier_status": record.raw_supplier_status,
        "directory_version": record.directory_version,
        "supplier_record_version": record.record_version,
        "latest_observed_supplier_record_version": record.latest_observed_record_version,
        "is_current_at_check": record.record_version == record.latest_observed_record_version,
    }


def _calculation_ref(context: AuthorizationContext) -> _Ref:
    calculation = context.calculation
    if calculation is None:
        return None
    return {
        "calculation_result_id": calculation.calculation_result_id,
        "calculation_ref": calculation.calculation_ref,
        "approval_required": calculation.approval_required,
        "approval_level": calculation.approval_level,
        "basis": dict(calculation.basis),
    }


def _approval_ref(check_input: CheckInput, context: AuthorizationContext) -> _Ref:
    approval, record = check_input.approval, context.approval_record
    if approval is None or record is None:
        return None
    bound = approval.bound
    current = (
        record.record_version == record.latest_observed_record_version
        and record.decision_record_seq == record.latest_observed_decision_record_seq
    )
    return {
        **_known_identity(record),
        "approval_id": record.approval_id,
        "approval_request_id": record.approval_request_id,
        "decision_status": approval.status,
        "bound_request_revision": bound.request_revision,
        "bound_calculation_ref": record.bound_calculation_ref,
        "bound_supplier_id": bound.supplier_id,
        "bound_amount": bound.total_amount,
        "bound_currency": bound.currency,
        "approval_level": bound.approval_level,
        "trusted_source_verified": False,  # synthetic records (source records §5)
        "approval_record_version": record.record_version,
        "latest_observed_approval_record_version": record.latest_observed_record_version,
        "decision_record_seq": record.decision_record_seq,
        "latest_observed_decision_record_seq": record.latest_observed_decision_record_seq,
        "is_current_at_check": current,
    }


def _known_identity(record: ApprovalRecord) -> dict[str, str]:
    """The records an approval can be traced to. An unknown one is left out, not written as null:
    the validator looks the event up whenever the key is present.
    """
    identity = {
        "approval_submission_result_id": record.approval_submission_result_id,
        "approval_event_id": record.approval_event_id,
    }
    return {name: value for name, value in identity.items() if value is not None}


def _claim(
    context: AuthorizationContext, allowed: bool, supplier: _Ref, approval: _Ref
) -> dict[str, Any]:
    """An ``ALLOW`` binds the record versions. It reads the claim and never consumes it."""
    return {
        "dispatch_claim_id": context.dispatch_claim.dispatch_claim_id,
        "claim_scope": CLAIM_SCOPE,
        "claim_status_at_check": "AVAILABLE_AT_CHECK" if allowed else "NOT_CLAIMED_BLOCKED",
        "bound_supplier_record_version": (supplier or {}).get("supplier_record_version"),
        "bound_approval_record_version": (approval or {}).get("approval_record_version"),
        "currentness_verified": allowed,
    }
