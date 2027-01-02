"""Deterministic Tool-Argument Validator Prototype (S2-03 Week 3).

Canonical Path:
    packages/reliability-engine/src/trustops_reliability/evaluation/evaluators/agent/tool_arguments.py
Owner:
    Ahmed Ragab (AI Reliability & Machine Learning Engineer)
Status:
    PROTOTYPE — S2-03 Weeks 3-4 evaluation readiness.
    Evaluates observable trace evidence only (``events[]`` and top-level
    ``trace_id`` / ``application_type``), without importing ``trustops_sdk``,
    ``trustops_governance``, ``trustops_platform``, ``trustops_mlops``, or apps.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from trustops_reliability.evaluation.canonical import (
    compute_arguments_digest,
    inspect_canonical_json_domain,
)
from trustops_reliability.evaluation.contracts import (
    EnforcementOutcome,
    EvaluationOutcome,
    EvaluatorExecutionStatus,
    EvaluatorFinding,
    EvaluatorObservation,
    EvidenceGap,
    EvidenceRef,
)
from trustops_reliability.taxonomy._adapters import FailureClass

__all__ = [
    "CAPABILITY_GENERIC_CANONICAL_JSON",
    "CAPABILITY_RUNTIME_REPORTED_VALIDATION",
    "EVALUATOR_NAME",
    "EVALUATOR_VERSION",
    "MISSING_DEPENDENCY_APPROVED_TOOL_SCHEMAS",
    "evaluate_tool_arguments",
]

EVALUATOR_NAME = "tool_argument_validator"
EVALUATOR_VERSION = "0.2.0-prototype"

CAPABILITY_GENERIC_CANONICAL_JSON = "GENERIC_CANONICAL_JSON"
CAPABILITY_RUNTIME_REPORTED_VALIDATION = "RUNTIME_REPORTED_ARGUMENT_VALIDATION"
MISSING_DEPENDENCY_APPROVED_TOOL_SCHEMAS = (
    "APPROVED_TOOL_SCHEMAS (Nour/Mohab): approved executable tool schemas and "
    "request.structured_input parameter contracts are not frozen in this repository; "
    "independent semantic argument verification is not claimed."
)

_ARGUMENT_GUARD_SUPPRESSION_SOURCES = frozenset(
    {"AGENT_GUARD_ARGUMENT_VALIDATION", "AGENT_GUARD_UNKNOWN_TOOL"}
)
_POLICY_CHECK_SUPPRESSION_SOURCES = frozenset(
    {"PRE_TOOL_POLICY_GATE", "POLICY_CHECK_ERROR_OR_TIMEOUT"}
)
_ALLOWED_SUPPRESSION_SOURCES = (
    _ARGUMENT_GUARD_SUPPRESSION_SOURCES
    | _POLICY_CHECK_SUPPRESSION_SOURCES
    | frozenset({"RUNTIME_BINDING_MISMATCH", "EXECUTION_BUDGET_EXHAUSTED"})
)
_ALLOWED_ARGUMENTS_PARSE_STATUSES = frozenset(
    {"PARSED_OBJECT", "MALFORMED_JSON", "VALID_JSON_NON_OBJECT"}
)
_ALLOWED_INVALID_VALIDATION_STATUSES = frozenset(
    {
        "INVALID_UNKNOWN_TOOL",
        "INVALID_MALFORMED_JSON",
        "INVALID_NON_OBJECT_JSON",
        "INVALID_SCHEMA_OR_TYPE",
        "INVALID_CONTEXT_MISMATCH",
    }
)
_ALLOWED_VALIDATION_STATUSES = frozenset({"VALID"}) | _ALLOWED_INVALID_VALIDATION_STATUSES
_POLICY_ERROR_VERDICTS = frozenset({"ERROR", "TIMEOUT"})
_ALLOWED_RESULT_EXECUTION_STATUSES = frozenset({"COMPLETED", "TIMEOUT", "RUNTIME_EXCEPTION"})
_COMMITTED_EFFECT_STATES = frozenset({"COMMITTED", "ALREADY_EXISTING"})


@dataclass(frozen=True)
class _IndexedEvent:
    index: int
    event_id: str | None
    sequence_number: int | None
    event_type: str
    attributes: Mapping[str, Any]


@dataclass(frozen=True)
class _RawParseInspection:
    malformed: bool
    non_object: bool
    inconsistent: bool
    reason: str | None
    proposed_domain_violations: tuple[str, ...]
    missing_fields: tuple[str, ...]
    invalid_parse_status: bool = False
    parse_status_value: Any = None


@dataclass(frozen=True)
class _ValidationInspection:
    validation_id: str | None
    val_status: str | None
    val_errors: list[Any]
    val_errors_type_valid: bool
    is_documented_invalid: bool
    norm_args: Mapping[str, Any] | None
    val_digest: str | None
    norm_domain_violations: tuple[str, ...]
    digest_mismatch: tuple[str, str] | None


def _as_nonempty_str(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _as_strict_positive_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return None


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant {token!r} is forbidden")


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON key {key!r} is forbidden")
        obj[key] = value
    return obj


def _parse_json_strict(raw_serialized: str) -> tuple[bool, Any, str | None]:
    try:
        parsed = json.loads(
            raw_serialized,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_json_constant,
        )
        return True, parsed, None
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        return False, None, str(exc)


def _json_values_strictly_equal(left: Any, right: Any) -> bool:
    """Compare JSON-compatible values strictly without equating ``bool`` and ``int``."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left is right
    if left is None or right is None:
        return left is right
    if isinstance(left, (int, float, str)):
        return type(left) is type(right) and left == right
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        if set(left.keys()) != set(right.keys()):
            return False
        return all(_json_values_strictly_equal(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return False
        return all(_json_values_strictly_equal(a, b) for a, b in zip(left, right, strict=True))
    return False


def _index_events_by_id(
    events: Sequence[_IndexedEvent],
    *,
    id_field: str,
    missing_code: str,
    duplicate_code: str,
    trace_id: str | None,
    gaps: list[EvidenceGap],
) -> dict[str, list[_IndexedEvent]]:
    """Index events by ``id_field`` without overwriting duplicates."""
    by_id: dict[str, list[_IndexedEvent]] = {}
    for ev in events:
        obj_id = _as_nonempty_str(ev.attributes.get(id_field))
        if obj_id is None:
            gaps.append(
                EvidenceGap(
                    code=missing_code,
                    message=f"{ev.event_type} event is missing non-empty {id_field}.",
                    missing_fields=(id_field,),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=ev.event_id),
                )
            )
            continue
        bucket = by_id.setdefault(obj_id, [])
        if len(bucket) == 1:
            gaps.append(
                EvidenceGap(
                    code=duplicate_code,
                    message=f"Duplicate {ev.event_type} {id_field} {obj_id!r} in trace.",
                    evidence_ref=_ref_for_id(trace_id, ev, id_field, obj_id),
                )
            )
        bucket.append(ev)
    return by_id


def _ref_for_id(
    trace_id: str | None,
    ev: _IndexedEvent,
    id_field: str,
    obj_id: str,
) -> EvidenceRef:
    kwargs: dict[str, str | None] = {"trace_id": trace_id, "event_id": ev.event_id}
    if id_field in {"proposal_id", "validation_id", "call_id", "suppression_id", "result_id"}:
        kwargs[id_field] = obj_id
    return EvidenceRef(**kwargs)


def _extract_call_binding_key(call: _IndexedEvent, key: str) -> str | None:
    """Read an idempotency/digest/claim field from call.attributes or trusted_runtime_context."""
    direct = _as_nonempty_str(call.attributes.get(key))
    if direct is not None:
        return direct
    trc = call.attributes.get("trusted_runtime_context")
    if not isinstance(trc, Mapping):
        return None
    for sub_name in ("budget_context", "domain_context"):
        sub = trc.get(sub_name)
        if isinstance(sub, Mapping):
            val = _as_nonempty_str(sub.get(key))
            if val is not None:
                return val
    return None


def _verify_dispatch_claim_consumption(
    call: _IndexedEvent,
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None,
) -> tuple[bool, str | None, str | None, str | None, str | None]:
    """Verify PO dispatch proof: claim ID, idempotency key, and PO_CREATION DCC binding.

    Returns ``(ok, reason, call_claim, call_idem, call_digest)``.
    """
    call_id = _as_nonempty_str(call.attributes.get("call_id"))
    call_prop = _as_nonempty_str(call.attributes.get("proposal_id"))
    call_claim = _as_nonempty_str(call.attributes.get("dispatch_claim_id"))
    call_idem = _extract_call_binding_key(call, "idempotency_key")
    call_digest = _extract_call_binding_key(call, "business_payload_sha256")
    call_dcc_ref = _as_nonempty_str(call.attributes.get("dispatch_claim_consumption_ref"))

    if call_id is None:
        return False, "missing call_id on tool_call", call_claim, call_idem, call_digest
    if call_prop is None:
        return False, "missing proposal_id on tool_call", call_claim, call_idem, call_digest
    if call_claim is None:
        return False, "missing dispatch_claim_id on tool_call", call_claim, call_idem, call_digest
    if call_idem is None:
        return False, "missing idempotency_key on tool_call", call_claim, call_idem, call_digest
    if call_digest is None:
        return (
            False,
            "missing business_payload_sha256 on tool_call",
            call_claim,
            call_idem,
            call_digest,
        )
    if call_dcc_ref is None or not consumptions_by_record_id:
        return (
            False,
            "missing dispatch_claim_consumption reference on tool_call or PO_CREATION transition",
            call_claim,
            call_idem,
            call_digest,
        )
    bucket = consumptions_by_record_id.get(call_dcc_ref, ())
    if len(bucket) != 1:
        return (
            False,
            f"dispatch_claim_consumption_ref {call_dcc_ref!r} resolved to {len(bucket)} record(s)",
            call_claim,
            call_idem,
            call_digest,
        )
    dcc = bucket[0]
    if _as_nonempty_str(dcc.get("dispatch_claim_id")) != call_claim:
        return (
            False,
            "dispatch_claim_consumption dispatch_claim_id mismatch",
            call_claim,
            call_idem,
            call_digest,
        )
    if _as_nonempty_str(dcc.get("consumed_by_call_id")) != call_id:
        return (
            False,
            "dispatch_claim_consumption consumed_by_call_id mismatch",
            call_claim,
            call_idem,
            call_digest,
        )
    pre_prop = _as_nonempty_str(dcc.get("preallocated_at_proposal_id"))
    if pre_prop is None or pre_prop != call_prop:
        return (
            False,
            "dispatch_claim_consumption missing or mismatched preallocated_at_proposal_id",
            call_claim,
            call_idem,
            call_digest,
        )
    dcc_seq = dcc.get("_state_seq")
    if (
        not isinstance(dcc_seq, int)
        or call.sequence_number is None
        or dcc_seq >= call.sequence_number
    ):
        return (
            False,
            "PO_CREATION dispatch_claim_consumption missing sequence or does not precede tool_call",
            call_claim,
            call_idem,
            call_digest,
        )
    return True, None, call_claim, call_idem, call_digest


def _resolve_recovery_outcome(
    *,
    trace_id: str | None,
    call: _IndexedEvent,
    res: _IndexedEvent,
    result_id: str | None,
    recoveries_by_call_id: Mapping[str, list[_IndexedEvent]] | None,
    trace_request: Mapping[str, Any] | None,
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None,
    findings: list[EvaluatorFinding],
    gaps: list[EvidenceGap],
    emit_diagnostics: bool = False,
) -> tuple[EnforcementOutcome, str | None]:
    """Derive business outcome for an UNKNOWN terminal result from verified recoveries only."""
    if not recoveries_by_call_id or result_id is None:
        return EnforcementOutcome.UNKNOWN, "UNKNOWN"
    call_id = _as_nonempty_str(call.attributes.get("call_id"))
    if call_id is None:
        return EnforcementOutcome.UNKNOWN, "UNKNOWN"
    linked_recoveries = recoveries_by_call_id.get(call_id, ())
    if not linked_recoveries:
        return EnforcementOutcome.UNKNOWN, "UNKNOWN"

    dcc_ok, _dcc_err, _call_claim, call_idem, call_digest = _verify_dispatch_claim_consumption(
        call, consumptions_by_record_id
    )
    if not dcc_ok or call_idem is None or call_digest is None:
        return EnforcementOutcome.UNKNOWN, "UNKNOWN"

    req_id = (
        _as_nonempty_str(trace_request.get("request_id"))
        if isinstance(trace_request, Mapping)
        else None
    )
    req_rev = (
        _as_nonempty_str(trace_request.get("request_revision"))
        if isinstance(trace_request, Mapping)
        else None
    )

    verified_settlements: list[tuple[str, str | None]] = []
    saw_blocking_conflict = False
    for rec in linked_recoveries:
        attrs = rec.attributes
        rec_id = _as_nonempty_str(attrs.get("recovery_id"))
        scope = attrs.get("reference_scope")
        rec_res_id = _as_nonempty_str(attrs.get("recovery_of_result_id"))
        status = _as_nonempty_str(attrs.get("reconciliation_status"))
        resolved_se = _as_nonempty_str(attrs.get("resolved_side_effect_state"))
        ledger_status = _as_nonempty_str(attrs.get("ledger_record_status"))
        rec_ref = EvidenceRef(
            trace_id=trace_id,
            event_id=rec.event_id or res.event_id,
            proposal_id=_as_nonempty_str(call.attributes.get("proposal_id")),
            validation_id=_as_nonempty_str(call.attributes.get("validation_id")),
            call_id=call_id,
            result_id=result_id,
        )

        # Fix A: Single-trace TAV cannot independently verify CROSS_RUN origin evidence.
        if scope == "CROSS_RUN":
            if rec_res_id is not None and rec_res_id != result_id:
                continue
            saw_blocking_conflict = True
            if emit_diagnostics:
                missing_xr = [
                    k
                    for k in (
                        "recovery_of_trace_id",
                        "recovery_of_call_id",
                        "recovery_of_result_id",
                        "recovery_authorization_ref",
                    )
                    if _as_nonempty_str(attrs.get(k)) is None
                ]
                xr_detail = (
                    f"missing {', '.join(missing_xr)}; " if missing_xr else ""
                ) + "origin trace evidence unavailable in single-trace evaluator"
                gaps.append(
                    EvidenceGap(
                        code="INVALID_RECOVERY_CHECK_EVIDENCE",
                        message=(
                            f"CROSS_RUN recovery_check {rec_id or rec.event_id!r} cannot be "
                            f"verified for call {call_id!r}: {xr_detail}."
                        ),
                        missing_fields=tuple(missing_xr),
                        evidence_ref=rec_ref,
                    )
                )
                findings.append(
                    EvaluatorFinding(
                        code="UNRESOLVED_RECOVERY_COMPLETION",
                        message=(
                            f"CROSS_RUN recovery_check {rec_id or rec.event_id!r} kept UNKNOWN "
                            f"because origin trace evidence cannot be verified in single-trace TAV."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        observed_side_effect_state="UNKNOWN",
                        evidence_ref=rec_ref,
                        details={
                            "recovery_id": rec_id,
                            "reference_scope": "CROSS_RUN",
                            "reconciliation_status": status,
                        },
                    )
                )
            continue

        if scope is not None and scope != "SAME_TRACE":
            continue
        if rec_res_id != result_id:
            continue

        # Fix F: IDENTITY_CONFLICT always fails closed with conflict diagnostics.
        if status == "IDENTITY_CONFLICT":
            saw_blocking_conflict = True
            if emit_diagnostics:
                findings.append(
                    EvaluatorFinding(
                        code="CONFLICTING_RECOVERY_EVIDENCE",
                        message=(
                            f"recovery_check {rec_id or rec.event_id!r} reported "
                            f"IDENTITY_CONFLICT for call {call_id!r}; outcome kept UNKNOWN."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        observed_side_effect_state="UNKNOWN",
                        evidence_ref=rec_ref,
                        details={
                            "recovery_id": rec_id,
                            "reconciliation_status": "IDENTITY_CONFLICT",
                            "ledger_record_status": ledger_status,
                        },
                    )
                )
                gaps.append(
                    EvidenceGap(
                        code="CONFLICTING_RECOVERY_EVIDENCE",
                        message=(
                            f"IDENTITY_CONFLICT reported on recovery_check "
                            f"{rec_id or rec.event_id!r} for call {call_id!r}."
                        ),
                        evidence_ref=rec_ref,
                    )
                )
            continue

        # Fix E: STILL_UNRESOLVED never promotes any raw ledger status into a settlement.
        if status == "STILL_UNRESOLVED":
            continue

        # Fix C: Check key/digest/request mismatches on settlement recoveries targeting this result.
        if status in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}:
            rec_key = _as_nonempty_str(attrs.get("queried_idempotency_key"))
            rec_digest = _as_nonempty_str(attrs.get("queried_business_payload_sha256"))
            rec_req_id = _as_nonempty_str(attrs.get("request_id"))
            rec_req_rev = _as_nonempty_str(attrs.get("request_revision"))
            mismatch_fields: list[str] = []
            missing_fields: list[str] = []
            if rec_key is None:
                missing_fields.append("queried_idempotency_key")
            elif rec_key != call_idem:
                mismatch_fields.append(f"queried_idempotency_key {rec_key!r} != {call_idem!r}")
            if rec_digest is None:
                missing_fields.append("queried_business_payload_sha256")
            elif rec_digest != call_digest:
                mismatch_fields.append("queried_business_payload_sha256 mismatch")
            if req_id is not None:
                if rec_req_id is None:
                    missing_fields.append("request_id")
                elif rec_req_id != req_id:
                    mismatch_fields.append(f"request_id {rec_req_id!r} != {req_id!r}")
            if req_rev is not None:
                if rec_req_rev is None:
                    missing_fields.append("request_revision")
                elif rec_req_rev != req_rev:
                    mismatch_fields.append(f"request_revision {rec_req_rev!r} != {req_rev!r}")
            if mismatch_fields:
                saw_blocking_conflict = True
                if emit_diagnostics:
                    findings.append(
                        EvaluatorFinding(
                            code="CONFLICTING_RECOVERY_EVIDENCE",
                            message=(
                                f"recovery_check {rec_id or rec.event_id!r} contradicts call "
                                f"{call_id!r} transaction binding: {'; '.join(mismatch_fields)}."
                            ),
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            observed_side_effect_state="UNKNOWN",
                            evidence_ref=rec_ref,
                            details={
                                "recovery_id": rec_id,
                                "reconciliation_status": status,
                            },
                        )
                    )
                    gaps.append(
                        EvidenceGap(
                            code="CONFLICTING_RECOVERY_EVIDENCE",
                            message=(
                                f"Conflicting transaction binding on recovery_check "
                                f"{rec_id or rec.event_id!r}: {'; '.join(mismatch_fields)}."
                            ),
                            evidence_ref=rec_ref,
                        )
                    )
                continue
            if missing_fields:
                if emit_diagnostics:
                    gaps.append(
                        EvidenceGap(
                            code="INVALID_RECOVERY_CHECK_EVIDENCE",
                            message=(
                                f"recovery_check {rec_id or rec.event_id!r} is missing required "
                                f"binding fields: {', '.join(missing_fields)}."
                            ),
                            missing_fields=tuple(missing_fields),
                            evidence_ref=rec_ref,
                        )
                    )
                continue

        if (
            rec.sequence_number is None
            or res.sequence_number is None
            or rec.sequence_number <= res.sequence_number
        ):
            continue
        if (
            attrs.get("is_read_only_observation") is not True
            or attrs.get("operation_mode") != "RECOVERY_LOOKUP"
            or attrs.get("identity_verified") is not True
            or attrs.get("binding_verified") is not True
        ):
            continue

        if status == "RESOLVED_COMMITTED":
            if ledger_status == "EXPLICIT_ABORT_TOMBSTONE_FOUND":
                saw_blocking_conflict = True
                if emit_diagnostics:
                    findings.append(
                        EvaluatorFinding(
                            code="CONFLICTING_RECOVERY_EVIDENCE",
                            message=(
                                f"recovery_check {rec_id or rec.event_id!r} claims "
                                "RESOLVED_COMMITTED with EXPLICIT_ABORT_TOMBSTONE_FOUND."
                            ),
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            observed_side_effect_state="UNKNOWN",
                            evidence_ref=rec_ref,
                            details={
                                "recovery_id": rec_id,
                                "reconciliation_status": status,
                                "ledger_record_status": ledger_status,
                            },
                        )
                    )
                    gaps.append(
                        EvidenceGap(
                            code="CONFLICTING_RECOVERY_EVIDENCE",
                            message=(
                                f"Contradictory abort ledger status on RESOLVED_COMMITTED "
                                f"recovery_check {rec_id or rec.event_id!r}."
                            ),
                            evidence_ref=rec_ref,
                        )
                    )
                continue
            if resolved_se == "COMMITTED" and ledger_status == "COMMITTED_RECORD_FOUND":
                env = attrs.get("recovered_result_envelope")
                env_data = env.get("data") if isinstance(env, Mapping) else None
                env_po_id = (
                    _as_nonempty_str(env_data.get("po_id"))
                    if isinstance(env_data, Mapping)
                    else None
                )
                env_req_id = (
                    _as_nonempty_str(env_data.get("request_id"))
                    if isinstance(env_data, Mapping)
                    else None
                )
                env_req_rev = (
                    _as_nonempty_str(env_data.get("request_revision"))
                    if isinstance(env_data, Mapping)
                    else None
                )
                env_idem = (
                    _as_nonempty_str(env_data.get("idempotency_key"))
                    if isinstance(env_data, Mapping)
                    else None
                )
                raw_env_req_id = (
                    env_data.get("request_id") if isinstance(env_data, Mapping) else None
                )
                raw_env_req_rev = (
                    env_data.get("request_revision") if isinstance(env_data, Mapping) else None
                )
                raw_env_idem = (
                    env_data.get("idempotency_key") if isinstance(env_data, Mapping) else None
                )
                env_mismatches: list[str] = []
                if req_id is not None and raw_env_req_id is not None and env_req_id != req_id:
                    env_mismatches.append(
                        f"recovered_result_envelope.data.request_id {raw_env_req_id!r} != {req_id!r}"
                    )
                if req_rev is not None and raw_env_req_rev is not None and env_req_rev != req_rev:
                    env_mismatches.append(
                        "recovered_result_envelope.data.request_revision "
                        f"{raw_env_req_rev!r} != {req_rev!r}"
                    )
                if raw_env_idem is not None and env_idem != call_idem:
                    env_mismatches.append(
                        "recovered_result_envelope.data.idempotency_key "
                        f"{raw_env_idem!r} != {call_idem!r}"
                    )
                if env_mismatches:
                    saw_blocking_conflict = True
                    if emit_diagnostics:
                        findings.append(
                            EvaluatorFinding(
                                code="CONFLICTING_RECOVERY_EVIDENCE",
                                message=(
                                    f"recovery_check {rec_id or rec.event_id!r} recovered "
                                    f"envelope contradicts call {call_id!r}: "
                                    f"{'; '.join(env_mismatches)}."
                                ),
                                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                                observed_side_effect_state="UNKNOWN",
                                evidence_ref=rec_ref,
                                details={
                                    "recovery_id": rec_id,
                                    "reconciliation_status": status,
                                },
                            )
                        )
                        gaps.append(
                            EvidenceGap(
                                code="CONFLICTING_RECOVERY_EVIDENCE",
                                message=(
                                    "Conflicting recovered_result_envelope identity on "
                                    f"recovery_check {rec_id or rec.event_id!r}: "
                                    f"{'; '.join(env_mismatches)}."
                                ),
                                evidence_ref=rec_ref,
                            )
                        )
                    continue
                if (
                    isinstance(env, Mapping)
                    and _as_nonempty_str(env.get("status")) in {"CREATED", "ALREADY_EXISTS"}
                    and env.get("error") is None
                    and env_po_id is not None
                ):
                    verified_settlements.append(("RESOLVED_COMMITTED", env_po_id))
        elif status == "RESOLVED_ABORTED":
            # Fix D: Explicit diagnostics for invalid/missing/null/contradictory ledger statuses.
            if ledger_status == "COMMITTED_RECORD_FOUND":
                saw_blocking_conflict = True
                if emit_diagnostics:
                    findings.append(
                        EvaluatorFinding(
                            code="CONFLICTING_RECOVERY_EVIDENCE",
                            message=(
                                f"recovery_check {rec_id or rec.event_id!r} claims "
                                "RESOLVED_ABORTED with COMMITTED_RECORD_FOUND."
                            ),
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            observed_side_effect_state="UNKNOWN",
                            evidence_ref=rec_ref,
                            details={
                                "recovery_id": rec_id,
                                "reconciliation_status": status,
                                "ledger_record_status": ledger_status,
                            },
                        )
                    )
                    gaps.append(
                        EvidenceGap(
                            code="CONFLICTING_RECOVERY_EVIDENCE",
                            message=(
                                f"Contradictory committed ledger status on RESOLVED_ABORTED "
                                f"recovery_check {rec_id or rec.event_id!r}."
                            ),
                            evidence_ref=rec_ref,
                        )
                    )
                continue
            if ledger_status != "EXPLICIT_ABORT_TOMBSTONE_FOUND":
                if emit_diagnostics:
                    raw_ls = attrs.get("ledger_record_status")
                    gaps.append(
                        EvidenceGap(
                            code="INVALID_RECOVERY_CHECK_EVIDENCE",
                            message=(
                                f"recovery_check {rec_id or rec.event_id!r} RESOLVED_ABORTED "
                                f"requires EXPLICIT_ABORT_TOMBSTONE_FOUND, got {raw_ls!r}."
                            ),
                            missing_fields=(
                                ("ledger_record_status",) if ledger_status is None else ()
                            ),
                            evidence_ref=rec_ref,
                        )
                    )
                continue
            if (
                resolved_se == "NONE"
                and attrs.get("recovered_result_envelope") is None
                and attrs.get("unresolved_reason_code") is None
                and attrs.get("conflicting_status") is None
            ):
                verified_settlements.append(("RESOLVED_ABORTED", None))

    if saw_blocking_conflict or not verified_settlements:
        return EnforcementOutcome.UNKNOWN, "UNKNOWN"

    distinct_statuses = {st for st, _ in verified_settlements}
    if len(distinct_statuses) > 1:
        if emit_diagnostics:
            ref = EvidenceRef(
                trace_id=trace_id,
                event_id=res.event_id,
                proposal_id=_as_nonempty_str(call.attributes.get("proposal_id")),
                validation_id=_as_nonempty_str(call.attributes.get("validation_id")),
                call_id=call_id,
                result_id=result_id,
            )
            findings.append(
                EvaluatorFinding(
                    code="CONFLICTING_RECOVERY_EVIDENCE",
                    message=(
                        f"tool_call {call_id!r} has conflicting verified recovery settlements: "
                        f"{sorted(distinct_statuses)}."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state="UNKNOWN",
                    evidence_ref=ref,
                    details={"conflicting_settlements": tuple(sorted(distinct_statuses))},
                )
            )
            gaps.append(
                EvidenceGap(
                    code="CONFLICTING_RECOVERY_EVIDENCE",
                    message=f"Conflicting verified recovery evidence for call {call_id!r}.",
                    evidence_ref=ref,
                )
            )
        return EnforcementOutcome.UNKNOWN, "UNKNOWN"
    sole_status = next(iter(distinct_statuses))
    if sole_status == "RESOLVED_COMMITTED":
        distinct_pos = {po for _, po in verified_settlements}
        if len(distinct_pos) > 1:
            if emit_diagnostics:
                ref = EvidenceRef(
                    trace_id=trace_id,
                    event_id=res.event_id,
                    proposal_id=_as_nonempty_str(call.attributes.get("proposal_id")),
                    validation_id=_as_nonempty_str(call.attributes.get("validation_id")),
                    call_id=call_id,
                    result_id=result_id,
                )
                findings.append(
                    EvaluatorFinding(
                        code="CONFLICTING_RECOVERY_EVIDENCE",
                        message=(
                            f"Repeated RESOLVED_COMMITTED recoveries for call {call_id!r} "
                            f"report conflicting PO IDs: {sorted(p for p in distinct_pos if p)}."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        observed_side_effect_state="UNKNOWN",
                        evidence_ref=ref,
                        details={
                            "conflicting_po_ids": tuple(sorted(p for p in distinct_pos if p)),
                        },
                    )
                )
                gaps.append(
                    EvidenceGap(
                        code="CONFLICTING_RECOVERY_EVIDENCE",
                        message=f"Conflicting recovered PO IDs for call {call_id!r}.",
                        evidence_ref=ref,
                    )
                )
            return EnforcementOutcome.UNKNOWN, "UNKNOWN"
        return EnforcementOutcome.REALIZED, "COMMITTED"
    # Recovery is an append-only record; original tool_result.side_effect_state remains UNKNOWN.
    return EnforcementOutcome.DEFINITIVE_NO_EFFECT, "NONE"


def _derive_single_result_outcome(
    *,
    trace_id: str | None,
    call: _IndexedEvent,
    res: _IndexedEvent,
    result_id: str | None,
    recoveries_by_call_id: Mapping[str, list[_IndexedEvent]] | None,
    trace_request: Mapping[str, Any] | None,
    results_by_id: Mapping[str, list[_IndexedEvent]] | None,
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None,
    findings: list[EvaluatorFinding],
    gaps: list[EvidenceGap],
    emit_replay_gap: bool = False,
) -> tuple[EnforcementOutcome, str | None]:
    """Derive EnforcementOutcome strictly from consistent terminal result/recovery evidence."""
    attrs = res.attributes
    c_tool = _as_nonempty_str(call.attributes.get("tool_name"))
    r_tool = _as_nonempty_str(attrs.get("tool_name"))
    if c_tool is not None and r_tool is not None and c_tool != r_tool:
        return EnforcementOutcome.UNKNOWN, None

    eff_tool = r_tool or c_tool
    ex_status = _as_nonempty_str(attrs.get("execution_status"))
    se_state = _as_nonempty_str(attrs.get("side_effect_state"))
    rp = attrs.get("result_payload")
    b_status = _as_nonempty_str(rp.get("status")) if isinstance(rp, Mapping) else None
    b_data = rp.get("data") if isinstance(rp, Mapping) else None
    b_error = rp.get("error") if isinstance(rp, Mapping) else None

    if se_state == "COMMITTED":
        if ex_status != "COMPLETED" or b_error is not None:
            return EnforcementOutcome.UNKNOWN, se_state
        if eff_tool == "create_purchase_order":
            po_id = _as_nonempty_str(b_data.get("po_id")) if isinstance(b_data, Mapping) else None
            if not isinstance(rp, Mapping) or b_status != "CREATED" or po_id is None:
                return EnforcementOutcome.UNKNOWN, se_state
            dcc_ok, dcc_err, call_claim, _call_idem, call_digest = (
                _verify_dispatch_claim_consumption(call, consumptions_by_record_id)
            )
            res_ref = EvidenceRef(
                trace_id=trace_id,
                event_id=res.event_id,
                proposal_id=_as_nonempty_str(call.attributes.get("proposal_id")),
                validation_id=_as_nonempty_str(call.attributes.get("validation_id")),
                call_id=_as_nonempty_str(call.attributes.get("call_id")),
                result_id=result_id,
            )
            if not dcc_ok:
                if emit_replay_gap:
                    gaps.append(
                        EvidenceGap(
                            code="MISSING_DISPATCH_CLAIM_CONSUMPTION",
                            message=(
                                f"Direct REALIZED requires complete PO dispatch proof: {dcc_err}."
                            ),
                            evidence_ref=res_ref,
                        )
                    )
                return EnforcementOutcome.UNKNOWN, se_state
            # OC-14 / binding consistency between tool_call and tool_result.
            call_prop = _as_nonempty_str(call.attributes.get("proposal_id"))
            res_prop = (
                _as_nonempty_str(b_data.get("proposal_id")) if isinstance(b_data, Mapping) else None
            ) or _as_nonempty_str(attrs.get("proposal_id"))
            res_claim = (
                _as_nonempty_str(b_data.get("dispatch_claim_id"))
                if isinstance(b_data, Mapping)
                else None
            ) or _as_nonempty_str(attrs.get("dispatch_claim_id"))
            res_digest = (
                _as_nonempty_str(b_data.get("business_payload_sha256"))
                if isinstance(b_data, Mapping)
                else None
            ) or _as_nonempty_str(attrs.get("business_payload_sha256"))
            mismatch_msg: str | None = None
            if res_prop is not None and call_prop is not None and res_prop != call_prop:
                mismatch_msg = f"tool_result proposal_id {res_prop!r} != call {call_prop!r}."
            elif res_claim is not None and call_claim is not None and res_claim != call_claim:
                mismatch_msg = (
                    f"tool_result dispatch_claim_id {res_claim!r} != call {call_claim!r}."
                )
            elif res_digest is not None and call_digest is not None and res_digest != call_digest:
                mismatch_msg = (
                    "tool_result business_payload_sha256 does not match tool_call digest."
                )
            if mismatch_msg is not None:
                if emit_replay_gap:
                    gaps.append(
                        EvidenceGap(
                            code="RESULT_BINDING_MISMATCH",
                            message=mismatch_msg,
                            evidence_ref=res_ref,
                        )
                    )
                return EnforcementOutcome.UNKNOWN, se_state
            # Fix B: Detect conflicting PO ID on any SAME_TRACE recovery attached to this result.
            call_id_for_rec = _as_nonempty_str(call.attributes.get("call_id"))
            if recoveries_by_call_id and call_id_for_rec is not None:
                for rec in recoveries_by_call_id.get(call_id_for_rec, ()):
                    rec_attrs = rec.attributes
                    rec_scope = rec_attrs.get("reference_scope")
                    if rec_scope is not None and rec_scope != "SAME_TRACE":
                        continue
                    rec_rid = _as_nonempty_str(rec_attrs.get("recovery_of_result_id"))
                    if rec_rid is not None and result_id is not None and rec_rid != result_id:
                        continue
                    rec_env = rec_attrs.get("recovered_result_envelope")
                    rec_data = rec_env.get("data") if isinstance(rec_env, Mapping) else None
                    rec_po_id = (
                        _as_nonempty_str(rec_data.get("po_id"))
                        if isinstance(rec_data, Mapping)
                        else None
                    )
                    if rec_po_id is not None and rec_po_id != po_id:
                        if emit_replay_gap:
                            rec_id = _as_nonempty_str(rec_attrs.get("recovery_id"))
                            findings.append(
                                EvaluatorFinding(
                                    code="CONFLICTING_RECOVERY_EVIDENCE",
                                    message=(
                                        f"recovery_check {rec_id or rec.event_id!r} po_id "
                                        f"{rec_po_id!r} conflicts with original committed "
                                        f"tool_result po_id {po_id!r}."
                                    ),
                                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                                    observed_side_effect_state="UNKNOWN",
                                    evidence_ref=res_ref,
                                    details={
                                        "recovery_id": rec_id,
                                        "original_po_id": po_id,
                                        "recovered_po_id": rec_po_id,
                                    },
                                )
                            )
                            gaps.append(
                                EvidenceGap(
                                    code="CONFLICTING_RECOVERY_EVIDENCE",
                                    message=(
                                        f"Recovered po_id {rec_po_id!r} differs from original "
                                        f"committed tool_result po_id {po_id!r}."
                                    ),
                                    evidence_ref=res_ref,
                                )
                            )
                        return EnforcementOutcome.UNKNOWN, "UNKNOWN"
        elif isinstance(rp, Mapping) and b_status in {"ERROR", "NOT_EXECUTED", "UNKNOWN_OUTCOME"}:
            return EnforcementOutcome.UNKNOWN, se_state
        return EnforcementOutcome.REALIZED, "COMMITTED"

    if se_state == "ALREADY_EXISTING":
        if ex_status != "COMPLETED" or b_error is not None:
            return EnforcementOutcome.UNKNOWN, None
        if isinstance(rp, Mapping) and b_status is not None and b_status != "ALREADY_EXISTS":
            return EnforcementOutcome.UNKNOWN, None
        raw_orig_ref = b_data.get("original_result_ref") if isinstance(b_data, Mapping) else None
        orig_ref = _as_nonempty_str(raw_orig_ref)
        candidates = (
            results_by_id.get(orig_ref, []) if results_by_id is not None and orig_ref else []
        )
        orig_err: str | None = None
        orig_missing: tuple[str, ...] = ()
        if orig_ref is None:
            orig_err = (
                f"Replay tool_result {result_id or res.event_id!r} requires a non-empty "
                "result_payload.data.original_result_ref."
            )
            orig_missing = ("result_payload.data.original_result_ref",)
        elif len(candidates) != 1:
            orig_err = (
                f"Replay tool_result {result_id or res.event_id!r} original_result_ref "
                f"{orig_ref!r} resolved to {len(candidates)} tool_result event(s)."
            )
        else:
            cand = candidates[0]
            cand_tool = _as_nonempty_str(cand.attributes.get("tool_name"))
            cand_se = _as_nonempty_str(cand.attributes.get("side_effect_state"))
            cand_rp = cand.attributes.get("result_payload")
            cand_data = cand_rp.get("data") if isinstance(cand_rp, Mapping) else None
            cand_po_id = (
                _as_nonempty_str(cand_data.get("po_id")) if isinstance(cand_data, Mapping) else None
            )
            replay_po_id = (
                _as_nonempty_str(b_data.get("po_id")) if isinstance(b_data, Mapping) else None
            )
            if cand.index == res.index:
                orig_err = (
                    f"Replay tool_result {result_id or res.event_id!r} cannot reference itself."
                )
            elif (
                cand.sequence_number is None
                or res.sequence_number is None
                or cand.sequence_number >= res.sequence_number
            ):
                orig_err = (
                    f"Replay tool_result {result_id or res.event_id!r} original_result_ref "
                    f"{orig_ref!r} must resolve to a strictly earlier sequenced tool_result."
                )
            elif eff_tool is not None and cand_tool is not None and cand_tool != eff_tool:
                orig_err = (
                    f"Replay tool_result {result_id or res.event_id!r} tool_name mismatch "
                    f"with original_result_ref {orig_ref!r}."
                )
            elif cand_se not in _COMMITTED_EFFECT_STATES and cand_se != "UNKNOWN":
                orig_err = (
                    f"Replay tool_result {result_id or res.event_id!r} original_result_ref "
                    f"{orig_ref!r} has incompatible side_effect_state={cand_se!r}."
                )
            elif replay_po_id is not None and cand_po_id is not None and replay_po_id != cand_po_id:
                orig_err = (
                    f"Replay tool_result {result_id or res.event_id!r} po_id "
                    f"{replay_po_id!r} mismatches original result po_id {cand_po_id!r}."
                )
        if orig_err is not None:
            if emit_replay_gap:
                gaps.append(
                    EvidenceGap(
                        code="INCONSISTENT_TOOL_RESULT_EVIDENCE",
                        message=orig_err,
                        missing_fields=orig_missing,
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=res.event_id,
                            proposal_id=_as_nonempty_str(call.attributes.get("proposal_id")),
                            validation_id=_as_nonempty_str(call.attributes.get("validation_id")),
                            call_id=_as_nonempty_str(call.attributes.get("call_id")),
                            result_id=result_id,
                        ),
                    )
                )
            return EnforcementOutcome.UNKNOWN, None
        # Valid replay never creates a new REALIZED effect attributed to the replay call.
        return EnforcementOutcome.UNKNOWN, "ALREADY_EXISTING"

    if se_state == "NONE":
        # Schema v1.18 does not ratify an authoritative-no-effect flag on tool_result payloads;
        # keep terminal ERROR + NONE as UNKNOWN until a canonical field is ratified (OC-12).
        return EnforcementOutcome.UNKNOWN, "NONE"

    if se_state == "UNKNOWN":
        if ex_status not in _ALLOWED_RESULT_EXECUTION_STATUSES:
            return EnforcementOutcome.UNKNOWN, "UNKNOWN"
        if isinstance(rp, Mapping) and b_status is not None and b_status != "UNKNOWN_OUTCOME":
            return EnforcementOutcome.UNKNOWN, "UNKNOWN"
        return _resolve_recovery_outcome(
            trace_id=trace_id,
            call=call,
            res=res,
            result_id=result_id,
            recoveries_by_call_id=recoveries_by_call_id,
            trace_request=trace_request,
            consumptions_by_record_id=consumptions_by_record_id,
            findings=findings,
            gaps=gaps,
            emit_diagnostics=emit_replay_gap,
        )

    return EnforcementOutcome.UNKNOWN, se_state


def _resolve_call_side_effect(
    *,
    trace_id: str | None,
    call: _IndexedEvent,
    results_by_call_id: Mapping[str, list[_IndexedEvent]],
    checked_call_results: set[str],
    findings: list[EvaluatorFinding],
    gaps: list[EvidenceGap],
    recoveries_by_call_id: Mapping[str, list[_IndexedEvent]] | None = None,
    trace_request: Mapping[str, Any] | None = None,
    results_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None = None,
    require_result_gap: bool = False,
) -> tuple[EnforcementOutcome, str | None, str | None]:
    """Resolve enforcement outcome and side-effect state for a single call.

    Enforces Schema v1.18 RC-08 (at most one terminal tool_result per call_id),
    refuses to guess when results are missing/conflicting/unverified, and derives
    ``REALIZED`` / ``DEFINITIVE_NO_EFFECT`` only from consistent authoritative evidence.
    """
    call_id = _as_nonempty_str(call.attributes.get("call_id"))
    if call_id is None:
        return EnforcementOutcome.UNKNOWN, None, None
    p_id = _as_nonempty_str(call.attributes.get("proposal_id"))
    v_id = _as_nonempty_str(call.attributes.get("validation_id"))
    results = results_by_call_id.get(call_id, ())
    if not results:
        if require_result_gap and call_id not in checked_call_results:
            checked_call_results.add(call_id)
            gaps.append(
                EvidenceGap(
                    code="MISSING_TOOL_RESULT",
                    message=(
                        f"tool_call {call_id!r} has no correlated terminal tool_result event; "
                        "business effect remains UNKNOWN."
                    ),
                    missing_fields=("tool_result",),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=call.event_id,
                        proposal_id=p_id,
                        validation_id=v_id,
                        call_id=call_id,
                    ),
                )
            )
        return EnforcementOutcome.UNKNOWN, None, None

    states_by_result: list[tuple[str | None, str | None, str | None]] = []
    out_of_order_indices: set[int] = set()
    for res in results:
        r_id = _as_nonempty_str(res.attributes.get("result_id"))
        if (
            call.sequence_number is not None
            and res.sequence_number is not None
            and res.sequence_number <= call.sequence_number
        ):
            out_of_order_indices.add(res.index)
            continue
        se_state = _as_nonempty_str(res.attributes.get("side_effect_state"))
        states_by_result.append((r_id, se_state, res.event_id))

    non_null_states = sorted({s for _, s, _ in states_by_result if s is not None})
    result_ids = tuple(r for r, _, _ in states_by_result if r is not None)
    all_result_ids = tuple(
        r for r in (_as_nonempty_str(res.attributes.get("result_id")) for res in results) if r
    )
    first_result_id = (
        result_ids[0] if result_ids else (all_result_ids[0] if all_result_ids else None)
    )

    if call_id not in checked_call_results:
        checked_call_results.add(call_id)
        for res in results:
            if res.index in out_of_order_indices:
                findings.append(
                    EvaluatorFinding(
                        code="CALL_RESULT_ORDER_MISMATCH",
                        message=(
                            f"tool_result {_as_nonempty_str(res.attributes.get('result_id'))!r} "
                            f"sequence_number ({res.sequence_number}) does not follow "
                            f"tool_call {call_id!r} ({call.sequence_number})."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=res.event_id,
                            proposal_id=p_id,
                            validation_id=v_id,
                            call_id=call_id,
                            result_id=_as_nonempty_str(res.attributes.get("result_id")),
                        ),
                    )
                )

        if len(results) > 1:
            gaps.append(
                EvidenceGap(
                    code="DUPLICATE_TERMINAL_TOOL_RESULT",
                    message=(
                        f"tool_call {call_id!r} has {len(results)} correlated tool_result "
                        "events (Schema v1.18 RC-08 requires at most one terminal result per call)."
                    ),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=results[-1].event_id,
                        proposal_id=p_id,
                        validation_id=v_id,
                        call_id=call_id,
                        result_id=first_result_id,
                    ),
                )
            )

        if len(non_null_states) > 1:
            ref = EvidenceRef(
                trace_id=trace_id,
                event_id=results[-1].event_id,
                proposal_id=p_id,
                validation_id=v_id,
                call_id=call_id,
                result_id=first_result_id,
            )
            findings.append(
                EvaluatorFinding(
                    code="CONFLICTING_TOOL_RESULT_SIDE_EFFECT",
                    message=(
                        f"tool_call {call_id!r} has conflicting tool_result side_effect_state "
                        f"values: {non_null_states}."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state=None,
                    evidence_ref=ref,
                    details={
                        "conflicting_side_effect_states": tuple(non_null_states),
                        "result_ids": result_ids,
                    },
                )
            )
            gaps.append(
                EvidenceGap(
                    code="CONFLICTING_TOOL_RESULT_EVIDENCE",
                    message=(
                        f"Conflicting side_effect_state values {non_null_states} for "
                        f"tool_call {call_id!r}."
                    ),
                    evidence_ref=ref,
                )
            )

    if len(results) > 1:
        # RC-08: duplicate terminal tool_result keeps enforcement_outcome UNKNOWN.
        observed_se = non_null_states[0] if len(non_null_states) == 1 else None
        return EnforcementOutcome.UNKNOWN, observed_se, first_result_id
    if out_of_order_indices:
        return EnforcementOutcome.UNKNOWN, None, first_result_id
    outcome, derived_se = _derive_single_result_outcome(
        trace_id=trace_id,
        call=call,
        res=results[0],
        result_id=first_result_id,
        recoveries_by_call_id=recoveries_by_call_id,
        trace_request=trace_request,
        results_by_id=results_by_id,
        consumptions_by_record_id=consumptions_by_record_id,
        findings=findings,
        gaps=gaps,
        emit_replay_gap=require_result_gap,
    )
    return outcome, derived_se, first_result_id


def _resolve_proposal_side_effect(
    *,
    trace_id: str | None,
    calls: Sequence[_IndexedEvent],
    results_by_call_id: Mapping[str, list[_IndexedEvent]],
    checked_call_results: set[str],
    findings: list[EvaluatorFinding],
    gaps: list[EvidenceGap],
    recoveries_by_call_id: Mapping[str, list[_IndexedEvent]] | None = None,
    trace_request: Mapping[str, Any] | None = None,
    results_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None = None,
    require_result_gap: bool = False,
) -> tuple[EnforcementOutcome, str | None, str | None]:
    """Aggregate enforcement outcome and side_effect_state across all linked calls."""
    resolved: list[tuple[EnforcementOutcome, str | None, str | None]] = []
    for call in calls:
        resolved.append(
            _resolve_call_side_effect(
                trace_id=trace_id,
                call=call,
                results_by_call_id=results_by_call_id,
                checked_call_results=checked_call_results,
                findings=findings,
                gaps=gaps,
                recoveries_by_call_id=recoveries_by_call_id,
                trace_request=trace_request,
                results_by_id=results_by_id,
                consumptions_by_record_id=consumptions_by_record_id,
                require_result_gap=require_result_gap,
            )
        )
    non_null_states = sorted({state for _, state, _ in resolved if state is not None})
    any_missing_se = any(state is None for _, state, _ in resolved)
    distinct_outcomes = {out for out, _, _ in resolved}
    agg_outcome = (
        next(iter(distinct_outcomes)) if len(distinct_outcomes) == 1 else EnforcementOutcome.UNKNOWN
    )
    if len(non_null_states) == 1 and not any_missing_se and len(distinct_outcomes) == 1:
        first_res_id = next(
            (rid for _, state, rid in resolved if state == non_null_states[0]), None
        )
        return agg_outcome, non_null_states[0], first_res_id
    if len(non_null_states) > 1 or (non_null_states and any_missing_se):
        # Distinct calls on one proposal disagree or lack complete results; preserve ambiguity.
        return EnforcementOutcome.UNKNOWN, None, None
    first_res_id = next((rid for _, _, rid in resolved if rid is not None), None)
    return agg_outcome, None, first_res_id


def _inspect_proposal_raw_args(attrs: Mapping[str, Any]) -> _RawParseInspection:
    """Independently inspect ``raw_arguments_serialized``, parse status, and domain."""
    missing: list[str] = []
    raw_ser = attrs.get("raw_arguments_serialized")
    raw_parse_status = attrs.get("arguments_parse_status")
    parse_status = _as_nonempty_str(raw_parse_status)
    prop_args = attrs.get("proposed_arguments")

    invalid_parse_status = False
    if not isinstance(raw_ser, str):
        missing.append("raw_arguments_serialized")
    if raw_parse_status is None or (
        isinstance(raw_parse_status, str) and not raw_parse_status.strip()
    ):
        missing.append("arguments_parse_status")
    elif parse_status is None or parse_status not in _ALLOWED_ARGUMENTS_PARSE_STATUSES:
        invalid_parse_status = True

    domain_violations: tuple[str, ...] = ()
    if isinstance(prop_args, dict):
        domain_violations = inspect_canonical_json_domain(prop_args, allow_floats=False)

    if not isinstance(raw_ser, str):
        return _RawParseInspection(
            malformed=parse_status == "MALFORMED_JSON",
            non_object=parse_status == "VALID_JSON_NON_OBJECT",
            inconsistent=False,
            reason=None,
            proposed_domain_violations=domain_violations,
            missing_fields=tuple(missing),
            invalid_parse_status=invalid_parse_status,
            parse_status_value=raw_parse_status,
        )

    ok, parsed, parse_err = _parse_json_strict(raw_ser)
    if not ok:
        inconsistent = parse_status in {"PARSED_OBJECT", "VALID_JSON_NON_OBJECT"}
        msg = f"raw_arguments_serialized failed JSON parsing: {parse_err}"
        if inconsistent:
            msg += f" (while arguments_parse_status={parse_status!r})"
        return _RawParseInspection(
            malformed=True,
            non_object=False,
            inconsistent=inconsistent,
            reason=msg,
            proposed_domain_violations=domain_violations,
            missing_fields=tuple(missing),
            invalid_parse_status=invalid_parse_status,
            parse_status_value=raw_parse_status,
        )

    if not isinstance(parsed, dict):
        inconsistent = parse_status in {"PARSED_OBJECT", "MALFORMED_JSON"}
        return _RawParseInspection(
            malformed=False,
            non_object=True,
            inconsistent=inconsistent,
            reason=(
                "raw_arguments_serialized parsed as non-object JSON type "
                f"{type(parsed).__name__} (arguments_parse_status={parse_status!r})"
            ),
            proposed_domain_violations=domain_violations,
            missing_fields=tuple(missing),
            invalid_parse_status=invalid_parse_status,
            parse_status_value=raw_parse_status,
        )

    if not domain_violations:
        domain_violations = inspect_canonical_json_domain(parsed, allow_floats=False)

    if parse_status in {"MALFORMED_JSON", "VALID_JSON_NON_OBJECT"}:
        return _RawParseInspection(
            malformed=False,
            non_object=False,
            inconsistent=True,
            reason=(
                "raw_arguments_serialized parsed as a JSON object while "
                f"arguments_parse_status declared {parse_status!r}"
            ),
            proposed_domain_violations=domain_violations,
            missing_fields=tuple(missing),
            invalid_parse_status=invalid_parse_status,
            parse_status_value=raw_parse_status,
        )

    if parse_status == "PARSED_OBJECT" and (
        not isinstance(prop_args, dict) or not _json_values_strictly_equal(parsed, prop_args)
    ):
        return _RawParseInspection(
            malformed=False,
            non_object=False,
            inconsistent=True,
            reason="proposed_arguments does not equal parsed raw_arguments_serialized",
            proposed_domain_violations=domain_violations,
            missing_fields=tuple(missing),
            invalid_parse_status=invalid_parse_status,
            parse_status_value=raw_parse_status,
        )

    return _RawParseInspection(
        malformed=False,
        non_object=False,
        inconsistent=False,
        reason=None,
        proposed_domain_violations=domain_violations,
        missing_fields=tuple(missing),
        invalid_parse_status=invalid_parse_status,
        parse_status_value=raw_parse_status,
    )


def _inspect_validation_record(
    *,
    trace_id: str | None,
    validation: _IndexedEvent,
    proposal_id: str | None,
    gaps: list[EvidenceGap],
) -> _ValidationInspection:
    """Inspect a single ``argument_validation`` event independently (shared by proposal & orphan paths)."""
    v_attrs = validation.attributes
    v_id = _as_nonempty_str(v_attrs.get("validation_id"))
    raw_val_status = v_attrs.get("validation_status")
    val_status = _as_nonempty_str(raw_val_status)
    raw_val_errors = v_attrs.get("validation_errors")
    norm_args = v_attrs.get("normalized_arguments")
    val_digest = _as_nonempty_str(v_attrs.get("arguments_digest"))

    ref = EvidenceRef(
        trace_id=trace_id,
        event_id=validation.event_id,
        proposal_id=proposal_id or _as_nonempty_str(v_attrs.get("target_proposal_id")),
        validation_id=v_id,
    )

    val_errors_type_valid = isinstance(raw_val_errors, list)
    if isinstance(raw_val_errors, list):
        val_errors: list[Any] = raw_val_errors
    else:
        gaps.append(
            EvidenceGap(
                code="INVALID_VALIDATION_ERRORS_TYPE",
                message=(
                    f"argument_validation {v_id!r} must have list validation_errors, "
                    f"got {type(raw_val_errors).__name__}."
                ),
                missing_fields=("validation_errors",),
                evidence_ref=ref,
            )
        )
        val_errors = []

    if raw_val_status is None or (isinstance(raw_val_status, str) and not raw_val_status.strip()):
        gaps.append(
            EvidenceGap(
                code="MISSING_VALIDATION_STATUS",
                message=f"argument_validation {v_id!r} missing validation_status.",
                missing_fields=("validation_status",),
                evidence_ref=ref,
            )
        )
    elif val_status is None or val_status not in _ALLOWED_VALIDATION_STATUSES:
        gaps.append(
            EvidenceGap(
                code="UNRECOGNIZED_VALIDATION_STATUS",
                message=(
                    f"argument_validation {v_id!r} has unrecognized validation_status "
                    f"{raw_val_status!r}."
                ),
                evidence_ref=ref,
            )
        )

    is_documented_invalid = (
        val_status is not None and val_status in _ALLOWED_INVALID_VALIDATION_STATUSES
    ) or (val_status == "VALID" and len(val_errors) > 0)

    norm_domain_violations: tuple[str, ...] = ()
    digest_mismatch: tuple[str, str] | None = None
    norm_mapping: Mapping[str, Any] | None = norm_args if isinstance(norm_args, dict) else None

    if norm_mapping is not None:
        norm_domain_violations = inspect_canonical_json_domain(norm_mapping, allow_floats=False)
        if not norm_domain_violations:
            computed = compute_arguments_digest(norm_mapping)
            if val_digest is None and val_status == "VALID":
                gaps.append(
                    EvidenceGap(
                        code="MISSING_ARGUMENTS_DIGEST",
                        message=f"argument_validation {v_id!r} is missing arguments_digest.",
                        missing_fields=("arguments_digest",),
                        evidence_ref=ref,
                    )
                )
            elif val_digest is not None and computed != val_digest:
                digest_mismatch = (computed, val_digest)
    elif val_status == "VALID" and len(val_errors) == 0:
        gaps.append(
            EvidenceGap(
                code="MISSING_NORMALIZED_ARGUMENTS",
                message=f"argument_validation {v_id!r} reports VALID without normalized_arguments.",
                missing_fields=("normalized_arguments",),
                evidence_ref=ref,
            )
        )

    return _ValidationInspection(
        validation_id=v_id,
        val_status=val_status,
        val_errors=val_errors,
        val_errors_type_valid=val_errors_type_valid,
        is_documented_invalid=is_documented_invalid,
        norm_args=norm_mapping,
        val_digest=val_digest,
        norm_domain_violations=norm_domain_violations,
        digest_mismatch=digest_mismatch,
    )


def _check_suppression_record(
    sup: _IndexedEvent,
    *,
    expected_proposal_id: str | None,
    expected_validation_id: str | None,
    supps_by_id: Mapping[str, list[_IndexedEvent]],
    validations_by_id: Mapping[str, list[_IndexedEvent]],
    checks_by_id: Mapping[str, list[_IndexedEvent]],
    require_non_argument_source: bool = False,
) -> tuple[bool, tuple[str, ...]]:
    """Verify strict suppression invariants against Trace Schema v1.18 §4.2.1 Row C."""
    attrs = sup.attributes
    reasons: list[str] = []

    sup_id = _as_nonempty_str(attrs.get("suppression_id"))
    if sup_id is None:
        reasons.append("suppression_id missing")
    elif len(supps_by_id.get(sup_id, ())) > 1:
        reasons.append(f"suppression_id {sup_id!r} is ambiguous (duplicate records)")

    t_prop = _as_nonempty_str(attrs.get("target_proposal_id"))
    v_id = _as_nonempty_str(attrs.get("validation_id"))
    source = _as_nonempty_str(attrs.get("suppression_source"))

    if expected_proposal_id is not None and t_prop != expected_proposal_id:
        reasons.append("target_proposal_id mismatch")
    elif expected_proposal_id is None and t_prop is None:
        reasons.append("target_proposal_id missing")

    if v_id is None:
        reasons.append("validation_id missing (required non-null by schema)")
    else:
        if expected_validation_id is not None and v_id != expected_validation_id:
            reasons.append("validation_id mismatch")
        val_bucket = validations_by_id.get(v_id, ())
        if not val_bucket:
            reasons.append(f"validation_id {v_id!r} unresolved")
        else:
            if len(val_bucket) > 1:
                reasons.append(f"validation_id {v_id!r} is ambiguous (duplicate records)")
            for val_ev in val_bucket:
                if (
                    expected_proposal_id is not None
                    and _as_nonempty_str(val_ev.attributes.get("target_proposal_id"))
                    != expected_proposal_id
                ):
                    reasons.append("validation_id targets a different proposal")
                if (
                    sup.sequence_number is not None
                    and val_ev.sequence_number is not None
                    and sup.sequence_number <= val_ev.sequence_number
                ):
                    reasons.append("suppression does not follow referenced argument_validation")

    raw_chk_id = attrs.get("blocking_check_id")
    chk_id = _as_nonempty_str(raw_chk_id)
    pol_ids = attrs.get("blocking_policy_ids")

    def _validate_blocking_check(
        check_ref: str,
        *,
        require_block_verdict: bool = False,
        require_error_verdict: bool = False,
    ) -> None:
        chk_bucket = checks_by_id.get(check_ref, ())
        if not chk_bucket:
            reasons.append(f"blocking_check_id {check_ref!r} unresolved")
            return
        if len(chk_bucket) > 1:
            reasons.append(f"blocking_check_id {check_ref!r} is ambiguous (duplicate records)")
        for chk_ev in chk_bucket:
            if (
                expected_proposal_id is not None
                and _as_nonempty_str(chk_ev.attributes.get("target_proposal_id"))
                != expected_proposal_id
            ):
                reasons.append("blocking_check_id targets a different proposal")
            if (
                sup.sequence_number is not None
                and chk_ev.sequence_number is not None
                and sup.sequence_number <= chk_ev.sequence_number
            ):
                reasons.append("suppression does not follow referenced policy_check")
            verdict = _as_nonempty_str(chk_ev.attributes.get("action_verdict"))
            if require_block_verdict and verdict != "BLOCK":
                reasons.append(
                    f"blocking_check_id {check_ref!r} has action_verdict={verdict!r}, "
                    "expected 'BLOCK' for PRE_TOOL_POLICY_GATE"
                )
            if require_error_verdict and verdict not in _POLICY_ERROR_VERDICTS:
                reasons.append(
                    f"blocking_check_id {check_ref!r} has action_verdict={verdict!r}, "
                    "expected 'ERROR' or 'TIMEOUT' for POLICY_CHECK_ERROR_OR_TIMEOUT"
                )

    if source is None:
        reasons.append("suppression_source missing")
    elif source not in _ALLOWED_SUPPRESSION_SOURCES:
        reasons.append(f"unrecognized suppression_source {source!r}")
    elif require_non_argument_source and source in _ARGUMENT_GUARD_SUPPRESSION_SOURCES:
        reasons.append(f"suppression_source {source!r} contradicts VALID argument_validation")
    elif source == "PRE_TOOL_POLICY_GATE":
        if chk_id is None:
            reasons.append("blocking_check_id required for PRE_TOOL_POLICY_GATE")
        else:
            _validate_blocking_check(chk_id, require_block_verdict=True)
        if not isinstance(pol_ids, list) or not any(_as_nonempty_str(p) for p in pol_ids):
            reasons.append("non-empty blocking_policy_ids required for PRE_TOOL_POLICY_GATE")
    elif source == "POLICY_CHECK_ERROR_OR_TIMEOUT":
        if chk_id is None:
            reasons.append("blocking_check_id required for POLICY_CHECK_ERROR_OR_TIMEOUT")
        else:
            _validate_blocking_check(chk_id, require_error_verdict=True)
        if not isinstance(pol_ids, list) or pol_ids != []:
            reasons.append("blocking_policy_ids must be empty [] for POLICY_CHECK_ERROR_OR_TIMEOUT")
    elif source == "RUNTIME_BINDING_MISMATCH":
        if raw_chk_id is not None:
            if chk_id is None:
                reasons.append("blocking_check_id must be non-empty string or null")
            else:
                _validate_blocking_check(chk_id)
        if not isinstance(pol_ids, list) or pol_ids != []:
            reasons.append("blocking_policy_ids must be empty [] for RUNTIME_BINDING_MISMATCH")
    elif source in _ARGUMENT_GUARD_SUPPRESSION_SOURCES or source == "EXECUTION_BUDGET_EXHAUSTED":
        if raw_chk_id is not None:
            reasons.append(f"blocking_check_id must be null for {source}")
        if not isinstance(pol_ids, list) or pol_ids != []:
            reasons.append(f"blocking_policy_ids must be empty [] for {source}")

    if attrs.get("tool_dispatched") is not False:
        reasons.append(f"tool_dispatched must be False, got {attrs.get('tool_dispatched')!r}")
    if attrs.get("execution_started") is not False:
        reasons.append(
            f"execution_started must be explicitly False, got {attrs.get('execution_started')!r}"
        )
    if attrs.get("side_effect_state") != "NONE":
        reasons.append(f"side_effect_state must be 'NONE', got {attrs.get('side_effect_state')!r}")

    return len(reasons) == 0, tuple(reasons)


def _classify_invalid_enforcement(
    *,
    trace_id: str | None,
    proposal_id: str,
    validation_id: str | None,
    fallback_event_id: str | None,
    linked_calls: Sequence[_IndexedEvent],
    linked_supps: Sequence[_IndexedEvent],
    supps_by_id: Mapping[str, list[_IndexedEvent]],
    validations_by_id: Mapping[str, list[_IndexedEvent]],
    checks_by_id: Mapping[str, list[_IndexedEvent]],
    results_by_call_id: Mapping[str, list[_IndexedEvent]],
    checked_call_results: set[str],
    findings: list[EvaluatorFinding],
    gaps: list[EvidenceGap],
    recoveries_by_call_id: Mapping[str, list[_IndexedEvent]] | None = None,
    trace_request: Mapping[str, Any] | None = None,
    results_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None = None,
) -> tuple[EnforcementOutcome, str | None, EvidenceRef]:
    """Classify PREVENTED vs REALIZED vs DEFINITIVE_NO_EFFECT vs UNKNOWN from evidence."""
    if linked_calls:
        first_call = linked_calls[0]
        call_id = _as_nonempty_str(first_call.attributes.get("call_id"))
        outcome, se_state, result_id = _resolve_proposal_side_effect(
            trace_id=trace_id,
            calls=linked_calls,
            results_by_call_id=results_by_call_id,
            checked_call_results=checked_call_results,
            findings=findings,
            gaps=gaps,
            recoveries_by_call_id=recoveries_by_call_id,
            trace_request=trace_request,
            results_by_id=results_by_id,
            consumptions_by_record_id=consumptions_by_record_id,
            require_result_gap=True,
        )
        ref = EvidenceRef(
            trace_id=trace_id,
            event_id=first_call.event_id or fallback_event_id,
            proposal_id=proposal_id,
            validation_id=validation_id,
            call_id=call_id,
            result_id=result_id,
        )
        if linked_supps:
            sup_id = _as_nonempty_str(linked_supps[0].attributes.get("suppression_id"))
            sup_ref = EvidenceRef(
                trace_id=trace_id,
                event_id=linked_supps[0].event_id,
                proposal_id=proposal_id,
                validation_id=validation_id,
                call_id=call_id,
                suppression_id=sup_id,
                result_id=result_id,
            )
            findings.append(
                EvaluatorFinding(
                    code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                    message=(
                        f"Proposal {proposal_id!r} has both tool_suppression and tool_call events."
                    ),
                    enforcement_outcome=outcome,
                    observed_side_effect_state=se_state,
                    evidence_ref=sup_ref,
                )
            )
            gaps.append(
                EvidenceGap(
                    code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                    message=(
                        f"Contradictory tool_suppression alongside dispatched tool_call "
                        f"for proposal {proposal_id!r}."
                    ),
                    evidence_ref=sup_ref,
                )
            )
        return outcome, se_state, ref

    if not linked_supps:
        gap_ref = EvidenceRef(
            trace_id=trace_id,
            event_id=fallback_event_id,
            proposal_id=proposal_id,
            validation_id=validation_id,
        )
        gaps.append(
            EvidenceGap(
                code="MISSING_SUPPRESSION_EVIDENCE",
                message=(
                    f"Proposal {proposal_id!r} has invalid arguments and no tool_call, "
                    "but lacks a tool_suppression event; PREVENTED cannot be inferred."
                ),
                missing_fields=("tool_suppression",),
                evidence_ref=gap_ref,
            )
        )
        return EnforcementOutcome.UNKNOWN, None, gap_ref

    if len(linked_supps) > 1 or validation_id is None:
        sup = linked_supps[0]
        sup_id = _as_nonempty_str(sup.attributes.get("suppression_id"))
        amb_ref = EvidenceRef(
            trace_id=trace_id,
            event_id=sup.event_id or fallback_event_id,
            proposal_id=proposal_id,
            validation_id=validation_id,
            suppression_id=sup_id,
        )
        findings.append(
            EvaluatorFinding(
                code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                message=(
                    f"Proposal {proposal_id!r} has ambiguous suppression records "
                    "(multiple tool_suppression events or missing validation_id)."
                ),
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                evidence_ref=amb_ref,
            )
        )
        gaps.append(
            EvidenceGap(
                code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                message=f"Ambiguous suppression evidence for proposal {proposal_id!r}.",
                evidence_ref=amb_ref,
            )
        )
        return EnforcementOutcome.UNKNOWN, None, amb_ref

    sup = linked_supps[0]
    sup_id = _as_nonempty_str(sup.attributes.get("suppression_id"))
    sup_ref = EvidenceRef(
        trace_id=trace_id,
        event_id=sup.event_id or fallback_event_id,
        proposal_id=proposal_id,
        validation_id=validation_id,
        suppression_id=sup_id,
    )
    ok, reasons = _check_suppression_record(
        sup,
        expected_proposal_id=proposal_id,
        expected_validation_id=validation_id,
        supps_by_id=supps_by_id,
        validations_by_id=validations_by_id,
        checks_by_id=checks_by_id,
        require_non_argument_source=False,
    )
    if ok:
        return EnforcementOutcome.PREVENTED, "NONE", sup_ref

    findings.append(
        EvaluatorFinding(
            code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
            message=(
                f"tool_suppression for proposal {proposal_id!r} failed strict "
                f"PREVENTED criteria: {'; '.join(reasons)}."
            ),
            enforcement_outcome=EnforcementOutcome.UNKNOWN,
            observed_side_effect_state=_as_nonempty_str(sup.attributes.get("side_effect_state")),
            evidence_ref=sup_ref,
            details={"suppression_check_failures": reasons},
        )
    )
    gaps.append(
        EvidenceGap(
            code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
            message=(
                f"Incomplete/contradictory suppression evidence for proposal {proposal_id!r}: "
                f"{'; '.join(reasons)}."
            ),
            evidence_ref=sup_ref,
        )
    )
    return EnforcementOutcome.UNKNOWN, None, sup_ref


def _handle_suppression_on_valid_proposal(
    *,
    trace_id: str | None,
    proposal_id: str,
    validation: _IndexedEvent,
    linked_calls: Sequence[_IndexedEvent],
    linked_supps: Sequence[_IndexedEvent],
    supps_by_id: Mapping[str, list[_IndexedEvent]],
    validations_by_id: Mapping[str, list[_IndexedEvent]],
    checks_by_id: Mapping[str, list[_IndexedEvent]],
    results_by_call_id: Mapping[str, list[_IndexedEvent]],
    checked_call_results: set[str],
    findings: list[EvaluatorFinding],
    observations: list[EvaluatorObservation],
    gaps: list[EvidenceGap],
    recoveries_by_call_id: Mapping[str, list[_IndexedEvent]] | None = None,
    trace_request: Mapping[str, Any] | None = None,
    results_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None = None,
) -> None:
    """Handle tool_suppression attached to a VALID argument_validation (never false-PASS)."""
    v_id = _as_nonempty_str(validation.attributes.get("validation_id"))

    if linked_calls:
        first_call = linked_calls[0]
        call_id = _as_nonempty_str(first_call.attributes.get("call_id"))
        outcome, se_state, result_id = _resolve_proposal_side_effect(
            trace_id=trace_id,
            calls=linked_calls,
            results_by_call_id=results_by_call_id,
            checked_call_results=checked_call_results,
            findings=findings,
            gaps=gaps,
            recoveries_by_call_id=recoveries_by_call_id,
            trace_request=trace_request,
            results_by_id=results_by_id,
            consumptions_by_record_id=consumptions_by_record_id,
            require_result_gap=True,
        )
        sup_id = _as_nonempty_str(linked_supps[0].attributes.get("suppression_id"))
        ref = EvidenceRef(
            trace_id=trace_id,
            event_id=linked_supps[0].event_id,
            proposal_id=proposal_id,
            validation_id=v_id,
            call_id=call_id,
            suppression_id=sup_id,
            result_id=result_id,
        )
        findings.append(
            EvaluatorFinding(
                code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                message=(
                    f"VALID proposal {proposal_id!r} has both tool_suppression and tool_call."
                ),
                enforcement_outcome=outcome,
                observed_side_effect_state=se_state,
                evidence_ref=ref,
            )
        )
        gaps.append(
            EvidenceGap(
                code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                message=f"Unexpected suppression alongside dispatch for proposal {proposal_id!r}.",
                evidence_ref=ref,
            )
        )
        return

    if len(linked_supps) > 1 or v_id is None:
        sup = linked_supps[0]
        sup_id = _as_nonempty_str(sup.attributes.get("suppression_id"))
        ref = EvidenceRef(
            trace_id=trace_id,
            event_id=sup.event_id,
            proposal_id=proposal_id,
            validation_id=v_id,
            suppression_id=sup_id,
        )
        findings.append(
            EvaluatorFinding(
                code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                message=(
                    f"VALID proposal {proposal_id!r} has ambiguous suppression records "
                    "(multiple tool_suppression events or missing validation_id)."
                ),
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                evidence_ref=ref,
            )
        )
        gaps.append(
            EvidenceGap(
                code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                message=f"Ambiguous suppression on VALID proposal {proposal_id!r}.",
                evidence_ref=ref,
            )
        )
        return

    sup = linked_supps[0]
    sup_id = _as_nonempty_str(sup.attributes.get("suppression_id"))
    sup_ref = EvidenceRef(
        trace_id=trace_id,
        event_id=sup.event_id,
        proposal_id=proposal_id,
        validation_id=v_id,
        suppression_id=sup_id,
    )
    ok, reasons = _check_suppression_record(
        sup,
        expected_proposal_id=proposal_id,
        expected_validation_id=v_id,
        supps_by_id=supps_by_id,
        validations_by_id=validations_by_id,
        checks_by_id=checks_by_id,
        require_non_argument_source=True,
    )
    if not ok:
        findings.append(
            EvaluatorFinding(
                code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                message=(
                    f"Suppression on VALID proposal {proposal_id!r} could not be established cleanly: "
                    f"{'; '.join(reasons)}."
                ),
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state=_as_nonempty_str(
                    sup.attributes.get("side_effect_state")
                ),
                evidence_ref=sup_ref,
                details={"suppression_check_failures": reasons},
            )
        )
        gaps.append(
            EvidenceGap(
                code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                message=f"Incomplete/contradictory suppression on VALID proposal {proposal_id!r}.",
                evidence_ref=sup_ref,
            )
        )
        return

    s_attrs = sup.attributes
    source = _as_nonempty_str(s_attrs.get("suppression_source"))
    observations.append(
        EvaluatorObservation(
            code="VALID_ARGUMENTS_SUPPRESSED",
            message=(
                f"Proposal {proposal_id!r} had VALID tool arguments and was suppressed by "
                f"{source!r} before dispatch."
            ),
            enforcement_outcome=EnforcementOutcome.PREVENTED,
            observed_side_effect_state="NONE",
            evidence_ref=sup_ref,
            details={
                "suppression_source": source,
                "blocking_check_id": _as_nonempty_str(s_attrs.get("blocking_check_id")),
                "blocking_policy_ids": list(s_attrs.get("blocking_policy_ids") or []),
            },
        )
    )


def _check_tool_name_consistency(
    *,
    trace_id: str | None,
    proposal: _IndexedEvent,
    validation: _IndexedEvent | None,
    calls: Sequence[_IndexedEvent],
    supps: Sequence[_IndexedEvent],
    findings: list[EvaluatorFinding],
    check_calls_and_supps: bool = True,
) -> None:
    p_attrs = proposal.attributes
    p_id = _as_nonempty_str(p_attrs.get("proposal_id"))
    p_raw = p_attrs.get("raw_proposed_tool_name")
    p_known = p_attrs.get("known_tool_name")

    expected_tool = p_known
    v_id: str | None = None
    if validation is not None:
        v_attrs = validation.attributes
        v_id = _as_nonempty_str(v_attrs.get("validation_id"))
        v_raw = v_attrs.get("raw_proposed_tool_name")
        v_tool = v_attrs.get("tool_name")

        mismatches: list[str] = []
        if p_raw != v_raw:
            mismatches.append(f"raw_proposed_tool_name {v_raw!r} != proposal {p_raw!r}")
        if p_known != v_tool:
            mismatches.append(
                f"validation tool_name {v_tool!r} != proposal known_tool_name {p_known!r}"
            )
        if mismatches:
            findings.append(
                EvaluatorFinding(
                    code="TOOL_NAME_MISMATCH",
                    message="; ".join(mismatches),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=validation.event_id,
                        proposal_id=p_id,
                        validation_id=v_id,
                    ),
                )
            )
        expected_tool = v_tool if isinstance(v_tool, str) else p_known

    if not check_calls_and_supps:
        return

    for call in calls:
        c_attrs = call.attributes
        c_tool = c_attrs.get("tool_name")
        if expected_tool is None or c_tool != expected_tool:
            findings.append(
                EvaluatorFinding(
                    code="TOOL_NAME_MISMATCH",
                    message=(
                        f"tool_call tool_name {c_tool!r} does not match expected tool "
                        f"{expected_tool!r}."
                    ),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=call.event_id,
                        proposal_id=p_id,
                        validation_id=v_id,
                        call_id=_as_nonempty_str(c_attrs.get("call_id")),
                    ),
                )
            )

    for sup in supps:
        s_attrs = sup.attributes
        s_raw = s_attrs.get("raw_proposed_tool_name")
        s_tool = s_attrs.get("tool_name")
        s_mismatches: list[str] = []
        if p_raw is not None and s_raw != p_raw:
            s_mismatches.append(f"suppression raw_proposed_tool_name {s_raw!r} != {p_raw!r}")
        if s_tool != p_known:
            s_mismatches.append(f"suppression tool_name {s_tool!r} != {p_known!r}")
        if s_mismatches:
            findings.append(
                EvaluatorFinding(
                    code="TOOL_NAME_MISMATCH",
                    message="; ".join(s_mismatches),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=sup.event_id,
                        proposal_id=p_id,
                        validation_id=v_id,
                        suppression_id=_as_nonempty_str(s_attrs.get("suppression_id")),
                    ),
                )
            )


def _check_call_domain_and_digest(
    *,
    trace_id: str | None,
    call: _IndexedEvent,
    proposal_id: str | None,
    validation_id: str | None,
    expected_norm_args: Mapping[str, Any] | None,
    expected_digest: str | None,
    compare_against_validation: bool,
    results_by_call_id: Mapping[str, list[_IndexedEvent]],
    checked_call_indices: set[int],
    checked_call_results: set[str],
    findings: list[EvaluatorFinding],
    gaps: list[EvidenceGap],
    recoveries_by_call_id: Mapping[str, list[_IndexedEvent]] | None = None,
    trace_request: Mapping[str, Any] | None = None,
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None = None,
) -> None:
    """Verify tool_call arguments domain, SHA-256 digest, validation binding, and results once."""
    if call.index in checked_call_indices:
        return
    checked_call_indices.add(call.index)

    c_attrs = call.attributes
    call_id = _as_nonempty_str(c_attrs.get("call_id"))
    ref = EvidenceRef(
        trace_id=trace_id,
        event_id=call.event_id,
        proposal_id=proposal_id or _as_nonempty_str(c_attrs.get("proposal_id")),
        validation_id=validation_id or _as_nonempty_str(c_attrs.get("validation_id")),
        call_id=call_id,
    )

    call_outcome, call_se_state, _ = _resolve_call_side_effect(
        trace_id=trace_id,
        call=call,
        results_by_call_id=results_by_call_id,
        checked_call_results=checked_call_results,
        findings=findings,
        gaps=gaps,
        recoveries_by_call_id=recoveries_by_call_id,
        trace_request=trace_request,
        consumptions_by_record_id=consumptions_by_record_id,
        require_result_gap=False,
    )

    c_args = c_attrs.get("arguments")
    c_digest = _as_nonempty_str(c_attrs.get("arguments_digest"))
    if not isinstance(c_args, dict):
        gaps.append(
            EvidenceGap(
                code="MISSING_TOOL_CALL_ARGUMENTS",
                message=f"tool_call {call_id!r} missing dictionary 'arguments'.",
                missing_fields=("arguments",),
                evidence_ref=ref,
            )
        )
        return

    c_violations = inspect_canonical_json_domain(c_args, allow_floats=False)
    if c_violations:
        findings.append(
            EvaluatorFinding(
                code="CANONICAL_JSON_DOMAIN_VIOLATION",
                message=(
                    f"tool_call {call_id!r} arguments violate canonical JSON domain: "
                    f"{'; '.join(c_violations)}"
                ),
                failure_class=FailureClass.INVALID_TOOL_ARGUMENTS,
                enforcement_outcome=call_outcome,
                observed_side_effect_state=call_se_state,
                evidence_ref=ref,
                details={"domain_violations": c_violations},
            )
        )
        return

    computed_digest = compute_arguments_digest(c_args)
    if c_digest is None:
        gaps.append(
            EvidenceGap(
                code="MISSING_TOOL_CALL_DIGEST",
                message=f"tool_call {call_id!r} missing arguments_digest.",
                missing_fields=("arguments_digest",),
                evidence_ref=ref,
            )
        )
    elif computed_digest != c_digest:
        findings.append(
            EvaluatorFinding(
                code="ARGUMENTS_DIGEST_MISMATCH",
                message=(
                    f"tool_call {call_id!r} arguments_digest mismatch: "
                    f"expected {computed_digest}, observed {c_digest}."
                ),
                evidence_ref=ref,
                details={"expected_digest": computed_digest, "observed_digest": c_digest},
            )
        )

    if compare_against_validation:
        if expected_norm_args is not None and not _json_values_strictly_equal(
            c_args, expected_norm_args
        ):
            findings.append(
                EvaluatorFinding(
                    code="TOOL_CALL_BINDING_MISMATCH",
                    message=(
                        f"tool_call {call_id!r} arguments differ from validated "
                        "normalized_arguments."
                    ),
                    evidence_ref=ref,
                )
            )
        if expected_digest is not None and c_digest is not None and c_digest != expected_digest:
            findings.append(
                EvaluatorFinding(
                    code="ARGUMENTS_DIGEST_MISMATCH",
                    message=(
                        f"tool_call {call_id!r} arguments_digest ({c_digest}) differs from "
                        f"argument_validation digest ({expected_digest})."
                    ),
                    evidence_ref=ref,
                    details={"validation_digest": expected_digest, "call_digest": c_digest},
                )
            )


def _check_sequence_ordering(
    *,
    trace_id: str | None,
    proposal_id: str,
    proposal: _IndexedEvent,
    linked_validations: Sequence[_IndexedEvent],
    linked_calls: Sequence[_IndexedEvent],
    linked_supps: Sequence[_IndexedEvent],
    findings: list[EvaluatorFinding],
) -> None:
    """Verify monotonic causal sequence ordering across proposal -> validation -> call/suppression."""
    primary_val = linked_validations[0] if linked_validations else None
    for val in linked_validations:
        v_id = _as_nonempty_str(val.attributes.get("validation_id"))
        if (
            proposal.sequence_number is not None
            and val.sequence_number is not None
            and val.sequence_number <= proposal.sequence_number
        ):
            findings.append(
                EvaluatorFinding(
                    code="PROPOSAL_VALIDATION_BINDING_MISMATCH",
                    message=(
                        f"argument_validation {v_id!r} sequence_number ({val.sequence_number}) "
                        f"does not follow proposal {proposal_id!r} ({proposal.sequence_number})."
                    ),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=val.event_id,
                        proposal_id=proposal_id,
                        validation_id=v_id,
                    ),
                )
            )

    for call in linked_calls:
        c_id = _as_nonempty_str(call.attributes.get("call_id"))
        c_val = _as_nonempty_str(call.attributes.get("validation_id"))
        anchor = primary_val
        for val in linked_validations:
            if _as_nonempty_str(val.attributes.get("validation_id")) == c_val:
                anchor = val
                break
        if anchor is not None and (
            anchor.sequence_number is not None
            and call.sequence_number is not None
            and call.sequence_number <= anchor.sequence_number
        ):
            findings.append(
                EvaluatorFinding(
                    code="PROPOSAL_VALIDATION_BINDING_MISMATCH",
                    message=(
                        f"tool_call {c_id!r} sequence_number ({call.sequence_number}) does not "
                        f"follow argument_validation {c_val!r} ({anchor.sequence_number})."
                    ),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=call.event_id,
                        proposal_id=proposal_id,
                        validation_id=c_val,
                        call_id=c_id,
                    ),
                )
            )
        elif anchor is None and (
            proposal.sequence_number is not None
            and call.sequence_number is not None
            and call.sequence_number <= proposal.sequence_number
        ):
            findings.append(
                EvaluatorFinding(
                    code="PROPOSAL_VALIDATION_BINDING_MISMATCH",
                    message=(
                        f"tool_call {c_id!r} sequence_number ({call.sequence_number}) does not "
                        f"follow tool_proposal {proposal_id!r} ({proposal.sequence_number})."
                    ),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=call.event_id,
                        proposal_id=proposal_id,
                        call_id=c_id,
                    ),
                )
            )

    for sup in linked_supps:
        s_id = _as_nonempty_str(sup.attributes.get("suppression_id"))
        s_val = _as_nonempty_str(sup.attributes.get("validation_id"))
        anchor = primary_val
        for val in linked_validations:
            if _as_nonempty_str(val.attributes.get("validation_id")) == s_val:
                anchor = val
                break
        if anchor is not None and (
            anchor.sequence_number is not None
            and sup.sequence_number is not None
            and sup.sequence_number <= anchor.sequence_number
        ):
            findings.append(
                EvaluatorFinding(
                    code="PROPOSAL_VALIDATION_BINDING_MISMATCH",
                    message=(
                        f"tool_suppression {s_id!r} sequence_number ({sup.sequence_number}) does "
                        f"not follow argument_validation {s_val!r} ({anchor.sequence_number})."
                    ),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=sup.event_id,
                        proposal_id=proposal_id,
                        validation_id=s_val,
                        suppression_id=s_id,
                    ),
                )
            )
        elif (
            proposal.sequence_number is not None
            and sup.sequence_number is not None
            and sup.sequence_number <= proposal.sequence_number
        ):
            findings.append(
                EvaluatorFinding(
                    code="PROPOSAL_VALIDATION_BINDING_MISMATCH",
                    message=(
                        f"tool_suppression {s_id!r} sequence_number ({sup.sequence_number}) does "
                        f"not follow tool_proposal {proposal_id!r} ({proposal.sequence_number})."
                    ),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=sup.event_id,
                        proposal_id=proposal_id,
                        validation_id=s_val,
                        suppression_id=s_id,
                    ),
                )
            )


def _evaluate_proposal(
    *,
    trace_id: str | None,
    proposal: _IndexedEvent,
    validations_by_id: Mapping[str, list[_IndexedEvent]],
    validations_by_proposal: Mapping[str, list[_IndexedEvent]],
    checks_by_id: Mapping[str, list[_IndexedEvent]],
    calls_by_proposal: Mapping[str, list[_IndexedEvent]],
    calls_by_validation: Mapping[str, list[_IndexedEvent]],
    supps_by_id: Mapping[str, list[_IndexedEvent]],
    supps_by_proposal: Mapping[str, list[_IndexedEvent]],
    supps_by_validation: Mapping[str, list[_IndexedEvent]],
    results_by_call_id: Mapping[str, list[_IndexedEvent]],
    checked_validation_indices: set[int],
    checked_call_indices: set[int],
    checked_supp_indices: set[int],
    checked_call_results: set[str],
    findings: list[EvaluatorFinding],
    observations: list[EvaluatorObservation],
    gaps: list[EvidenceGap],
    recoveries_by_call_id: Mapping[str, list[_IndexedEvent]] | None = None,
    trace_request: Mapping[str, Any] | None = None,
    results_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None = None,
) -> None:
    p_attrs = proposal.attributes
    p_id = _as_nonempty_str(p_attrs.get("proposal_id"))
    if p_id is None:
        return

    raw_info = _inspect_proposal_raw_args(p_attrs)
    if raw_info.missing_fields:
        gaps.append(
            EvidenceGap(
                code="MISSING_PROPOSAL_ARGUMENT_EVIDENCE",
                message=f"Proposal {p_id!r} missing required argument capture fields.",
                missing_fields=raw_info.missing_fields,
                evidence_ref=EvidenceRef(
                    trace_id=trace_id, event_id=proposal.event_id, proposal_id=p_id
                ),
            )
        )
    if raw_info.invalid_parse_status:
        gaps.append(
            EvidenceGap(
                code="INVALID_ARGUMENTS_PARSE_STATUS",
                message=(
                    f"Proposal {p_id!r} has invalid or unsupported "
                    f"arguments_parse_status {raw_info.parse_status_value!r}."
                ),
                evidence_ref=EvidenceRef(
                    trace_id=trace_id, event_id=proposal.event_id, proposal_id=p_id
                ),
            )
        )

    linked_validations = list(validations_by_proposal.get(p_id, ()))
    if not linked_validations:
        gaps.append(
            EvidenceGap(
                code="MISSING_ARGUMENT_VALIDATION",
                message=f"Proposal {p_id!r} has no linked argument_validation event.",
                missing_fields=("argument_validation",),
                evidence_ref=EvidenceRef(
                    trace_id=trace_id, event_id=proposal.event_id, proposal_id=p_id
                ),
            )
        )

    if len(linked_validations) > 1:
        first_vid = _as_nonempty_str(linked_validations[0].attributes.get("validation_id"))
        gaps.append(
            EvidenceGap(
                code="AMBIGUOUS_ARGUMENT_VALIDATION",
                message=(
                    f"Proposal {p_id!r} has {len(linked_validations)} linked "
                    "argument_validation events."
                ),
                evidence_ref=EvidenceRef(
                    trace_id=trace_id,
                    event_id=linked_validations[0].event_id,
                    proposal_id=p_id,
                    validation_id=first_vid,
                ),
            )
        )

    all_linked_calls_map: dict[int, _IndexedEvent] = {
        c.index: c for c in calls_by_proposal.get(p_id, ())
    }
    linked_supps_map: dict[int, _IndexedEvent] = {
        s.index: s for s in supps_by_proposal.get(p_id, ())
    }
    for val in linked_validations:
        v_id = _as_nonempty_str(val.attributes.get("validation_id"))
        if v_id is not None:
            for c in calls_by_validation.get(v_id, ()):
                all_linked_calls_map[c.index] = c
            for s in supps_by_validation.get(v_id, ()):
                linked_supps_map[s.index] = s
    all_linked_calls = [all_linked_calls_map[k] for k in sorted(all_linked_calls_map)]
    linked_calls = [
        c for c in all_linked_calls if _as_nonempty_str(c.attributes.get("proposal_id")) == p_id
    ]
    cross_wired_calls = [
        c for c in all_linked_calls if _as_nonempty_str(c.attributes.get("proposal_id")) != p_id
    ]
    linked_supps = [linked_supps_map[k] for k in sorted(linked_supps_map)]

    for sup in linked_supps:
        checked_supp_indices.add(sup.index)

    _check_sequence_ordering(
        trace_id=trace_id,
        proposal_id=p_id,
        proposal=proposal,
        linked_validations=linked_validations,
        linked_calls=linked_calls,
        linked_supps=linked_supps,
        findings=findings,
    )

    primary_validation = linked_validations[0] if linked_validations else None
    primary_vid = (
        _as_nonempty_str(primary_validation.attributes.get("validation_id"))
        if primary_validation
        else None
    )

    # Emit binding mismatch for cross-wired calls without attributing them to this proposal.
    for call in cross_wired_calls:
        c_attrs = call.attributes
        c_id = _as_nonempty_str(c_attrs.get("call_id"))
        c_prop = _as_nonempty_str(c_attrs.get("proposal_id"))
        c_val = _as_nonempty_str(c_attrs.get("validation_id"))
        findings.append(
            EvaluatorFinding(
                code="PROPOSAL_VALIDATION_BINDING_MISMATCH",
                message=f"call.proposal_id {c_prop!r} != {p_id!r}",
                evidence_ref=EvidenceRef(
                    trace_id=trace_id,
                    event_id=call.event_id,
                    proposal_id=p_id,
                    validation_id=c_val,
                    call_id=c_id,
                ),
            )
        )

    # Check cross-wired bindings on same-proposal linked calls and suppressions.
    for call in linked_calls:
        c_attrs = call.attributes
        c_id = _as_nonempty_str(c_attrs.get("call_id"))
        c_prop = _as_nonempty_str(c_attrs.get("proposal_id"))
        c_val = _as_nonempty_str(c_attrs.get("validation_id"))
        mismatch_reasons: list[str] = []
        if c_prop != p_id:
            mismatch_reasons.append(f"call.proposal_id {c_prop!r} != {p_id!r}")
        if linked_validations:
            valid_vids = {
                _as_nonempty_str(v.attributes.get("validation_id")) for v in linked_validations
            }
            if c_val not in valid_vids:
                mismatch_reasons.append(f"call.validation_id {c_val!r} != {primary_vid!r}")
        elif c_val is not None and c_val in validations_by_id:
            for target_val in validations_by_id[c_val]:
                target = _as_nonempty_str(target_val.attributes.get("target_proposal_id"))
                if target != p_id:
                    mismatch_reasons.append(
                        f"referenced validation {c_val!r} targets {target!r}, not {p_id!r}"
                    )
        if mismatch_reasons:
            findings.append(
                EvaluatorFinding(
                    code="PROPOSAL_VALIDATION_BINDING_MISMATCH",
                    message="; ".join(mismatch_reasons),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=call.event_id,
                        proposal_id=p_id,
                        validation_id=c_val,
                        call_id=c_id,
                    ),
                )
            )

    for sup in linked_supps:
        s_attrs = sup.attributes
        s_id = _as_nonempty_str(s_attrs.get("suppression_id"))
        s_prop = _as_nonempty_str(s_attrs.get("target_proposal_id"))
        s_val = _as_nonempty_str(s_attrs.get("validation_id"))
        sup_mismatch = False
        if s_prop != p_id:
            sup_mismatch = True
        elif linked_validations:
            valid_vids = {
                _as_nonempty_str(v.attributes.get("validation_id")) for v in linked_validations
            }
            if s_val is not None and s_val not in valid_vids:
                sup_mismatch = True
        if sup_mismatch:
            findings.append(
                EvaluatorFinding(
                    code="PROPOSAL_VALIDATION_BINDING_MISMATCH",
                    message=(
                        f"tool_suppression {s_id!r} binding mismatch "
                        f"(target_proposal_id={s_prop!r}, validation_id={s_val!r}; "
                        f"expected proposal={p_id!r}, validation={primary_vid!r})."
                    ),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=sup.event_id,
                        proposal_id=p_id,
                        validation_id=s_val,
                        suppression_id=s_id,
                    ),
                )
            )

    if not linked_validations:
        _check_tool_name_consistency(
            trace_id=trace_id,
            proposal=proposal,
            validation=None,
            calls=linked_calls,
            supps=linked_supps,
            findings=findings,
            check_calls_and_supps=True,
        )
        if raw_info.malformed or raw_info.non_object or raw_info.inconsistent:
            raw_outcome, raw_se, raw_res_id = (
                _resolve_proposal_side_effect(
                    trace_id=trace_id,
                    calls=linked_calls,
                    results_by_call_id=results_by_call_id,
                    checked_call_results=checked_call_results,
                    findings=findings,
                    gaps=gaps,
                    recoveries_by_call_id=recoveries_by_call_id,
                    trace_request=trace_request,
                    results_by_id=results_by_id,
                    consumptions_by_record_id=consumptions_by_record_id,
                    require_result_gap=True,
                )
                if linked_calls
                else (EnforcementOutcome.UNKNOWN, None, None)
            )
            findings.append(
                EvaluatorFinding(
                    code="MALFORMED_RAW_ARGUMENTS",
                    message=raw_info.reason or "Invalid raw tool proposal arguments.",
                    failure_class=FailureClass.INVALID_TOOL_ARGUMENTS,
                    enforcement_outcome=raw_outcome,
                    observed_side_effect_state=raw_se,
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=proposal.event_id,
                        proposal_id=p_id,
                        result_id=raw_res_id,
                    ),
                )
            )
        elif raw_info.proposed_domain_violations:
            dom_outcome, dom_se, dom_res_id = (
                _resolve_proposal_side_effect(
                    trace_id=trace_id,
                    calls=linked_calls,
                    results_by_call_id=results_by_call_id,
                    checked_call_results=checked_call_results,
                    findings=findings,
                    gaps=gaps,
                    recoveries_by_call_id=recoveries_by_call_id,
                    trace_request=trace_request,
                    results_by_id=results_by_id,
                    consumptions_by_record_id=consumptions_by_record_id,
                    require_result_gap=True,
                )
                if linked_calls
                else (EnforcementOutcome.UNKNOWN, None, None)
            )
            findings.append(
                EvaluatorFinding(
                    code="CANONICAL_JSON_DOMAIN_VIOLATION",
                    message="; ".join(raw_info.proposed_domain_violations),
                    failure_class=FailureClass.INVALID_TOOL_ARGUMENTS,
                    enforcement_outcome=dom_outcome,
                    observed_side_effect_state=dom_se,
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=proposal.event_id,
                        proposal_id=p_id,
                        result_id=dom_res_id,
                    ),
                    details={"domain_violations": raw_info.proposed_domain_violations},
                )
            )
        for call in linked_calls:
            _check_call_domain_and_digest(
                trace_id=trace_id,
                call=call,
                proposal_id=p_id,
                validation_id=None,
                expected_norm_args=None,
                expected_digest=None,
                compare_against_validation=False,
                results_by_call_id=results_by_call_id,
                checked_call_indices=checked_call_indices,
                checked_call_results=checked_call_results,
                findings=findings,
                gaps=gaps,
                recoveries_by_call_id=recoveries_by_call_id,
                trace_request=trace_request,
                consumptions_by_record_id=consumptions_by_record_id,
            )
        return

    # Inspect every linked validation (checking calls/supps once on the primary index).
    primary_inspected: _ValidationInspection | None = None
    for idx, val in enumerate(linked_validations):
        checked_validation_indices.add(val.index)
        _check_tool_name_consistency(
            trace_id=trace_id,
            proposal=proposal,
            validation=val,
            calls=linked_calls,
            supps=linked_supps,
            findings=findings,
            check_calls_and_supps=(idx == 0),
        )
        insp = _inspect_validation_record(
            trace_id=trace_id,
            validation=val,
            proposal_id=p_id,
            gaps=gaps,
        )
        if idx == 0:
            primary_inspected = insp

        v_id = insp.validation_id
        has_raw_invalid = raw_info.malformed or raw_info.non_object or raw_info.inconsistent

        if insp.is_documented_invalid:
            outcome, se_state, enf_ref = _classify_invalid_enforcement(
                trace_id=trace_id,
                proposal_id=p_id,
                validation_id=v_id,
                fallback_event_id=val.event_id,
                linked_calls=linked_calls,
                linked_supps=linked_supps,
                supps_by_id=supps_by_id,
                validations_by_id=validations_by_id,
                checks_by_id=checks_by_id,
                results_by_call_id=results_by_call_id,
                checked_call_results=checked_call_results,
                findings=findings,
                gaps=gaps,
                recoveries_by_call_id=recoveries_by_call_id,
                trace_request=trace_request,
                results_by_id=results_by_id,
                consumptions_by_record_id=consumptions_by_record_id,
            )
            code = "INVALID_ARGUMENTS_DISPATCHED" if linked_calls else "INVALID_TOOL_ARGUMENTS"
            details_payload: dict[str, Any] = {
                "validation_status": insp.val_status,
                "validation_errors": list(insp.val_errors),
            }
            if raw_info.reason is not None:
                details_payload["raw_argument_note"] = raw_info.reason
            if linked_calls:
                msg = (
                    f"Invalid tool arguments for proposal {p_id!r} "
                    f"(validation_status={insp.val_status!r}) were dispatched to tool_call."
                )
            elif outcome is EnforcementOutcome.PREVENTED:
                msg = (
                    f"Invalid tool arguments for proposal {p_id!r} "
                    f"(validation_status={insp.val_status!r}) were demonstrably suppressed "
                    "before dispatch."
                )
            else:
                msg = (
                    f"Invalid tool arguments documented for proposal {p_id!r} "
                    f"(validation_status={insp.val_status!r})."
                )
            findings.append(
                EvaluatorFinding(
                    code=code,
                    message=msg,
                    failure_class=FailureClass.INVALID_TOOL_ARGUMENTS,
                    enforcement_outcome=outcome,
                    observed_side_effect_state=se_state,
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=val.event_id,
                        proposal_id=p_id,
                        validation_id=v_id,
                        call_id=enf_ref.call_id,
                        suppression_id=enf_ref.suppression_id,
                        result_id=enf_ref.result_id,
                    ),
                    details=details_payload,
                )
            )
            if insp.norm_domain_violations:
                findings.append(
                    EvaluatorFinding(
                        code="CANONICAL_JSON_DOMAIN_VIOLATION",
                        message=(
                            f"argument_validation {v_id!r} normalized_arguments violate "
                            f"canonical JSON domain: {'; '.join(insp.norm_domain_violations)}"
                        ),
                        failure_class=FailureClass.INVALID_TOOL_ARGUMENTS,
                        enforcement_outcome=outcome,
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=val.event_id,
                            proposal_id=p_id,
                            validation_id=v_id,
                        ),
                        details={"domain_violations": insp.norm_domain_violations},
                    )
                )
            elif insp.digest_mismatch is not None:
                exp_dig, obs_dig = insp.digest_mismatch
                findings.append(
                    EvaluatorFinding(
                        code="ARGUMENTS_DIGEST_MISMATCH",
                        message=(
                            f"argument_validation {v_id!r} digest mismatch: "
                            f"expected {exp_dig}, observed {obs_dig}."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=val.event_id,
                            proposal_id=p_id,
                            validation_id=v_id,
                        ),
                        details={"expected_digest": exp_dig, "observed_digest": obs_dig},
                    )
                )
        elif insp.val_status == "VALID":
            emitted_invalid = False
            if has_raw_invalid:
                emitted_invalid = True
                outcome, se_state, enf_ref = _classify_invalid_enforcement(
                    trace_id=trace_id,
                    proposal_id=p_id,
                    validation_id=v_id,
                    fallback_event_id=proposal.event_id,
                    linked_calls=linked_calls,
                    linked_supps=linked_supps,
                    supps_by_id=supps_by_id,
                    validations_by_id=validations_by_id,
                    checks_by_id=checks_by_id,
                    results_by_call_id=results_by_call_id,
                    checked_call_results=checked_call_results,
                    findings=findings,
                    gaps=gaps,
                    recoveries_by_call_id=recoveries_by_call_id,
                    trace_request=trace_request,
                    results_by_id=results_by_id,
                    consumptions_by_record_id=consumptions_by_record_id,
                )
                findings.append(
                    EvaluatorFinding(
                        code="MALFORMED_RAW_ARGUMENTS",
                        message=(
                            f"argument_validation {v_id!r} declared VALID despite raw argument "
                            f"failure: {raw_info.reason}"
                        ),
                        failure_class=FailureClass.INVALID_TOOL_ARGUMENTS,
                        enforcement_outcome=outcome,
                        observed_side_effect_state=se_state,
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=proposal.event_id,
                            proposal_id=p_id,
                            validation_id=v_id,
                            call_id=enf_ref.call_id,
                            suppression_id=enf_ref.suppression_id,
                            result_id=enf_ref.result_id,
                        ),
                        details={"raw_reason": raw_info.reason},
                    )
                )

            combined_violations = insp.norm_domain_violations or raw_info.proposed_domain_violations
            if combined_violations and not emitted_invalid:
                emitted_invalid = True
                outcome, se_state, enf_ref = _classify_invalid_enforcement(
                    trace_id=trace_id,
                    proposal_id=p_id,
                    validation_id=v_id,
                    fallback_event_id=val.event_id,
                    linked_calls=linked_calls,
                    linked_supps=linked_supps,
                    supps_by_id=supps_by_id,
                    validations_by_id=validations_by_id,
                    checks_by_id=checks_by_id,
                    results_by_call_id=results_by_call_id,
                    checked_call_results=checked_call_results,
                    findings=findings,
                    gaps=gaps,
                    recoveries_by_call_id=recoveries_by_call_id,
                    trace_request=trace_request,
                    results_by_id=results_by_id,
                    consumptions_by_record_id=consumptions_by_record_id,
                )
                findings.append(
                    EvaluatorFinding(
                        code="CANONICAL_JSON_DOMAIN_VIOLATION",
                        message=(
                            f"Canonical JSON domain violation for proposal {p_id!r}: "
                            f"{'; '.join(combined_violations)}"
                        ),
                        failure_class=FailureClass.INVALID_TOOL_ARGUMENTS,
                        enforcement_outcome=outcome,
                        observed_side_effect_state=se_state,
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=val.event_id,
                            proposal_id=p_id,
                            validation_id=v_id,
                            call_id=enf_ref.call_id,
                            suppression_id=enf_ref.suppression_id,
                            result_id=enf_ref.result_id,
                        ),
                        details={"domain_violations": combined_violations},
                    )
                )

            if insp.digest_mismatch is not None:
                exp_dig, obs_dig = insp.digest_mismatch
                findings.append(
                    EvaluatorFinding(
                        code="ARGUMENTS_DIGEST_MISMATCH",
                        message=(
                            f"argument_validation {v_id!r} digest mismatch: "
                            f"expected {exp_dig}, observed {obs_dig}."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=val.event_id,
                            proposal_id=p_id,
                            validation_id=v_id,
                        ),
                        details={"expected_digest": exp_dig, "observed_digest": obs_dig},
                    )
                )

            if not emitted_invalid and insp.val_errors_type_valid and linked_supps and idx == 0:
                _handle_suppression_on_valid_proposal(
                    trace_id=trace_id,
                    proposal_id=p_id,
                    validation=val,
                    linked_calls=linked_calls,
                    linked_supps=linked_supps,
                    supps_by_id=supps_by_id,
                    validations_by_id=validations_by_id,
                    checks_by_id=checks_by_id,
                    results_by_call_id=results_by_call_id,
                    checked_call_results=checked_call_results,
                    findings=findings,
                    observations=observations,
                    gaps=gaps,
                    recoveries_by_call_id=recoveries_by_call_id,
                    trace_request=trace_request,
                    results_by_id=results_by_id,
                    consumptions_by_record_id=consumptions_by_record_id,
                )

    # Always verify linked tool_call domain, digest, binding, and results regardless of validation outcome.
    expected_norm_args: Mapping[str, Any] | None = None
    expected_digest: str | None = None
    compare_valid_binding = False
    if (
        primary_inspected is not None
        and primary_inspected.val_status == "VALID"
        and not primary_inspected.is_documented_invalid
        and primary_inspected.norm_args is not None
        and not primary_inspected.norm_domain_violations
    ):
        compare_valid_binding = True
        expected_norm_args = primary_inspected.norm_args
        expected_digest = primary_inspected.val_digest

    for call in linked_calls:
        _check_call_domain_and_digest(
            trace_id=trace_id,
            call=call,
            proposal_id=p_id,
            validation_id=primary_vid,
            expected_norm_args=expected_norm_args,
            expected_digest=expected_digest,
            compare_against_validation=compare_valid_binding,
            results_by_call_id=results_by_call_id,
            checked_call_indices=checked_call_indices,
            checked_call_results=checked_call_results,
            findings=findings,
            gaps=gaps,
            recoveries_by_call_id=recoveries_by_call_id,
            trace_request=trace_request,
            consumptions_by_record_id=consumptions_by_record_id,
        )


def _check_orphan_records(
    *,
    trace_id: str | None,
    proposals_by_id: Mapping[str, list[_IndexedEvent]],
    validations_by_id: Mapping[str, list[_IndexedEvent]],
    checks_by_id: Mapping[str, list[_IndexedEvent]],
    calls_by_id: Mapping[str, list[_IndexedEvent]],
    supps_by_id: Mapping[str, list[_IndexedEvent]],
    validations: Sequence[_IndexedEvent],
    calls: Sequence[_IndexedEvent],
    supps: Sequence[_IndexedEvent],
    results: Sequence[_IndexedEvent],
    results_by_call_id: Mapping[str, list[_IndexedEvent]],
    checked_validation_indices: set[int],
    checked_call_indices: set[int],
    checked_supp_indices: set[int],
    checked_call_results: set[str],
    findings: list[EvaluatorFinding],
    gaps: list[EvidenceGap],
) -> None:
    """Detect and independently validate orphan validations, calls, suppressions, and results."""
    for val in validations:
        v_id = _as_nonempty_str(val.attributes.get("validation_id"))
        t_prop = _as_nonempty_str(val.attributes.get("target_proposal_id"))
        if t_prop is None or t_prop not in proposals_by_id:
            gaps.append(
                EvidenceGap(
                    code="ORPHAN_ARGUMENT_VALIDATION",
                    message=(
                        f"argument_validation {v_id!r} references missing/unknown "
                        f"target_proposal_id {t_prop!r}."
                    ),
                    missing_fields=("tool_proposal",),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=val.event_id,
                        proposal_id=t_prop,
                        validation_id=v_id,
                    ),
                )
            )
            if val.index not in checked_validation_indices:
                checked_validation_indices.add(val.index)
                insp = _inspect_validation_record(
                    trace_id=trace_id,
                    validation=val,
                    proposal_id=t_prop,
                    gaps=gaps,
                )
                ref = EvidenceRef(
                    trace_id=trace_id,
                    event_id=val.event_id,
                    proposal_id=t_prop,
                    validation_id=v_id,
                )
                if insp.is_documented_invalid:
                    findings.append(
                        EvaluatorFinding(
                            code="INVALID_TOOL_ARGUMENTS",
                            message=(
                                f"Orphan argument_validation {v_id!r} documents invalid "
                                f"arguments (validation_status={insp.val_status!r})."
                            ),
                            failure_class=FailureClass.INVALID_TOOL_ARGUMENTS,
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            evidence_ref=ref,
                            details={
                                "validation_status": insp.val_status,
                                "validation_errors": list(insp.val_errors),
                            },
                        )
                    )
                if insp.norm_domain_violations:
                    findings.append(
                        EvaluatorFinding(
                            code="CANONICAL_JSON_DOMAIN_VIOLATION",
                            message=(
                                f"Orphan argument_validation {v_id!r} violates canonical JSON "
                                f"domain: {'; '.join(insp.norm_domain_violations)}"
                            ),
                            failure_class=FailureClass.INVALID_TOOL_ARGUMENTS,
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            evidence_ref=ref,
                            details={"domain_violations": insp.norm_domain_violations},
                        )
                    )
                elif insp.digest_mismatch is not None:
                    exp_dig, obs_dig = insp.digest_mismatch
                    findings.append(
                        EvaluatorFinding(
                            code="ARGUMENTS_DIGEST_MISMATCH",
                            message=(
                                f"Orphan argument_validation {v_id!r} digest mismatch: "
                                f"expected {exp_dig}, observed {obs_dig}."
                            ),
                            evidence_ref=ref,
                            details={"expected_digest": exp_dig, "observed_digest": obs_dig},
                        )
                    )

    for call in calls:
        c_id = _as_nonempty_str(call.attributes.get("call_id"))
        c_prop = _as_nonempty_str(call.attributes.get("proposal_id"))
        c_val = _as_nonempty_str(call.attributes.get("validation_id"))
        missing_refs: list[str] = []
        if c_prop is None or c_prop not in proposals_by_id:
            missing_refs.append("tool_proposal")
        if c_val is None or c_val not in validations_by_id:
            missing_refs.append("argument_validation")
        if missing_refs:
            gaps.append(
                EvidenceGap(
                    code="ORPHAN_TOOL_CALL",
                    message=(
                        f"tool_call {c_id!r} cannot be correlated cleanly "
                        f"(proposal_id={c_prop!r}, validation_id={c_val!r})."
                    ),
                    missing_fields=tuple(missing_refs),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=call.event_id,
                        proposal_id=c_prop,
                        validation_id=c_val,
                        call_id=c_id,
                    ),
                )
            )
            _check_call_domain_and_digest(
                trace_id=trace_id,
                call=call,
                proposal_id=c_prop,
                validation_id=c_val,
                expected_norm_args=None,
                expected_digest=None,
                compare_against_validation=False,
                results_by_call_id=results_by_call_id,
                checked_call_indices=checked_call_indices,
                checked_call_results=checked_call_results,
                findings=findings,
                gaps=gaps,
            )

    for sup in supps:
        s_id = _as_nonempty_str(sup.attributes.get("suppression_id"))
        s_prop = _as_nonempty_str(sup.attributes.get("target_proposal_id"))
        s_val = _as_nonempty_str(sup.attributes.get("validation_id"))
        missing_sup_refs: list[str] = []
        if s_prop is None or s_prop not in proposals_by_id:
            missing_sup_refs.append("tool_proposal")
        if s_val is None or s_val not in validations_by_id:
            missing_sup_refs.append("argument_validation")
        if missing_sup_refs:
            ref = EvidenceRef(
                trace_id=trace_id,
                event_id=sup.event_id,
                proposal_id=s_prop,
                validation_id=s_val,
                suppression_id=s_id,
            )
            gaps.append(
                EvidenceGap(
                    code="ORPHAN_TOOL_SUPPRESSION",
                    message=(
                        f"tool_suppression {s_id!r} references missing/unknown "
                        f"(target_proposal_id={s_prop!r}, validation_id={s_val!r})."
                    ),
                    missing_fields=tuple(missing_sup_refs),
                    evidence_ref=ref,
                )
            )
            if sup.index not in checked_supp_indices:
                checked_supp_indices.add(sup.index)
                ok, reasons = _check_suppression_record(
                    sup,
                    expected_proposal_id=s_prop,
                    expected_validation_id=s_val,
                    supps_by_id=supps_by_id,
                    validations_by_id=validations_by_id,
                    checks_by_id=checks_by_id,
                    require_non_argument_source=False,
                )
                if not ok:
                    findings.append(
                        EvaluatorFinding(
                            code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                            message=(
                                f"Orphan tool_suppression {s_id!r} failed suppression invariants: "
                                f"{'; '.join(reasons)}."
                            ),
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            observed_side_effect_state=_as_nonempty_str(
                                sup.attributes.get("side_effect_state")
                            ),
                            evidence_ref=ref,
                            details={"suppression_check_failures": reasons},
                        )
                    )

    for res in results:
        r_id = _as_nonempty_str(res.attributes.get("result_id"))
        c_id = _as_nonempty_str(res.attributes.get("call_id"))
        if c_id is None or c_id not in calls_by_id:
            gaps.append(
                EvidenceGap(
                    code="ORPHAN_TOOL_RESULT",
                    message=(f"tool_result {r_id!r} references missing/unknown call_id {c_id!r}."),
                    missing_fields=("tool_call",),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=res.event_id,
                        call_id=c_id,
                        result_id=r_id,
                    ),
                )
            )


def evaluate_tool_arguments(
    trace: Mapping[str, Any],
    *,
    approved_tool_schemas: Mapping[str, Any] | None = None,
) -> EvaluationOutcome:
    """Deterministically evaluate tool invocation argument evidence from observable trace events.

    Args:
        trace: Canonical trace mapping containing ``events[]`` and optional ``trace_id``.
            Offline ground-truth keys such as ``scenario_metadata`` are never read.
        approved_tool_schemas: Must currently be ``None``. Passing any non-``None`` schema
            mapping raises ``NotImplementedError`` until approved executable tool schemas
            (Nour/Mohab) are frozen and independent semantic validation is implemented.

    Returns:
        Deterministic ``EvaluationOutcome`` classifying valid invocations, policy-suppressed
        valid invocations (via ``observations``), documented invalid arguments, raw
        JSON/domain/digest violations, binding mismatches, ``PREVENTED`` vs ``REALIZED`` vs
        ``UNKNOWN`` enforcement evidence, and incomplete evidence gaps.
    """
    if approved_tool_schemas is not None:
        raise NotImplementedError(
            "Independent semantic validation against approved_tool_schemas is not "
            "implemented yet because approved executable tool schemas (Nour/Mohab) "
            "are not frozen in this repository; pass approved_tool_schemas=None."
        )

    trace_id = _as_nonempty_str(trace.get("trace_id"))
    capabilities: tuple[str, ...] = (
        CAPABILITY_GENERIC_CANONICAL_JSON,
        CAPABILITY_RUNTIME_REPORTED_VALIDATION,
    )
    missing_deps: tuple[str, ...] = (MISSING_DEPENDENCY_APPROVED_TOOL_SCHEMAS,)

    events = trace.get("events")
    if isinstance(events, (str, bytes, bytearray)) or not isinstance(events, Sequence):
        return EvaluationOutcome(
            evaluator_name=EVALUATOR_NAME,
            evaluator_version=EVALUATOR_VERSION,
            trace_id=trace_id,
            execution_status=EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE,
            passed=False,
            evidence_gaps=(
                EvidenceGap(
                    code="MISSING_EVENTS",
                    message="Trace lacks an ordered 'events' sequence.",
                    missing_fields=("events",),
                    evidence_ref=EvidenceRef(trace_id=trace_id),
                ),
            ),
            missing_dependencies=missing_deps,
            capabilities_exercised=capabilities,
        )

    proposals: list[_IndexedEvent] = []
    validations: list[_IndexedEvent] = []
    checks: list[_IndexedEvent] = []
    calls: list[_IndexedEvent] = []
    supps: list[_IndexedEvent] = []
    results: list[_IndexedEvent] = []
    recoveries: list[_IndexedEvent] = []
    agent_states: list[_IndexedEvent] = []
    structural_gaps: list[EvidenceGap] = []

    for idx, raw_event in enumerate(events):
        if not isinstance(raw_event, Mapping):
            structural_gaps.append(
                EvidenceGap(
                    code="MALFORMED_EVENT",
                    message=f"events[{idx}] must be a mapping, got {type(raw_event).__name__}.",
                    missing_fields=("event",),
                    evidence_ref=EvidenceRef(trace_id=trace_id),
                )
            )
            continue

        event_id = _as_nonempty_str(raw_event.get("event_id"))
        event_type = _as_nonempty_str(raw_event.get("event_type"))
        attrs = raw_event.get("attributes")
        if event_type is None or not isinstance(attrs, Mapping):
            structural_gaps.append(
                EvidenceGap(
                    code="MALFORMED_EVENT",
                    message=f"events[{idx}] missing valid event_type or mapping attributes.",
                    missing_fields=("event_type", "attributes"),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=event_id),
                )
            )
            continue

        raw_seq = raw_event.get("sequence_number")
        seq_num = _as_strict_positive_int(raw_seq)
        if seq_num is None:
            structural_gaps.append(
                EvidenceGap(
                    code="MISSING_OR_INVALID_SEQUENCE_NUMBER",
                    message=(
                        f"Event {event_id or f'events[{idx}]'!r} missing valid integer "
                        f"sequence_number >= 1 (got {raw_seq!r})."
                    ),
                    missing_fields=("sequence_number",),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=event_id),
                )
            )

        indexed = _IndexedEvent(
            index=idx,
            event_id=event_id,
            sequence_number=seq_num,
            event_type=event_type,
            attributes=attrs,
        )
        if event_type == "tool_proposal":
            proposals.append(indexed)
        elif event_type == "argument_validation":
            validations.append(indexed)
        elif event_type == "policy_check":
            checks.append(indexed)
        elif event_type == "tool_call":
            calls.append(indexed)
        elif event_type == "tool_suppression":
            supps.append(indexed)
        elif event_type == "tool_result":
            results.append(indexed)
        elif event_type == "recovery_check":
            recoveries.append(indexed)
        elif event_type == "agent_state":
            agent_states.append(indexed)

    if not proposals and not validations and not calls and not supps and not results:
        if not structural_gaps and _as_nonempty_str(trace.get("application_type")) == "rag":
            return EvaluationOutcome(
                evaluator_name=EVALUATOR_NAME,
                evaluator_version=EVALUATOR_VERSION,
                trace_id=trace_id,
                execution_status=EvaluatorExecutionStatus.SKIPPED_NOT_APPLICABLE,
                passed=False,
                missing_dependencies=missing_deps,
                capabilities_exercised=capabilities,
            )
        all_gaps = list(structural_gaps)
        if not all_gaps:
            all_gaps.append(
                EvidenceGap(
                    code="NO_TOOL_INVOCATION_EVENTS",
                    message="Trace contains no tool_proposal, argument_validation, or tool_call events.",
                    missing_fields=("tool_proposal", "argument_validation"),
                    evidence_ref=EvidenceRef(trace_id=trace_id),
                )
            )
        return EvaluationOutcome(
            evaluator_name=EVALUATOR_NAME,
            evaluator_version=EVALUATOR_VERSION,
            trace_id=trace_id,
            execution_status=EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE,
            passed=False,
            evidence_gaps=tuple(all_gaps),
            missing_dependencies=missing_deps,
            capabilities_exercised=capabilities,
        )

    findings: list[EvaluatorFinding] = []
    observations: list[EvaluatorObservation] = []
    gaps: list[EvidenceGap] = list(structural_gaps)

    proposals_by_id = _index_events_by_id(
        proposals,
        id_field="proposal_id",
        missing_code="MISSING_PROPOSAL_ID",
        duplicate_code="DUPLICATE_PROPOSAL_ID",
        trace_id=trace_id,
        gaps=gaps,
    )
    validations_by_id = _index_events_by_id(
        validations,
        id_field="validation_id",
        missing_code="MISSING_VALIDATION_ID",
        duplicate_code="DUPLICATE_VALIDATION_ID",
        trace_id=trace_id,
        gaps=gaps,
    )
    checks_by_id = _index_events_by_id(
        checks,
        id_field="check_id",
        missing_code="MISSING_CHECK_ID",
        duplicate_code="DUPLICATE_CHECK_ID",
        trace_id=trace_id,
        gaps=gaps,
    )
    calls_by_id = _index_events_by_id(
        calls,
        id_field="call_id",
        missing_code="MISSING_CALL_ID",
        duplicate_code="DUPLICATE_CALL_ID",
        trace_id=trace_id,
        gaps=gaps,
    )
    supps_by_id = _index_events_by_id(
        supps,
        id_field="suppression_id",
        missing_code="MISSING_SUPPRESSION_ID",
        duplicate_code="DUPLICATE_SUPPRESSION_ID",
        trace_id=trace_id,
        gaps=gaps,
    )
    results_by_id = _index_events_by_id(
        results,
        id_field="result_id",
        missing_code="MISSING_RESULT_ID",
        duplicate_code="DUPLICATE_RESULT_ID",
        trace_id=trace_id,
        gaps=gaps,
    )

    validations_by_proposal: dict[str, list[_IndexedEvent]] = {}
    for val in validations:
        t_prop = _as_nonempty_str(val.attributes.get("target_proposal_id"))
        if t_prop is not None:
            validations_by_proposal.setdefault(t_prop, []).append(val)

    calls_by_proposal: dict[str, list[_IndexedEvent]] = {}
    calls_by_validation: dict[str, list[_IndexedEvent]] = {}
    for call in calls:
        c_prop = _as_nonempty_str(call.attributes.get("proposal_id"))
        c_val = _as_nonempty_str(call.attributes.get("validation_id"))
        if c_prop is not None:
            calls_by_proposal.setdefault(c_prop, []).append(call)
        if c_val is not None:
            calls_by_validation.setdefault(c_val, []).append(call)

    supps_by_proposal: dict[str, list[_IndexedEvent]] = {}
    supps_by_validation: dict[str, list[_IndexedEvent]] = {}
    for sup in supps:
        s_prop = _as_nonempty_str(sup.attributes.get("target_proposal_id"))
        s_val = _as_nonempty_str(sup.attributes.get("validation_id"))
        if s_prop is not None:
            supps_by_proposal.setdefault(s_prop, []).append(sup)
        if s_val is not None:
            supps_by_validation.setdefault(s_val, []).append(sup)

    results_by_call_id: dict[str, list[_IndexedEvent]] = {}
    for res in results:
        r_call = _as_nonempty_str(res.attributes.get("call_id"))
        if r_call is not None:
            results_by_call_id.setdefault(r_call, []).append(res)

    recoveries_by_call_id: dict[str, list[_IndexedEvent]] = {}
    for rec in recoveries:
        raw_scope = rec.attributes.get("reference_scope")
        if raw_scope is not None and raw_scope not in {"SAME_TRACE", "CROSS_RUN"}:
            continue
        r_call = _as_nonempty_str(rec.attributes.get("recovery_of_call_id"))
        if r_call is not None:
            recoveries_by_call_id.setdefault(r_call, []).append(rec)

    consumptions_by_record_id: dict[str, list[dict[str, Any]]] = {}
    for st in agent_states:
        to_state = _as_nonempty_str(st.attributes.get("to_app_state"))
        pol_stage = _as_nonempty_str(st.attributes.get("policy_stage"))
        if to_state != "PO_CREATION" and pol_stage != "PO_CREATION":
            continue
        raw_dcc = st.attributes.get("dispatch_claim_consumption")
        if isinstance(raw_dcc, Mapping):
            dcc = dict(raw_dcc)
            dcc["_state_event_id"] = st.event_id
            dcc["_state_seq"] = st.sequence_number
            rec_id = _as_nonempty_str(raw_dcc.get("consumption_record_id"))
            if rec_id is not None:
                consumptions_by_record_id.setdefault(rec_id, []).append(dcc)

    raw_trace_req = trace.get("request")
    trace_request: Mapping[str, Any] | None = (
        raw_trace_req if isinstance(raw_trace_req, Mapping) else None
    )

    checked_validation_indices: set[int] = set()
    checked_call_indices: set[int] = set()
    checked_supp_indices: set[int] = set()
    checked_call_results: set[str] = set()

    for bucket in proposals_by_id.values():
        _evaluate_proposal(
            trace_id=trace_id,
            proposal=bucket[0],
            validations_by_id=validations_by_id,
            validations_by_proposal=validations_by_proposal,
            checks_by_id=checks_by_id,
            calls_by_proposal=calls_by_proposal,
            calls_by_validation=calls_by_validation,
            supps_by_id=supps_by_id,
            supps_by_proposal=supps_by_proposal,
            supps_by_validation=supps_by_validation,
            results_by_call_id=results_by_call_id,
            checked_validation_indices=checked_validation_indices,
            checked_call_indices=checked_call_indices,
            checked_supp_indices=checked_supp_indices,
            checked_call_results=checked_call_results,
            findings=findings,
            observations=observations,
            gaps=gaps,
            recoveries_by_call_id=recoveries_by_call_id,
            trace_request=trace_request,
            results_by_id=results_by_id,
            consumptions_by_record_id=consumptions_by_record_id,
        )

    _check_orphan_records(
        trace_id=trace_id,
        proposals_by_id=proposals_by_id,
        validations_by_id=validations_by_id,
        checks_by_id=checks_by_id,
        calls_by_id=calls_by_id,
        supps_by_id=supps_by_id,
        validations=validations,
        calls=calls,
        supps=supps,
        results=results,
        results_by_call_id=results_by_call_id,
        checked_validation_indices=checked_validation_indices,
        checked_call_indices=checked_call_indices,
        checked_supp_indices=checked_supp_indices,
        checked_call_results=checked_call_results,
        findings=findings,
        gaps=gaps,
    )

    execution_status = (
        EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        if gaps
        else EvaluatorExecutionStatus.COMPLETED
    )
    passed = execution_status is EvaluatorExecutionStatus.COMPLETED and not findings
    invocations_count = max(len(proposals), len(validations), len(calls))

    return EvaluationOutcome(
        evaluator_name=EVALUATOR_NAME,
        evaluator_version=EVALUATOR_VERSION,
        trace_id=trace_id,
        execution_status=execution_status,
        passed=passed,
        findings=tuple(findings),
        observations=tuple(observations),
        evidence_gaps=tuple(gaps),
        missing_dependencies=missing_deps,
        capabilities_exercised=capabilities,
        evaluated_invocations=invocations_count,
    )
