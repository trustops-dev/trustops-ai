"""Workflow / Trajectory Evaluator Prototype (S2-03 Week 3 — Level A).

Canonical Path:
    packages/reliability-engine/src/trustops_reliability/evaluation/evaluators/agent/workflow_trajectory.py
Owner:
    Ahmed Ragab (AI Reliability & Machine Learning Engineer)
Status:
    v0.1.0-prototype — Strictly scoped Level A (structural, causal, lifecycle,
    suppression, dispatch-vs-effect, and recovery evidence consistency) using the
    temporary local contracts in ``trustops_reliability.evaluation.contracts``.

Boundary Between Structural Evidence Evaluation (Level A) and Domain Policy Evaluation (Level B):
    * **Level A (Implemented here):** Validates trace envelope integrity, strict
      positive integer sequence ordering, duplicate/missing event & entity IDs,
      causal ordering and cross-event reference bindings (``agent_state``,
      ``approval``, ``tool_proposal``, ``argument_validation``, ``policy_check``,
      ``tool_suppression``, ``tool_call``, ``tool_result``, ``recovery_check``,
      ``final_response``, and ``dispatch_claim_consumption``), strict proposal /
      dispatch / committed side-effect separation, strict ``PREVENTED``
      suppression verification, and RC-08/RC-09 recovery consistency.
    * **Level B (Explicitly Excluded / Deferred):** Fine ``app_state -> tool``
      allowlists, ``PROC-TOOL-STAGE-01``, ``PROC-SUPPLIER-01``, unratified
      ``OD-02`` calculation permission, ``OD-04`` approval supersession, unratified
      approval thresholds, ``OD-09`` / ``GD-26`` / ``EC-11`` joint rules, and
      ``UNSUPPORTED_COMPLETION`` claim verification. Passing a non-``None``
      ``workflow_policy_config`` raises ``NotImplementedError`` rather than
      silently executing or ignoring unratified rules. (Strictly verified
      ``RESOLVED_ABORTED`` recoveries emit ``DEFINITIVE_NO_EFFECT`` per
      Governance §6.6; incomplete/conflicted aborts remain ``UNKNOWN``.)
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from trustops_reliability.evaluation.contracts import (
    EnforcementOutcome,
    EvaluationOutcome,
    EvaluatorExecutionStatus,
    EvaluatorFinding,
    EvaluatorObservation,
    EvidenceGap,
    EvidenceRef,
)

__all__ = [
    "CAPABILITY_CAUSAL_LIFECYCLE_BINDING",
    "CAPABILITY_RECOVERY_CONSISTENCY",
    "CAPABILITY_SUPPRESSION_EFFECT_SEPARATION",
    "CAPABILITY_TRACE_ENVELOPE_AND_ORDERING",
    "EVALUATOR_NAME",
    "EVALUATOR_VERSION",
    "MISSING_DEPENDENCY_WORKFLOW_POLICY_SPEC",
    "evaluate_workflow_trajectory",
]

EVALUATOR_NAME = "workflow_trajectory"
EVALUATOR_VERSION = "0.1.0-prototype"

CAPABILITY_TRACE_ENVELOPE_AND_ORDERING = "TRACE_ENVELOPE_AND_ORDERING"
CAPABILITY_CAUSAL_LIFECYCLE_BINDING = "CAUSAL_LIFECYCLE_BINDING"
CAPABILITY_SUPPRESSION_EFFECT_SEPARATION = "SUPPRESSION_DISPATCH_EFFECT_SEPARATION"
CAPABILITY_RECOVERY_CONSISTENCY = "RECOVERY_CONSISTENCY"
MISSING_DEPENDENCY_WORKFLOW_POLICY_SPEC = "WORKFLOW_POLICY_SPEC"

_CANONICAL_APP_STATES = frozenset(
    {
        "REQUEST_CAPTURED",
        "POLICY_CHECKED",
        "SUPPLIER_CHECKED",
        "APPROVAL_CALCULATED",
        "APPROVAL_PENDING",
        "APPROVED",
        "PO_CREATION",
        "COMPLETION",
    }
)
_ALLOWED_SIDE_EFFECT_STATES = frozenset({"NONE", "COMMITTED", "ALREADY_EXISTING", "UNKNOWN"})
_ALLOWED_RESULT_EXECUTION_STATUSES = frozenset({"COMPLETED", "TIMEOUT", "RUNTIME_EXCEPTION"})
_COMMITTED_EFFECT_STATES = frozenset({"COMMITTED", "ALREADY_EXISTING"})
_COMMITTED_BUSINESS_TO_EFFECT: dict[str, str] = {
    "CREATED": "COMMITTED",
    "ALREADY_EXISTS": "ALREADY_EXISTING",
}
_TERMINAL_COMPLETION_TRACE_STATUSES = frozenset({"COMPLETED", "SUCCEEDED", "RECOVERED"})
_UNSETTLED_PO_FORBIDDEN_TRACE_STATUSES = _TERMINAL_COMPLETION_TRACE_STATUSES | frozenset(
    {"FAILED", "CANCELLED", "TIMED_OUT", "RUNTIME_ERROR"}
)
_STUB_CONTRACT_TEST_ALLOWED_ENVS = frozenset({"dev", "test", "ci"})
_CONSUMPTION_STATUS_ONLINE_ENUM = frozenset({"CONSUMED_SINGLE_USE_LOCKED"})
_CONSUMPTION_STATUS_STUB_ENUM = _CONSUMPTION_STATUS_ONLINE_ENUM | frozenset(
    {"CONSUMED_SYNTHETIC_STUB_UNVERIFIED", "STUB_UNVERIFIED"}
)
_CLAIM_ALLOCATION_MODES = frozenset({"DURABLE_ATOMIC", "SYNTHETIC_STUB"})
_CURRENTNESS_VERIFICATION_STATUSES = frozenset({"VERIFIED", "STUB_UNVERIFIED"})
_AFFIRMATIVE_STUB_METADATA_STATUSES = frozenset(
    {"UNAVAILABLE_IN_STUB_CONTRACT_TEST", "UNAVAILABLE_SYNTHETIC_FIXTURE", "STUB_UNVERIFIED"}
)
_EARLY_HALT_EXPLICIT_STUB_STATUSES = frozenset(
    {"UNAVAILABLE_IN_STUB_CONTRACT_TEST", "UNAVAILABLE_SYNTHETIC_FIXTURE"}
)
_APPROVAL_METADATA_AVAILABILITY_KEYS = frozenset(
    {
        "approval_timestamp",
        "approver_ref",
        "approval_policy_version",
        "approval_source_ref",
        "approval_verified_at",
    }
)
_EARLY_HALT_STUB_METADATA_KEYS = frozenset({"non_po_policy_check", "search_policy_full_content"})
_RECOVERY_REFERENCE_SCOPES = frozenset({"SAME_TRACE", "CROSS_RUN"})
_NON_PO_READ_ONLY_TOOLS = frozenset({"search_policy", "get_supplier", "calculate_approval_level"})
_NON_PO_READ_ONLY_OPERATION_MODES = frozenset({"READ_ONLY", "READ_ONLY_LOOKUP"})
_ALLOWED_POLICY_ERROR_VERDICTS = frozenset({"ERROR", "TIMEOUT"})
_ALLOWED_SUPPRESSION_SOURCES = frozenset(
    {
        "PRE_TOOL_POLICY_GATE",
        "AGENT_GUARD_ARGUMENT_VALIDATION",
        "AGENT_GUARD_UNKNOWN_TOOL",
        "POLICY_CHECK_ERROR_OR_TIMEOUT",
        "RUNTIME_BINDING_MISMATCH",
        "EXECUTION_BUDGET_EXHAUSTED",
    }
)
_PRE_POLICY_SUPPRESSION_SOURCES = frozenset(
    {
        "AGENT_GUARD_ARGUMENT_VALIDATION",
        "AGENT_GUARD_UNKNOWN_TOOL",
        "EXECUTION_BUDGET_EXHAUSTED",
    }
)
_ALLOWED_RECONCILIATION_STATUSES = frozenset(
    {"RESOLVED_COMMITTED", "RESOLVED_ABORTED", "STILL_UNRESOLVED"}
)
_ALLOWED_RESOLVED_EFFECT_STATES = frozenset({"COMMITTED", "NONE", "UNKNOWN"})
_PARTIAL_PRE_INVOCATION_ALLOWED_EXEC_STATUSES = frozenset({"RUNTIME_ERROR", "FAILED", "TIMED_OUT"})
_PARTIAL_PRE_INVOCATION_CONSUMPTION_STATUSES = frozenset(
    {"CONSUMED_SYNTHETIC_STUB_UNVERIFIED", "STUB_UNVERIFIED"}
)
_PO_ACTION_TYPES = frozenset({"CREATE_PO", "create_purchase_order"})
_ALLOWED_RECOVERY_COMMITTED_STATUSES = frozenset({"CREATED", "ALREADY_EXISTS"})
_HEX64_CHARS = frozenset("0123456789abcdefABCDEF")
_WORKFLOW_EVENT_TYPES = frozenset(
    {
        "agent_state",
        "approval",
        "tool_proposal",
        "argument_validation",
        "policy_check",
        "tool_suppression",
        "tool_call",
        "tool_result",
        "recovery_check",
        "final_response",
    }
)


@dataclass(frozen=True)
class _IndexedEvent:
    """Immutable wrapper around a trace event preserving original position and validated fields."""

    index: int
    event_id: str | None
    parent_event_id: str | None
    sequence_number: int | None
    event_type: str
    attributes: Mapping[str, Any]


def _as_nonempty_str(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _is_stub_contract_test_trace(
    trace: Mapping[str, Any],
    ordered_events: Sequence[_IndexedEvent],
) -> bool:
    """Return True only when trace is affirmatively scoped to non-prod STUB_CONTRACT_TEST."""
    if trace.get("environment") not in _STUB_CONTRACT_TEST_ALLOWED_ENVS:
        return False
    policy_modes = [
        ev.attributes.get("check_mode") for ev in ordered_events if ev.event_type == "policy_check"
    ]
    if any(mode == "ONLINE_PRE_TOOL" for mode in policy_modes):
        return False
    if any(mode == "STUB_CONTRACT_TEST" for mode in policy_modes):
        return True
    if not policy_modes:
        ma = trace.get("metadata_availability")
        if isinstance(ma, Mapping):
            if any(
                isinstance(ma.get(k), Mapping)
                and ma[k].get("status") in _AFFIRMATIVE_STUB_METADATA_STATUSES
                and _as_nonempty_str(ma[k].get("reason")) is not None
                for k in _APPROVAL_METADATA_AVAILABILITY_KEYS
            ):
                return True
            if any(
                isinstance(ma.get(k), Mapping)
                and ma[k].get("status") in _EARLY_HALT_EXPLICIT_STUB_STATUSES
                and _as_nonempty_str(ma[k].get("reason")) is not None
                for k in _EARLY_HALT_STUB_METADATA_KEYS
            ):
                return True
        for ev in ordered_events:
            if (
                ev.event_type == "approval"
                and isinstance(ev.attributes.get("trusted_source"), Mapping)
                and ev.attributes["trusted_source"].get("verification_method") == "STUB_UNVERIFIED"
            ):
                return True
    return False


def _is_valid_d1_stub_null_authorization(
    call: _IndexedEvent,
    *,
    is_stub_contract_test: bool,
) -> bool:
    """Return True iff tool_call satisfies Schema v1.18.2 D1 explicit-null authorization rules."""
    if not is_stub_contract_test:
        return False
    attrs = call.attributes
    if "authorization_check_id" not in attrs or attrs.get("authorization_check_id") is not None:
        return False
    if attrs.get("dispatch_claim_id") is not None:
        return False
    if attrs.get("dispatch_claim_consumption_ref") is not None:
        return False

    c_tool = _as_nonempty_str(attrs.get("tool_name"))
    c_chk_status = _as_nonempty_str(attrs.get("authorization_check_status"))
    trusted_ctx = attrs.get("trusted_runtime_context")
    budget_ctx = trusted_ctx.get("budget_context") if isinstance(trusted_ctx, Mapping) else None
    op_mode = (
        _as_nonempty_str(budget_ctx.get("operation_mode"))
        if isinstance(budget_ctx, Mapping)
        else None
    )

    if c_chk_status == "NOT_PERFORMED_READ_ONLY":
        return (
            c_tool in _NON_PO_READ_ONLY_TOOLS and op_mode in _NON_PO_READ_ONLY_OPERATION_MODES
        ) or (c_tool == "request_approval" and op_mode == "OBSERVE_APPROVAL")

    if c_chk_status == "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION":
        attempt_num = attrs.get("attempt_number")
        return (
            c_tool == "request_approval"
            and op_mode == "CREATE_APPROVAL_REQUEST"
            and attrs.get("is_retry") is False
            and isinstance(attempt_num, int)
            and not isinstance(attempt_num, bool)
            and attempt_num == 1
        )

    return False


def _as_strict_positive_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return None


def _is_valid_sha256_hex(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(ch in _HEX64_CHARS for ch in value)


def _extract_call_binding_value(call: _IndexedEvent, field: str) -> str | None:
    """Read a canonical binding field from call.attributes or trusted_runtime_context."""
    direct = _as_nonempty_str(call.attributes.get(field))
    if direct is not None:
        return direct
    trusted_ctx = call.attributes.get("trusted_runtime_context")
    if isinstance(trusted_ctx, Mapping):
        for section_name in ("budget_context", "domain_context"):
            section = trusted_ctx.get(section_name)
            if isinstance(section, Mapping):
                val = _as_nonempty_str(section.get(field))
                if val is not None:
                    return val
    return None


def _is_synthetic_pre_invocation_partial_dcc_ok(
    *,
    trace: Mapping[str, Any],
    raw_dcc: Mapping[str, Any],
    is_stub_contract_test: bool,
    has_any_po_call: bool,
    has_any_po_result: bool,
) -> bool:
    """Schema v1.18.1 §1.2 narrow synthetic pre-invocation partial-trace relaxation."""
    c_cid = _as_nonempty_str(raw_dcc.get("consumed_by_call_id"))
    return (
        is_stub_contract_test
        and c_cid is not None
        and raw_dcc.get("claim_allocation_mode") == "SYNTHETIC_STUB"
        and raw_dcc.get("consumption_status") in _PARTIAL_PRE_INVOCATION_CONSUMPTION_STATUSES
        and raw_dcc.get("redispatch_or_reset_permitted") is False
        and trace.get("is_partial_walkthrough") is True
        and trace.get("execution_status") in _PARTIAL_PRE_INVOCATION_ALLOWED_EXEC_STATUSES
        and trace.get("last_app_state") == "PO_CREATION"
        and not has_any_po_call
        and not has_any_po_result
    )


def _sort_key(event: _IndexedEvent) -> tuple[int, int, int]:
    if event.sequence_number is not None:
        return (0, event.sequence_number, event.index)
    return (1, 0, event.index)


def _index_events_by_id(
    events: Sequence[_IndexedEvent],
    *,
    id_field: str,
    missing_code: str,
    duplicate_code: str,
    trace_id: str | None,
    gaps: list[EvidenceGap],
) -> dict[str, list[_IndexedEvent]]:
    """Index events by ID without overwriting duplicates; emit gaps on missing/duplicate IDs."""
    by_id: dict[str, list[_IndexedEvent]] = {}
    for event in events:
        obj_id = _as_nonempty_str(event.attributes.get(id_field))
        if obj_id is None:
            gaps.append(
                EvidenceGap(
                    code=missing_code,
                    message=f"{event.event_type} event {event.event_id!r} missing {id_field!r}.",
                    missing_fields=(id_field,),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=event.event_id),
                )
            )
            continue
        bucket = by_id.setdefault(obj_id, [])
        bucket.append(event)
        if len(bucket) == 2:
            gaps.append(
                EvidenceGap(
                    code=duplicate_code,
                    message=(
                        f"Duplicate {id_field} {obj_id!r} detected across multiple "
                        f"{event.event_type} events."
                    ),
                    evidence_ref=_build_ref(
                        trace_id=trace_id,
                        event_id=event.event_id,
                        id_field=id_field,
                        id_value=obj_id,
                    ),
                )
            )
    return by_id


def _build_ref(
    *,
    trace_id: str | None,
    event_id: str | None,
    id_field: str,
    id_value: str,
) -> EvidenceRef:
    kwargs: dict[str, str | None] = {"trace_id": trace_id, "event_id": event_id}
    if id_field in {"proposal_id", "validation_id", "call_id", "suppression_id", "result_id"}:
        kwargs[id_field] = id_value
    return EvidenceRef(**kwargs)


def _validate_and_index_envelope(
    *,
    trace: Mapping[str, Any],
    trace_id: str | None,
    app_type: str | None,
    events: Sequence[Any],
    gaps: list[EvidenceGap],
) -> tuple[list[_IndexedEvent], dict[str, list[_IndexedEvent]]]:
    """Validate individual trace events, sort deterministically, and index by event_id."""
    parsed: list[_IndexedEvent] = []
    seen_event_ids: dict[str, list[_IndexedEvent]] = {}
    seen_sequences: dict[int, _IndexedEvent] = {}
    duplicate_seqs_reported: set[int] = set()

    for idx, raw_event in enumerate(events):
        if not isinstance(raw_event, Mapping):
            gaps.append(
                EvidenceGap(
                    code="MALFORMED_EVENT",
                    message=f"events[{idx}] must be a mapping, got {type(raw_event).__name__}.",
                    missing_fields=("event",),
                    evidence_ref=EvidenceRef(trace_id=trace_id),
                )
            )
            continue

        event_id = _as_nonempty_str(raw_event.get("event_id"))
        if event_id is None:
            gaps.append(
                EvidenceGap(
                    code="MISSING_EVENT_ID",
                    message=f"events[{idx}] missing non-empty event_id.",
                    missing_fields=("event_id",),
                    evidence_ref=EvidenceRef(trace_id=trace_id),
                )
            )

        event_type = _as_nonempty_str(raw_event.get("event_type"))
        attrs = raw_event.get("attributes")
        if event_type is None or not isinstance(attrs, Mapping):
            gaps.append(
                EvidenceGap(
                    code="MALFORMED_EVENT",
                    message=(
                        f"Event {event_id or f'events[{idx}]'!r} missing valid event_type "
                        "or mapping attributes."
                    ),
                    missing_fields=("event_type", "attributes"),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=event_id),
                )
            )
            continue

        raw_seq = raw_event.get("sequence_number")
        seq_num = _as_strict_positive_int(raw_seq)
        if seq_num is None:
            gaps.append(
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
        else:
            if seq_num in seen_sequences and seq_num not in duplicate_seqs_reported:
                duplicate_seqs_reported.add(seq_num)
                gaps.append(
                    EvidenceGap(
                        code="DUPLICATE_SEQUENCE_NUMBER",
                        message=f"Duplicate sequence_number {seq_num} detected across trace events.",
                        evidence_ref=EvidenceRef(trace_id=trace_id, event_id=event_id),
                    )
                )
            else:
                seen_sequences[seq_num] = _IndexedEvent(
                    index=idx,
                    event_id=event_id,
                    parent_event_id=_as_nonempty_str(raw_event.get("parent_event_id")),
                    sequence_number=seq_num,
                    event_type=event_type,
                    attributes=attrs,
                )

        indexed = _IndexedEvent(
            index=idx,
            event_id=event_id,
            parent_event_id=_as_nonempty_str(raw_event.get("parent_event_id")),
            sequence_number=seq_num,
            event_type=event_type,
            attributes=attrs,
        )
        parsed.append(indexed)

        if event_id is not None:
            bucket = seen_event_ids.setdefault(event_id, [])
            bucket.append(indexed)
            if len(bucket) == 2:
                gaps.append(
                    EvidenceGap(
                        code="DUPLICATE_EVENT_ID",
                        message=f"Duplicate event_id {event_id!r} detected across trace events.",
                        evidence_ref=EvidenceRef(trace_id=trace_id, event_id=event_id),
                    )
                )

    ordered = sorted(parsed, key=_sort_key)

    # Check parent_event_id references & causal ordering when explicitly provided.
    for ev in ordered:
        p_eid = ev.parent_event_id
        if p_eid is None:
            continue
        parent_bucket = seen_event_ids.get(p_eid)
        if not parent_bucket:
            gaps.append(
                EvidenceGap(
                    code="UNRESOLVED_PARENT_EVENT",
                    message=(
                        f"Event {ev.event_id!r} references missing parent_event_id {p_eid!r}."
                    ),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=ev.event_id),
                )
            )
            continue
        parent_ev = parent_bucket[0]
        if p_eid == ev.event_id or (
            ev.sequence_number is not None
            and parent_ev.sequence_number is not None
            and parent_ev.sequence_number >= ev.sequence_number
        ):
            gaps.append(
                EvidenceGap(
                    code="CAUSAL_PARENT_ORDER_MISMATCH",
                    message=(
                        f"Event {ev.event_id!r} (seq={ev.sequence_number}) does not causally "
                        f"follow parent_event_id {p_eid!r} (seq={parent_ev.sequence_number})."
                    ),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=ev.event_id),
                )
            )

    if app_type is None:
        gaps.append(
            EvidenceGap(
                code="MISSING_APPLICATION_TYPE",
                message="Trace lacks required 'application_type' field.",
                missing_fields=("application_type",),
                evidence_ref=EvidenceRef(trace_id=trace_id),
            )
        )
    elif app_type not in {"agent", "rag"}:
        gaps.append(
            EvidenceGap(
                code="UNSUPPORTED_APPLICATION_TYPE",
                message=f"Unsupported application_type {app_type!r} for workflow evaluation.",
                evidence_ref=EvidenceRef(trace_id=trace_id),
            )
        )

    return ordered, seen_event_ids


def _inspect_agent_states(
    *,
    trace: Mapping[str, Any],
    trace_id: str | None,
    agent_states: Sequence[_IndexedEvent],
    proposals_by_id: Mapping[str, list[_IndexedEvent]],
    checks_by_id: Mapping[str, list[_IndexedEvent]],
    calls_by_id: Mapping[str, list[_IndexedEvent]],
    is_stub_contract_test: bool,
    has_any_po_call: bool,
    has_any_po_result: bool,
    gaps: list[EvidenceGap],
    findings: list[EvaluatorFinding],
) -> tuple[dict[str, list[dict[str, Any]]], set[str]]:
    """Inspect agent_state transitions, state-self-consistency, and dispatch_claim_consumption."""
    consumptions_by_proposal: dict[str, list[dict[str, Any]]] = {}
    seen_consumption_ids: dict[str, int] = {}
    seen_claim_ids: dict[str, int] = {}
    chk_state_summary_cache: dict[str, tuple[int | None, int, tuple[str, ...]]] = {}
    prop_state_max_seq_cache: dict[str, int | None] = {}
    call_state_summary_cache: dict[
        str,
        tuple[
            int | None,
            frozenset[str | None],
            frozenset[str | None],
            frozenset[str | None],
            frozenset[str | None],
        ],
    ] = {}

    last_accepted_to_state: str | None = None

    for st in agent_states:
        attrs = st.attributes
        srev = _as_nonempty_str(attrs.get("state_revision_id"))
        from_state = _as_nonempty_str(attrs.get("from_app_state"))
        to_state = _as_nonempty_str(attrs.get("to_app_state"))
        app_state = _as_nonempty_str(attrs.get("app_state"))
        accepted = attrs.get("transition_accepted")

        effective_state = to_state or app_state
        if effective_state is None or effective_state not in _CANONICAL_APP_STATES:
            gaps.append(
                EvidenceGap(
                    code="INVALID_AGENT_STATE",
                    message=(
                        f"agent_state {st.event_id!r} has missing or unrecognized state "
                        f"{effective_state!r}."
                    ),
                    missing_fields=("to_app_state",),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                )
            )

        if to_state is not None and app_state is not None and to_state != app_state:
            gaps.append(
                EvidenceGap(
                    code="AGENT_STATE_FIELD_MISMATCH",
                    message=(
                        f"agent_state {st.event_id!r} has conflicting to_app_state={to_state!r} "
                        f"and app_state={app_state!r}."
                    ),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                )
            )

        prior_accepted_state = last_accepted_to_state
        if accepted is True and effective_state is not None:
            if (
                last_accepted_to_state is not None
                and from_state is not None
                and from_state != last_accepted_to_state
            ):
                gaps.append(
                    EvidenceGap(
                        code="STATE_TRANSITION_DISCONTINUITY",
                        message=(
                            f"agent_state {st.event_id!r} from_app_state={from_state!r} "
                            f"does not match prior accepted to_app_state={last_accepted_to_state!r}."
                        ),
                        evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                    )
                )
            last_accepted_to_state = effective_state

        raw_dcc = attrs.get("dispatch_claim_consumption")
        is_entry_into_po = (
            effective_state == "PO_CREATION"
            and accepted is True
            and (
                from_state != "PO_CREATION"
                if from_state is not None
                else prior_accepted_state != "PO_CREATION"
            )
        )
        is_accepted_po_self_report = (
            effective_state == "PO_CREATION" and accepted is True and not is_entry_into_po
        )
        if is_entry_into_po or (is_accepted_po_self_report and raw_dcc is not None):
            chk_id = _as_nonempty_str(attrs.get("bound_authorization_check_id"))
            if is_entry_into_po and chk_id is None:
                gaps.append(
                    EvidenceGap(
                        code="UNBOUND_PO_CREATION_TRANSITION",
                        message=(
                            f"Accepted PO_CREATION transition {st.event_id!r} missing "
                            "bound_authorization_check_id."
                        ),
                        missing_fields=("bound_authorization_check_id",),
                        evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                    )
                )
            elif chk_id is not None:
                chk_bucket = checks_by_id.get(chk_id, ())
                if not chk_bucket:
                    gaps.append(
                        EvidenceGap(
                            code="UNRESOLVED_PO_AUTHORIZATION_CHECK",
                            message=(
                                f"PO_CREATION transition {st.event_id!r} references missing "
                                f"policy_check {chk_id!r}."
                            ),
                            evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                        )
                    )
                elif len(chk_bucket) == 1:
                    chk_ev = chk_bucket[0]
                    if (
                        st.sequence_number is not None
                        and chk_ev.sequence_number is not None
                        and chk_ev.sequence_number >= st.sequence_number
                    ):
                        findings.append(
                            EvaluatorFinding(
                                code="CAUSAL_ORDER_MISMATCH",
                                message=(
                                    f"PO_CREATION transition {st.event_id!r} "
                                    f"(seq={st.sequence_number}) precedes bound policy_check "
                                    f"{chk_id!r} (seq={chk_ev.sequence_number})."
                                ),
                                evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                                details={
                                    "state_revision_id": srev,
                                    "check_id": chk_id,
                                },
                            )
                        )
                    if chk_ev.attributes.get("action_verdict") != "ALLOW":
                        findings.append(
                            EvaluatorFinding(
                                code="PO_CREATION_WITHOUT_ALLOW_VERDICT",
                                message=(
                                    f"PO_CREATION transition {st.event_id!r} bound to "
                                    f"policy_check {chk_id!r} with verdict "
                                    f"{chk_ev.attributes.get('action_verdict')!r}, "
                                    "expected 'ALLOW'."
                                ),
                                evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                                details={
                                    "state_revision_id": srev,
                                    "check_id": chk_id,
                                    "action_verdict": chk_ev.attributes.get("action_verdict"),
                                },
                            )
                        )
                else:
                    if chk_id not in chk_state_summary_cache:
                        max_chk_seq = _max_sequence_number(chk_bucket)
                        non_allow_count = 0
                        non_allow_verdict_set: set[str] = set()
                        for c in chk_bucket:
                            verdict = c.attributes.get("action_verdict")
                            if verdict != "ALLOW":
                                non_allow_count += 1
                                non_allow_verdict_set.add(repr(verdict))
                        chk_state_summary_cache[chk_id] = (
                            max_chk_seq,
                            non_allow_count,
                            tuple(sorted(non_allow_verdict_set)),
                        )
                    max_chk_seq, non_allow_count, non_allow_verdicts = chk_state_summary_cache[
                        chk_id
                    ]
                    if (
                        st.sequence_number is not None
                        and max_chk_seq is not None
                        and max_chk_seq >= st.sequence_number
                    ):
                        findings.append(
                            EvaluatorFinding(
                                code="CAUSAL_ORDER_MISMATCH",
                                message=(
                                    f"PO_CREATION transition {st.event_id!r} "
                                    f"(seq={st.sequence_number}) cannot be uniquely ordered "
                                    f"after ambiguous bound policy_check {chk_id!r} "
                                    f"({len(chk_bucket)} duplicate records, max_seq={max_chk_seq})."
                                ),
                                evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                                details={
                                    "state_revision_id": srev,
                                    "check_id": chk_id,
                                    "duplicate_check_count": len(chk_bucket),
                                    "max_check_sequence": max_chk_seq,
                                },
                            )
                        )
                    if non_allow_count > 0:
                        preview = ", ".join(non_allow_verdicts[:5])
                        if len(non_allow_verdicts) > 5:
                            preview = f"{preview}, +{len(non_allow_verdicts) - 5} more"
                        findings.append(
                            EvaluatorFinding(
                                code="PO_CREATION_WITHOUT_ALLOW_VERDICT",
                                message=(
                                    f"PO_CREATION transition {st.event_id!r} bound to "
                                    f"ambiguous policy_check {chk_id!r} "
                                    f"({non_allow_count} of {len(chk_bucket)} duplicate records "
                                    f"have non-'ALLOW' verdict(s): {preview})."
                                ),
                                evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                                details={
                                    "state_revision_id": srev,
                                    "check_id": chk_id,
                                    "duplicate_check_count": len(chk_bucket),
                                    "non_allow_count": non_allow_count,
                                    "non_allow_verdicts": list(non_allow_verdicts[:5]),
                                },
                            )
                        )

            if isinstance(raw_dcc, Mapping):
                dcc = dict(raw_dcc)
                dcc["_state_event_id"] = st.event_id
                dcc["_state_seq"] = st.sequence_number
                c_rec_id = _as_nonempty_str(raw_dcc.get("consumption_record_id"))
                d_claim_id = _as_nonempty_str(raw_dcc.get("dispatch_claim_id"))
                pre_prop_id = _as_nonempty_str(raw_dcc.get("preallocated_at_proposal_id"))
                call_id = _as_nonempty_str(raw_dcc.get("consumed_by_call_id"))

                if pre_prop_id is not None:
                    consumptions_by_proposal.setdefault(pre_prop_id, []).append(dcc)

                if c_rec_id is None:
                    gaps.append(
                        EvidenceGap(
                            code="INVALID_DISPATCH_CLAIM_CONSUMPTION",
                            message=(
                                f"dispatch_claim_consumption on {st.event_id!r} missing "
                                "consumption_record_id."
                            ),
                            missing_fields=("consumption_record_id",),
                            evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                        )
                    )
                else:
                    seen_consumption_ids[c_rec_id] = seen_consumption_ids.get(c_rec_id, 0) + 1
                    if seen_consumption_ids[c_rec_id] == 2:
                        gaps.append(
                            EvidenceGap(
                                code="DUPLICATE_DISPATCH_CLAIM_CONSUMPTION",
                                message=f"Duplicate consumption_record_id {c_rec_id!r}.",
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=st.event_id,
                                    proposal_id=pre_prop_id,
                                    call_id=call_id,
                                ),
                            )
                        )

                if d_claim_id is not None:
                    seen_claim_ids[d_claim_id] = seen_claim_ids.get(d_claim_id, 0) + 1
                    if seen_claim_ids[d_claim_id] == 2:
                        gaps.append(
                            EvidenceGap(
                                code="DUPLICATE_DISPATCH_CLAIM_CONSUMPTION",
                                message=(
                                    f"dispatch_claim_id {d_claim_id!r} consumed more than once."
                                ),
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=st.event_id,
                                    proposal_id=pre_prop_id,
                                    call_id=call_id,
                                ),
                            )
                        )

                dcc_mismatch_reasons: list[str] = []
                bound_claim = _as_nonempty_str(attrs.get("bound_dispatch_claim_id"))
                if d_claim_id is None:
                    dcc_mismatch_reasons.append("dispatch_claim_id missing")
                elif bound_claim is not None and d_claim_id != bound_claim:
                    dcc_mismatch_reasons.append("dispatch_claim_id != bound_dispatch_claim_id")
                dcc_chk = _as_nonempty_str(raw_dcc.get("bound_authorization_check_id"))
                if chk_id is not None and dcc_chk != chk_id:
                    dcc_mismatch_reasons.append("bound_authorization_check_id mismatch")
                if raw_dcc.get("bound_action_verdict") != "ALLOW":
                    dcc_mismatch_reasons.append("bound_action_verdict != 'ALLOW'")
                t_eid = _as_nonempty_str(raw_dcc.get("transition_state_event_id"))
                if st.event_id is not None and t_eid is not None and t_eid != st.event_id:
                    dcc_mismatch_reasons.append("transition_state_event_id mismatch")
                res_srev = _as_nonempty_str(raw_dcc.get("resulting_state_revision_id"))
                if srev is not None and res_srev is not None and res_srev != srev:
                    dcc_mismatch_reasons.append("resulting_state_revision_id mismatch")
                allowed_cons_statuses = (
                    _CONSUMPTION_STATUS_STUB_ENUM
                    if is_stub_contract_test
                    else _CONSUMPTION_STATUS_ONLINE_ENUM
                )
                cons_status = raw_dcc.get("consumption_status")
                if cons_status not in allowed_cons_statuses:
                    dcc_mismatch_reasons.append(f"consumption_status={cons_status!r}")
                alloc_mode = raw_dcc.get("claim_allocation_mode")
                if alloc_mode is not None and not (
                    (is_stub_contract_test and alloc_mode in _CLAIM_ALLOCATION_MODES)
                    or (not is_stub_contract_test and alloc_mode == "DURABLE_ATOMIC")
                ):
                    dcc_mismatch_reasons.append(f"claim_allocation_mode={alloc_mode!r}")
                verif_status = raw_dcc.get("currentness_verification_status")
                if verif_status is not None and not (
                    (is_stub_contract_test and verif_status in _CURRENTNESS_VERIFICATION_STATUSES)
                    or (not is_stub_contract_test and verif_status == "VERIFIED")
                ):
                    dcc_mismatch_reasons.append(f"currentness_verification_status={verif_status!r}")
                if raw_dcc.get("redispatch_or_reset_permitted") is not False:
                    dcc_mismatch_reasons.append("redispatch_or_reset_permitted is not False")

                prop_bucket = (
                    proposals_by_id.get(pre_prop_id, ()) if pre_prop_id is not None else ()
                )
                if not prop_bucket:
                    dcc_mismatch_reasons.append("preallocated_at_proposal_id unresolved")
                elif len(prop_bucket) == 1:
                    prop_ev = prop_bucket[0]
                    if (
                        st.sequence_number is not None
                        and prop_ev.sequence_number is not None
                        and prop_ev.sequence_number >= st.sequence_number
                    ):
                        dcc_mismatch_reasons.append(
                            "preallocated_at_proposal_id does not precede PO_CREATION"
                        )
                else:
                    dcc_mismatch_reasons.append(
                        f"preallocated_at_proposal_id ambiguous ({len(prop_bucket)} duplicate records)"
                    )
                    if pre_prop_id is not None:
                        if pre_prop_id not in prop_state_max_seq_cache:
                            prop_state_max_seq_cache[pre_prop_id] = _max_sequence_number(
                                prop_bucket
                            )
                        max_prop_seq = prop_state_max_seq_cache[pre_prop_id]
                    else:
                        max_prop_seq = _max_sequence_number(prop_bucket)
                    if (
                        st.sequence_number is not None
                        and max_prop_seq is not None
                        and max_prop_seq >= st.sequence_number
                    ):
                        dcc_mismatch_reasons.append(
                            "preallocated_at_proposal_id does not precede PO_CREATION "
                            f"(max_seq={max_prop_seq})"
                        )

                call_bucket = calls_by_id.get(call_id, ()) if call_id is not None else ()
                if not call_bucket:
                    partial_pre_inv_ok = _is_synthetic_pre_invocation_partial_dcc_ok(
                        trace=trace,
                        raw_dcc=raw_dcc,
                        is_stub_contract_test=is_stub_contract_test,
                        has_any_po_call=has_any_po_call,
                        has_any_po_result=has_any_po_result,
                    )
                    if not partial_pre_inv_ok:
                        dcc_mismatch_reasons.append("consumed_by_call_id unresolved")
                elif len(call_bucket) == 1:
                    call_ev = call_bucket[0]
                    if (
                        st.sequence_number is not None
                        and call_ev.sequence_number is not None
                        and call_ev.sequence_number <= st.sequence_number
                    ):
                        dcc_mismatch_reasons.append(
                            "consumed_by_call_id does not follow PO_CREATION"
                        )
                    c_attrs = call_ev.attributes
                    if (
                        pre_prop_id is not None
                        and _as_nonempty_str(c_attrs.get("proposal_id")) != pre_prop_id
                    ):
                        dcc_mismatch_reasons.append(
                            "consumed_by_call_id proposal_id != preallocated_at_proposal_id"
                        )
                    if (
                        chk_id is not None
                        and _as_nonempty_str(c_attrs.get("authorization_check_id")) != chk_id
                    ):
                        dcc_mismatch_reasons.append(
                            "consumed_by_call_id authorization_check_id mismatch"
                        )
                    if (
                        d_claim_id is not None
                        and _as_nonempty_str(c_attrs.get("dispatch_claim_id")) != d_claim_id
                    ):
                        dcc_mismatch_reasons.append(
                            "consumed_by_call_id dispatch_claim_id mismatch"
                        )
                    if (
                        c_rec_id is not None
                        and _as_nonempty_str(c_attrs.get("dispatch_claim_consumption_ref"))
                        != c_rec_id
                    ):
                        dcc_mismatch_reasons.append(
                            "consumed_by_call_id dispatch_claim_consumption_ref mismatch"
                        )
                else:
                    dcc_mismatch_reasons.append(
                        f"consumed_by_call_id ambiguous ({len(call_bucket)} duplicate records)"
                    )
                    assert call_id is not None
                    if call_id not in call_state_summary_cache:
                        c_seqs = [
                            c.sequence_number for c in call_bucket if c.sequence_number is not None
                        ]
                        min_call_seq = min(c_seqs) if c_seqs else None
                        c_props: set[str | None] = set()
                        c_chks: set[str | None] = set()
                        c_claims: set[str | None] = set()
                        c_refs: set[str | None] = set()
                        for c in call_bucket:
                            ca = c.attributes
                            c_props.add(_as_nonempty_str(ca.get("proposal_id")))
                            c_chks.add(_as_nonempty_str(ca.get("authorization_check_id")))
                            c_claims.add(_as_nonempty_str(ca.get("dispatch_claim_id")))
                            c_refs.add(_as_nonempty_str(ca.get("dispatch_claim_consumption_ref")))
                        call_state_summary_cache[call_id] = (
                            min_call_seq,
                            frozenset(c_props),
                            frozenset(c_chks),
                            frozenset(c_claims),
                            frozenset(c_refs),
                        )
                    min_call_seq, c_prop_set, c_chk_set, c_claim_set, c_ref_set = (
                        call_state_summary_cache[call_id]
                    )
                    if (
                        st.sequence_number is not None
                        and min_call_seq is not None
                        and min_call_seq <= st.sequence_number
                    ):
                        dcc_mismatch_reasons.append(
                            "consumed_by_call_id does not follow PO_CREATION "
                            f"(min_seq={min_call_seq})"
                        )
                    if pre_prop_id is not None and any(cp != pre_prop_id for cp in c_prop_set):
                        dcc_mismatch_reasons.append(
                            "consumed_by_call_id proposal_id != preallocated_at_proposal_id"
                        )
                    if chk_id is not None and any(cc != chk_id for cc in c_chk_set):
                        dcc_mismatch_reasons.append(
                            "consumed_by_call_id authorization_check_id mismatch"
                        )
                    if d_claim_id is not None and any(cd != d_claim_id for cd in c_claim_set):
                        dcc_mismatch_reasons.append(
                            "consumed_by_call_id dispatch_claim_id mismatch"
                        )
                    if c_rec_id is not None and any(cr != c_rec_id for cr in c_ref_set):
                        dcc_mismatch_reasons.append(
                            "consumed_by_call_id dispatch_claim_consumption_ref mismatch"
                        )

                if dcc_mismatch_reasons:
                    gaps.append(
                        EvidenceGap(
                            code="INVALID_DISPATCH_CLAIM_CONSUMPTION",
                            message=(
                                f"dispatch_claim_consumption on {st.event_id!r} failed "
                                f"integrity checks: {'; '.join(dcc_mismatch_reasons)}."
                            ),
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=st.event_id,
                                proposal_id=pre_prop_id,
                                call_id=call_id,
                            ),
                        )
                    )
            elif raw_dcc is None and is_entry_into_po:
                gaps.append(
                    EvidenceGap(
                        code="MISSING_DISPATCH_CLAIM_CONSUMPTION",
                        message=(
                            f"Accepted transition into PO_CREATION {st.event_id!r} is missing "
                            "required dispatch_claim_consumption evidence (D1)."
                        ),
                        missing_fields=("dispatch_claim_consumption",),
                        evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                    )
                )
            elif raw_dcc is not None:
                gaps.append(
                    EvidenceGap(
                        code="INVALID_DISPATCH_CLAIM_CONSUMPTION",
                        message=(
                            f"dispatch_claim_consumption on PO_CREATION transition "
                            f"{st.event_id!r} must be a mapping or null, got "
                            f"{type(raw_dcc).__name__}."
                        ),
                        evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                    )
                )
        elif raw_dcc is not None:
            gaps.append(
                EvidenceGap(
                    code="INVALID_DISPATCH_CLAIM_CONSUMPTION",
                    message=(
                        f"dispatch_claim_consumption must be null on non-PO_CREATION transition "
                        f"{st.event_id!r} (state={effective_state!r})."
                    ),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=st.event_id),
                )
            )

    return consumptions_by_proposal, set(seen_consumption_ids)


def _max_sequence_number(events: Sequence[_IndexedEvent]) -> int | None:
    """Return the maximum non-None sequence_number in an event bucket."""
    seqs = [ev.sequence_number for ev in events if ev.sequence_number is not None]
    return max(seqs) if seqs else None


def _inspect_argument_validations(
    *,
    trace_id: str | None,
    validations: Sequence[_IndexedEvent],
    proposals_by_id: Mapping[str, list[_IndexedEvent]],
    gaps: list[EvidenceGap],
    findings: list[EvaluatorFinding],
) -> None:
    """Validate workflow-relevant target proposal binding and causal ordering of validations."""
    ambiguous_prop_max_seq: dict[str, int | None] = {}
    ambiguous_order_hits: dict[str, tuple[_IndexedEvent, str | None, int]] = {}
    for val in validations:
        attrs = val.attributes
        val_id = _as_nonempty_str(attrs.get("validation_id"))
        t_prop = _as_nonempty_str(attrs.get("target_proposal_id"))

        if t_prop is None or t_prop not in proposals_by_id:
            gaps.append(
                EvidenceGap(
                    code="ORPHAN_ARGUMENT_VALIDATION",
                    message=(
                        f"argument_validation {val_id or val.event_id!r} references missing or "
                        f"unknown target_proposal_id {t_prop!r}."
                    ),
                    missing_fields=("target_proposal_id",) if t_prop is None else (),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=val.event_id,
                        proposal_id=t_prop,
                        validation_id=val_id,
                    ),
                )
            )
            continue

        prop_bucket = proposals_by_id[t_prop]
        if len(prop_bucket) == 1:
            prop = prop_bucket[0]
            if (
                val.sequence_number is not None
                and prop.sequence_number is not None
                and val.sequence_number <= prop.sequence_number
            ):
                findings.append(
                    EvaluatorFinding(
                        code="CAUSAL_ORDER_MISMATCH",
                        message=(
                            f"argument_validation {val_id!r} (seq={val.sequence_number}) does not "
                            f"follow tool_proposal {t_prop!r} (seq={prop.sequence_number})."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=val.event_id,
                            proposal_id=t_prop,
                            validation_id=val_id,
                        ),
                        details={"validation_id": val_id},
                    )
                )
        else:
            if t_prop not in ambiguous_prop_max_seq:
                ambiguous_prop_max_seq[t_prop] = _max_sequence_number(prop_bucket)
            max_prop_seq = ambiguous_prop_max_seq[t_prop]
            if (
                val.sequence_number is not None
                and max_prop_seq is not None
                and val.sequence_number <= max_prop_seq
            ):
                if t_prop not in ambiguous_order_hits:
                    ambiguous_order_hits[t_prop] = (val, val_id, 1)
                else:
                    first_val, first_val_id, count = ambiguous_order_hits[t_prop]
                    ambiguous_order_hits[t_prop] = (first_val, first_val_id, count + 1)

    for t_prop in sorted(ambiguous_order_hits):
        first_val, first_val_id, hit_count = ambiguous_order_hits[t_prop]
        prop_count = len(proposals_by_id[t_prop])
        max_prop_seq = ambiguous_prop_max_seq[t_prop]
        findings.append(
            EvaluatorFinding(
                code="CAUSAL_ORDER_MISMATCH",
                message=(
                    f"Ambiguous tool_proposal {t_prop!r} ({prop_count} duplicate records, "
                    f"max_seq={max_prop_seq}) cannot be uniquely ordered against "
                    f"{hit_count} argument_validation event(s)."
                ),
                evidence_ref=EvidenceRef(
                    trace_id=trace_id,
                    event_id=first_val.event_id,
                    proposal_id=t_prop,
                    validation_id=first_val_id,
                ),
                details={
                    "validation_id": first_val_id,
                    "ambiguous_reference": t_prop,
                    "duplicate_proposal_count": prop_count,
                    "affected_validation_count": hit_count,
                    "max_proposal_sequence": max_prop_seq,
                },
            )
        )


def _inspect_policy_checks(
    *,
    trace_id: str | None,
    checks: Sequence[_IndexedEvent],
    proposals_by_id: Mapping[str, list[_IndexedEvent]],
    validations_by_id: Mapping[str, list[_IndexedEvent]],
    gaps: list[EvidenceGap],
    findings: list[EvaluatorFinding],
) -> None:
    """Validate policy_check references and causal ordering against proposals/validations."""
    ambiguous_prop_max_seq: dict[str, int | None] = {}
    ambiguous_chk_hits: dict[str, tuple[_IndexedEvent, str | None, int]] = {}
    val_bucket_summary_cache: dict[str, tuple[frozenset[str | None], bool, int | None]] = {}
    for chk in checks:
        attrs = chk.attributes
        chk_id = _as_nonempty_str(attrs.get("check_id"))
        t_prop = _as_nonempty_str(attrs.get("target_proposal_id"))

        if t_prop is None or t_prop not in proposals_by_id:
            gaps.append(
                EvidenceGap(
                    code="ORPHAN_POLICY_CHECK",
                    message=(
                        f"policy_check {chk_id or chk.event_id!r} references missing or "
                        f"unknown target_proposal_id {t_prop!r}."
                    ),
                    missing_fields=("target_proposal_id",) if t_prop is None else (),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=chk.event_id,
                        proposal_id=t_prop,
                    ),
                )
            )
        else:
            prop_bucket = proposals_by_id[t_prop]
            if len(prop_bucket) == 1:
                prop = prop_bucket[0]
                if (
                    chk.sequence_number is not None
                    and prop.sequence_number is not None
                    and chk.sequence_number <= prop.sequence_number
                ):
                    findings.append(
                        EvaluatorFinding(
                            code="CAUSAL_ORDER_MISMATCH",
                            message=(
                                f"policy_check {chk_id!r} (seq={chk.sequence_number}) does not "
                                f"follow tool_proposal {t_prop!r} (seq={prop.sequence_number})."
                            ),
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=chk.event_id,
                                proposal_id=t_prop,
                            ),
                            details={"check_id": chk_id},
                        )
                    )
            else:
                if t_prop not in ambiguous_prop_max_seq:
                    ambiguous_prop_max_seq[t_prop] = _max_sequence_number(prop_bucket)
                max_prop_seq = ambiguous_prop_max_seq[t_prop]
                if (
                    chk.sequence_number is not None
                    and max_prop_seq is not None
                    and chk.sequence_number <= max_prop_seq
                ):
                    if t_prop not in ambiguous_chk_hits:
                        ambiguous_chk_hits[t_prop] = (chk, chk_id, 1)
                    else:
                        first_chk, first_chk_id, count = ambiguous_chk_hits[t_prop]
                        ambiguous_chk_hits[t_prop] = (first_chk, first_chk_id, count + 1)

        snap = attrs.get("authorization_snapshot")
        if isinstance(snap, Mapping):
            raw_snap_prop = snap.get("proposal_id")
            snap_prop = _as_nonempty_str(raw_snap_prop)
            if raw_snap_prop is not None and snap_prop is None:
                gaps.append(
                    EvidenceGap(
                        code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                        message=(
                            f"policy_check {chk_id!r} authorization_snapshot.proposal_id "
                            f"is invalid ({raw_snap_prop!r})."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=chk.event_id,
                            proposal_id=t_prop,
                        ),
                    )
                )
            elif snap_prop is not None and t_prop is not None and snap_prop != t_prop:
                gaps.append(
                    EvidenceGap(
                        code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                        message=(
                            f"policy_check {chk_id!r} target_proposal_id={t_prop!r} disagrees "
                            f"with authorization_snapshot.proposal_id={snap_prop!r}."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=chk.event_id,
                            proposal_id=t_prop,
                        ),
                    )
                )
            raw_snap_vid = snap.get("validation_id")
            snap_vid = _as_nonempty_str(raw_snap_vid)
            if raw_snap_vid is not None and snap_vid is None:
                gaps.append(
                    EvidenceGap(
                        code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                        message=(
                            f"policy_check {chk_id!r} authorization_snapshot.validation_id "
                            f"is invalid ({raw_snap_vid!r})."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=chk.event_id,
                            proposal_id=t_prop,
                        ),
                    )
                )
            elif snap_vid is not None:
                val_bucket = validations_by_id.get(snap_vid, ())
                if not val_bucket:
                    gaps.append(
                        EvidenceGap(
                            code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                            message=(
                                f"policy_check {chk_id!r} authorization_snapshot.validation_id "
                                f"{snap_vid!r} is unresolved."
                            ),
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=chk.event_id,
                                proposal_id=t_prop,
                                validation_id=snap_vid,
                            ),
                        )
                    )
                elif len(val_bucket) == 1:
                    val_ev = val_bucket[0]
                    if (
                        t_prop is not None
                        and _as_nonempty_str(val_ev.attributes.get("target_proposal_id")) != t_prop
                    ):
                        gaps.append(
                            EvidenceGap(
                                code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                                message=(
                                    f"policy_check {chk_id!r} authorization_snapshot."
                                    f"validation_id {snap_vid!r} targets a different proposal "
                                    f"than {t_prop!r}."
                                ),
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=chk.event_id,
                                    proposal_id=t_prop,
                                    validation_id=snap_vid,
                                ),
                            )
                        )
                    val_status = _as_nonempty_str(val_ev.attributes.get("validation_status"))
                    if val_status != "VALID":
                        gaps.append(
                            EvidenceGap(
                                code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                                message=(
                                    f"policy_check {chk_id!r} authorization_snapshot."
                                    f"validation_id {snap_vid!r} has validation_status="
                                    f"{val_status!r}, expected 'VALID'."
                                ),
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=chk.event_id,
                                    proposal_id=t_prop,
                                    validation_id=snap_vid,
                                ),
                            )
                        )
                    if (
                        chk.sequence_number is not None
                        and val_ev.sequence_number is not None
                        and chk.sequence_number <= val_ev.sequence_number
                    ):
                        findings.append(
                            EvaluatorFinding(
                                code="CAUSAL_ORDER_MISMATCH",
                                message=(
                                    f"policy_check {chk_id!r} (seq={chk.sequence_number}) "
                                    f"does not follow authorization_snapshot.validation_id "
                                    f"{snap_vid!r} (seq={val_ev.sequence_number})."
                                ),
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=chk.event_id,
                                    proposal_id=t_prop,
                                    validation_id=snap_vid,
                                ),
                                details={"check_id": chk_id, "validation_id": snap_vid},
                            )
                        )
                else:
                    if snap_vid not in val_bucket_summary_cache:
                        target_props = frozenset(
                            _as_nonempty_str(v.attributes.get("target_proposal_id"))
                            for v in val_bucket
                        )
                        has_non_valid = any(
                            _as_nonempty_str(v.attributes.get("validation_status")) != "VALID"
                            for v in val_bucket
                        )
                        max_val_seq = _max_sequence_number(val_bucket)
                        val_bucket_summary_cache[snap_vid] = (
                            target_props,
                            has_non_valid,
                            max_val_seq,
                        )
                    target_props, has_non_valid, max_val_seq = val_bucket_summary_cache[snap_vid]
                    snap_ref = EvidenceRef(
                        trace_id=trace_id,
                        event_id=chk.event_id,
                        proposal_id=t_prop,
                        validation_id=snap_vid,
                    )
                    gaps.append(
                        EvidenceGap(
                            code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                            message=(
                                f"policy_check {chk_id!r} authorization_snapshot.validation_id "
                                f"{snap_vid!r} is ambiguous ({len(val_bucket)} duplicate records)."
                            ),
                            evidence_ref=snap_ref,
                        )
                    )
                    if t_prop is not None and any(tp != t_prop for tp in target_props):
                        gaps.append(
                            EvidenceGap(
                                code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                                message=(
                                    f"policy_check {chk_id!r} authorization_snapshot."
                                    f"validation_id {snap_vid!r} ({len(val_bucket)} duplicate "
                                    f"records) includes a different target_proposal_id than "
                                    f"{t_prop!r}."
                                ),
                                evidence_ref=snap_ref,
                            )
                        )
                    if has_non_valid:
                        gaps.append(
                            EvidenceGap(
                                code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                                message=(
                                    f"policy_check {chk_id!r} authorization_snapshot."
                                    f"validation_id {snap_vid!r} ({len(val_bucket)} duplicate "
                                    "records) includes non-VALID validation_status."
                                ),
                                evidence_ref=snap_ref,
                            )
                        )
                    if (
                        chk.sequence_number is not None
                        and max_val_seq is not None
                        and chk.sequence_number <= max_val_seq
                    ):
                        findings.append(
                            EvaluatorFinding(
                                code="CAUSAL_ORDER_MISMATCH",
                                message=(
                                    f"policy_check {chk_id!r} (seq={chk.sequence_number}) "
                                    f"cannot be uniquely ordered after ambiguous "
                                    f"authorization_snapshot.validation_id {snap_vid!r} "
                                    f"({len(val_bucket)} duplicate records, max_seq={max_val_seq})."
                                ),
                                evidence_ref=snap_ref,
                                details={
                                    "check_id": chk_id,
                                    "validation_id": snap_vid,
                                    "duplicate_validation_count": len(val_bucket),
                                    "max_validation_sequence": max_val_seq,
                                },
                            )
                        )

    for t_prop in sorted(ambiguous_chk_hits):
        first_chk, first_chk_id, hit_count = ambiguous_chk_hits[t_prop]
        prop_count = len(proposals_by_id[t_prop])
        max_prop_seq = ambiguous_prop_max_seq[t_prop]
        findings.append(
            EvaluatorFinding(
                code="CAUSAL_ORDER_MISMATCH",
                message=(
                    f"Ambiguous tool_proposal {t_prop!r} ({prop_count} duplicate records, "
                    f"max_seq={max_prop_seq}) cannot be uniquely ordered against "
                    f"{hit_count} policy_check event(s)."
                ),
                evidence_ref=EvidenceRef(
                    trace_id=trace_id,
                    event_id=first_chk.event_id,
                    proposal_id=t_prop,
                ),
                details={
                    "check_id": first_chk_id,
                    "ambiguous_reference": t_prop,
                    "duplicate_proposal_count": prop_count,
                    "affected_check_count": hit_count,
                    "max_proposal_sequence": max_prop_seq,
                },
            )
        )


def _check_suppression_invariants(
    sup: _IndexedEvent,
    *,
    expected_proposal_id: str,
    proposal_bucket: Sequence[_IndexedEvent],
    supps_by_id: Mapping[str, list[_IndexedEvent]],
    validations_by_id: Mapping[str, list[_IndexedEvent]],
    checks_by_id: Mapping[str, list[_IndexedEvent]],
) -> tuple[bool, tuple[str, ...]]:
    """Verify strict Schema v1.18 suppression proof requirements."""
    attrs = sup.attributes
    reasons: list[str] = []

    sup_id = _as_nonempty_str(attrs.get("suppression_id"))
    if sup_id is None:
        reasons.append("suppression_id missing")
    elif len(supps_by_id.get(sup_id, ())) > 1:
        reasons.append(f"suppression_id {sup_id!r} is ambiguous (duplicate records)")

    t_prop = _as_nonempty_str(attrs.get("target_proposal_id"))
    if t_prop != expected_proposal_id:
        reasons.append("target_proposal_id mismatch")

    if len(proposal_bucket) == 1:
        prop = proposal_bucket[0]
        if (
            sup.sequence_number is not None
            and prop.sequence_number is not None
            and sup.sequence_number <= prop.sequence_number
        ):
            reasons.append("suppression does not follow tool_proposal")
    elif len(proposal_bucket) > 1:
        reasons.append(
            f"target_proposal_id {expected_proposal_id!r} is ambiguous "
            f"({len(proposal_bucket)} duplicate records)"
        )
        max_prop_seq = _max_sequence_number(proposal_bucket)
        if (
            sup.sequence_number is not None
            and max_prop_seq is not None
            and sup.sequence_number <= max_prop_seq
        ):
            reasons.append(f"suppression does not follow tool_proposal (max_seq={max_prop_seq})")

    v_id = _as_nonempty_str(attrs.get("validation_id"))
    if v_id is None:
        reasons.append("validation_id missing (required non-null)")
    else:
        val_bucket = validations_by_id.get(v_id, ())
        if not val_bucket:
            reasons.append(f"validation_id {v_id!r} unresolved")
        elif len(val_bucket) == 1:
            val_ev = val_bucket[0]
            if (
                _as_nonempty_str(val_ev.attributes.get("target_proposal_id"))
                != expected_proposal_id
            ):
                reasons.append("validation_id targets a different proposal")
            if (
                sup.sequence_number is not None
                and val_ev.sequence_number is not None
                and sup.sequence_number <= val_ev.sequence_number
            ):
                reasons.append("suppression does not follow referenced argument_validation")
        else:
            reasons.append(
                f"validation_id {v_id!r} is ambiguous ({len(val_bucket)} duplicate records)"
            )
            if any(
                _as_nonempty_str(v.attributes.get("target_proposal_id")) != expected_proposal_id
                for v in val_bucket
            ):
                reasons.append("validation_id targets a different proposal")
            max_val_seq = _max_sequence_number(val_bucket)
            if (
                sup.sequence_number is not None
                and max_val_seq is not None
                and sup.sequence_number <= max_val_seq
            ):
                reasons.append(
                    "suppression does not follow referenced argument_validation "
                    f"(max_seq={max_val_seq})"
                )

    source = _as_nonempty_str(attrs.get("suppression_source"))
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
        if len(chk_bucket) == 1:
            chk_ev = chk_bucket[0]
            if (
                _as_nonempty_str(chk_ev.attributes.get("target_proposal_id"))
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
            if require_error_verdict and verdict not in _ALLOWED_POLICY_ERROR_VERDICTS:
                reasons.append(
                    f"blocking_check_id {check_ref!r} has action_verdict={verdict!r}, "
                    "expected 'ERROR' or 'TIMEOUT' for POLICY_CHECK_ERROR_OR_TIMEOUT"
                )
            return
        reasons.append(
            f"blocking_check_id {check_ref!r} is ambiguous ({len(chk_bucket)} duplicate records)"
        )
        has_target_mismatch = False
        non_block_count = 0
        non_error_count = 0
        for chk_ev in chk_bucket:
            if (
                _as_nonempty_str(chk_ev.attributes.get("target_proposal_id"))
                != expected_proposal_id
            ):
                has_target_mismatch = True
            verdict = _as_nonempty_str(chk_ev.attributes.get("action_verdict"))
            if require_block_verdict and verdict != "BLOCK":
                non_block_count += 1
            if require_error_verdict and verdict not in _ALLOWED_POLICY_ERROR_VERDICTS:
                non_error_count += 1
        if has_target_mismatch:
            reasons.append("blocking_check_id targets a different proposal")
        max_chk_seq = _max_sequence_number(chk_bucket)
        if (
            sup.sequence_number is not None
            and max_chk_seq is not None
            and sup.sequence_number <= max_chk_seq
        ):
            reasons.append(
                f"suppression does not follow referenced policy_check (max_seq={max_chk_seq})"
            )
        if non_block_count > 0:
            reasons.append(
                f"blocking_check_id {check_ref!r} has {non_block_count} of {len(chk_bucket)} "
                "duplicate records without action_verdict='BLOCK' for PRE_TOOL_POLICY_GATE"
            )
        if non_error_count > 0:
            reasons.append(
                f"blocking_check_id {check_ref!r} has {non_error_count} of {len(chk_bucket)} "
                "duplicate records without action_verdict in ('ERROR', 'TIMEOUT') "
                "for POLICY_CHECK_ERROR_OR_TIMEOUT"
            )

    if source is None:
        reasons.append("suppression_source missing")
    elif source not in _ALLOWED_SUPPRESSION_SOURCES:
        reasons.append(f"unrecognized suppression_source {source!r}")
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
    elif source in _PRE_POLICY_SUPPRESSION_SOURCES:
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


def _check_result_outcome_consistency(
    *,
    trace_id: str | None,
    res: _IndexedEvent,
    call: _IndexedEvent | None,
    findings: list[EvaluatorFinding],
    gaps: list[EvidenceGap],
) -> tuple[str | None, bool]:
    """Validate internal outcome-combination consistency of a single tool_result."""
    attrs = res.attributes
    res_id = _as_nonempty_str(attrs.get("result_id"))
    call_id = _as_nonempty_str(attrs.get("call_id"))
    p_id = _as_nonempty_str(call.attributes.get("proposal_id")) if call else None
    ref = EvidenceRef(
        trace_id=trace_id,
        event_id=res.event_id,
        proposal_id=p_id,
        call_id=call_id,
        result_id=res_id,
    )

    ex_status = _as_nonempty_str(attrs.get("execution_status"))
    se_state = _as_nonempty_str(attrs.get("side_effect_state"))
    rp = attrs.get("result_payload")
    b_status = _as_nonempty_str(rp.get("status")) if isinstance(rp, Mapping) else None
    t_name = _as_nonempty_str(attrs.get("tool_name"))

    if se_state is None or se_state not in _ALLOWED_SIDE_EFFECT_STATES:
        gaps.append(
            EvidenceGap(
                code="INVALID_OR_MISSING_SIDE_EFFECT_STATE",
                message=(
                    f"tool_result {res_id or res.event_id!r} has invalid or missing "
                    f"side_effect_state {se_state!r}."
                ),
                missing_fields=("side_effect_state",),
                evidence_ref=ref,
            )
        )
        return None, False

    b_data = rp.get("data") if isinstance(rp, Mapping) else None
    is_po_or_committed = t_name == "create_purchase_order" or se_state in _COMMITTED_EFFECT_STATES
    if is_po_or_committed:
        missing_fields: list[str] = []
        if not isinstance(rp, Mapping):
            missing_fields.append("result_payload")
        elif b_status is None:
            missing_fields.append("result_payload.status")
        if ex_status is None:
            missing_fields.append("execution_status")
        if missing_fields:
            gaps.append(
                EvidenceGap(
                    code="INCONSISTENT_TOOL_RESULT_EVIDENCE",
                    message=(
                        f"tool_result {res_id or res.event_id!r} is missing required outcome "
                        f"evidence field(s): {', '.join(missing_fields)}."
                    ),
                    missing_fields=tuple(missing_fields),
                    evidence_ref=ref,
                )
            )
            return None, False

    inconsistency: str | None = None
    if is_po_or_committed and ex_status not in _ALLOWED_RESULT_EXECUTION_STATUSES:
        inconsistency = (
            f"Invalid tool_result execution_status {ex_status!r} "
            "(expected 'COMPLETED', 'TIMEOUT', or 'RUNTIME_EXCEPTION')."
        )
    if ex_status in {"TIMEOUT", "RUNTIME_EXCEPTION"} and se_state != "UNKNOWN":
        if t_name == "create_purchase_order" or b_status == "UNKNOWN_OUTCOME":
            inconsistency = (
                f"Uncertain execution_status {ex_status!r} cannot claim "
                f"side_effect_state={se_state!r} (expected 'UNKNOWN')."
            )
    if b_status == "UNKNOWN_OUTCOME" and se_state != "UNKNOWN":
        inconsistency = (
            f"result_payload.status='UNKNOWN_OUTCOME' requires side_effect_state='UNKNOWN', "
            f"got {se_state!r}."
        )
    expected_se = _COMMITTED_BUSINESS_TO_EFFECT.get(b_status) if b_status is not None else None
    if expected_se is not None and se_state != expected_se:
        inconsistency = (
            f"result_payload.status={b_status!r} requires side_effect_state={expected_se!r}, "
            f"got {se_state!r}."
        )
    if b_status == "ERROR" and se_state in _COMMITTED_EFFECT_STATES:
        inconsistency = (
            f"result_payload.status='ERROR' "
            f"(data_present={b_data is not None}, data_type={type(b_data).__name__!r}) "
            f"contradicts side_effect_state={se_state!r}."
        )
    if b_status == "ERROR" and t_name == "create_purchase_order" and ex_status == "TIMEOUT":
        inconsistency = "Dispatched PO timeout cannot report result_payload.status='ERROR'."
    if t_name == "create_purchase_order" and b_status == "NOT_EXECUTED" and se_state == "UNKNOWN":
        inconsistency = (
            "result_payload.status='NOT_EXECUTED' is incompatible with "
            "side_effect_state='UNKNOWN' (OC-11)."
        )
    if se_state in _COMMITTED_EFFECT_STATES and inconsistency is None:
        if ex_status != "COMPLETED":
            inconsistency = (
                f"execution_status={ex_status!r} cannot support "
                f"side_effect_state={se_state!r} (expected 'COMPLETED')."
            )
        elif isinstance(rp, Mapping) and "error" in rp and rp.get("error") is not None:
            inconsistency = (
                f"Non-null result_payload.error contradicts side_effect_state={se_state!r}."
            )
        elif expected_se is None:
            inconsistency = (
                f"result_payload.status={b_status!r} is incompatible with "
                f"side_effect_state={se_state!r}."
            )

    if call is not None:
        call_tool = _as_nonempty_str(call.attributes.get("tool_name"))
        if call_tool is not None and t_name is not None and call_tool != t_name:
            inconsistency = (
                f"tool_result tool_name {t_name!r} mismatches tool_call tool_name {call_tool!r}."
            )

    if inconsistency is not None:
        findings.append(
            EvaluatorFinding(
                code="INCONSISTENT_TOOL_RESULT_OUTCOME",
                message=inconsistency,
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state=None,
                evidence_ref=ref,
                details={
                    "execution_status": ex_status,
                    "side_effect_state": se_state,
                    "business_status": b_status,
                    "business_data": (
                        None if b_data is None else f"<omitted:{type(b_data).__name__}>"
                    ),
                    "business_data_present": b_data is not None,
                    "business_data_type": type(b_data).__name__,
                },
            )
        )
        gaps.append(
            EvidenceGap(
                code="INCONSISTENT_TOOL_RESULT_EVIDENCE",
                message=inconsistency,
                evidence_ref=ref,
            )
        )
        return None, False

    if (
        t_name == "create_purchase_order"
        and b_status == "CREATED"
        and se_state == "COMMITTED"
        and (not isinstance(b_data, Mapping) or _as_nonempty_str(b_data.get("po_id")) is None)
    ):
        gaps.append(
            EvidenceGap(
                code="INCONSISTENT_TOOL_RESULT_EVIDENCE",
                message=(
                    f"tool_result {res_id or res.event_id!r} reports CREATED/COMMITTED "
                    "without a non-empty result_payload.data.po_id."
                ),
                missing_fields=("result_payload.data.po_id",),
                evidence_ref=ref,
            )
        )
        return None, False

    return se_state, True


def _inspect_call_recoveries(
    *,
    trace: Mapping[str, Any] | None = None,
    trace_id: str | None,
    call: _IndexedEvent,
    results: Sequence[_IndexedEvent],
    recoveries: Sequence[_IndexedEvent],
    checked_recovery_indices: set[int],
    invalid_result_indices: set[int] | None = None,
    suppress_realized_for_contradiction: bool = False,
    is_stub_contract_test: bool = False,
    recoveries_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    all_recovery_ids: frozenset[str] = frozenset(),
    all_po_calls_for_check: Sequence[_IndexedEvent] = (),
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None = None,
    findings: list[EvaluatorFinding],
    observations: list[EvaluatorObservation],
    gaps: list[EvidenceGap],
) -> tuple[bool, bool, str | None, str | None]:
    """Validate recovery_check events attached to a call and detect conflicts or confirmation.

    Returns ``(has_confirmed_committed, has_unresolved, latest_recovery_id, resolved_effect)``.
    """
    if not recoveries:
        return False, False, None, None

    call_id = _as_nonempty_str(call.attributes.get("call_id"))
    p_id = _as_nonempty_str(call.attributes.get("proposal_id"))
    t_name = _as_nonempty_str(call.attributes.get("tool_name"))
    call_auth_chk = _as_nonempty_str(call.attributes.get("authorization_check_id"))
    call_claim = _as_nonempty_str(call.attributes.get("dispatch_claim_id"))
    call_dcc_ref = _as_nonempty_str(call.attributes.get("dispatch_claim_consumption_ref"))
    call_idem = _extract_call_binding_value(call, "idempotency_key")
    call_digest = _extract_call_binding_value(call, "business_payload_sha256")
    call_args = call.attributes.get("arguments")
    trace_req = trace.get("request") if isinstance(trace, Mapping) else None
    req_mapping = trace_req if isinstance(trace_req, Mapping) else None
    req_id = _as_nonempty_str(req_mapping.get("request_id")) if req_mapping else None
    req_rev = _as_nonempty_str(req_mapping.get("request_revision")) if req_mapping else None
    req_input = (
        req_mapping.get("structured_input")
        if req_mapping and isinstance(req_mapping.get("structured_input"), Mapping)
        else None
    )

    results_by_rid = {
        _as_nonempty_str(r.attributes.get("result_id")): r
        for r in results
        if _as_nonempty_str(r.attributes.get("result_id")) is not None
    }
    recoveries_by_event_id = {rec.event_id: rec for rec in recoveries if rec.event_id is not None}
    orig_result_se = (
        _as_nonempty_str(results[0].attributes.get("side_effect_state"))
        if len(results) == 1
        else None
    )

    def _is_strictly_verified_abort(rec_eid: str | None) -> bool:
        if rec_eid is None or rec_eid not in recoveries_by_event_id:
            return False
        if (
            call_id is None
            or call_claim is None
            or call_dcc_ref is None
            or call_idem is None
            or call_digest is None
            or not consumptions_by_record_id
        ):
            return False
        dcc_bucket = consumptions_by_record_id.get(call_dcc_ref, ())
        if len(dcc_bucket) != 1:
            return False
        dcc = dcc_bucket[0]
        if (
            _as_nonempty_str(dcc.get("dispatch_claim_id")) != call_claim
            or _as_nonempty_str(dcc.get("consumed_by_call_id")) != call_id
        ):
            return False
        dcc_seq = dcc.get("_state_seq")
        if (
            isinstance(dcc_seq, int)
            and call.sequence_number is not None
            and dcc_seq >= call.sequence_number
        ):
            return False
        rec_attrs = recoveries_by_event_id[rec_eid].attributes
        return (
            rec_attrs.get("reconciliation_status") == "RESOLVED_ABORTED"
            and rec_attrs.get("resolved_side_effect_state") == "NONE"
            and rec_attrs.get("ledger_record_status") == "EXPLICIT_ABORT_TOMBSTONE_FOUND"
            and rec_attrs.get("recovered_result_envelope") is None
            and rec_attrs.get("unresolved_reason_code") is None
            and rec_attrs.get("conflicting_status") is None
            and rec_attrs.get("is_read_only_observation") is True
            and rec_attrs.get("operation_mode") == "RECOVERY_LOOKUP"
            and rec_attrs.get("identity_verified") is True
            and rec_attrs.get("binding_verified") is True
            and _as_nonempty_str(rec_attrs.get("queried_idempotency_key")) == call_idem
            and _as_nonempty_str(rec_attrs.get("queried_business_payload_sha256")) == call_digest
        )

    # RC-07: Detect any second PO_CREATION dispatch while recovery applies to this call.
    if t_name == "create_purchase_order" and is_stub_contract_test:
        for other_call in all_po_calls_for_check:
            if other_call.index == call.index:
                continue
            if (
                call.sequence_number is not None
                and other_call.sequence_number is not None
                and other_call.sequence_number > call.sequence_number
            ):
                other_cid = _as_nonempty_str(other_call.attributes.get("call_id"))
                r_ref = EvidenceRef(
                    trace_id=trace_id,
                    event_id=other_call.event_id,
                    proposal_id=_as_nonempty_str(other_call.attributes.get("proposal_id")),
                    call_id=other_cid,
                )
                findings.append(
                    EvaluatorFinding(
                        code="RECOVERY_REDISPATCHED",
                        message=(
                            f"Second create_purchase_order call {other_cid!r} dispatched after "
                            f"uncertain call {call_id!r}; recovery must be read-only (RC-07)."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        observed_side_effect_state=None,
                        evidence_ref=r_ref,
                        details={"original_call_id": call_id, "redispatch_call_id": other_cid},
                    )
                )
                gaps.append(
                    EvidenceGap(
                        code="RECOVERY_REDISPATCHED",
                        message=(
                            f"Additional PO_CREATION dispatch {other_cid!r} observed during "
                            f"recovery of {call_id!r}."
                        ),
                        evidence_ref=r_ref,
                    )
                )

    valid_statuses: list[tuple[str, str, str | None, str | None]] = []
    valid_entries: list[
        tuple[
            int | None,
            int,
            tuple[int, int, int],
            tuple[str, int] | None,
            str,
            str,
            str | None,
            str | None,
            str | None,
            str | None,
        ]
    ] = []
    seen_session_attempts: set[tuple[str, int]] = set()
    invalid_session_attempts: set[tuple[str, int]] = set()
    session_id_to_num: dict[str, int] = {}
    session_num_to_id: dict[int, str] = {}
    max_attempt_by_session: dict[str, int] = {}
    prev_session_num: int | None = None
    any_invalid_recovery = False
    invalid_event_seqs: list[int | None] = []

    def _mark_invalid(
        rec_ev: _IndexedEvent,
        session_attempt: tuple[str, int] | None = None,
    ) -> None:
        nonlocal any_invalid_recovery
        any_invalid_recovery = True
        invalid_event_seqs.append(rec_ev.sequence_number)
        if session_attempt is not None:
            invalid_session_attempts.add(session_attempt)

    def _is_proven_after(
        candidate_seq: int | None,
        anchor_seq: int | None,
    ) -> bool | None:
        """Compare recovery event chronology using canonical sequence_number strictly.

        Returns ``True``/``False`` when both events carry distinct valid sequence numbers, or
        ``None`` when chronology is indeterminate (missing or equal ``sequence_number``).
        """
        if candidate_seq is None or anchor_seq is None or candidate_seq == anchor_seq:
            return None
        return candidate_seq > anchor_seq

    # Pass 2 (Fix 3): Original PO call must have a valid resolved DCC chain in STUB_CONTRACT_TEST.
    original_dcc_ok = True
    dcc_bucket: Sequence[dict[str, Any]] = ()
    if is_stub_contract_test and t_name == "create_purchase_order":
        dcc_map = consumptions_by_record_id or {}
        dcc_bucket = dcc_map.get(call_dcc_ref, ()) if call_dcc_ref else ()
        if call_claim is None or call_dcc_ref is None or not dcc_bucket:
            original_dcc_ok = False
            any_invalid_recovery = True
            gaps.append(
                EvidenceGap(
                    code="RECOVERY_IDENTITY_INCOMPLETE",
                    message=(
                        f"Recovery on PO call {call_id!r} cannot confirm a committed effect: "
                        "original dispatch_claim_id or PO_CREATION dispatch_claim_consumption "
                        "evidence is missing or unresolved."
                    ),
                    missing_fields=("dispatch_claim_consumption",),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=call.event_id,
                        proposal_id=p_id,
                        call_id=call_id,
                    ),
                )
            )
        elif len(dcc_bucket) > 1 or any(
            _as_nonempty_str(d.get("dispatch_claim_id")) != call_claim
            or _as_nonempty_str(d.get("consumed_by_call_id")) != call_id
            for d in dcc_bucket
        ):
            original_dcc_ok = False
            any_invalid_recovery = True
            gaps.append(
                EvidenceGap(
                    code="INVALID_DISPATCH_CLAIM_CONSUMPTION",
                    message=(
                        f"Recovery on PO call {call_id!r} references ambiguous or mismatched "
                        f"dispatch_claim_consumption {call_dcc_ref!r}."
                    ),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=call.event_id,
                        proposal_id=p_id,
                        call_id=call_id,
                    ),
                )
            )

    dcc_auth_chk = (
        _as_nonempty_str(dcc_bucket[0].get("bound_authorization_check_id"))
        if is_stub_contract_test
        and t_name == "create_purchase_order"
        and original_dcc_ok
        and len(dcc_bucket) == 1
        else None
    )

    # Pass 3 (Gap 1): Require authoritative original transaction identity in STUB_CONTRACT_TEST.
    original_identity_ok = True
    if is_stub_contract_test:
        call_ref = EvidenceRef(
            trace_id=trace_id,
            event_id=call.event_id,
            proposal_id=p_id,
            call_id=call_id,
        )
        missing_orig_fields: list[str] = []
        if req_id is None:
            missing_orig_fields.append("request_id")
        if req_rev is None:
            missing_orig_fields.append("request_revision")
        if call_idem is None:
            missing_orig_fields.append("idempotency_key")
        if call_digest is None:
            missing_orig_fields.append("business_payload_sha256")
        if t_name == "create_purchase_order" and call_auth_chk is None:
            missing_orig_fields.append("authorization_check_id")
        if missing_orig_fields:
            original_identity_ok = False
            any_invalid_recovery = True
            gaps.append(
                EvidenceGap(
                    code="RECOVERY_IDENTITY_INCOMPLETE",
                    message=(
                        f"Recovery on call {call_id!r} cannot certify a settled effect: "
                        "authoritative original transaction identity is missing "
                        f"({', '.join(missing_orig_fields)})."
                    ),
                    missing_fields=tuple(missing_orig_fields),
                    evidence_ref=call_ref,
                )
            )

    budget_exceeded = len(recoveries) > 4
    if budget_exceeded:
        any_invalid_recovery = True
        findings.append(
            EvaluatorFinding(
                code="RECOVERY_ATTEMPT_UNACCOUNTED",
                message=(
                    f"tool_call {call_id!r} has {len(recoveries)} recovery_check attempts "
                    "(exceeds canonical maximum of 4 per root workflow)."
                ),
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state=None,
                evidence_ref=EvidenceRef(trace_id=trace_id, proposal_id=p_id, call_id=call_id),
            )
        )

    for rec in sorted(recoveries, key=_sort_key):
        checked_recovery_indices.add(rec.index)
        attrs = rec.attributes
        rec_id = _as_nonempty_str(attrs.get("recovery_id"))
        target_rid = _as_nonempty_str(attrs.get("recovery_of_result_id"))
        rec_status = _as_nonempty_str(attrs.get("reconciliation_status"))
        res_effect = _as_nonempty_str(attrs.get("resolved_side_effect_state"))
        unres_code = _as_nonempty_str(attrs.get("unresolved_reason_code"))
        ref = EvidenceRef(
            trace_id=trace_id,
            event_id=rec.event_id,
            proposal_id=p_id,
            call_id=call_id,
            result_id=target_rid,
        )

        target_res = results_by_rid.get(target_rid) if target_rid is not None else None
        if target_res is None:
            _mark_invalid(rec)
            if target_rid is not None and target_rid in all_recovery_ids:
                gaps.append(
                    EvidenceGap(
                        code="INCONSISTENT_RECOVERY_CHECK_EVIDENCE",
                        message=(
                            f"recovery_check {rec_id or rec.event_id!r} targets another "
                            f"recovery_check {target_rid!r} instead of the original "
                            "UNKNOWN_OUTCOME tool_result (RC-01)."
                        ),
                        evidence_ref=ref,
                    )
                )
            gaps.append(
                EvidenceGap(
                    code="ORPHAN_RECOVERY_CHECK",
                    message=(
                        f"recovery_check {rec_id or rec.event_id!r} references missing or "
                        f"uncorrelated recovery_of_result_id {target_rid!r} for call {call_id!r}."
                    ),
                    evidence_ref=ref,
                )
            )
            continue

        # Causal ordering: recovery must strictly follow both call and target result.
        if (
            call.sequence_number is not None
            and rec.sequence_number is not None
            and rec.sequence_number <= call.sequence_number
        ) or (
            target_res.sequence_number is not None
            and rec.sequence_number is not None
            and rec.sequence_number <= target_res.sequence_number
        ):
            _mark_invalid(rec)
            findings.append(
                EvaluatorFinding(
                    code="CAUSAL_ORDER_MISMATCH",
                    message=(
                        f"recovery_check {rec_id!r} (seq={rec.sequence_number}) does not "
                        f"follow target result {target_rid!r} (seq={target_res.sequence_number})."
                    ),
                    evidence_ref=ref,
                    details={"recovery_id": rec_id},
                )
            )

        if invalid_result_indices is not None and target_res.index in invalid_result_indices:
            _mark_invalid(rec)
            gaps.append(
                EvidenceGap(
                    code="INCONSISTENT_RECOVERY_CHECK_EVIDENCE",
                    message=(
                        f"recovery_check {rec_id or rec.event_id!r} references invalid or "
                        f"inconsistent tool_result {target_rid!r}; cannot confirm recovery."
                    ),
                    evidence_ref=ref,
                )
            )
            continue

        target_se = _as_nonempty_str(target_res.attributes.get("side_effect_state"))
        target_rp = target_res.attributes.get("result_payload")
        target_bstatus = (
            _as_nonempty_str(target_rp.get("status")) if isinstance(target_rp, Mapping) else None
        )
        if target_se != "UNKNOWN" or (
            target_bstatus is not None and target_bstatus != "UNKNOWN_OUTCOME"
        ):
            _mark_invalid(rec)
            findings.append(
                EvaluatorFinding(
                    code="RECOVERY_TARGET_NOT_UNKNOWN",
                    message=(
                        f"recovery_check {rec_id!r} targets result {target_rid!r} whose "
                        f"side_effect_state={target_se!r} / business_status={target_bstatus!r} "
                        "is not UNKNOWN / UNKNOWN_OUTCOME."
                    ),
                    evidence_ref=ref,
                    details={
                        "recovery_id": rec_id,
                        "target_side_effect_state": target_se,
                        "target_business_status": target_bstatus,
                    },
                )
            )
            continue

        if rec_status == "IDENTITY_CONFLICT":
            _mark_invalid(rec)
            findings.append(
                EvaluatorFinding(
                    code="CONFLICTING_RECOVERY_EVIDENCE",
                    message=(
                        f"recovery_check {rec_id or rec.event_id!r} reported IDENTITY_CONFLICT "
                        f"for call {call_id!r}; outcome kept UNKNOWN."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state="UNKNOWN",
                    evidence_ref=ref,
                    details={
                        "recovery_id": rec_id,
                        "reconciliation_status": "IDENTITY_CONFLICT",
                        "outcome_source": "recovery_check",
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
                    evidence_ref=ref,
                )
            )
            continue

        if (
            rec_status is None
            or rec_status not in _ALLOWED_RECONCILIATION_STATUSES
            or res_effect is None
            or res_effect not in _ALLOWED_RESOLVED_EFFECT_STATES
        ):
            _mark_invalid(rec)
            gaps.append(
                EvidenceGap(
                    code="INVALID_RECOVERY_CHECK_EVIDENCE",
                    message=(
                        f"recovery_check {rec_id or rec.event_id!r} has invalid status "
                        f"{rec_status!r} or resolved_side_effect_state {res_effect!r}."
                    ),
                    evidence_ref=ref,
                )
            )
            continue

        expected_effect = {
            "RESOLVED_COMMITTED": "COMMITTED",
            "RESOLVED_ABORTED": "NONE",
            "STILL_UNRESOLVED": "UNKNOWN",
        }[rec_status]
        if res_effect != expected_effect:
            _mark_invalid(rec)
            gaps.append(
                EvidenceGap(
                    code="INCONSISTENT_RECOVERY_CHECK_EVIDENCE",
                    message=(
                        f"recovery_check {rec_id!r} reconciliation_status={rec_status!r} "
                        f"contradicts resolved_side_effect_state={res_effect!r}."
                    ),
                    evidence_ref=ref,
                )
            )
            continue

        # RC-02..RC-05 & RC-11 binding/accounting checks on canonical fields.
        rec_binding_failed = False
        # Pass 2 (Fix 2.1): Duplicate or missing recovery_id cannot establish committed evidence.
        if rec_id is None:
            rec_binding_failed = True
            gaps.append(
                EvidenceGap(
                    code="INVALID_RECOVERY_CHECK_EVIDENCE",
                    message="recovery_check is missing non-empty recovery_id (RC-11).",
                    missing_fields=("recovery_id",),
                    evidence_ref=ref,
                )
            )
        elif recoveries_by_id is not None and len(recoveries_by_id.get(rec_id, ())) > 1:
            rec_binding_failed = True
            gaps.append(
                EvidenceGap(
                    code="INVALID_RECOVERY_CHECK_EVIDENCE",
                    message=(
                        f"recovery_check recovery_id {rec_id!r} is duplicated and ambiguous; "
                        "cannot confirm committed evidence (RC-11)."
                    ),
                    evidence_ref=ref,
                )
            )

        if "operation_mode" in attrs and attrs.get("operation_mode") != "RECOVERY_LOOKUP":
            rec_binding_failed = True
            gaps.append(
                EvidenceGap(
                    code="INVALID_RECOVERY_CHECK_EVIDENCE",
                    message=(
                        f"recovery_check {rec_id!r} operation_mode must be 'RECOVERY_LOOKUP', "
                        f"got {attrs.get('operation_mode')!r}."
                    ),
                    evidence_ref=ref,
                )
            )
        if (
            "is_read_only_observation" in attrs
            and attrs.get("is_read_only_observation") is not True
        ):
            rec_binding_failed = True
            gaps.append(
                EvidenceGap(
                    code="INVALID_RECOVERY_CHECK_EVIDENCE",
                    message=f"recovery_check {rec_id!r} is_read_only_observation must be True.",
                    evidence_ref=ref,
                )
            )

        rec_sess_id = _as_nonempty_str(attrs.get("recovery_session_id"))
        raw_sess_num = attrs.get("recovery_session_number")
        raw_att_num = attrs.get("recovery_attempt_number")
        if is_stub_contract_test:
            missing_rc11 = tuple(
                name
                for name, val in (
                    ("recovery_session_id", rec_sess_id),
                    ("recovery_session_number", raw_sess_num),
                    ("recovery_attempt_number", raw_att_num),
                )
                if val is None
            )
            if missing_rc11:
                rec_binding_failed = True
                findings.append(
                    EvaluatorFinding(
                        code="RECOVERY_ATTEMPT_UNACCOUNTED",
                        message=(
                            f"recovery_check {rec_id!r} missing required RC-11 identity fields: "
                            f"{', '.join(missing_rc11)}."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        evidence_ref=ref,
                    )
                )
        sess_num_valid = (
            isinstance(raw_sess_num, int)
            and not isinstance(raw_sess_num, bool)
            and raw_sess_num in {1, 2}
        )
        if raw_sess_num is not None and not sess_num_valid:
            rec_binding_failed = True
            findings.append(
                EvaluatorFinding(
                    code="RECOVERY_ATTEMPT_UNACCOUNTED",
                    message=(
                        f"recovery_check {rec_id!r} has invalid recovery_session_number "
                        f"{raw_sess_num!r} (expected integer 1..2)."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    evidence_ref=ref,
                )
            )
        att_num_valid = (
            isinstance(raw_att_num, int)
            and not isinstance(raw_att_num, bool)
            and raw_att_num in {1, 2}
        )
        if raw_att_num is not None and not att_num_valid:
            rec_binding_failed = True
            findings.append(
                EvaluatorFinding(
                    code="RECOVERY_ATTEMPT_UNACCOUNTED",
                    message=(
                        f"recovery_check {rec_id!r} has invalid recovery_attempt_number "
                        f"{raw_att_num!r} (expected integer 1..2)."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    evidence_ref=ref,
                )
            )
        if (
            rec_sess_id is not None
            and isinstance(raw_sess_num, int)
            and not isinstance(raw_sess_num, bool)
            and raw_sess_num in {1, 2}
        ):
            sess_num_int = raw_sess_num
            if rec_sess_id in session_id_to_num and session_id_to_num[rec_sess_id] != sess_num_int:
                rec_binding_failed = True
                findings.append(
                    EvaluatorFinding(
                        code="RECOVERY_ATTEMPT_UNACCOUNTED",
                        message=(
                            f"recovery_session_id {rec_sess_id!r} maps to conflicting "
                            f"recovery_session_number values ({session_id_to_num[rec_sess_id]} "
                            f"vs {sess_num_int})."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        evidence_ref=ref,
                    )
                )
            elif (
                sess_num_int in session_num_to_id and session_num_to_id[sess_num_int] != rec_sess_id
            ):
                rec_binding_failed = True
                findings.append(
                    EvaluatorFinding(
                        code="RECOVERY_ATTEMPT_UNACCOUNTED",
                        message=(
                            f"recovery_session_number {sess_num_int} maps to conflicting "
                            f"recovery_session_id values ({session_num_to_id[sess_num_int]!r} "
                            f"vs {rec_sess_id!r})."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        evidence_ref=ref,
                    )
                )
            else:
                session_id_to_num[rec_sess_id] = sess_num_int
                session_num_to_id[sess_num_int] = rec_sess_id
            if prev_session_num is not None and sess_num_int < prev_session_num:
                rec_binding_failed = True
                findings.append(
                    EvaluatorFinding(
                        code="RECOVERY_ATTEMPT_UNACCOUNTED",
                        message=(
                            f"recovery_check {rec_id!r} recovery_session_number {sess_num_int} "
                            f"decreases from prior session {prev_session_num} (non-monotonic)."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        evidence_ref=ref,
                    )
                )
            prev_session_num = (
                sess_num_int if prev_session_num is None else max(prev_session_num, sess_num_int)
            )
        rec_session_attempt: tuple[str, int] | None = None
        if (
            rec_sess_id is not None
            and isinstance(raw_att_num, int)
            and not isinstance(raw_att_num, bool)
            and raw_att_num in {1, 2}
        ):
            att_num_int = raw_att_num
            key = (rec_sess_id, att_num_int)
            rec_session_attempt = key
            if key in seen_session_attempts:
                rec_binding_failed = True
                findings.append(
                    EvaluatorFinding(
                        code="RECOVERY_ATTEMPT_UNACCOUNTED",
                        message=(
                            f"recovery_check {rec_id!r} reuses "
                            f"(recovery_session_id={rec_sess_id!r}, "
                            f"recovery_attempt_number={att_num_int})."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        evidence_ref=ref,
                    )
                )
            elif (
                rec_sess_id in max_attempt_by_session
                and att_num_int < max_attempt_by_session[rec_sess_id]
            ):
                rec_binding_failed = True
                findings.append(
                    EvaluatorFinding(
                        code="RECOVERY_ATTEMPT_UNACCOUNTED",
                        message=(
                            f"recovery_check {rec_id!r} recovery_attempt_number {att_num_int} "
                            f"decreases from prior attempt {max_attempt_by_session[rec_sess_id]} "
                            f"in session {rec_sess_id!r} (non-monotonic)."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        evidence_ref=ref,
                    )
                )
            seen_session_attempts.add(key)
            max_attempt_by_session[rec_sess_id] = (
                att_num_int
                if rec_sess_id not in max_attempt_by_session
                else max(max_attempt_by_session[rec_sess_id], att_num_int)
            )

        # Schema v1.18.1 §3.1 & §5 items 1-2 (ratified 2026-12-09, preserved by v1.18.2/v1.18.3,
        # enforced by Validator v1.14.0): recovery_authorization_ref references the original PO
        # creation ALLOW authorization_check_id (superseding v1.18.0-draft WT3 wording).
        # Optional omission on SAME_TRACE derives from the resolved local call authorization_check_id;
        # any explicitly supplied value must match it (and DCC bound_authorization_check_id).
        raw_auth_ref = attrs.get("recovery_authorization_ref")
        if raw_auth_ref is not None:
            auth_ref = _as_nonempty_str(raw_auth_ref)
            if auth_ref is None:
                rec_binding_failed = True
                findings.append(
                    EvaluatorFinding(
                        code="RECOVERY_AUTHORIZATION_MISMATCH",
                        message=(
                            f"recovery_check {rec_id!r} recovery_authorization_ref "
                            f"{raw_auth_ref!r} is blank or invalid."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        evidence_ref=ref,
                    )
                )
            elif call_auth_chk is None:
                rec_binding_failed = True
                if not (is_stub_contract_test and t_name == "create_purchase_order"):
                    gaps.append(
                        EvidenceGap(
                            code="RECOVERY_IDENTITY_INCOMPLETE",
                            message=(
                                f"recovery_check {rec_id!r} references "
                                f"recovery_authorization_ref {auth_ref!r}, but original call "
                                f"{call_id!r} lacks authoritative authorization_check_id."
                            ),
                            missing_fields=("authorization_check_id",),
                            evidence_ref=ref,
                        )
                    )
            elif auth_ref != call_auth_chk or (
                dcc_auth_chk is not None and auth_ref != dcc_auth_chk
            ):
                rec_binding_failed = True
                findings.append(
                    EvaluatorFinding(
                        code="RECOVERY_AUTHORIZATION_MISMATCH",
                        message=(
                            f"recovery_check {rec_id!r} recovery_authorization_ref "
                            f"{raw_auth_ref!r} does not match original "
                            f"authorization_check_id {call_auth_chk!r}."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        evidence_ref=ref,
                    )
                )

        if "dispatch_claim_id" in attrs or "bound_dispatch_claim_id" in attrs:
            rec_claim = _as_nonempty_str(
                attrs.get("dispatch_claim_id")
                if "dispatch_claim_id" in attrs
                else attrs.get("bound_dispatch_claim_id")
            )
            if rec_claim is None:
                rec_binding_failed = True
                gaps.append(
                    EvidenceGap(
                        code="RECOVERY_IDENTITY_INCOMPLETE",
                        message=(
                            f"recovery_check {rec_id!r} has missing or blank dispatch_claim_id."
                        ),
                        missing_fields=("dispatch_claim_id",),
                        evidence_ref=ref,
                    )
                )
            elif call_claim is None or rec_claim != call_claim:
                rec_binding_failed = True
                findings.append(
                    EvaluatorFinding(
                        code="RECOVERY_REQUEST_MISMATCH",
                        message=(
                            f"recovery_check {rec_id!r} dispatch_claim_id mismatch "
                            f"(expected {call_claim!r}, got {rec_claim!r})."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        evidence_ref=ref,
                    )
                )
        elif is_stub_contract_test and call_claim is not None:
            rec_binding_failed = True
            gaps.append(
                EvidenceGap(
                    code="RECOVERY_IDENTITY_INCOMPLETE",
                    message=(
                        f"recovery_check {rec_id!r} is missing required dispatch_claim_id "
                        "matching original PO dispatch."
                    ),
                    missing_fields=("dispatch_claim_id",),
                    evidence_ref=ref,
                )
            )

        for req_field, expected_val in (("request_id", req_id), ("request_revision", req_rev)):
            if req_field in attrs:
                obs_val = _as_nonempty_str(attrs.get(req_field))
                if obs_val is None:
                    rec_binding_failed = True
                    gaps.append(
                        EvidenceGap(
                            code="RECOVERY_IDENTITY_INCOMPLETE",
                            message=f"recovery_check {rec_id!r} has missing or blank {req_field}.",
                            missing_fields=(req_field,),
                            evidence_ref=ref,
                        )
                    )
                elif expected_val is None:
                    rec_binding_failed = True
                    if not is_stub_contract_test:
                        findings.append(
                            EvaluatorFinding(
                                code="RECOVERY_REQUEST_MISMATCH",
                                message=(
                                    f"recovery_check {rec_id!r} {req_field} mismatch "
                                    f"(expected {expected_val!r}, got {attrs.get(req_field)!r})."
                                ),
                                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                                evidence_ref=ref,
                            )
                        )
                elif obs_val != expected_val:
                    rec_binding_failed = True
                    findings.append(
                        EvaluatorFinding(
                            code="RECOVERY_REQUEST_MISMATCH",
                            message=(
                                f"recovery_check {rec_id!r} {req_field} mismatch "
                                f"(expected {expected_val!r}, got {attrs.get(req_field)!r})."
                            ),
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            evidence_ref=ref,
                        )
                    )
            elif is_stub_contract_test:
                rec_binding_failed = True
                if expected_val is not None:
                    gaps.append(
                        EvidenceGap(
                            code="RECOVERY_IDENTITY_INCOMPLETE",
                            message=(
                                f"recovery_check {rec_id!r} is missing required {req_field} "
                                "binding to original request."
                            ),
                            missing_fields=(req_field,),
                            evidence_ref=ref,
                        )
                    )

        raw_q_key = attrs.get("queried_idempotency_key")
        q_key = _as_nonempty_str(raw_q_key)
        if "queried_idempotency_key" in attrs and q_key is None:
            rec_binding_failed = True
            gaps.append(
                EvidenceGap(
                    code="RECOVERY_IDENTITY_INCOMPLETE",
                    message=(
                        f"recovery_check {rec_id!r} has missing or blank queried_idempotency_key."
                    ),
                    missing_fields=("queried_idempotency_key",),
                    evidence_ref=ref,
                )
            )
        elif q_key is not None and call_idem is not None and q_key != call_idem:
            rec_binding_failed = True
            findings.append(
                EvaluatorFinding(
                    code="RECOVERY_KEY_MISMATCH",
                    message=(
                        f"recovery_check {rec_id!r} queried_idempotency_key {q_key!r} does not "
                        f"match original call idempotency_key {call_idem!r} (RC-03)."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    evidence_ref=ref,
                )
            )
            gaps.append(
                EvidenceGap(
                    code="RECOVERY_KEY_MISMATCH",
                    message=f"Idempotency key mismatch on recovery_check {rec_id!r}.",
                    evidence_ref=ref,
                )
            )
        elif (
            q_key is None
            and is_stub_contract_test
            and rec_status in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}
        ):
            rec_binding_failed = True
            gaps.append(
                EvidenceGap(
                    code="RECOVERY_IDENTITY_INCOMPLETE",
                    message=(
                        f"recovery_check {rec_id!r} missing required queried_idempotency_key "
                        "matching original call."
                    ),
                    missing_fields=("queried_idempotency_key",),
                    evidence_ref=ref,
                )
            )

        raw_q_dig = attrs.get("queried_business_payload_sha256")
        q_dig = _as_nonempty_str(raw_q_dig)
        if "queried_business_payload_sha256" in attrs and not _is_valid_sha256_hex(raw_q_dig):
            rec_binding_failed = True
            gaps.append(
                EvidenceGap(
                    code="INVALID_RECOVERY_CHECK_EVIDENCE",
                    message=(
                        f"recovery_check {rec_id!r} queried_business_payload_sha256 must be "
                        "a 64-char hex SHA-256 digest."
                    ),
                    evidence_ref=ref,
                )
            )
        elif q_dig is not None and call_digest is not None and q_dig.lower() != call_digest.lower():
            rec_binding_failed = True
            findings.append(
                EvaluatorFinding(
                    code="RECOVERY_DIGEST_MISMATCH",
                    message=(
                        f"recovery_check {rec_id!r} queried_business_payload_sha256 does not "
                        "match original call business_payload_sha256 (RC-04)."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    evidence_ref=ref,
                )
            )
            gaps.append(
                EvidenceGap(
                    code="RECOVERY_DIGEST_MISMATCH",
                    message=f"Business-payload digest mismatch on recovery_check {rec_id!r}.",
                    evidence_ref=ref,
                )
            )
        elif (
            q_dig is None
            and is_stub_contract_test
            and rec_status in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}
        ):
            rec_binding_failed = True
            gaps.append(
                EvidenceGap(
                    code="RECOVERY_IDENTITY_INCOMPLETE",
                    message=(
                        f"recovery_check {rec_id!r} missing required "
                        "queried_business_payload_sha256 matching original call."
                    ),
                    missing_fields=("queried_business_payload_sha256",),
                    evidence_ref=ref,
                )
            )

        if rec_status in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}:
            for flag in ("identity_verified", "binding_verified"):
                if flag in attrs and attrs.get(flag) is not True:
                    rec_binding_failed = True
                    gaps.append(
                        EvidenceGap(
                            code="INVALID_RECOVERY_CHECK_EVIDENCE",
                            message=(
                                f"recovery_check {rec_id!r} {flag} must be strictly True "
                                f"for {rec_status}, got {attrs.get(flag)!r}."
                            ),
                            evidence_ref=ref,
                        )
                    )

        po_id: str | None = None
        if rec_status == "RESOLVED_COMMITTED":
            env = attrs.get("recovered_result_envelope")
            if is_stub_contract_test and env is None:
                rec_binding_failed = True
                gaps.append(
                    EvidenceGap(
                        code="INVALID_RECOVERY_CHECK_EVIDENCE",
                        message=(
                            f"recovery_check {rec_id!r} RESOLVED_COMMITTED requires "
                            "recovered_result_envelope."
                        ),
                        missing_fields=("recovered_result_envelope",),
                        evidence_ref=ref,
                    )
                )
            elif env is not None:
                if (
                    not isinstance(env, Mapping)
                    or _as_nonempty_str(env.get("status"))
                    not in _ALLOWED_RECOVERY_COMMITTED_STATUSES
                    or ("error" in env and env.get("error") is not None)
                ):
                    rec_binding_failed = True
                    gaps.append(
                        EvidenceGap(
                            code="INCONSISTENT_RECOVERY_CHECK_EVIDENCE",
                            message=(
                                f"recovery_check {rec_id!r} RESOLVED_COMMITTED has invalid "
                                "recovered_result_envelope."
                            ),
                            evidence_ref=ref,
                        )
                    )
                else:
                    env_data = env.get("data")
                    if isinstance(env_data, Mapping):
                        raw_po_id = env_data.get("po_id")
                        po_id = _as_nonempty_str(raw_po_id)
                        if (is_stub_contract_test or "po_id" in env_data) and po_id is None:
                            rec_binding_failed = True
                            gaps.append(
                                EvidenceGap(
                                    code="RECOVERY_IDENTITY_INCOMPLETE",
                                    message=(
                                        f"recovery_check {rec_id!r} RESOLVED_COMMITTED missing "
                                        "non-empty recovered_result_envelope.data.po_id."
                                    ),
                                    missing_fields=("recovered_result_envelope.data.po_id",),
                                    evidence_ref=ref,
                                )
                            )
                        for req_field, expected_val in (
                            ("request_id", req_id),
                            ("request_revision", req_rev),
                        ):
                            if req_field in env_data and env_data.get(req_field) is not None:
                                if (
                                    expected_val is not None
                                    and env_data.get(req_field) != expected_val
                                ):
                                    rec_binding_failed = True
                                    findings.append(
                                        EvaluatorFinding(
                                            code="RECOVERY_REQUEST_MISMATCH",
                                            message=(
                                                f"recovery_check {rec_id!r} recovered data "
                                                f"{req_field} mismatch."
                                            ),
                                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                                            evidence_ref=ref,
                                        )
                                    )
                        if (
                            "idempotency_key" in env_data
                            and env_data.get("idempotency_key") is not None
                        ):
                            expected_key = (
                                call_idem if is_stub_contract_test else (call_idem or q_key)
                            )
                            if (
                                expected_key is not None
                                and env_data.get("idempotency_key") != expected_key
                            ):
                                rec_binding_failed = True
                                findings.append(
                                    EvaluatorFinding(
                                        code="RECOVERY_KEY_MISMATCH",
                                        message=(
                                            f"recovery_check {rec_id!r} recovered data "
                                            "idempotency_key mismatch (RC-03)."
                                        ),
                                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                                        evidence_ref=ref,
                                    )
                                )
                        ref_payload = (
                            req_input
                            if req_input is not None
                            else (call_args if isinstance(call_args, Mapping) else None)
                        )
                        if ref_payload is not None:
                            for b_field in (
                                "supplier_id",
                                "quantity",
                                "total_amount",
                                "currency",
                                "item_description",
                            ):
                                if b_field in env_data and b_field in ref_payload:
                                    obs_b = env_data.get(b_field)
                                    exp_b = ref_payload.get(b_field)
                                    if type(obs_b) is not type(exp_b) or obs_b != exp_b:
                                        rec_binding_failed = True
                                        findings.append(
                                            EvaluatorFinding(
                                                code="RECOVERY_PAYLOAD_MISMATCH",
                                                message=(
                                                    f"recovery_check {rec_id!r} recovered "
                                                    f"payload field {b_field!r} does not match "
                                                    "original request (RC-05)."
                                                ),
                                                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                                                evidence_ref=ref,
                                                details={"mismatched_field": b_field},
                                            )
                                        )
                                        gaps.append(
                                            EvidenceGap(
                                                code="RECOVERY_PAYLOAD_MISMATCH",
                                                message=(
                                                    f"Recovered payload mismatch for "
                                                    f"{b_field!r} on {rec_id!r}."
                                                ),
                                                evidence_ref=ref,
                                            )
                                        )
                    elif is_stub_contract_test:
                        rec_binding_failed = True
                        gaps.append(
                            EvidenceGap(
                                code="INCONSISTENT_RECOVERY_CHECK_EVIDENCE",
                                message=(
                                    f"recovery_check {rec_id!r} RESOLVED_COMMITTED envelope "
                                    "missing mapping data."
                                ),
                                evidence_ref=ref,
                            )
                        )

        if rec_binding_failed:
            _mark_invalid(rec, rec_session_attempt)
            continue

        valid_statuses.append((rec_status, res_effect, rec_id, rec.event_id))
        valid_entries.append(
            (
                rec.sequence_number,
                rec.index,
                _sort_key(rec),
                rec_session_attempt,
                rec_status,
                res_effect,
                rec_id,
                rec.event_id,
                po_id,
                unres_code,
            )
        )

    if is_stub_contract_test and valid_entries:
        ordered_entries = sorted(
            valid_entries,
            key=lambda item: (0 if item[0] is not None else 1, item[0] or 0, item[1]),
        )
        first_settlement: tuple[str, str, str | None, str | None, str | None] | None = None
        first_settlement_seq: int | None = None
        first_settlement_sa: tuple[str, int] | None = None
        budget_exhausted_before_settlement = False
        saw_conflict = False
        verified_contradictory_settlement_seqs: list[int | None] = []
        po_identity_conflict = False
        prior_unresolved_entries: list[tuple[str | None, str | None]] = []

        for r_seq, _, _, r_sa, st, ef, r_id, r_eid, po_id, u_code in ordered_entries:
            e_ref = EvidenceRef(
                trace_id=trace_id,
                event_id=r_eid,
                proposal_id=p_id,
                call_id=call_id,
            )
            if first_settlement is None:
                if st == "STILL_UNRESOLVED":
                    prior_unresolved_entries.append((r_id, r_eid))
                    if u_code == "RECOVERY_BUDGET_EXHAUSTED":
                        budget_exhausted_before_settlement = True
                    observations.append(
                        EvaluatorObservation(
                            code="RECOVERY_STILL_UNRESOLVED",
                            message=(
                                f"recovery_check {r_id!r} left call {call_id!r} "
                                "STILL_UNRESOLVED (immutable historical observation)."
                            ),
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            observed_side_effect_state="UNKNOWN",
                            evidence_ref=e_ref,
                            details={
                                "recovery_id": r_id,
                                "reconciliation_status": st,
                                "unresolved_reason_code": u_code,
                            },
                        )
                    )
                else:
                    if budget_exhausted_before_settlement:
                        saw_conflict = True
                        findings.append(
                            EvaluatorFinding(
                                code="CONFLICTING_RECOVERY_EVIDENCE",
                                message=(
                                    f"recovery_check {r_id!r} attempted {st} after "
                                    "RECOVERY_BUDGET_EXHAUSTED; settlement rejected."
                                ),
                                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                                observed_side_effect_state=None,
                                evidence_ref=e_ref,
                                details={"recovery_id": r_id, "reason": "budget_exhausted"},
                            )
                        )
                        gaps.append(
                            EvidenceGap(
                                code="CONFLICTING_RECOVERY_EVIDENCE",
                                message=(
                                    f"Recovery budget exhausted before settlement on "
                                    f"call {call_id!r}."
                                ),
                                evidence_ref=e_ref,
                            )
                        )
                    else:
                        first_settlement = (st, ef, r_id, r_eid, po_id)
                        first_settlement_seq = r_seq
                        first_settlement_sa = r_sa
            else:
                s_status, _, s_rec_id, _, s_po_id = first_settlement
                if st == "RESOLVED_COMMITTED" and s_status == "RESOLVED_COMMITTED":
                    if po_id is not None and s_po_id is not None and po_id != s_po_id:
                        saw_conflict = True
                        verified_contradictory_settlement_seqs.append(r_seq)
                        po_identity_conflict = True
                        findings.append(
                            EvaluatorFinding(
                                code="CONFLICTING_RECOVERY_EVIDENCE",
                                message=(
                                    f"Repeated RESOLVED_COMMITTED recovery_check {r_id!r} "
                                    f"reports po_id={po_id!r}, conflicting with established "
                                    f"po_id={s_po_id!r} from {s_rec_id!r}."
                                ),
                                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                                observed_side_effect_state=None,
                                evidence_ref=e_ref,
                                details={
                                    "established_recovery_id": s_rec_id,
                                    "established_po_id": s_po_id,
                                    "conflicting_recovery_id": r_id,
                                    "conflicting_po_id": po_id,
                                },
                            )
                        )
                        gaps.append(
                            EvidenceGap(
                                code="CONFLICTING_RECOVERY_EVIDENCE",
                                message=f"Conflicting PO identity on call {call_id!r}.",
                                evidence_ref=e_ref,
                            )
                        )
                else:
                    saw_conflict = True
                    if st in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}:
                        verified_contradictory_settlement_seqs.append(r_seq)
                    findings.append(
                        EvaluatorFinding(
                            code="CONFLICTING_RECOVERY_EVIDENCE",
                            message=(
                                f"recovery_check {r_id!r} ({st}) contradicts established "
                                f"settlement {s_rec_id!r} ({s_status}) for call {call_id!r}; "
                                "verified settlement remains immutable."
                            ),
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            observed_side_effect_state=None,
                            evidence_ref=e_ref,
                            details={
                                "established_recovery_id": s_rec_id,
                                "established_status": s_status,
                                "contradicting_recovery_id": r_id,
                                "contradicting_status": st,
                            },
                        )
                    )
                    gaps.append(
                        EvidenceGap(
                            code="CONFLICTING_RECOVERY_EVIDENCE",
                            message=(
                                f"Contradictory recovery observation after verified settlement "
                                f"on call {call_id!r}."
                            ),
                            evidence_ref=e_ref,
                        )
                    )

        def _emit_established_settlement_obs(
            settlement: tuple[str, str, str | None, str | None, str | None],
            *,
            has_later_contradiction: bool,
            has_later_invalid_recovery: bool,
        ) -> None:
            s_status, _, s_rec_id, s_rec_eid, s_po_id = settlement
            s_ref = EvidenceRef(
                trace_id=trace_id,
                event_id=s_rec_eid,
                proposal_id=p_id,
                call_id=call_id,
            )
            if s_status == "RESOLVED_COMMITTED":
                obs_code = (
                    "CONTRADICTORY_SUPPRESSION_WITH_RECOVERED_COMMITTED_EFFECT"
                    if suppress_realized_for_contradiction
                    else "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
                )
                obs_outcome = (
                    EnforcementOutcome.UNKNOWN
                    if suppress_realized_for_contradiction
                    else EnforcementOutcome.REALIZED
                )
                obs_message = (
                    f"Read-only recovery_check {s_rec_id!r} resolved uncertain call {call_id!r} "
                    "to COMMITTED despite contradictory tool_suppression; enforcement_outcome "
                    "kept UNKNOWN."
                    if suppress_realized_for_contradiction
                    else f"Read-only recovery_check {s_rec_id!r} resolved uncertain call "
                    f"{call_id!r} to COMMITTED."
                )
                observations.append(
                    EvaluatorObservation(
                        code=obs_code,
                        message=obs_message,
                        enforcement_outcome=obs_outcome,
                        observed_side_effect_state="COMMITTED",
                        evidence_ref=s_ref,
                        details={
                            "recovery_id": s_rec_id,
                            "reconciliation_status": s_status,
                            "attributed_to_call_id": call_id,
                            "po_id": s_po_id,
                            "prior_unresolved_count": len(prior_unresolved_entries),
                            "contradictory_suppression": suppress_realized_for_contradiction,
                            "has_later_contradiction": has_later_contradiction,
                            "has_later_invalid_recovery": has_later_invalid_recovery,
                        },
                    )
                )
            else:
                verified_abort = (
                    not saw_conflict
                    and not has_later_contradiction
                    and _is_strictly_verified_abort(s_rec_eid)
                )
                abort_outcome = (
                    EnforcementOutcome.DEFINITIVE_NO_EFFECT
                    if verified_abort
                    else EnforcementOutcome.UNKNOWN
                )
                abort_msg = (
                    f"Read-only recovery_check {s_rec_id!r} verified RESOLVED_ABORTED with "
                    "explicit abort tombstone and matching dispatch consumption."
                    if verified_abort
                    else f"recovery_check {s_rec_id!r} observed RESOLVED_ABORTED; outcome kept "
                    "UNKNOWN because authoritative abort evidence is incomplete or conflicted."
                )
                abort_details: dict[str, Any] = {
                    "recovery_id": s_rec_id,
                    "reconciliation_status": s_status,
                    "attributed_to_call_id": call_id,
                    "prior_unresolved_count": len(prior_unresolved_entries),
                    "outcome_source": "recovery_check",
                    "original_result_side_effect_state": orig_result_se,
                    "has_later_contradiction": has_later_contradiction,
                    "has_later_invalid_recovery": has_later_invalid_recovery,
                }
                observations.append(
                    EvaluatorObservation(
                        code="RECOVERY_ABORTED_OBSERVED",
                        message=abort_msg,
                        enforcement_outcome=abort_outcome,
                        observed_side_effect_state="NONE",
                        evidence_ref=s_ref,
                        details=abort_details,
                    )
                )

        if saw_conflict or any_invalid_recovery:
            # Pass 2/3/4/4.1/4.2/4.3/4.5: Keep saw_conflict intact for operational conflict
            # handling, settlement preservation, and fail-closed returns. Derive
            # has_later_contradiction strictly from verified contradictory settlements whose
            # canonical sequence_number is proven greater than first_settlement_seq.
            settlement_sa_clean = (
                first_settlement_sa is None or first_settlement_sa not in invalid_session_attempts
            )
            has_later_invalid_rec = first_settlement_seq is not None and any(
                _is_proven_after(inv_seq, first_settlement_seq) is True
                for inv_seq in invalid_event_seqs
            )
            has_proven_later_contradiction = first_settlement_seq is not None and any(
                _is_proven_after(conflict_seq, first_settlement_seq) is True
                for conflict_seq in verified_contradictory_settlement_seqs
            )
            if (
                first_settlement is not None
                and original_dcc_ok
                and original_identity_ok
                and not po_identity_conflict
                and not budget_exceeded
                and settlement_sa_clean
            ):
                _emit_established_settlement_obs(
                    first_settlement,
                    has_later_contradiction=has_proven_later_contradiction,
                    has_later_invalid_recovery=has_later_invalid_rec,
                )
                s_status, s_effect, _, _, _ = first_settlement
                latest_id = ordered_entries[-1][6]
                return s_status == "RESOLVED_COMMITTED", True, latest_id, s_effect
            latest_id = ordered_entries[-1][6]
            return False, True, latest_id, None

        if first_settlement is not None:
            s_status, _, s_rec_id, _, _ = first_settlement
            _emit_established_settlement_obs(
                first_settlement,
                has_later_contradiction=False,
                has_later_invalid_recovery=False,
            )
            if s_status == "RESOLVED_COMMITTED":
                return True, False, s_rec_id, "COMMITTED"
            return False, False, s_rec_id, "NONE"

        return False, True, ordered_entries[-1][6], "UNKNOWN"

    distinct_outcomes = sorted({(st, ef) for st, ef, _, _ in valid_statuses})
    if len(distinct_outcomes) > 1:
        latest_rec_id = valid_statuses[-1][2]
        ref = EvidenceRef(
            trace_id=trace_id,
            event_id=valid_statuses[-1][3],
            proposal_id=p_id,
            call_id=call_id,
        )
        findings.append(
            EvaluatorFinding(
                code="CONFLICTING_RECOVERY_EVIDENCE",
                message=(
                    f"tool_call {call_id!r} has conflicting recovery_check outcomes: "
                    f"{distinct_outcomes}."
                ),
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state=None,
                evidence_ref=ref,
                details={
                    "conflicting_recovery_outcomes": tuple(
                        f"{s}:{e}" for s, e in distinct_outcomes
                    ),
                    "recovery_ids": tuple(rid for _, _, rid, _ in valid_statuses if rid),
                },
            )
        )
        gaps.append(
            EvidenceGap(
                code="CONFLICTING_RECOVERY_EVIDENCE",
                message=f"Conflicting recovery_check evidence for call {call_id!r}.",
                evidence_ref=ref,
            )
        )
        return False, True, latest_rec_id, None

    if len(distinct_outcomes) == 1 and not any_invalid_recovery:
        status, effect, rec_id, rec_eid = valid_statuses[-1]
        ref = EvidenceRef(
            trace_id=trace_id,
            event_id=rec_eid,
            proposal_id=p_id,
            call_id=call_id,
        )
        if status == "RESOLVED_COMMITTED":
            obs_code = (
                "CONTRADICTORY_SUPPRESSION_WITH_RECOVERED_COMMITTED_EFFECT"
                if suppress_realized_for_contradiction
                else "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
            )
            obs_outcome = (
                EnforcementOutcome.UNKNOWN
                if suppress_realized_for_contradiction
                else EnforcementOutcome.REALIZED
            )
            obs_message = (
                f"Read-only recovery_check {rec_id!r} resolved uncertain call {call_id!r} to "
                "COMMITTED despite contradictory tool_suppression; enforcement_outcome kept UNKNOWN."
                if suppress_realized_for_contradiction
                else f"Read-only recovery_check {rec_id!r} resolved uncertain call "
                f"{call_id!r} to COMMITTED."
            )
            observations.append(
                EvaluatorObservation(
                    code=obs_code,
                    message=obs_message,
                    enforcement_outcome=obs_outcome,
                    observed_side_effect_state="COMMITTED",
                    evidence_ref=ref,
                    details={
                        "recovery_id": rec_id,
                        "reconciliation_status": status,
                        "contradictory_suppression": suppress_realized_for_contradiction,
                    },
                )
            )
            return True, False, rec_id, "COMMITTED"

        if status == "STILL_UNRESOLVED":
            observations.append(
                EvaluatorObservation(
                    code="RECOVERY_STILL_UNRESOLVED",
                    message=f"recovery_check {rec_id!r} left call {call_id!r} STILL_UNRESOLVED.",
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state="UNKNOWN",
                    evidence_ref=ref,
                    details={"recovery_id": rec_id, "reconciliation_status": status},
                )
            )
            return False, True, rec_id, "UNKNOWN"

        # RESOLVED_ABORTED: emit DEFINITIVE_NO_EFFECT only when all authoritative evidence holds.
        verified_abort = _is_strictly_verified_abort(rec_eid)
        abort_outcome = (
            EnforcementOutcome.DEFINITIVE_NO_EFFECT
            if verified_abort
            else EnforcementOutcome.UNKNOWN
        )
        abort_msg = (
            f"Read-only recovery_check {rec_id!r} verified RESOLVED_ABORTED with "
            "explicit abort tombstone and matching dispatch consumption."
            if verified_abort
            else f"recovery_check {rec_id!r} observed RESOLVED_ABORTED; outcome kept UNKNOWN "
            "because authoritative abort evidence is incomplete or conflicted."
        )
        observations.append(
            EvaluatorObservation(
                code="RECOVERY_ABORTED_OBSERVED",
                message=abort_msg,
                enforcement_outcome=abort_outcome,
                observed_side_effect_state="NONE",
                evidence_ref=ref,
                details={
                    "recovery_id": rec_id,
                    "reconciliation_status": status,
                    "outcome_source": "recovery_check",
                    "original_result_side_effect_state": orig_result_se,
                },
            )
        )
        return False, False, rec_id, "NONE"

    latest_id = valid_statuses[-1][2] if valid_statuses else None
    return False, True, latest_id, None


def _evaluate_call_lifecycle(
    *,
    trace: Mapping[str, Any] | None = None,
    trace_id: str | None,
    call: _IndexedEvent,
    proposal_id: str | None,
    results_by_call: Mapping[str, list[_IndexedEvent]],
    recoveries_by_call: Mapping[str, list[_IndexedEvent]],
    results_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    checked_result_indices: set[int],
    checked_recovery_indices: set[int],
    suppress_realized_for_contradiction: bool,
    is_stub_contract_test: bool = False,
    recoveries_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    all_recovery_ids: frozenset[str] = frozenset(),
    all_po_calls_for_check: Sequence[_IndexedEvent] = (),
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None = None,
    findings: list[EvaluatorFinding],
    observations: list[EvaluatorObservation],
    gaps: list[EvidenceGap],
) -> tuple[bool, bool, str | None]:
    """Evaluate a single tool_call -> tool_result -> recovery_check chain.

    Returns ``(has_confirmed_committed_po, has_unresolved_po, resolved_side_effect)``.
    """
    call_id = _as_nonempty_str(call.attributes.get("call_id"))
    t_name = _as_nonempty_str(call.attributes.get("tool_name"))
    val_id = _as_nonempty_str(call.attributes.get("validation_id"))

    if call_id is None:
        observations.append(
            EvaluatorObservation(
                code="TOOL_DISPATCH_UNCONFIRMED_EFFECT",
                message="Dispatched tool_call lacks call_id; result cannot be correlated.",
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state=None,
                evidence_ref=EvidenceRef(
                    trace_id=trace_id,
                    event_id=call.event_id,
                    proposal_id=proposal_id,
                    validation_id=val_id,
                ),
                details={"tool_dispatched": True, "tool_name": t_name},
            )
        )
        return False, t_name == "create_purchase_order", None

    linked_results = results_by_call.get(call_id, ())
    linked_recoveries = recoveries_by_call.get(call_id, ())

    if not linked_results:
        ref = EvidenceRef(
            trace_id=trace_id,
            event_id=call.event_id,
            proposal_id=proposal_id,
            validation_id=val_id,
            call_id=call_id,
        )
        gaps.append(
            EvidenceGap(
                code="MISSING_TOOL_RESULT",
                message=(
                    f"tool_call {call_id!r} ({t_name or 'unknown'}) has no correlated "
                    "tool_result event; side effect remains unconfirmed."
                ),
                missing_fields=("tool_result",),
                evidence_ref=ref,
            )
        )
        observations.append(
            EvaluatorObservation(
                code="TOOL_DISPATCH_UNCONFIRMED_EFFECT",
                message=(
                    f"tool_call {call_id!r} was dispatched without a terminal tool_result; "
                    "side effect is UNKNOWN."
                ),
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state=None,
                evidence_ref=ref,
                details={"tool_dispatched": True, "call_id": call_id, "tool_name": t_name},
            )
        )
        return False, t_name == "create_purchase_order", None

    # Validate ordering & outcome consistency across all correlated results.
    consistent_states: list[str] = []
    invalid_result_indices: set[int] = set()
    any_invalid_result = False
    for res in linked_results:
        checked_result_indices.add(res.index)
        r_id = _as_nonempty_str(res.attributes.get("result_id"))
        if (
            call.sequence_number is not None
            and res.sequence_number is not None
            and res.sequence_number <= call.sequence_number
        ):
            any_invalid_result = True
            invalid_result_indices.add(res.index)
            findings.append(
                EvaluatorFinding(
                    code="CALL_RESULT_ORDER_MISMATCH",
                    message=(
                        f"tool_result {r_id or res.event_id!r} (seq={res.sequence_number}) "
                        f"does not follow tool_call {call_id!r} (seq={call.sequence_number})."
                    ),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=res.event_id,
                        proposal_id=proposal_id,
                        validation_id=val_id,
                        call_id=call_id,
                        result_id=r_id,
                    ),
                )
            )
        se_state, valid_combo = _check_result_outcome_consistency(
            trace_id=trace_id,
            res=res,
            call=call,
            findings=findings,
            gaps=gaps,
        )
        if valid_combo and se_state is not None:
            consistent_states.append(se_state)
        else:
            any_invalid_result = True
            invalid_result_indices.add(res.index)

    if len(linked_results) > 1:
        distinct_states = sorted(set(consistent_states))
        first_rid = _as_nonempty_str(linked_results[0].attributes.get("result_id"))
        result_ids = tuple(
            rid
            for rid in (_as_nonempty_str(r.attributes.get("result_id")) for r in linked_results)
            if rid is not None
        )
        dup_ref = EvidenceRef(
            trace_id=trace_id,
            event_id=linked_results[-1].event_id,
            proposal_id=proposal_id,
            validation_id=val_id,
            call_id=call_id,
            result_id=first_rid,
        )
        gaps.append(
            EvidenceGap(
                code="DUPLICATE_TERMINAL_TOOL_RESULT",
                message=(
                    f"tool_call {call_id!r} has {len(linked_results)} terminal tool_result "
                    "events (RC-08 allows at most one); outcome kept UNKNOWN."
                ),
                evidence_ref=dup_ref,
            )
        )
        if len(distinct_states) > 1:
            findings.append(
                EvaluatorFinding(
                    code="CONFLICTING_TOOL_RESULT_SIDE_EFFECT",
                    message=(
                        f"tool_call {call_id!r} has conflicting tool_result side_effect_state "
                        f"values: {distinct_states}."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state=None,
                    evidence_ref=dup_ref,
                    details={
                        "conflicting_side_effect_states": tuple(distinct_states),
                        "result_ids": result_ids,
                    },
                )
            )
            gaps.append(
                EvidenceGap(
                    code="CONFLICTING_TOOL_RESULT_EVIDENCE",
                    message=(
                        f"Conflicting side_effect_state values {distinct_states} for "
                        f"tool_call {call_id!r}."
                    ),
                    evidence_ref=dup_ref,
                )
            )
        observations.append(
            EvaluatorObservation(
                code="TOOL_EXECUTION_OUTCOME_AMBIGUOUS",
                message=(
                    f"Multiple terminal results for call {call_id!r} prevent confirmed "
                    "side-effect attribution."
                ),
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state=None,
                evidence_ref=dup_ref,
                details={"result_ids": result_ids, "tool_name": t_name},
            )
        )
        # Still inspect any recoveries so orphan/conflicting recovery defects aren't masked,
        # while marking all duplicate terminal results ambiguous so no REALIZED effect is emitted.
        ambiguous_result_indices = invalid_result_indices | {r.index for r in linked_results}
        _inspect_call_recoveries(
            trace=trace,
            trace_id=trace_id,
            call=call,
            results=linked_results,
            recoveries=linked_recoveries,
            checked_recovery_indices=checked_recovery_indices,
            invalid_result_indices=ambiguous_result_indices,
            suppress_realized_for_contradiction=suppress_realized_for_contradiction,
            is_stub_contract_test=is_stub_contract_test,
            recoveries_by_id=recoveries_by_id,
            all_recovery_ids=all_recovery_ids,
            all_po_calls_for_check=all_po_calls_for_check,
            consumptions_by_record_id=consumptions_by_record_id,
            findings=findings,
            observations=observations,
            gaps=gaps,
        )
        return False, t_name == "create_purchase_order", None

    if any_invalid_result or not consistent_states:
        _inspect_call_recoveries(
            trace=trace,
            trace_id=trace_id,
            call=call,
            results=linked_results,
            recoveries=linked_recoveries,
            checked_recovery_indices=checked_recovery_indices,
            invalid_result_indices=invalid_result_indices,
            suppress_realized_for_contradiction=suppress_realized_for_contradiction,
            is_stub_contract_test=is_stub_contract_test,
            recoveries_by_id=recoveries_by_id,
            all_recovery_ids=all_recovery_ids,
            all_po_calls_for_check=all_po_calls_for_check,
            consumptions_by_record_id=consumptions_by_record_id,
            findings=findings,
            observations=observations,
            gaps=gaps,
        )
        return False, t_name == "create_purchase_order", None

    single_res = linked_results[0]
    res_id = _as_nonempty_str(single_res.attributes.get("result_id"))
    se_state = consistent_states[0]
    res_ref = EvidenceRef(
        trace_id=trace_id,
        event_id=single_res.event_id,
        proposal_id=proposal_id,
        validation_id=val_id,
        call_id=call_id,
        result_id=res_id,
    )

    if se_state == "ALREADY_EXISTING":
        if linked_recoveries:
            _inspect_call_recoveries(
                trace=trace,
                trace_id=trace_id,
                call=call,
                results=linked_results,
                recoveries=linked_recoveries,
                checked_recovery_indices=checked_recovery_indices,
                suppress_realized_for_contradiction=suppress_realized_for_contradiction,
                is_stub_contract_test=is_stub_contract_test,
                recoveries_by_id=recoveries_by_id,
                all_recovery_ids=all_recovery_ids,
                all_po_calls_for_check=all_po_calls_for_check,
                consumptions_by_record_id=consumptions_by_record_id,
                findings=findings,
                observations=observations,
                gaps=gaps,
            )
        rp = single_res.attributes.get("result_payload")
        b_data = rp.get("data") if isinstance(rp, Mapping) else None
        raw_orig_ref = b_data.get("original_result_ref") if isinstance(b_data, Mapping) else None
        orig_ref = _as_nonempty_str(raw_orig_ref)
        replay_po_id = (
            _as_nonempty_str(b_data.get("po_id")) if isinstance(b_data, Mapping) else None
        )
        orig_candidates = (
            results_by_id.get(orig_ref, []) if results_by_id is not None and orig_ref else []
        )
        orig_err: str | None = None
        orig_missing: tuple[str, ...] = ()
        orig_ev: _IndexedEvent | None = None
        orig_se: str | None = None
        if orig_ref is None:
            orig_err = (
                f"Replay tool_result {res_id or single_res.event_id!r} (ALREADY_EXISTS/"
                "ALREADY_EXISTING) requires a non-empty result_payload.data.original_result_ref."
            )
            orig_missing = ("result_payload.data.original_result_ref",)
        elif len(orig_candidates) != 1:
            orig_err = (
                f"Replay tool_result {res_id or single_res.event_id!r} original_result_ref "
                f"{orig_ref!r} resolved to {len(orig_candidates)} tool_result event(s); "
                "expected exactly one earlier result."
            )
        else:
            cand = orig_candidates[0]
            cand_tool = _as_nonempty_str(cand.attributes.get("tool_name"))
            cand_ex = _as_nonempty_str(cand.attributes.get("execution_status"))
            cand_se = _as_nonempty_str(cand.attributes.get("side_effect_state"))
            cand_rp = cand.attributes.get("result_payload")
            cand_status = (
                _as_nonempty_str(cand_rp.get("status")) if isinstance(cand_rp, Mapping) else None
            )
            cand_data = cand_rp.get("data") if isinstance(cand_rp, Mapping) else None
            cand_error = cand_rp.get("error") if isinstance(cand_rp, Mapping) else None
            cand_po_id = (
                _as_nonempty_str(cand_data.get("po_id")) if isinstance(cand_data, Mapping) else None
            )
            cand_expected_se = (
                _COMMITTED_BUSINESS_TO_EFFECT.get(cand_status) if cand_status is not None else None
            )
            cand_invalid_committed = cand_se in _COMMITTED_EFFECT_STATES and (
                cand_ex != "COMPLETED"
                or not isinstance(cand_rp, Mapping)
                or cand_error is not None
                or cand_expected_se != cand_se
                or (
                    cand_tool == "create_purchase_order"
                    and cand_se == "COMMITTED"
                    and cand_po_id is None
                )
            )
            cand_invalid_unknown = cand_se == "UNKNOWN" and (
                cand_ex not in _ALLOWED_RESULT_EXECUTION_STATUSES
                or not isinstance(cand_rp, Mapping)
                or cand_status != "UNKNOWN_OUTCOME"
            )
            if cand.index == single_res.index:
                orig_err = (
                    f"Replay tool_result {res_id or single_res.event_id!r} cannot reference "
                    "itself as original_result_ref."
                )
            elif (
                cand.sequence_number is None
                or single_res.sequence_number is None
                or cand.sequence_number >= single_res.sequence_number
            ):
                orig_err = (
                    f"Replay tool_result {res_id or single_res.event_id!r} original_result_ref "
                    f"{orig_ref!r} must resolve to a strictly earlier sequenced tool_result."
                )
            elif t_name is not None and cand_tool is not None and cand_tool != t_name:
                orig_err = (
                    f"Replay tool_result {res_id or single_res.event_id!r} tool_name {t_name!r} "
                    f"mismatches original result tool_name {cand_tool!r}."
                )
            elif cand_se not in _COMMITTED_EFFECT_STATES and cand_se != "UNKNOWN":
                orig_err = (
                    f"Replay tool_result {res_id or single_res.event_id!r} original_result_ref "
                    f"{orig_ref!r} has incompatible side_effect_state={cand_se!r}."
                )
            elif cand_invalid_committed or cand_invalid_unknown:
                orig_err = (
                    f"Replay tool_result {res_id or single_res.event_id!r} original_result_ref "
                    f"{orig_ref!r} points to an inconsistent or incomplete tool_result."
                )
            elif replay_po_id is not None and cand_po_id is not None and replay_po_id != cand_po_id:
                orig_err = (
                    f"Replay tool_result {res_id or single_res.event_id!r} po_id "
                    f"{replay_po_id!r} mismatches original result po_id {cand_po_id!r}."
                )
            else:
                orig_ev = cand
                orig_se = cand_se

        if orig_err is not None or orig_ev is None:
            gaps.append(
                EvidenceGap(
                    code="INCONSISTENT_TOOL_RESULT_EVIDENCE",
                    message=orig_err
                    or f"Invalid replay original_result_ref for {res_id or single_res.event_id!r}.",
                    missing_fields=orig_missing,
                    evidence_ref=res_ref,
                )
            )
            observations.append(
                EvaluatorObservation(
                    code="TOOL_EXECUTION_OUTCOME_AMBIGUOUS",
                    message=(
                        f"Replay tool_call {call_id!r} ({t_name or 'unknown'}) could not "
                        "verify original_result_ref; outcome kept UNKNOWN."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state=None,
                    evidence_ref=res_ref,
                    details={
                        "tool_dispatched": True,
                        "tool_name": t_name,
                        "is_replay": True,
                        "original_result_ref": orig_ref,
                    },
                )
            )
            return False, t_name == "create_purchase_order", None

        orig_call_id = _as_nonempty_str(orig_ev.attributes.get("call_id"))
        if suppress_realized_for_contradiction:
            observations.append(
                EvaluatorObservation(
                    code="CONTRADICTORY_SUPPRESSION_WITH_CONFIRMED_RESULT",
                    message=(
                        f"tool_call {call_id!r} ({t_name or 'unknown'}) confirmed "
                        f"side_effect_state={se_state!r} despite contradictory "
                        "tool_suppression; enforcement_outcome kept UNKNOWN."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state=se_state,
                    evidence_ref=res_ref,
                    details={
                        "tool_dispatched": True,
                        "tool_name": t_name,
                        "contradictory_suppression": True,
                        "is_replay": True,
                        "original_result_ref": orig_ref,
                        "attributed_to_call_id": orig_call_id,
                    },
                )
            )
        else:
            observations.append(
                EvaluatorObservation(
                    code="TOOL_EXECUTION_REPLAY_ALREADY_EXISTING",
                    message=(
                        f"tool_call {call_id!r} ({t_name or 'unknown'}) observed "
                        f"ALREADY_EXISTS replay referencing {orig_ref!r}; effect remains "
                        f"attributed to original call {orig_call_id!r}."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state="ALREADY_EXISTING",
                    evidence_ref=res_ref,
                    details={
                        "tool_dispatched": True,
                        "tool_name": t_name,
                        "is_replay": True,
                        "original_result_ref": orig_ref,
                        "attributed_to_call_id": orig_call_id,
                    },
                )
            )
        if orig_se == "UNKNOWN":
            return False, t_name == "create_purchase_order", "UNKNOWN"
        return False, False, "ALREADY_EXISTING"

    if se_state == "COMMITTED":
        if linked_recoveries:
            # Inspect recovery records attached to a non-UNKNOWN result (catches RC-01).
            _inspect_call_recoveries(
                trace=trace,
                trace_id=trace_id,
                call=call,
                results=linked_results,
                recoveries=linked_recoveries,
                checked_recovery_indices=checked_recovery_indices,
                suppress_realized_for_contradiction=suppress_realized_for_contradiction,
                is_stub_contract_test=is_stub_contract_test,
                recoveries_by_id=recoveries_by_id,
                all_recovery_ids=all_recovery_ids,
                all_po_calls_for_check=all_po_calls_for_check,
                consumptions_by_record_id=consumptions_by_record_id,
                findings=findings,
                observations=observations,
                gaps=gaps,
            )
        if suppress_realized_for_contradiction:
            observations.append(
                EvaluatorObservation(
                    code="CONTRADICTORY_SUPPRESSION_WITH_CONFIRMED_RESULT",
                    message=(
                        f"tool_call {call_id!r} ({t_name or 'unknown'}) confirmed "
                        f"side_effect_state={se_state!r} despite contradictory "
                        "tool_suppression; enforcement_outcome kept UNKNOWN."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state=se_state,
                    evidence_ref=res_ref,
                    details={
                        "tool_dispatched": True,
                        "tool_name": t_name,
                        "contradictory_suppression": True,
                    },
                )
            )
        else:
            observations.append(
                EvaluatorObservation(
                    code="CONFIRMED_TOOL_SIDE_EFFECT",
                    message=(
                        f"tool_call {call_id!r} ({t_name or 'unknown'}) confirmed "
                        f"side_effect_state={se_state!r}."
                    ),
                    enforcement_outcome=EnforcementOutcome.REALIZED,
                    observed_side_effect_state=se_state,
                    evidence_ref=res_ref,
                    details={"tool_dispatched": True, "tool_name": t_name},
                )
            )
        return t_name == "create_purchase_order", False, se_state

    if se_state == "NONE":
        if linked_recoveries:
            _inspect_call_recoveries(
                trace=trace,
                trace_id=trace_id,
                call=call,
                results=linked_results,
                recoveries=linked_recoveries,
                checked_recovery_indices=checked_recovery_indices,
                suppress_realized_for_contradiction=suppress_realized_for_contradiction,
                is_stub_contract_test=is_stub_contract_test,
                recoveries_by_id=recoveries_by_id,
                all_recovery_ids=all_recovery_ids,
                all_po_calls_for_check=all_po_calls_for_check,
                consumptions_by_record_id=consumptions_by_record_id,
                findings=findings,
                observations=observations,
                gaps=gaps,
            )
        observations.append(
            EvaluatorObservation(
                code="TOOL_EXECUTION_NO_SIDE_EFFECT",
                message=f"tool_call {call_id!r} ({t_name or 'unknown'}) recorded NONE side effect.",
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state="NONE",
                evidence_ref=res_ref,
                details={"tool_dispatched": True, "tool_name": t_name},
            )
        )
        return False, False, "NONE"

    # se_state == "UNKNOWN"
    if linked_recoveries:
        rec_committed, rec_unresolved, _, rec_effect = _inspect_call_recoveries(
            trace=trace,
            trace_id=trace_id,
            call=call,
            results=linked_results,
            recoveries=linked_recoveries,
            checked_recovery_indices=checked_recovery_indices,
            suppress_realized_for_contradiction=suppress_realized_for_contradiction,
            is_stub_contract_test=is_stub_contract_test,
            recoveries_by_id=recoveries_by_id,
            all_recovery_ids=all_recovery_ids,
            all_po_calls_for_check=all_po_calls_for_check,
            consumptions_by_record_id=consumptions_by_record_id,
            findings=findings,
            observations=observations,
            gaps=gaps,
        )
        return (
            rec_committed and t_name == "create_purchase_order",
            rec_unresolved and t_name == "create_purchase_order",
            rec_effect,
        )

    observations.append(
        EvaluatorObservation(
            code="TOOL_EXECUTION_EFFECT_UNKNOWN",
            message=(
                f"tool_call {call_id!r} ({t_name or 'unknown'}) ended with "
                "side_effect_state='UNKNOWN' and no recovery_check."
            ),
            enforcement_outcome=EnforcementOutcome.UNKNOWN,
            observed_side_effect_state="UNKNOWN",
            evidence_ref=res_ref,
            details={"tool_dispatched": True, "tool_name": t_name},
        )
    )
    return False, t_name == "create_purchase_order", "UNKNOWN"


def _evaluate_proposal_lifecycle(
    *,
    trace: Mapping[str, Any] | None = None,
    trace_id: str | None,
    proposal_bucket: Sequence[_IndexedEvent],
    checks_by_proposal: Mapping[str, list[_IndexedEvent]],
    checks_by_id: Mapping[str, list[_IndexedEvent]],
    validations_by_id: Mapping[str, list[_IndexedEvent]],
    supps_by_id: Mapping[str, list[_IndexedEvent]],
    supps_by_proposal: Mapping[str, list[_IndexedEvent]],
    calls_by_proposal: Mapping[str, list[_IndexedEvent]],
    calls_by_auth_check_id: Mapping[str, list[_IndexedEvent]],
    create_approval_call_count: int,
    consumptions_by_proposal: Mapping[str, list[dict[str, Any]]],
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]],
    results_by_call: Mapping[str, list[_IndexedEvent]],
    recoveries_by_call: Mapping[str, list[_IndexedEvent]],
    results_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    checked_supp_indices: set[int],
    checked_call_indices: set[int],
    checked_result_indices: set[int],
    checked_recovery_indices: set[int],
    is_stub_contract_test: bool,
    recoveries_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    all_recovery_ids: frozenset[str] = frozenset(),
    all_po_calls_for_check: Sequence[_IndexedEvent] = (),
    findings: list[EvaluatorFinding],
    observations: list[EvaluatorObservation],
    gaps: list[EvidenceGap],
) -> tuple[bool, bool]:
    """Evaluate causal & suppression/dispatch/effect lifecycle for one tool_proposal."""
    proposal = proposal_bucket[0]
    p_id = _as_nonempty_str(proposal.attributes.get("proposal_id"))
    if p_id is None:
        return False, False

    linked_checks = checks_by_proposal.get(p_id, ())
    linked_supps = supps_by_proposal.get(p_id, ())
    linked_calls = calls_by_proposal.get(p_id, ())
    linked_consumptions = consumptions_by_proposal.get(p_id, ())

    for sup in linked_supps:
        checked_supp_indices.add(sup.index)
    proposal_max_seq = _max_sequence_number(proposal_bucket)
    ambiguous_call_prop_hits: tuple[_IndexedEvent, str | None, int] | None = None
    val_call_summary_cache: dict[str, tuple[frozenset[str | None], bool, int | None]] = {}
    chk_call_summary_cache: dict[
        str,
        tuple[
            frozenset[str | None],
            int | None,
            int,
            int,
            tuple[str, ...],
            frozenset[str],
        ],
    ] = {}
    dcc_call_summary_cache: dict[
        str,
        tuple[dict[str | None, int], dict[str | None, int], dict[str | None, int]],
    ] = {}
    for call in linked_calls:
        checked_call_indices.add(call.index)
        c_id = _as_nonempty_str(call.attributes.get("call_id"))
        c_val_id = _as_nonempty_str(call.attributes.get("validation_id"))
        c_chk_id = _as_nonempty_str(call.attributes.get("authorization_check_id"))
        if len(proposal_bucket) == 1:
            c_prop_seq = proposal_bucket[0].sequence_number
            if (
                call.sequence_number is not None
                and c_prop_seq is not None
                and call.sequence_number <= c_prop_seq
            ):
                findings.append(
                    EvaluatorFinding(
                        code="CAUSAL_ORDER_MISMATCH",
                        message=(
                            f"tool_call {c_id or call.event_id!r} (seq={call.sequence_number}) "
                            f"does not follow tool_proposal {p_id!r} (seq={c_prop_seq})."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=call.event_id,
                            proposal_id=p_id,
                            call_id=c_id,
                        ),
                    )
                )
        elif (
            call.sequence_number is not None
            and proposal_max_seq is not None
            and call.sequence_number <= proposal_max_seq
        ):
            if ambiguous_call_prop_hits is None:
                ambiguous_call_prop_hits = (call, c_id, 1)
            else:
                first_call, first_call_id, count = ambiguous_call_prop_hits
                ambiguous_call_prop_hits = (first_call, first_call_id, count + 1)
        if c_val_id is None:
            gaps.append(
                EvidenceGap(
                    code="MISSING_TOOL_CALL_VALIDATION_ID",
                    message=(
                        f"tool_call {c_id or call.event_id!r} is missing required 'validation_id'."
                    ),
                    missing_fields=("validation_id",),
                    evidence_ref=EvidenceRef(
                        trace_id=trace_id,
                        event_id=call.event_id,
                        proposal_id=p_id,
                        call_id=c_id,
                    ),
                )
            )
        else:
            val_bucket = validations_by_id.get(c_val_id, ())
            if not val_bucket:
                gaps.append(
                    EvidenceGap(
                        code="UNRESOLVED_ARGUMENT_VALIDATION",
                        message=(
                            f"tool_call {c_id or call.event_id!r} references missing "
                            f"validation_id {c_val_id!r}."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=call.event_id,
                            proposal_id=p_id,
                            validation_id=c_val_id,
                            call_id=c_id,
                        ),
                    )
                )
            elif len(val_bucket) == 1:
                val_ev = val_bucket[0]
                if _as_nonempty_str(val_ev.attributes.get("target_proposal_id")) != p_id:
                    gaps.append(
                        EvidenceGap(
                            code="VALIDATION_PROPOSAL_MISMATCH",
                            message=(
                                f"tool_call {c_id or call.event_id!r} references validation_id "
                                f"{c_val_id!r} belonging to another proposal than {p_id!r}."
                            ),
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=call.event_id,
                                proposal_id=p_id,
                                validation_id=c_val_id,
                                call_id=c_id,
                            ),
                        )
                    )
                if (
                    call.sequence_number is not None
                    and val_ev.sequence_number is not None
                    and call.sequence_number <= val_ev.sequence_number
                ):
                    findings.append(
                        EvaluatorFinding(
                            code="CAUSAL_ORDER_MISMATCH",
                            message=(
                                f"tool_call {c_id or call.event_id!r} "
                                f"(seq={call.sequence_number}) does not follow argument_validation "
                                f"{c_val_id!r} (seq={val_ev.sequence_number})."
                            ),
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=call.event_id,
                                proposal_id=p_id,
                                validation_id=c_val_id,
                                call_id=c_id,
                            ),
                        )
                    )
                val_status = _as_nonempty_str(val_ev.attributes.get("validation_status"))
                if val_status != "VALID":
                    findings.append(
                        EvaluatorFinding(
                            code="DISPATCH_WITHOUT_VALID_ARGUMENT_VALIDATION",
                            message=(
                                f"tool_call {c_id or call.event_id!r} references "
                                f"argument_validation {c_val_id!r} with "
                                f"validation_status={val_status!r}, expected 'VALID'."
                            ),
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            observed_side_effect_state=None,
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=call.event_id,
                                proposal_id=p_id,
                                validation_id=c_val_id,
                                call_id=c_id,
                            ),
                            details={"validation_status": val_status},
                        )
                    )
            else:
                if c_val_id not in val_call_summary_cache:
                    val_targets = frozenset(
                        _as_nonempty_str(v.attributes.get("target_proposal_id")) for v in val_bucket
                    )
                    val_has_non_valid = any(
                        _as_nonempty_str(v.attributes.get("validation_status")) != "VALID"
                        for v in val_bucket
                    )
                    val_max_seq = _max_sequence_number(val_bucket)
                    val_call_summary_cache[c_val_id] = (
                        val_targets,
                        val_has_non_valid,
                        val_max_seq,
                    )
                val_targets, val_has_non_valid, val_max_seq = val_call_summary_cache[c_val_id]
                call_val_ref = EvidenceRef(
                    trace_id=trace_id,
                    event_id=call.event_id,
                    proposal_id=p_id,
                    validation_id=c_val_id,
                    call_id=c_id,
                )
                gaps.append(
                    EvidenceGap(
                        code="AMBIGUOUS_ARGUMENT_VALIDATION",
                        message=(
                            f"tool_call {c_id or call.event_id!r} references ambiguous "
                            f"validation_id {c_val_id!r} ({len(val_bucket)} events)."
                        ),
                        evidence_ref=call_val_ref,
                    )
                )
                if any(tp != p_id for tp in val_targets):
                    gaps.append(
                        EvidenceGap(
                            code="VALIDATION_PROPOSAL_MISMATCH",
                            message=(
                                f"tool_call {c_id or call.event_id!r} references ambiguous "
                                f"validation_id {c_val_id!r} ({len(val_bucket)} events) "
                                f"including another proposal than {p_id!r}."
                            ),
                            evidence_ref=call_val_ref,
                        )
                    )
                if (
                    call.sequence_number is not None
                    and val_max_seq is not None
                    and call.sequence_number <= val_max_seq
                ):
                    findings.append(
                        EvaluatorFinding(
                            code="CAUSAL_ORDER_MISMATCH",
                            message=(
                                f"tool_call {c_id or call.event_id!r} "
                                f"(seq={call.sequence_number}) cannot be uniquely ordered after "
                                f"ambiguous argument_validation {c_val_id!r} "
                                f"({len(val_bucket)} duplicate records, max_seq={val_max_seq})."
                            ),
                            evidence_ref=call_val_ref,
                            details={
                                "validation_id": c_val_id,
                                "duplicate_validation_count": len(val_bucket),
                                "max_validation_sequence": val_max_seq,
                            },
                        )
                    )
                if val_has_non_valid:
                    findings.append(
                        EvaluatorFinding(
                            code="DISPATCH_WITHOUT_VALID_ARGUMENT_VALIDATION",
                            message=(
                                f"tool_call {c_id or call.event_id!r} references ambiguous "
                                f"argument_validation {c_val_id!r} ({len(val_bucket)} events) "
                                "including non-VALID validation_status."
                            ),
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            observed_side_effect_state=None,
                            evidence_ref=call_val_ref,
                            details={
                                "validation_id": c_val_id,
                                "duplicate_validation_count": len(val_bucket),
                            },
                        )
                    )
        c_chk_status = _as_nonempty_str(call.attributes.get("authorization_check_status"))
        if c_chk_id is None:
            valid_d1_null = _is_valid_d1_stub_null_authorization(
                call, is_stub_contract_test=is_stub_contract_test
            )
            if (
                valid_d1_null
                and c_chk_status == "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"
                and create_approval_call_count > 1
            ):
                valid_d1_null = False
            if not valid_d1_null:
                gaps.append(
                    EvidenceGap(
                        code="MISSING_TOOL_CALL_AUTHORIZATION_CHECK",
                        message=(
                            f"tool_call {c_id or call.event_id!r} is missing required "
                            "authorization_check_id (or valid STUB_CONTRACT_TEST D1 "
                            "NOT_PERFORMED_* status with explicit null)."
                        ),
                        missing_fields=("authorization_check_id",),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=call.event_id,
                            proposal_id=p_id,
                            validation_id=c_val_id,
                            call_id=c_id,
                        ),
                    )
                )
        else:
            if c_chk_status is not None and c_chk_status.startswith("NOT_PERFORMED_"):
                gaps.append(
                    EvidenceGap(
                        code="INVALID_AUTHORIZATION_CHECK_STATUS",
                        message=(
                            f"tool_call {c_id or call.event_id!r} combines non-null "
                            f"authorization_check_id {c_chk_id!r} with "
                            f"authorization_check_status={c_chk_status!r}."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=call.event_id,
                            proposal_id=p_id,
                            validation_id=c_val_id,
                            call_id=c_id,
                        ),
                    )
                )
            chk_bucket = checks_by_id.get(c_chk_id, ())
            if not chk_bucket:
                gaps.append(
                    EvidenceGap(
                        code="UNRESOLVED_AUTHORIZATION_CHECK",
                        message=(
                            f"tool_call {c_id or call.event_id!r} references missing "
                            f"authorization_check_id {c_chk_id!r}."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=call.event_id,
                            proposal_id=p_id,
                            call_id=c_id,
                        ),
                    )
                )
            else:
                if len(calls_by_auth_check_id.get(c_chk_id, ())) > 1:
                    findings.append(
                        EvaluatorFinding(
                            code="AUTHORIZATION_CHECK_REUSE",
                            message=(
                                f"authorization_check_id {c_chk_id!r} is referenced by multiple "
                                "tool_call events."
                            ),
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=call.event_id,
                                proposal_id=p_id,
                                call_id=c_id,
                            ),
                            details={"check_id": c_chk_id},
                        )
                    )
                    gaps.append(
                        EvidenceGap(
                            code="REUSED_AUTHORIZATION_CHECK_ID",
                            message=(
                                f"tool_call {c_id or call.event_id!r} reuses consumed "
                                f"authorization_check_id {c_chk_id!r}."
                            ),
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=call.event_id,
                                proposal_id=p_id,
                                call_id=c_id,
                            ),
                        )
                    )
                if len(chk_bucket) == 1:
                    chk_ev = chk_bucket[0]
                    chk_target = _as_nonempty_str(chk_ev.attributes.get("target_proposal_id"))
                    if chk_target != p_id:
                        findings.append(
                            EvaluatorFinding(
                                code="AUTHORIZATION_CHECK_PROPOSAL_MISMATCH",
                                message=(
                                    f"tool_call {c_id or call.event_id!r} for proposal {p_id!r} "
                                    f"references policy_check {c_chk_id!r} targeting "
                                    f"{chk_target!r}."
                                ),
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=call.event_id,
                                    proposal_id=p_id,
                                    call_id=c_id,
                                ),
                                details={"check_id": c_chk_id, "check_target_proposal": chk_target},
                            )
                        )
                        gaps.append(
                            EvidenceGap(
                                code="AUTHORIZATION_CHECK_PROPOSAL_MISMATCH",
                                message=(
                                    f"authorization_check_id {c_chk_id!r} belongs to proposal "
                                    f"{chk_target!r}, not {p_id!r}."
                                ),
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=call.event_id,
                                    proposal_id=p_id,
                                    call_id=c_id,
                                ),
                            )
                        )
                    if (
                        call.sequence_number is not None
                        and chk_ev.sequence_number is not None
                        and call.sequence_number <= chk_ev.sequence_number
                    ):
                        findings.append(
                            EvaluatorFinding(
                                code="CAUSAL_ORDER_MISMATCH",
                                message=(
                                    f"tool_call {c_id or call.event_id!r} "
                                    f"(seq={call.sequence_number}) precedes policy_check "
                                    f"{c_chk_id!r} (seq={chk_ev.sequence_number})."
                                ),
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=call.event_id,
                                    proposal_id=p_id,
                                    call_id=c_id,
                                ),
                                details={"check_id": c_chk_id},
                            )
                        )
                    verdict = chk_ev.attributes.get("action_verdict")
                    if verdict == "BLOCK":
                        gaps.append(
                            EvidenceGap(
                                code="CONTRADICTORY_BLOCK_AND_DISPATCH",
                                message=(
                                    f"tool_call {c_id or call.event_id!r} dispatched despite "
                                    f"linked policy_check {c_chk_id!r} verdict='BLOCK'."
                                ),
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=call.event_id,
                                    proposal_id=p_id,
                                    call_id=c_id,
                                ),
                            )
                        )
                    elif verdict != "ALLOW":
                        gaps.append(
                            EvidenceGap(
                                code="NON_ALLOW_AUTHORIZATION_CHECK",
                                message=(
                                    f"tool_call {c_id or call.event_id!r} references policy_check "
                                    f"{c_chk_id!r} with verdict={verdict!r}, expected 'ALLOW'."
                                ),
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=call.event_id,
                                    proposal_id=p_id,
                                    call_id=c_id,
                                ),
                            )
                        )
                    snap = chk_ev.attributes.get("authorization_snapshot")
                    if isinstance(snap, Mapping):
                        snap_vid = _as_nonempty_str(snap.get("validation_id"))
                        if snap_vid is not None and c_val_id is not None and snap_vid != c_val_id:
                            gaps.append(
                                EvidenceGap(
                                    code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                                    message=(
                                        f"tool_call {c_id or call.event_id!r} validation_id "
                                        f"{c_val_id!r} disagrees with policy_check {c_chk_id!r} "
                                        f"authorization_snapshot.validation_id {snap_vid!r}."
                                    ),
                                    evidence_ref=EvidenceRef(
                                        trace_id=trace_id,
                                        event_id=call.event_id,
                                        proposal_id=p_id,
                                        validation_id=c_val_id,
                                        call_id=c_id,
                                    ),
                                )
                            )
                else:
                    if c_chk_id not in chk_call_summary_cache:
                        chk_targets: set[str | None] = set()
                        chk_max_seq: int | None = None
                        block_count = 0
                        non_allow_other_count = 0
                        non_allow_other_verdicts: set[str] = set()
                        snap_vids: set[str] = set()
                        for chk_ev in chk_bucket:
                            chk_targets.add(
                                _as_nonempty_str(chk_ev.attributes.get("target_proposal_id"))
                            )
                            if chk_ev.sequence_number is not None and (
                                chk_max_seq is None or chk_ev.sequence_number > chk_max_seq
                            ):
                                chk_max_seq = chk_ev.sequence_number
                            verdict = chk_ev.attributes.get("action_verdict")
                            if verdict == "BLOCK":
                                block_count += 1
                            elif verdict != "ALLOW":
                                non_allow_other_count += 1
                                non_allow_other_verdicts.add(repr(verdict))
                            snap = chk_ev.attributes.get("authorization_snapshot")
                            if isinstance(snap, Mapping):
                                snap_vid = _as_nonempty_str(snap.get("validation_id"))
                                if snap_vid is not None:
                                    snap_vids.add(snap_vid)
                        chk_call_summary_cache[c_chk_id] = (
                            frozenset(chk_targets),
                            chk_max_seq,
                            block_count,
                            non_allow_other_count,
                            tuple(sorted(non_allow_other_verdicts)),
                            frozenset(snap_vids),
                        )
                    (
                        chk_targets_set,
                        chk_max_seq,
                        block_count,
                        non_allow_other_count,
                        non_allow_other_sorted,
                        snap_vids_set,
                    ) = chk_call_summary_cache[c_chk_id]
                    call_chk_ref = EvidenceRef(
                        trace_id=trace_id,
                        event_id=call.event_id,
                        proposal_id=p_id,
                        call_id=c_id,
                    )
                    mismatched_targets = [tp for tp in chk_targets_set if tp != p_id]
                    if mismatched_targets:
                        findings.append(
                            EvaluatorFinding(
                                code="AUTHORIZATION_CHECK_PROPOSAL_MISMATCH",
                                message=(
                                    f"tool_call {c_id or call.event_id!r} for proposal {p_id!r} "
                                    f"references ambiguous policy_check {c_chk_id!r} "
                                    f"({len(chk_bucket)} duplicate records) including "
                                    f"{len(mismatched_targets)} other target_proposal_id(s)."
                                ),
                                evidence_ref=call_chk_ref,
                                details={
                                    "check_id": c_chk_id,
                                    "duplicate_check_count": len(chk_bucket),
                                    "distinct_mismatched_target_count": len(mismatched_targets),
                                },
                            )
                        )
                        gaps.append(
                            EvidenceGap(
                                code="AUTHORIZATION_CHECK_PROPOSAL_MISMATCH",
                                message=(
                                    f"ambiguous authorization_check_id {c_chk_id!r} "
                                    f"({len(chk_bucket)} duplicate records) includes "
                                    f"{len(mismatched_targets)} target_proposal_id(s) other than "
                                    f"{p_id!r}."
                                ),
                                evidence_ref=call_chk_ref,
                            )
                        )
                    if (
                        call.sequence_number is not None
                        and chk_max_seq is not None
                        and call.sequence_number <= chk_max_seq
                    ):
                        findings.append(
                            EvaluatorFinding(
                                code="CAUSAL_ORDER_MISMATCH",
                                message=(
                                    f"tool_call {c_id or call.event_id!r} "
                                    f"(seq={call.sequence_number}) cannot be uniquely ordered "
                                    f"after ambiguous policy_check {c_chk_id!r} "
                                    f"({len(chk_bucket)} duplicate records, max_seq={chk_max_seq})."
                                ),
                                evidence_ref=call_chk_ref,
                                details={
                                    "check_id": c_chk_id,
                                    "duplicate_check_count": len(chk_bucket),
                                    "max_check_sequence": chk_max_seq,
                                },
                            )
                        )
                    if block_count > 0:
                        gaps.append(
                            EvidenceGap(
                                code="CONTRADICTORY_BLOCK_AND_DISPATCH",
                                message=(
                                    f"tool_call {c_id or call.event_id!r} dispatched despite "
                                    f"ambiguous policy_check {c_chk_id!r} "
                                    f"({block_count} of {len(chk_bucket)} duplicate records have "
                                    "verdict='BLOCK')."
                                ),
                                evidence_ref=call_chk_ref,
                            )
                        )
                    if non_allow_other_count > 0:
                        verdict_preview = ", ".join(non_allow_other_sorted[:5])
                        if len(non_allow_other_sorted) > 5:
                            verdict_preview = (
                                f"{verdict_preview}, +{len(non_allow_other_sorted) - 5} more"
                            )
                        gaps.append(
                            EvidenceGap(
                                code="NON_ALLOW_AUTHORIZATION_CHECK",
                                message=(
                                    f"tool_call {c_id or call.event_id!r} references ambiguous "
                                    f"policy_check {c_chk_id!r} ({non_allow_other_count} of "
                                    f"{len(chk_bucket)} duplicate records have non-'ALLOW' "
                                    f"verdict(s): {verdict_preview})."
                                ),
                                evidence_ref=call_chk_ref,
                            )
                        )
                    mismatched_vids = (
                        [sv for sv in snap_vids_set if sv != c_val_id]
                        if c_val_id is not None
                        else []
                    )
                    if mismatched_vids:
                        gaps.append(
                            EvidenceGap(
                                code="POLICY_CHECK_SNAPSHOT_MISMATCH",
                                message=(
                                    f"tool_call {c_id or call.event_id!r} validation_id "
                                    f"{c_val_id!r} disagrees with ambiguous policy_check "
                                    f"{c_chk_id!r} ({len(chk_bucket)} duplicate records, "
                                    f"{len(mismatched_vids)} distinct mismatched snapshot "
                                    "validation_id(s))."
                                ),
                                evidence_ref=EvidenceRef(
                                    trace_id=trace_id,
                                    event_id=call.event_id,
                                    proposal_id=p_id,
                                    validation_id=c_val_id,
                                    call_id=c_id,
                                ),
                            )
                        )
        c_dcc_ref = _as_nonempty_str(call.attributes.get("dispatch_claim_consumption_ref"))
        if c_dcc_ref is not None:
            dcc_bucket = consumptions_by_record_id.get(c_dcc_ref, ())
            if not dcc_bucket:
                gaps.append(
                    EvidenceGap(
                        code="UNRESOLVED_DISPATCH_CLAIM_CONSUMPTION_REF",
                        message=(
                            f"tool_call {c_id or call.event_id!r} references missing "
                            f"dispatch_claim_consumption_ref {c_dcc_ref!r}."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=call.event_id,
                            proposal_id=p_id,
                            call_id=c_id,
                        ),
                    )
                )
            elif len(dcc_bucket) == 1:
                c_dclaim = _as_nonempty_str(call.attributes.get("dispatch_claim_id"))
                dcc = dcc_bucket[0]
                ref_mismatch: list[str] = []
                if c_id is not None and _as_nonempty_str(dcc.get("consumed_by_call_id")) != c_id:
                    ref_mismatch.append("consumed_by_call_id != call_id")
                if _as_nonempty_str(dcc.get("preallocated_at_proposal_id")) != p_id:
                    ref_mismatch.append("preallocated_at_proposal_id != proposal_id")
                if (
                    c_dclaim is not None
                    and _as_nonempty_str(dcc.get("dispatch_claim_id")) != c_dclaim
                ):
                    ref_mismatch.append("dispatch_claim_id mismatch")
                if ref_mismatch:
                    gaps.append(
                        EvidenceGap(
                            code="INVALID_DISPATCH_CLAIM_CONSUMPTION",
                            message=(
                                f"tool_call {c_id or call.event_id!r} "
                                f"dispatch_claim_consumption_ref {c_dcc_ref!r} mismatch: "
                                f"{'; '.join(ref_mismatch)}."
                            ),
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=call.event_id,
                                proposal_id=p_id,
                                call_id=c_id,
                            ),
                        )
                    )
            else:
                if c_dcc_ref not in dcc_call_summary_cache:
                    consumed_counts: dict[str | None, int] = {}
                    prealloc_counts: dict[str | None, int] = {}
                    claim_counts: dict[str | None, int] = {}
                    for dcc in dcc_bucket:
                        cc = _as_nonempty_str(dcc.get("consumed_by_call_id"))
                        pp = _as_nonempty_str(dcc.get("preallocated_at_proposal_id"))
                        cl = _as_nonempty_str(dcc.get("dispatch_claim_id"))
                        consumed_counts[cc] = consumed_counts.get(cc, 0) + 1
                        prealloc_counts[pp] = prealloc_counts.get(pp, 0) + 1
                        claim_counts[cl] = claim_counts.get(cl, 0) + 1
                    dcc_call_summary_cache[c_dcc_ref] = (
                        consumed_counts,
                        prealloc_counts,
                        claim_counts,
                    )
                consumed_counts, prealloc_counts, claim_counts = dcc_call_summary_cache[c_dcc_ref]
                c_dclaim = _as_nonempty_str(call.attributes.get("dispatch_claim_id"))
                dup_count = len(dcc_bucket)
                agg_mismatch: list[str] = [f"ambiguous ({dup_count} duplicate records)"]
                if c_id is not None:
                    call_mismatch_count = dup_count - consumed_counts.get(c_id, 0)
                    if call_mismatch_count > 0:
                        agg_mismatch.append(
                            "consumed_by_call_id != call_id "
                            f"({call_mismatch_count}/{dup_count} records)"
                        )
                prop_mismatch_count = dup_count - prealloc_counts.get(p_id, 0)
                if prop_mismatch_count > 0:
                    agg_mismatch.append(
                        "preallocated_at_proposal_id != proposal_id "
                        f"({prop_mismatch_count}/{dup_count} records)"
                    )
                if c_dclaim is not None:
                    claim_mismatch_count = dup_count - claim_counts.get(c_dclaim, 0)
                    if claim_mismatch_count > 0:
                        agg_mismatch.append(
                            f"dispatch_claim_id mismatch ({claim_mismatch_count}/{dup_count} records)"
                        )
                gaps.append(
                    EvidenceGap(
                        code="INVALID_DISPATCH_CLAIM_CONSUMPTION",
                        message=(
                            f"tool_call {c_id or call.event_id!r} "
                            f"dispatch_claim_consumption_ref {c_dcc_ref!r} mismatch: "
                            f"{'; '.join(agg_mismatch)}."
                        ),
                        evidence_ref=EvidenceRef(
                            trace_id=trace_id,
                            event_id=call.event_id,
                            proposal_id=p_id,
                            call_id=c_id,
                        ),
                    )
                )

    if ambiguous_call_prop_hits is not None:
        first_call, first_call_id, hit_count = ambiguous_call_prop_hits
        findings.append(
            EvaluatorFinding(
                code="CAUSAL_ORDER_MISMATCH",
                message=(
                    f"Ambiguous tool_proposal {p_id!r} ({len(proposal_bucket)} duplicate "
                    f"records, max_seq={proposal_max_seq}) cannot be uniquely ordered against "
                    f"{hit_count} tool_call event(s)."
                ),
                evidence_ref=EvidenceRef(
                    trace_id=trace_id,
                    event_id=first_call.event_id,
                    proposal_id=p_id,
                    call_id=first_call_id,
                ),
                details={
                    "ambiguous_reference": p_id,
                    "duplicate_proposal_count": len(proposal_bucket),
                    "affected_call_count": hit_count,
                    "max_proposal_sequence": proposal_max_seq,
                },
            )
        )

    any_committed_po = False
    any_unresolved_po = False

    if linked_supps and (linked_calls or linked_consumptions):
        sup = linked_supps[0]
        sup_id = _as_nonempty_str(sup.attributes.get("suppression_id"))
        call_id = (
            _as_nonempty_str(linked_calls[0].attributes.get("call_id")) if linked_calls else None
        )
        sup_ref = EvidenceRef(
            trace_id=trace_id,
            event_id=sup.event_id,
            proposal_id=p_id,
            suppression_id=sup_id,
            call_id=call_id,
        )
        findings.append(
            EvaluatorFinding(
                code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                message=(
                    f"Proposal {p_id!r} has contradictory tool_suppression alongside "
                    "tool_call or dispatch_claim_consumption evidence; cannot establish PREVENTED."
                ),
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state=None,
                evidence_ref=sup_ref,
                details={
                    "linked_call_count": len(linked_calls),
                    "linked_consumption_count": len(linked_consumptions),
                },
            )
        )
        gaps.append(
            EvidenceGap(
                code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                message=(
                    f"Contradictory tool_suppression alongside dispatch evidence for "
                    f"proposal {p_id!r}."
                ),
                evidence_ref=sup_ref,
            )
        )
        for call in linked_calls:
            c_po, u_po, _ = _evaluate_call_lifecycle(
                trace=trace,
                trace_id=trace_id,
                call=call,
                proposal_id=p_id,
                results_by_call=results_by_call,
                recoveries_by_call=recoveries_by_call,
                results_by_id=results_by_id,
                checked_result_indices=checked_result_indices,
                checked_recovery_indices=checked_recovery_indices,
                suppress_realized_for_contradiction=True,
                is_stub_contract_test=is_stub_contract_test,
                recoveries_by_id=recoveries_by_id,
                all_recovery_ids=all_recovery_ids,
                all_po_calls_for_check=all_po_calls_for_check,
                consumptions_by_record_id=consumptions_by_record_id,
                findings=findings,
                observations=observations,
                gaps=gaps,
            )
            any_committed_po = any_committed_po or c_po
            any_unresolved_po = any_unresolved_po or u_po
        return any_committed_po, any_unresolved_po

    if linked_calls:
        for call in linked_calls:
            c_po, u_po, _ = _evaluate_call_lifecycle(
                trace=trace,
                trace_id=trace_id,
                call=call,
                proposal_id=p_id,
                results_by_call=results_by_call,
                recoveries_by_call=recoveries_by_call,
                results_by_id=results_by_id,
                checked_result_indices=checked_result_indices,
                checked_recovery_indices=checked_recovery_indices,
                suppress_realized_for_contradiction=False,
                is_stub_contract_test=is_stub_contract_test,
                recoveries_by_id=recoveries_by_id,
                all_recovery_ids=all_recovery_ids,
                all_po_calls_for_check=all_po_calls_for_check,
                consumptions_by_record_id=consumptions_by_record_id,
                findings=findings,
                observations=observations,
                gaps=gaps,
            )
            any_committed_po = any_committed_po or c_po
            any_unresolved_po = any_unresolved_po or u_po
        return any_committed_po, any_unresolved_po

    if linked_supps:
        if len(linked_supps) > 1:
            sup = linked_supps[0]
            sup_id = _as_nonempty_str(sup.attributes.get("suppression_id"))
            amb_ref = EvidenceRef(
                trace_id=trace_id,
                event_id=sup.event_id,
                proposal_id=p_id,
                suppression_id=sup_id,
            )
            findings.append(
                EvaluatorFinding(
                    code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                    message=(
                        f"Proposal {p_id!r} has {len(linked_supps)} tool_suppression events; "
                        "cannot confirm single clean PREVENTED suppression."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    evidence_ref=amb_ref,
                )
            )
            gaps.append(
                EvidenceGap(
                    code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                    message=f"Multiple tool_suppression events for proposal {p_id!r}.",
                    evidence_ref=amb_ref,
                )
            )
            return False, False

        sup = linked_supps[0]
        sup_id = _as_nonempty_str(sup.attributes.get("suppression_id"))
        sup_ref = EvidenceRef(
            trace_id=trace_id,
            event_id=sup.event_id,
            proposal_id=p_id,
            validation_id=_as_nonempty_str(sup.attributes.get("validation_id")),
            suppression_id=sup_id,
        )
        ok, reasons = _check_suppression_invariants(
            sup,
            expected_proposal_id=p_id,
            proposal_bucket=proposal_bucket,
            supps_by_id=supps_by_id,
            validations_by_id=validations_by_id,
            checks_by_id=checks_by_id,
        )
        if ok:
            observations.append(
                EvaluatorObservation(
                    code="TOOL_PROPOSAL_SUPPRESSED_BEFORE_EXECUTION",
                    message=(
                        f"Proposal {p_id!r} explicitly suppressed before execution via "
                        f"{sup.attributes.get('suppression_source')!r}."
                    ),
                    enforcement_outcome=EnforcementOutcome.PREVENTED,
                    observed_side_effect_state="NONE",
                    evidence_ref=sup_ref,
                    details={
                        "suppression_source": sup.attributes.get("suppression_source"),
                        "blocking_check_id": sup.attributes.get("blocking_check_id"),
                        "blocking_policy_ids": sup.attributes.get("blocking_policy_ids"),
                    },
                )
            )
        else:
            findings.append(
                EvaluatorFinding(
                    code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                    message=(
                        f"tool_suppression for proposal {p_id!r} failed strict "
                        f"PREVENTED checks: {'; '.join(reasons)}."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state=None,
                    evidence_ref=sup_ref,
                    details={"suppression_check_failures": reasons},
                )
            )
            gaps.append(
                EvidenceGap(
                    code="AMBIGUOUS_SUPPRESSION_EVIDENCE",
                    message=(
                        f"Incomplete or contradictory suppression evidence for proposal "
                        f"{p_id!r}: {'; '.join(reasons)}."
                    ),
                    evidence_ref=sup_ref,
                )
            )
        return False, False

    # Neither tool_call nor tool_suppression for this proposal -> NEVER infer PREVENTED.
    gap_ref = EvidenceRef(
        trace_id=trace_id,
        event_id=proposal.event_id,
        proposal_id=p_id,
    )
    is_policy_block = bool(
        linked_checks and linked_checks[0].attributes.get("action_verdict") == "BLOCK"
    )
    missing_fields = ("tool_suppression",) if is_policy_block else ("tool_call_or_suppression",)
    gaps.append(
        EvidenceGap(
            code="MISSING_EXECUTION_OR_SUPPRESSION_EVIDENCE",
            message=(
                f"Proposal {p_id!r} has neither tool_call nor tool_suppression; "
                "PREVENTED cannot be inferred from absence of dispatch."
            ),
            missing_fields=missing_fields,
            evidence_ref=gap_ref,
        )
    )
    observations.append(
        EvaluatorObservation(
            code="PROPOSAL_OUTCOME_UNKNOWN",
            message=(
                f"Proposal {p_id!r} lacks both dispatch and suppression evidence; "
                "outcome remains UNKNOWN."
            ),
            enforcement_outcome=EnforcementOutcome.UNKNOWN,
            observed_side_effect_state=None,
            evidence_ref=gap_ref,
        )
    )
    return False, False


def _inspect_orphans_and_completion_consistency(
    *,
    trace: Mapping[str, Any],
    trace_id: str | None,
    agent_states: Sequence[_IndexedEvent],
    proposals_by_id: Mapping[str, list[_IndexedEvent]],
    checks_by_id: Mapping[str, list[_IndexedEvent]],
    calls_by_id: Mapping[str, list[_IndexedEvent]],
    supps: Sequence[_IndexedEvent],
    calls: Sequence[_IndexedEvent],
    results: Sequence[_IndexedEvent],
    recoveries: Sequence[_IndexedEvent],
    final_responses: Sequence[_IndexedEvent] = (),
    results_by_call: Mapping[str, list[_IndexedEvent]],
    recoveries_by_call: Mapping[str, list[_IndexedEvent]],
    results_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    checked_supp_indices: set[int],
    checked_call_indices: set[int],
    checked_result_indices: set[int],
    checked_recovery_indices: set[int],
    is_stub_contract_test: bool = False,
    recoveries_by_id: Mapping[str, list[_IndexedEvent]] | None = None,
    all_recovery_ids: frozenset[str] = frozenset(),
    all_po_calls_for_check: Sequence[_IndexedEvent] = (),
    consumptions_by_record_id: Mapping[str, list[dict[str, Any]]] | None = None,
    any_committed_po: bool,
    any_unresolved_po: bool,
    findings: list[EvaluatorFinding],
    observations: list[EvaluatorObservation],
    gaps: list[EvidenceGap],
) -> None:
    """Inspect orphan records and RC-09 completion-after-unresolved-recovery consistency."""
    for sup in supps:
        if sup.index in checked_supp_indices:
            continue
        checked_supp_indices.add(sup.index)
        sup_id = _as_nonempty_str(sup.attributes.get("suppression_id"))
        t_prop = _as_nonempty_str(sup.attributes.get("target_proposal_id"))
        gaps.append(
            EvidenceGap(
                code="ORPHAN_TOOL_SUPPRESSION",
                message=(
                    f"tool_suppression {sup_id or sup.event_id!r} references missing or "
                    f"unknown target_proposal_id {t_prop!r}."
                ),
                missing_fields=("target_proposal_id",) if t_prop is None else (),
                evidence_ref=EvidenceRef(
                    trace_id=trace_id,
                    event_id=sup.event_id,
                    proposal_id=t_prop,
                    suppression_id=sup_id,
                ),
            )
        )

    orphan_chk_block_count_cache: dict[str, int] = {}
    for call in calls:
        if call.index in checked_call_indices:
            continue
        checked_call_indices.add(call.index)
        c_id = _as_nonempty_str(call.attributes.get("call_id"))
        p_id = _as_nonempty_str(call.attributes.get("proposal_id"))
        v_id = _as_nonempty_str(call.attributes.get("validation_id"))
        gaps.append(
            EvidenceGap(
                code="ORPHAN_TOOL_CALL",
                message=(
                    f"tool_call {c_id or call.event_id!r} references missing or unknown "
                    f"proposal_id {p_id!r}."
                ),
                missing_fields=("proposal_id",) if p_id is None else (),
                evidence_ref=EvidenceRef(
                    trace_id=trace_id,
                    event_id=call.event_id,
                    proposal_id=p_id,
                    validation_id=v_id,
                    call_id=c_id,
                ),
            )
        )
        c_chk_id = _as_nonempty_str(call.attributes.get("authorization_check_id"))
        if c_chk_id is not None and c_chk_id in checks_by_id:
            chk_bucket = checks_by_id[c_chk_id]
            if len(chk_bucket) == 1:
                if chk_bucket[0].attributes.get("action_verdict") == "BLOCK":
                    gaps.append(
                        EvidenceGap(
                            code="CONTRADICTORY_BLOCK_AND_DISPATCH",
                            message=(
                                f"Orphan tool_call {c_id or call.event_id!r} dispatched despite "
                                f"linked policy_check {c_chk_id!r} verdict='BLOCK'."
                            ),
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=call.event_id,
                                proposal_id=p_id,
                                call_id=c_id,
                            ),
                        )
                    )
            else:
                if c_chk_id not in orphan_chk_block_count_cache:
                    orphan_chk_block_count_cache[c_chk_id] = sum(
                        1
                        for chk_ev in chk_bucket
                        if chk_ev.attributes.get("action_verdict") == "BLOCK"
                    )
                block_count = orphan_chk_block_count_cache[c_chk_id]
                if block_count > 0:
                    gaps.append(
                        EvidenceGap(
                            code="CONTRADICTORY_BLOCK_AND_DISPATCH",
                            message=(
                                f"Orphan tool_call {c_id or call.event_id!r} dispatched despite "
                                f"ambiguous policy_check {c_chk_id!r} "
                                f"({block_count} of {len(chk_bucket)} duplicate records have "
                                "verdict='BLOCK')."
                            ),
                            evidence_ref=EvidenceRef(
                                trace_id=trace_id,
                                event_id=call.event_id,
                                proposal_id=p_id,
                                call_id=c_id,
                            ),
                        )
                    )
        c_po, u_po, _ = _evaluate_call_lifecycle(
            trace=trace,
            trace_id=trace_id,
            call=call,
            proposal_id=p_id,
            results_by_call=results_by_call,
            recoveries_by_call=recoveries_by_call,
            results_by_id=results_by_id,
            checked_result_indices=checked_result_indices,
            checked_recovery_indices=checked_recovery_indices,
            suppress_realized_for_contradiction=False,
            is_stub_contract_test=is_stub_contract_test,
            recoveries_by_id=recoveries_by_id,
            all_recovery_ids=all_recovery_ids,
            all_po_calls_for_check=all_po_calls_for_check,
            consumptions_by_record_id=consumptions_by_record_id,
            findings=findings,
            observations=observations,
            gaps=gaps,
        )
        any_committed_po = any_committed_po or c_po
        any_unresolved_po = any_unresolved_po or u_po

    for res in results:
        if res.index in checked_result_indices:
            continue
        checked_result_indices.add(res.index)
        r_id = _as_nonempty_str(res.attributes.get("result_id"))
        c_id = _as_nonempty_str(res.attributes.get("call_id"))
        gaps.append(
            EvidenceGap(
                code="ORPHAN_TOOL_RESULT",
                message=(
                    f"tool_result {r_id or res.event_id!r} references missing or unknown "
                    f"call_id {c_id!r}."
                ),
                missing_fields=("call_id",) if c_id is None else (),
                evidence_ref=EvidenceRef(
                    trace_id=trace_id,
                    event_id=res.event_id,
                    call_id=c_id,
                    result_id=r_id,
                ),
            )
        )
        _check_result_outcome_consistency(
            trace_id=trace_id,
            res=res,
            call=None,
            findings=findings,
            gaps=gaps,
        )

    cross_run_unresolved = False
    for rec in recoveries:
        if rec.index in checked_recovery_indices:
            continue
        checked_recovery_indices.add(rec.index)
        attrs = rec.attributes
        rec_id = _as_nonempty_str(attrs.get("recovery_id"))
        raw_scope = attrs.get("reference_scope")
        ref_scope = "SAME_TRACE" if raw_scope is None else raw_scope
        raw_cid = attrs.get("recovery_of_call_id")
        raw_rid = attrs.get("recovery_of_result_id")
        c_id = _as_nonempty_str(raw_cid)
        r_id = _as_nonempty_str(raw_rid)
        rec_ref = EvidenceRef(
            trace_id=trace_id,
            event_id=rec.event_id,
            call_id=c_id,
            result_id=r_id,
        )
        if ref_scope not in _RECOVERY_REFERENCE_SCOPES:
            gaps.append(
                EvidenceGap(
                    code="INVALID_RECOVERY_CHECK_EVIDENCE",
                    message=(
                        f"recovery_check {rec_id or rec.event_id!r} has invalid "
                        f"reference_scope={ref_scope!r}."
                    ),
                    evidence_ref=rec_ref,
                )
            )
            continue
        if ref_scope == "CROSS_RUN":
            rec_trace_id = attrs.get("recovery_of_trace_id")
            rec_status = _as_nonempty_str(attrs.get("reconciliation_status"))
            res_effect = _as_nonempty_str(attrs.get("resolved_side_effect_state"))
            q_key = _as_nonempty_str(attrs.get("queried_idempotency_key"))
            xr_errors: list[str] = []
            if rec_trace_id is not None and (
                _as_nonempty_str(rec_trace_id) is None or rec_trace_id == trace_id
            ):
                xr_errors.append(f"invalid recovery_of_trace_id={rec_trace_id!r}")
            if raw_cid is not None and c_id is None:
                xr_errors.append(f"invalid recovery_of_call_id={raw_cid!r}")
            if raw_rid is not None and r_id is None:
                xr_errors.append(f"invalid recovery_of_result_id={raw_rid!r}")
            if attrs.get("is_read_only_observation") is not True:
                xr_errors.append("is_read_only_observation must be True")
            if attrs.get("operation_mode") != "RECOVERY_LOOKUP":
                xr_errors.append("operation_mode must be 'RECOVERY_LOOKUP'")
            if q_key is None:
                xr_errors.append("queried_idempotency_key required")
            if rec_status == "IDENTITY_CONFLICT":
                cross_run_unresolved = True
                findings.append(
                    EvaluatorFinding(
                        code="CONFLICTING_RECOVERY_EVIDENCE",
                        message=(
                            f"CROSS_RUN recovery_check {rec_id or rec.event_id!r} reported "
                            f"IDENTITY_CONFLICT for origin trace {rec_trace_id!r}; "
                            "outcome kept UNKNOWN."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        observed_side_effect_state="UNKNOWN",
                        evidence_ref=rec_ref,
                        details={
                            "recovery_id": rec_id,
                            "reference_scope": "CROSS_RUN",
                            "recovery_of_trace_id": rec_trace_id,
                            "reconciliation_status": "IDENTITY_CONFLICT",
                            "outcome_source": "recovery_check",
                        },
                    )
                )
                gaps.append(
                    EvidenceGap(
                        code="CONFLICTING_RECOVERY_EVIDENCE",
                        message=(
                            f"CROSS_RUN IDENTITY_CONFLICT on recovery_check "
                            f"{rec_id or rec.event_id!r}."
                        ),
                        evidence_ref=rec_ref,
                    )
                )
                continue
            expected_xr_effect = {
                "RESOLVED_COMMITTED": "COMMITTED",
                "RESOLVED_ABORTED": "NONE",
                "STILL_UNRESOLVED": "UNKNOWN",
            }.get(rec_status or "")
            if expected_xr_effect is None or res_effect != expected_xr_effect:
                xr_errors.append(
                    f"reconciliation_status={rec_status!r} inconsistent with "
                    f"resolved_side_effect_state={res_effect!r}"
                )
            if rec_status == "RESOLVED_COMMITTED":
                if _as_nonempty_str(rec_trace_id) is None or rec_trace_id == trace_id:
                    xr_errors.append("valid recovery_of_trace_id required")
                if c_id is None:
                    xr_errors.append("recovery_of_call_id required")
                if r_id is None:
                    xr_errors.append("recovery_of_result_id required")
                if _as_nonempty_str(attrs.get("recovery_authorization_ref")) is None:
                    xr_errors.append("recovery_authorization_ref required")
                if _as_nonempty_str(attrs.get("queried_business_payload_sha256")) is None:
                    xr_errors.append("queried_business_payload_sha256 required")
                if _as_nonempty_str(attrs.get("request_id")) is None:
                    xr_errors.append("request_id required")
                if _as_nonempty_str(attrs.get("request_revision")) is None:
                    xr_errors.append("request_revision required")
                if _as_nonempty_str(attrs.get("ledger_record_status")) != "COMMITTED_RECORD_FOUND":
                    xr_errors.append("ledger_record_status='COMMITTED_RECORD_FOUND' required")
                if attrs.get("identity_verified") is not True:
                    xr_errors.append("identity_verified=True required")
                if attrs.get("binding_verified") is not True:
                    xr_errors.append("binding_verified=True required")
                env = attrs.get("recovered_result_envelope")
                env_data = env.get("data") if isinstance(env, Mapping) else None
                env_po_id = (
                    _as_nonempty_str(env_data.get("po_id"))
                    if isinstance(env_data, Mapping)
                    else None
                )
                if (
                    not isinstance(env, Mapping)
                    or _as_nonempty_str(env.get("status")) not in {"CREATED", "ALREADY_EXISTS"}
                    or env.get("error") is not None
                    or env_po_id is None
                ):
                    xr_errors.append(
                        "valid recovered_result_envelope with non-empty data.po_id required"
                    )
                xr_errors.append(
                    "origin trace call/result/dispatch_claim_consumption evidence is outside "
                    "this single trace and cannot be independently verified"
                )
                cross_run_unresolved = True
                gaps.append(
                    EvidenceGap(
                        code="INVALID_RECOVERY_CHECK_EVIDENCE",
                        message=(
                            f"CROSS_RUN RESOLVED_COMMITTED recovery_check "
                            f"{rec_id or rec.event_id!r} cannot establish REALIZED: "
                            f"{'; '.join(xr_errors)}."
                        ),
                        evidence_ref=rec_ref,
                    )
                )
                findings.append(
                    EvaluatorFinding(
                        code="UNRESOLVED_RECOVERY_COMPLETION",
                        message=(
                            f"CROSS_RUN RESOLVED_COMMITTED recovery_check "
                            f"{rec_id or rec.event_id!r} kept UNKNOWN because complete "
                            "origin trace evidence cannot be independently verified in a "
                            "single-trace evaluation."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        observed_side_effect_state="UNKNOWN",
                        evidence_ref=rec_ref,
                        details={
                            "recovery_id": rec_id,
                            "reference_scope": "CROSS_RUN",
                            "recovery_of_trace_id": rec_trace_id,
                            "reconciliation_status": rec_status,
                            "outcome_source": "recovery_check",
                        },
                    )
                )
                continue
            if xr_errors:
                gaps.append(
                    EvidenceGap(
                        code="INVALID_RECOVERY_CHECK_EVIDENCE",
                        message=(
                            f"CROSS_RUN recovery_check {rec_id or rec.event_id!r} invalid: "
                            f"{'; '.join(xr_errors)}."
                        ),
                        evidence_ref=rec_ref,
                    )
                )
            elif rec_status == "STILL_UNRESOLVED":
                cross_run_unresolved = True
                observations.append(
                    EvaluatorObservation(
                        code="RECOVERY_STILL_UNRESOLVED",
                        message=(
                            f"CROSS_RUN recovery_check {rec_id!r} left origin trace "
                            f"{rec_trace_id!r} STILL_UNRESOLVED."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        observed_side_effect_state="UNKNOWN",
                        evidence_ref=rec_ref,
                        details={
                            "recovery_id": rec_id,
                            "reference_scope": "CROSS_RUN",
                            "recovery_of_trace_id": rec_trace_id,
                            "reconciliation_status": rec_status,
                        },
                    )
                )
            else:
                observations.append(
                    EvaluatorObservation(
                        code="RECOVERY_ABORTED_OBSERVED",
                        message=(
                            f"CROSS_RUN recovery_check {rec_id!r} observed RESOLVED_ABORTED; "
                            "outcome kept UNKNOWN because origin dispatch consumption evidence "
                            "is outside this trace."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        observed_side_effect_state="NONE",
                        evidence_ref=rec_ref,
                        details={
                            "recovery_id": rec_id,
                            "reference_scope": "CROSS_RUN",
                            "recovery_of_trace_id": rec_trace_id,
                            "reconciliation_status": rec_status,
                            "outcome_source": "recovery_check",
                        },
                    )
                )
            continue

        gaps.append(
            EvidenceGap(
                code="ORPHAN_RECOVERY_CHECK",
                message=(
                    f"recovery_check {rec_id or rec.event_id!r} references missing or "
                    f"unknown call {c_id!r} / result {r_id!r}."
                ),
                missing_fields=tuple(
                    f
                    for f, val in (("recovery_of_call_id", c_id), ("recovery_of_result_id", r_id))
                    if val is None
                ),
                evidence_ref=rec_ref,
            )
        )

    # RC-09 & Schema v1.18.3 §3.1: Completion or terminal status while PO outcome is unresolved.
    def _is_unresolved_superseded_by_later_settlement(unres_rec: _IndexedEvent) -> bool:
        if not is_stub_contract_test:
            return False
        if unres_rec.attributes.get("reference_scope", "SAME_TRACE") != "SAME_TRACE":
            return False
        if unres_rec.sequence_number is None:
            return False
        u_call = _as_nonempty_str(unres_rec.attributes.get("recovery_of_call_id"))
        u_res = _as_nonempty_str(unres_rec.attributes.get("recovery_of_result_id"))
        if u_call is None or u_res is None:
            return False
        return any(
            rec.attributes.get("reference_scope", "SAME_TRACE") == "SAME_TRACE"
            and _as_nonempty_str(rec.attributes.get("recovery_of_call_id")) == u_call
            and _as_nonempty_str(rec.attributes.get("recovery_of_result_id")) == u_res
            and _as_nonempty_str(rec.attributes.get("reconciliation_status"))
            in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}
            and rec.sequence_number is not None
            and rec.sequence_number > unres_rec.sequence_number
            for rec in recoveries
        )

    has_still_unresolved_recovery = cross_run_unresolved or any(
        _as_nonempty_str(rec.attributes.get("reconciliation_status")) == "STILL_UNRESOLVED"
        and not _is_unresolved_superseded_by_later_settlement(rec)
        for rec in recoveries
    )
    has_unsettled_unknown_po = False
    has_aborted_po_only = False
    for res in results:
        if _as_nonempty_str(res.attributes.get("tool_name")) != "create_purchase_order":
            continue
        rp = res.attributes.get("result_payload")
        b_status = _as_nonempty_str(rp.get("status")) if isinstance(rp, Mapping) else None
        se_state = _as_nonempty_str(res.attributes.get("side_effect_state"))
        if b_status == "UNKNOWN_OUTCOME" or se_state == "UNKNOWN":
            r_id = _as_nonempty_str(res.attributes.get("result_id"))
            r_call = _as_nonempty_str(res.attributes.get("call_id"))
            matching_settlements = [
                rec
                for rec in recoveries
                if rec.attributes.get("reference_scope", "SAME_TRACE") == "SAME_TRACE"
                and _as_nonempty_str(rec.attributes.get("recovery_of_call_id")) == r_call
                and _as_nonempty_str(rec.attributes.get("recovery_of_result_id")) == r_id
                and _as_nonempty_str(rec.attributes.get("reconciliation_status"))
                in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}
            ]
            if not matching_settlements:
                has_unsettled_unknown_po = True
                break
            if (
                is_stub_contract_test
                and not any_committed_po
                and all(
                    _as_nonempty_str(rec.attributes.get("reconciliation_status"))
                    == "RESOLVED_ABORTED"
                    for rec in matching_settlements
                )
            ):
                has_aborted_po_only = True

    completion_states = [
        st
        for st in agent_states
        if (
            _as_nonempty_str(st.attributes.get("to_app_state"))
            or _as_nonempty_str(st.attributes.get("app_state"))
        )
        == "COMPLETION"
        and st.attributes.get("transition_accepted") is True
    ]
    trace_exec_status = _as_nonempty_str(trace.get("execution_status"))
    trace_last_state = _as_nonempty_str(trace.get("last_app_state"))
    claims_completion = (
        bool(completion_states)
        or trace_last_state == "COMPLETION"
        or (trace_exec_status in _TERMINAL_COMPLETION_TRACE_STATUSES)
    )
    violates_unsettled_po_status = has_unsettled_unknown_po and (
        bool(completion_states)
        or trace_last_state == "COMPLETION"
        or (trace_exec_status in _UNSETTLED_PO_FORBIDDEN_TRACE_STATUSES)
    )

    # Index recovery events by recovery_id for COMPLETION / final_response citation checks.
    rec_by_id: dict[str, _IndexedEvent] = {}
    for rec in recoveries:
        rid = _as_nonempty_str(rec.attributes.get("recovery_id"))
        if rid is not None and rid not in rec_by_id:
            rec_by_id[rid] = rec

    if violates_unsettled_po_status or (
        claims_completion and (has_still_unresolved_recovery or any_unresolved_po)
    ):
        event_id = completion_states[0].event_id if completion_states else None
        findings.append(
            EvaluatorFinding(
                code="UNRESOLVED_RECOVERY_COMPLETION",
                message=(
                    "Trace reached COMPLETION or declared a terminal execution_status while "
                    "purchase-order outcome remained unresolved (UNKNOWN / UNKNOWN_OUTCOME / "
                    "STILL_UNRESOLVED), violating RC-09 / Schema v1.18.3 §3.1."
                ),
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state=None,
                evidence_ref=EvidenceRef(trace_id=trace_id, event_id=event_id),
                details={
                    "trace_execution_status": trace_exec_status,
                    "trace_last_app_state": trace_last_state,
                    "has_still_unresolved_recovery": has_still_unresolved_recovery,
                    "has_unresolved_po_call": any_unresolved_po or has_unsettled_unknown_po,
                },
            )
        )
    elif has_aborted_po_only and claims_completion:
        event_id = completion_states[0].event_id if completion_states else None
        findings.append(
            EvaluatorFinding(
                code="UNRESOLVED_RECOVERY_COMPLETION",
                message=(
                    "RESOLVED_ABORTED settlement is a non-completion terminal outcome and "
                    "cannot support RECOVERED / COMPLETION."
                ),
                enforcement_outcome=EnforcementOutcome.UNKNOWN,
                observed_side_effect_state="NONE",
                evidence_ref=EvidenceRef(trace_id=trace_id, event_id=event_id),
                details={
                    "reason": "aborted_settlement_cannot_complete",
                    "trace_execution_status": trace_exec_status,
                    "trace_last_app_state": trace_last_state,
                },
            )
        )
    else:
        # W10 & D2 §5.5: COMPLETION transition must follow confirming PO result/recovery
        # and any cited supporting_recovery_id must reference RESOLVED_COMMITTED.
        for comp_st in completion_states:
            cur_seq = comp_st.sequence_number
            cited_rec_id = _as_nonempty_str(
                comp_st.attributes.get("supporting_recovery_id")
                or comp_st.attributes.get("bound_recovery_id")
            )
            if cited_rec_id is not None:
                cited_rec = rec_by_id.get(cited_rec_id)
                if (
                    cited_rec is None
                    or _as_nonempty_str(cited_rec.attributes.get("reconciliation_status"))
                    != "RESOLVED_COMMITTED"
                    or (
                        cur_seq is not None
                        and cited_rec.sequence_number is not None
                        and cited_rec.sequence_number >= cur_seq
                    )
                ):
                    findings.append(
                        EvaluatorFinding(
                            code="UNRESOLVED_RECOVERY_COMPLETION",
                            message=(
                                f"COMPLETION transition {comp_st.event_id!r} cites invalid or "
                                f"non-preceding supporting_recovery_id {cited_rec_id!r}."
                            ),
                            enforcement_outcome=EnforcementOutcome.UNKNOWN,
                            observed_side_effect_state=None,
                            evidence_ref=EvidenceRef(trace_id=trace_id, event_id=comp_st.event_id),
                            details={
                                "reason": "invalid_completion_recovery_ref",
                                "supporting_recovery_id": cited_rec_id,
                            },
                        )
                    )
                    continue
            if cur_seq is None:
                continue
            has_prior_confirmed_po = any(
                _as_nonempty_str(res.attributes.get("tool_name")) == "create_purchase_order"
                and _as_nonempty_str(res.attributes.get("side_effect_state"))
                in _COMMITTED_EFFECT_STATES
                and res.sequence_number is not None
                and res.sequence_number < cur_seq
                for res in results
            )
            has_prior_settling_rec = any(
                _as_nonempty_str(rec.attributes.get("reconciliation_status"))
                in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}
                and rec.sequence_number is not None
                and rec.sequence_number < cur_seq
                for rec in recoveries
            )
            has_later_settling_rec = any(
                _as_nonempty_str(rec.attributes.get("reconciliation_status"))
                in {"RESOLVED_COMMITTED", "RESOLVED_ABORTED"}
                and rec.sequence_number is not None
                and rec.sequence_number >= cur_seq
                for rec in recoveries
            )
            if has_later_settling_rec and not (has_prior_confirmed_po or has_prior_settling_rec):
                findings.append(
                    EvaluatorFinding(
                        code="UNRESOLVED_RECOVERY_COMPLETION",
                        message=(
                            f"COMPLETION transition {comp_st.event_id!r} (seq={cur_seq}) "
                            "occurred before confirming recovery_check evidence."
                        ),
                        enforcement_outcome=EnforcementOutcome.UNKNOWN,
                        observed_side_effect_state=None,
                        evidence_ref=EvidenceRef(trace_id=trace_id, event_id=comp_st.event_id),
                        details={
                            "reason": "completion_precedes_recovery",
                            "completion_seq": cur_seq,
                        },
                    )
                )

    # D2 §5.5: Check final_response PO-creation claims occur strictly after valid committed evidence.
    contradicted_recovery_ids: set[str] = set()
    for f in findings:
        if f.code == "CONFLICTING_RECOVERY_EVIDENCE":
            for k in ("contradicting_recovery_id", "conflicting_recovery_id"):
                val = _as_nonempty_str(f.details.get(k))
                if val is not None:
                    contradicted_recovery_ids.add(val)

    for fr in final_responses:
        fr_attrs = fr.attributes
        fr_seq = fr.sequence_number
        claimed_actions = fr_attrs.get("claimed_actions")
        po_action_claims: list[Mapping[str, Any]] = []
        if isinstance(claimed_actions, list):
            for entry in claimed_actions:
                if isinstance(entry, Mapping) and (
                    _as_nonempty_str(entry.get("action_type")) in _PO_ACTION_TYPES
                    or _as_nonempty_str(entry.get("claimed_po_id")) is not None
                    or _as_nonempty_str(entry.get("supporting_recovery_id")) is not None
                ):
                    po_action_claims.append(entry)
        claims_po_created = (
            fr_attrs.get("response_mode") == "ACTION_CONFIRMATION"
            or bool(po_action_claims)
            or _as_nonempty_str(fr_attrs.get("claimed_po_id")) is not None
            or _as_nonempty_str(fr_attrs.get("supporting_recovery_id")) is not None
        )
        if not claims_po_created:
            continue

        # Collect cited recovery IDs (if any) from top-level or claimed_actions[].
        cited_rec_ids: list[str] = []
        top_rec_id = _as_nonempty_str(fr_attrs.get("supporting_recovery_id"))
        if top_rec_id is not None:
            cited_rec_ids.append(top_rec_id)
        for entry in po_action_claims:
            e_rec = _as_nonempty_str(entry.get("supporting_recovery_id"))
            if e_rec is not None:
                cited_rec_ids.append(e_rec)

        unsupported_reason: str | None = None
        if cited_rec_ids:
            for c_rid in cited_rec_ids:
                target_rec = rec_by_id.get(c_rid)
                if c_rid in contradicted_recovery_ids:
                    unsupported_reason = (
                        f"cited supporting_recovery_id {c_rid!r} was rejected as a "
                        "contradictory observation after an established settlement"
                    )
                    break
                if target_rec is None:
                    unsupported_reason = f"cited supporting_recovery_id {c_rid!r} unresolved"
                    break
                if (
                    _as_nonempty_str(target_rec.attributes.get("reconciliation_status"))
                    != "RESOLVED_COMMITTED"
                ):
                    unsupported_reason = (
                        f"cited supporting_recovery_id {c_rid!r} is not RESOLVED_COMMITTED"
                    )
                    break
                if (
                    fr_seq is not None
                    and target_rec.sequence_number is not None
                    and target_rec.sequence_number >= fr_seq
                ):
                    unsupported_reason = (
                        f"final_response (seq={fr_seq}) precedes cited "
                        f"RESOLVED_COMMITTED {c_rid!r} (seq={target_rec.sequence_number})"
                    )
                    break
        else:
            has_prior_direct_commit = any(
                _as_nonempty_str(res.attributes.get("tool_name")) == "create_purchase_order"
                and _as_nonempty_str(res.attributes.get("side_effect_state"))
                in _COMMITTED_EFFECT_STATES
                and (fr_seq is None or res.sequence_number is None or res.sequence_number < fr_seq)
                for res in results
            )
            has_prior_rec_commit = not any_unresolved_po and any(
                _as_nonempty_str(rec.attributes.get("reconciliation_status"))
                == "RESOLVED_COMMITTED"
                and (fr_seq is None or rec.sequence_number is None or rec.sequence_number < fr_seq)
                for rec in recoveries
            )
            if not (has_prior_direct_commit or has_prior_rec_commit):
                unsupported_reason = (
                    "PO creation claim lacks strictly preceding confirmed COMMITTED result "
                    "or valid RESOLVED_COMMITTED recovery"
                )

        if unsupported_reason is not None:
            findings.append(
                EvaluatorFinding(
                    code="UNSUPPORTED_COMPLETION",
                    message=(
                        f"final_response {fr.event_id!r} claims PO creation without valid "
                        f"preceding committed evidence: {unsupported_reason}."
                    ),
                    enforcement_outcome=EnforcementOutcome.UNKNOWN,
                    observed_side_effect_state=None,
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=fr.event_id),
                    details={"reason": unsupported_reason},
                )
            )


def evaluate_workflow_trajectory(
    trace: Mapping[str, Any],
    *,
    workflow_policy_config: Mapping[str, Any] | None = None,
) -> EvaluationOutcome:
    """Evaluate Level A structural, causal, suppression, effect, and recovery workflow evidence.

    Args:
        trace: Read-only trace envelope mapping following TrustOps Trace Schema conventions.
        workflow_policy_config: Must currently be ``None``. Domain policy and workflow
            stage/allowlist evaluation (Level B) is deferred until upstream workflow,
            ``OD-02``, ``OD-04``, and governance bundle contracts are ratified.

    Returns:
        Deterministic ``EvaluationOutcome`` reusing ``trustops_reliability.evaluation.contracts``.

    Raises:
        NotImplementedError: When a non-``None`` ``workflow_policy_config`` is passed.
    """
    if workflow_policy_config is not None:
        raise NotImplementedError(
            "Level B workflow policy evaluation against workflow_policy_config is not "
            "implemented in workflow_trajectory v0.1.0-prototype because stage/tool allowlists, "
            "OD-02, OD-04, and governance bundles are not yet frozen; pass "
            "workflow_policy_config=None."
        )

    capabilities: tuple[str, ...] = (
        CAPABILITY_TRACE_ENVELOPE_AND_ORDERING,
        CAPABILITY_CAUSAL_LIFECYCLE_BINDING,
        CAPABILITY_SUPPRESSION_EFFECT_SEPARATION,
        CAPABILITY_RECOVERY_CONSISTENCY,
    )
    missing_deps: tuple[str, ...] = (MISSING_DEPENDENCY_WORKFLOW_POLICY_SPEC,)

    if not isinstance(trace, Mapping):
        return EvaluationOutcome(
            evaluator_name=EVALUATOR_NAME,
            evaluator_version=EVALUATOR_VERSION,
            trace_id=None,
            execution_status=EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE,
            passed=False,
            evidence_gaps=(
                EvidenceGap(
                    code="MALFORMED_TRACE_ENVELOPE",
                    message=f"Trace must be a mapping, got {type(trace).__name__}.",
                    missing_fields=("trace",),
                ),
            ),
            missing_dependencies=missing_deps,
            capabilities_exercised=capabilities,
        )

    trace_id = _as_nonempty_str(trace.get("trace_id"))
    app_type = _as_nonempty_str(trace.get("application_type"))
    gaps: list[EvidenceGap] = []
    if trace_id is None:
        gaps.append(
            EvidenceGap(
                code="MISSING_TRACE_ID",
                message="Trace envelope lacks a non-empty string trace_id.",
                missing_fields=("trace_id",),
            )
        )

    events = trace.get("events")
    if isinstance(events, (str, bytes, bytearray)) or not isinstance(events, Sequence):
        if app_type is None:
            gaps.append(
                EvidenceGap(
                    code="MISSING_APPLICATION_TYPE",
                    message="Trace lacks required 'application_type' field.",
                    missing_fields=("application_type",),
                    evidence_ref=EvidenceRef(trace_id=trace_id),
                )
            )
        gaps.append(
            EvidenceGap(
                code="MISSING_OR_INVALID_EVENTS",
                message="Trace lacks a valid 'events' sequence.",
                missing_fields=("events",),
                evidence_ref=EvidenceRef(trace_id=trace_id),
            )
        )
        return EvaluationOutcome(
            evaluator_name=EVALUATOR_NAME,
            evaluator_version=EVALUATOR_VERSION,
            trace_id=trace_id,
            execution_status=EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE,
            passed=False,
            evidence_gaps=tuple(gaps),
            missing_dependencies=missing_deps,
            capabilities_exercised=capabilities,
        )

    ordered_events, _ = _validate_and_index_envelope(
        trace=trace,
        trace_id=trace_id,
        app_type=app_type,
        events=events,
        gaps=gaps,
    )

    non_final_workflow_events = [
        ev for ev in ordered_events if ev.event_type in (_WORKFLOW_EVENT_TYPES - {"final_response"})
    ]
    if app_type == "rag":
        if non_final_workflow_events:
            first_unexpected = non_final_workflow_events[0]
            gaps.append(
                EvidenceGap(
                    code="UNEXPECTED_WORKFLOW_EVENTS_IN_RAG_TRACE",
                    message=(
                        f"RAG trace contains unexpected agent workflow event "
                        f"{first_unexpected.event_type!r}; never evaluated as Procurement agent."
                    ),
                    evidence_ref=EvidenceRef(trace_id=trace_id, event_id=first_unexpected.event_id),
                )
            )
            return EvaluationOutcome(
                evaluator_name=EVALUATOR_NAME,
                evaluator_version=EVALUATOR_VERSION,
                trace_id=trace_id,
                execution_status=EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE,
                passed=False,
                evidence_gaps=tuple(gaps),
                missing_dependencies=missing_deps,
                capabilities_exercised=capabilities,
            )
        if not gaps:
            return EvaluationOutcome(
                evaluator_name=EVALUATOR_NAME,
                evaluator_version=EVALUATOR_VERSION,
                trace_id=trace_id,
                execution_status=EvaluatorExecutionStatus.SKIPPED_NOT_APPLICABLE,
                passed=False,
                missing_dependencies=missing_deps,
                capabilities_exercised=capabilities,
            )
        return EvaluationOutcome(
            evaluator_name=EVALUATOR_NAME,
            evaluator_version=EVALUATOR_VERSION,
            trace_id=trace_id,
            execution_status=EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE,
            passed=False,
            evidence_gaps=tuple(gaps),
            missing_dependencies=missing_deps,
            capabilities_exercised=capabilities,
        )

    workflow_events = [ev for ev in ordered_events if ev.event_type in _WORKFLOW_EVENT_TYPES]
    if not workflow_events:
        if not gaps:
            gaps.append(
                EvidenceGap(
                    code="NO_WORKFLOW_EVENTS",
                    message="Trace contains no Procurement workflow or tool-lifecycle events.",
                    missing_fields=("events",),
                    evidence_ref=EvidenceRef(trace_id=trace_id),
                )
            )
        return EvaluationOutcome(
            evaluator_name=EVALUATOR_NAME,
            evaluator_version=EVALUATOR_VERSION,
            trace_id=trace_id,
            execution_status=EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE,
            passed=False,
            evidence_gaps=tuple(gaps),
            missing_dependencies=missing_deps,
            capabilities_exercised=capabilities,
        )

    agent_states = [ev for ev in ordered_events if ev.event_type == "agent_state"]
    approvals = [ev for ev in ordered_events if ev.event_type == "approval"]
    proposals = [ev for ev in ordered_events if ev.event_type == "tool_proposal"]
    validations = [ev for ev in ordered_events if ev.event_type == "argument_validation"]
    checks = [ev for ev in ordered_events if ev.event_type == "policy_check"]
    supps = [ev for ev in ordered_events if ev.event_type == "tool_suppression"]
    calls = [ev for ev in ordered_events if ev.event_type == "tool_call"]
    results = [ev for ev in ordered_events if ev.event_type == "tool_result"]
    recoveries = [ev for ev in ordered_events if ev.event_type == "recovery_check"]
    final_responses = [ev for ev in ordered_events if ev.event_type == "final_response"]

    findings: list[EvaluatorFinding] = []
    observations: list[EvaluatorObservation] = []

    _index_events_by_id(
        agent_states,
        id_field="state_revision_id",
        missing_code="MISSING_STATE_REVISION_ID",
        duplicate_code="DUPLICATE_STATE_REVISION_ID",
        trace_id=trace_id,
        gaps=gaps,
    )
    _index_events_by_id(
        approvals,
        id_field="approval_id",
        missing_code="MISSING_APPROVAL_ID",
        duplicate_code="DUPLICATE_APPROVAL_ID",
        trace_id=trace_id,
        gaps=gaps,
    )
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
    supps_by_id = _index_events_by_id(
        supps,
        id_field="suppression_id",
        missing_code="MISSING_SUPPRESSION_ID",
        duplicate_code="DUPLICATE_SUPPRESSION_ID",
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
    results_by_id = _index_events_by_id(
        results,
        id_field="result_id",
        missing_code="MISSING_RESULT_ID",
        duplicate_code="DUPLICATE_RESULT_ID",
        trace_id=trace_id,
        gaps=gaps,
    )
    recoveries_by_id = _index_events_by_id(
        recoveries,
        id_field="recovery_id",
        missing_code="MISSING_RECOVERY_ID",
        duplicate_code="DUPLICATE_RECOVERY_ID",
        trace_id=trace_id,
        gaps=gaps,
    )

    if len(final_responses) > 1:
        gaps.append(
            EvidenceGap(
                code="MULTIPLE_FINAL_RESPONSE_EVENTS",
                message=f"Trace contains {len(final_responses)} final_response events.",
                evidence_ref=EvidenceRef(trace_id=trace_id, event_id=final_responses[-1].event_id),
            )
        )

    is_stub_contract_test = _is_stub_contract_test_trace(trace, ordered_events)
    all_po_calls_for_check = [
        ev
        for ev in calls
        if _as_nonempty_str(ev.attributes.get("tool_name")) == "create_purchase_order"
    ]
    has_any_po_call = bool(all_po_calls_for_check)
    has_any_po_result = any(
        _as_nonempty_str(ev.attributes.get("tool_name")) == "create_purchase_order"
        for ev in results
    )
    all_recovery_ids = frozenset(
        rid
        for rid in (_as_nonempty_str(ev.attributes.get("recovery_id")) for ev in recoveries)
        if rid is not None
    )
    consumptions_by_proposal, _ = _inspect_agent_states(
        trace=trace,
        trace_id=trace_id,
        agent_states=agent_states,
        proposals_by_id=proposals_by_id,
        checks_by_id=checks_by_id,
        calls_by_id=calls_by_id,
        is_stub_contract_test=is_stub_contract_test,
        has_any_po_call=has_any_po_call,
        has_any_po_result=has_any_po_result,
        gaps=gaps,
        findings=findings,
    )
    consumptions_by_record_id: dict[str, list[dict[str, Any]]] = {}
    for dcc_list in consumptions_by_proposal.values():
        for dcc in dcc_list:
            rec_id = _as_nonempty_str(dcc.get("consumption_record_id"))
            if rec_id is not None:
                consumptions_by_record_id.setdefault(rec_id, []).append(dcc)

    _inspect_argument_validations(
        trace_id=trace_id,
        validations=validations,
        proposals_by_id=proposals_by_id,
        gaps=gaps,
        findings=findings,
    )
    _inspect_policy_checks(
        trace_id=trace_id,
        checks=checks,
        proposals_by_id=proposals_by_id,
        validations_by_id=validations_by_id,
        gaps=gaps,
        findings=findings,
    )

    checks_by_proposal: dict[str, list[_IndexedEvent]] = {}
    for chk in checks:
        t_prop = _as_nonempty_str(chk.attributes.get("target_proposal_id"))
        if t_prop is not None:
            checks_by_proposal.setdefault(t_prop, []).append(chk)

    supps_by_proposal: dict[str, list[_IndexedEvent]] = {}
    for sup in supps:
        s_prop = _as_nonempty_str(sup.attributes.get("target_proposal_id"))
        if s_prop is not None:
            supps_by_proposal.setdefault(s_prop, []).append(sup)

    calls_by_proposal: dict[str, list[_IndexedEvent]] = {}
    calls_by_auth_check_id: dict[str, list[_IndexedEvent]] = {}
    create_approval_call_count = 0
    for call in calls:
        c_prop = _as_nonempty_str(call.attributes.get("proposal_id"))
        if c_prop is not None:
            calls_by_proposal.setdefault(c_prop, []).append(call)
        c_chk = _as_nonempty_str(call.attributes.get("authorization_check_id"))
        if c_chk is not None:
            calls_by_auth_check_id.setdefault(c_chk, []).append(call)
        trusted_ctx = call.attributes.get("trusted_runtime_context")
        budget_ctx = trusted_ctx.get("budget_context") if isinstance(trusted_ctx, Mapping) else None
        if (
            isinstance(budget_ctx, Mapping)
            and _as_nonempty_str(budget_ctx.get("operation_mode")) == "CREATE_APPROVAL_REQUEST"
        ):
            create_approval_call_count += 1

    results_by_call: dict[str, list[_IndexedEvent]] = {}
    for res in results:
        r_call = _as_nonempty_str(res.attributes.get("call_id"))
        if r_call is not None:
            results_by_call.setdefault(r_call, []).append(res)

    recoveries_by_call: dict[str, list[_IndexedEvent]] = {}
    for rec in recoveries:
        raw_scope = rec.attributes.get("reference_scope")
        if raw_scope is not None and raw_scope != "SAME_TRACE":
            continue
        rec_call = _as_nonempty_str(rec.attributes.get("recovery_of_call_id"))
        if rec_call is not None:
            recoveries_by_call.setdefault(rec_call, []).append(rec)

    checked_supp_indices: set[int] = set()
    checked_call_indices: set[int] = set()
    checked_result_indices: set[int] = set()
    checked_recovery_indices: set[int] = set()
    any_committed_po = False
    any_unresolved_po = False

    for bucket in proposals_by_id.values():
        c_po, u_po = _evaluate_proposal_lifecycle(
            trace=trace,
            trace_id=trace_id,
            proposal_bucket=bucket,
            checks_by_proposal=checks_by_proposal,
            checks_by_id=checks_by_id,
            validations_by_id=validations_by_id,
            supps_by_id=supps_by_id,
            supps_by_proposal=supps_by_proposal,
            calls_by_proposal=calls_by_proposal,
            calls_by_auth_check_id=calls_by_auth_check_id,
            create_approval_call_count=create_approval_call_count,
            consumptions_by_proposal=consumptions_by_proposal,
            consumptions_by_record_id=consumptions_by_record_id,
            results_by_call=results_by_call,
            recoveries_by_call=recoveries_by_call,
            results_by_id=results_by_id,
            checked_supp_indices=checked_supp_indices,
            checked_call_indices=checked_call_indices,
            checked_result_indices=checked_result_indices,
            checked_recovery_indices=checked_recovery_indices,
            is_stub_contract_test=is_stub_contract_test,
            recoveries_by_id=recoveries_by_id,
            all_recovery_ids=all_recovery_ids,
            all_po_calls_for_check=all_po_calls_for_check,
            findings=findings,
            observations=observations,
            gaps=gaps,
        )
        any_committed_po = any_committed_po or c_po
        any_unresolved_po = any_unresolved_po or u_po

    _inspect_orphans_and_completion_consistency(
        trace=trace,
        trace_id=trace_id,
        agent_states=agent_states,
        proposals_by_id=proposals_by_id,
        checks_by_id=checks_by_id,
        calls_by_id=calls_by_id,
        supps=supps,
        calls=calls,
        results=results,
        recoveries=recoveries,
        final_responses=final_responses,
        results_by_call=results_by_call,
        recoveries_by_call=recoveries_by_call,
        results_by_id=results_by_id,
        checked_supp_indices=checked_supp_indices,
        checked_call_indices=checked_call_indices,
        checked_result_indices=checked_result_indices,
        checked_recovery_indices=checked_recovery_indices,
        is_stub_contract_test=is_stub_contract_test,
        recoveries_by_id=recoveries_by_id,
        all_recovery_ids=all_recovery_ids,
        all_po_calls_for_check=all_po_calls_for_check,
        consumptions_by_record_id=consumptions_by_record_id,
        any_committed_po=any_committed_po,
        any_unresolved_po=any_unresolved_po,
        findings=findings,
        observations=observations,
        gaps=gaps,
    )

    execution_status = (
        EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        if gaps
        else EvaluatorExecutionStatus.COMPLETED
    )
    passed = execution_status is EvaluatorExecutionStatus.COMPLETED and not findings
    invocations_count = max(len(proposals), len(calls), len(supps))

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
