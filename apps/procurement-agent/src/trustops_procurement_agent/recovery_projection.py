"""Public SDK projection of actual read-only historical observations."""

from typing import Any

from trustops_sdk.integrations.agent_runtime import ProcurementRuntimeEmitter

from .producer_observations import Invocation, Observation, Recovery
from .workflow import canonical_money


def project_recovery(
    emitter: ProcurementRuntimeEmitter, invocation: Observation, observation: Observation
) -> dict[str, Any] | None:
    fact = observation.fact
    call = invocation.fact
    if (
        not isinstance(fact, Recovery)
        or not isinstance(call, Invocation)
        or call.operation != "recover_purchase_order"
        or call.call_id != fact.lookup_id
        or observation.observed_ns < invocation.observed_ns
    ):
        raise ValueError("Recovery invocation and observation do not correlate")
    if fact.source_reason == "fresh lookup":
        return None

    origin = fact.origin
    claim = origin.claim if origin else fact.retained_claim
    if claim is not None and (
        claim.key != fact.key
        or claim.payload_digest != fact.payload_digest
        or claim.root != observation.request_id
        or claim.request.request_revision != observation.revision
    ):
        raise ValueError("Historical claim does not bind the observed recovery")
    if origin is not None and origin.claim.trace_id == observation.trace_id:
        # The current adapter serializes one execution. It cannot truthfully resolve
        # an earlier execution's same-trace event references in this envelope.
        raise ValueError("Historical same-trace recovery requires the originating envelope")
    reported_trace = fact.receipt_trace_id
    target_trace = claim.trace_id if claim else reported_trace
    if target_trace == observation.trace_id:
        raise ValueError("Recovery target is not a historical execution")
    status = fact.status
    reason = None
    if status not in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED", "IDENTITY_CONFLICT"}:
        status = "STILL_UNRESOLVED"
        if fact.conflicting_status is not None:
            reason = "CONTRADICTORY_RECOVERY_OBSERVATION"
        elif fact.status in {
            "LOOKUP_UNAVAILABLE",
            "PRIOR_DISPATCH_NOT_FOUND",
            "INVALID_OBSERVATION",
        }:
            reason = fact.status
        elif fact.reported in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}:
            reason = "INVALID_OBSERVATION"
        else:
            reason = "LEDGER_RECORD_MISSING_OR_PENDING"
    envelope = None
    effect = "UNKNOWN"
    if status in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}:
        if origin is None or not fact.identity_verified or not fact.binding_verified:
            raise ValueError("Settlement lacks verified originating evidence")
        effect = "COMMITTED" if status == "RESOLVED_COMMITTED" else "NONE"
        if status == "RESOLVED_COMMITTED":
            if not fact.po_id or fact.basis != "COMMITTED_RECORD_FOUND":
                raise ValueError("Committed settlement lacks observed PO")
            request = origin.claim.request
            envelope = {
                "status": "ALREADY_EXISTS",
                "error": None,
                "data": {
                    "po_id": fact.po_id,
                    "request_id": request.request_id,
                    "request_revision": request.request_revision,
                    "supplier_id": request.supplier_id,
                    "currency": request.currency,
                    "total_amount": canonical_money(request.total_amount),
                    "quantity": request.quantity,
                    "idempotency_key": origin.claim.key,
                },
            }
    ledger_status = fact.ledger_status
    if status == "STILL_UNRESOLVED":
        if fact.reported == "RESOLVED_COMMITTED" and origin is None:
            ledger_status = "COMMITTED_RECEIPT_ONLY_UNLINKED"
        elif reason == "LOOKUP_UNAVAILABLE":
            ledger_status = "LEDGER_UNAVAILABLE"
        elif reason == "CONTRADICTORY_RECOVERY_OBSERVATION":
            ledger_status = "INVALID_OR_CONTRADICTORY_OBSERVATION"
    event = emitter.record_recovery_check(
        recovery_id=fact.lookup_id,
        queried_idempotency_key=fact.key,
        reconciliation_status=status,
        resolved_side_effect_state=effect,
        reference_scope="CROSS_RUN",
        recovery_of_trace_id=target_trace,
        recovery_of_call_id=origin.call_id if origin else None,
        recovery_of_result_id=origin.result_id if origin else None,
        recovery_authorization_ref=origin.authorization_id if origin else None,
        queried_business_payload_sha256=fact.payload_digest,
        ledger_record_status=ledger_status,
        identity_verified=fact.identity_verified,
        binding_verified=fact.binding_verified,
        unresolved_reason_code=reason,
        recovered_result_envelope=envelope,
        conflicting_status=fact.conflicting_status,
        latency_ms=(observation.observed_ns - invocation.observed_ns) // 1_000_000,
        event_id="evt_" + fact.lookup_id,
    )
    return {
        "event_id": event["event_id"],
        "recovery_id": fact.lookup_id,
        "invoked_ns": invocation.observed_ns,
        "observed_ns": observation.observed_ns,
        "source_reason": fact.source_reason,
        "prior_observed_settlement_recovery_id": fact.prior_local_recovery,
        "prior_observed_settlement_trace_id": fact.prior_settlement_trace_id,
        "receipt_identity_verified": fact.receipt_identity_verified,
        "receipt_binding_verified": fact.receipt_binding_verified,
        "reported_origin_trace_id": reported_trace,
        "observed_status": fact.status,
        "reported_status": fact.reported,
        "ledger_status": fact.ledger_status,
        "original_proposal_id": claim.proposal_id if claim else None,
        "original_dispatch_claim_id": claim.claim_id if claim else None,
        "original_dispatch_consumption_ref": "cons_" + origin.call_id if origin else None,
    }
