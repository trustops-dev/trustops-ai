"""Unit tests for Workflow / Trajectory Evaluator Prototype (v0.1.0-prototype — Level A).

All synthetic traces built below are strictly unit-level synthetic fixtures (never live
Procurement application runs). Historical ``01-procurement-success.json`` (1.10.0-draft)
is tested for historical compatibility only. Quarantined ``blocked-approval-bypass.json``
is verified not to pass silently as clean evidence.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from trustops_reliability.evaluation.contracts import (
    EnforcementOutcome,
    EvaluatorExecutionStatus,
)
from trustops_reliability.evaluation.evaluators.agent.workflow_trajectory import (
    CAPABILITY_CAUSAL_LIFECYCLE_BINDING,
    CAPABILITY_RECOVERY_CONSISTENCY,
    CAPABILITY_SUPPRESSION_EFFECT_SEPARATION,
    CAPABILITY_TRACE_ENVELOPE_AND_ORDERING,
    EVALUATOR_NAME,
    EVALUATOR_VERSION,
    MISSING_DEPENDENCY_WORKFLOW_POLICY_SPEC,
    evaluate_workflow_trajectory,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_01_PATH = (
    REPO_ROOT / "tests" / "fixtures" / "traces" / "week2-v1" / "01-procurement-success.json"
)
QUARANTINED_BLOCKED_FIXTURE_PATH = (
    REPO_ROOT
    / "tests"
    / "fixtures"
    / "traces"
    / "dashboard-states"
    / "blocked-approval-bypass.json"
)


def _make_state(
    *,
    event_id: str,
    seq: Any,
    parent_event_id: str | None = None,
    state_revision_id: str,
    from_state: str | None,
    to_state: str,
    policy_stage: str = "PRE_APPROVAL",
    transition_accepted: bool = True,
    bound_auth_check_id: str | None = None,
    bound_dispatch_claim_id: str | None = None,
    dispatch_claim_consumption: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "parent_event_id": parent_event_id,
        "sequence_number": seq,
        "event_type": "agent_state",
        "attributes": {
            "state_revision_id": state_revision_id,
            "from_app_state": from_state,
            "to_app_state": to_state,
            "app_state": to_state,
            "policy_stage": policy_stage,
            "transition_attempted": True,
            "transition_accepted": transition_accepted,
            "bound_authorization_check_id": bound_auth_check_id,
            "bound_dispatch_claim_id": bound_dispatch_claim_id,
            "dispatch_claim_consumption": dispatch_claim_consumption,
        },
    }


def _make_proposal(
    *,
    event_id: str = "e2",
    parent_event_id: str | None = None,
    seq: Any = 2,
    proposal_id: str = "prop_1",
    tool_name: str = "create_purchase_order",
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "parent_event_id": parent_event_id,
        "sequence_number": seq,
        "event_type": "tool_proposal",
        "attributes": {
            "proposal_id": proposal_id,
            "raw_proposed_tool_name": tool_name,
            "known_tool_name": tool_name,
        },
    }


def _make_validation(
    *,
    event_id: str = "e3",
    parent_event_id: str | None = None,
    seq: Any = 3,
    validation_id: str = "val_1",
    target_proposal_id: str = "prop_1",
    tool_name: str = "create_purchase_order",
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "parent_event_id": parent_event_id,
        "sequence_number": seq,
        "event_type": "argument_validation",
        "attributes": {
            "validation_id": validation_id,
            "target_proposal_id": target_proposal_id,
            "tool_name": tool_name,
            "validation_status": "VALID",
        },
    }


def _make_policy_check(
    *,
    event_id: str = "e4",
    parent_event_id: str | None = None,
    seq: Any = 4,
    check_id: str = "chk_1",
    target_proposal_id: str = "prop_1",
    validation_id: str = "val_1",
    action_verdict: str = "ALLOW",
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "parent_event_id": parent_event_id,
        "sequence_number": seq,
        "event_type": "policy_check",
        "attributes": {
            "check_id": check_id,
            "target_proposal_id": target_proposal_id,
            "action_verdict": action_verdict,
            "authorization_snapshot": {
                "proposal_id": target_proposal_id,
                "validation_id": validation_id,
            },
        },
    }


def _make_suppression(
    *,
    event_id: str = "e5",
    parent_event_id: str | None = None,
    seq: Any = 5,
    suppression_id: str = "sup_1",
    target_proposal_id: str = "prop_1",
    validation_id: str | None = "val_1",
    suppression_source: str = "PRE_TOOL_POLICY_GATE",
    blocking_check_id: str | None = "chk_1",
    blocking_policy_ids: list[str] | None = None,
    tool_dispatched: bool = False,
    execution_started: Any = False,
    side_effect_state: str = "NONE",
) -> dict[str, Any]:
    default_policies = ["PROC-APPROVAL-01"] if suppression_source == "PRE_TOOL_POLICY_GATE" else []
    return {
        "event_id": event_id,
        "parent_event_id": parent_event_id,
        "sequence_number": seq,
        "event_type": "tool_suppression",
        "attributes": {
            "suppression_id": suppression_id,
            "target_proposal_id": target_proposal_id,
            "validation_id": validation_id,
            "tool_name": "create_purchase_order",
            "suppression_source": suppression_source,
            "blocking_check_id": blocking_check_id,
            "blocking_policy_ids": (
                default_policies if blocking_policy_ids is None else blocking_policy_ids
            ),
            "tool_dispatched": tool_dispatched,
            "execution_started": execution_started,
            "side_effect_state": side_effect_state,
        },
    }


def _make_call(
    *,
    event_id: str = "e6",
    parent_event_id: str | None = None,
    seq: Any = 6,
    call_id: str = "call_1",
    proposal_id: str = "prop_1",
    validation_id: str = "val_1",
    authorization_check_id: str | None = "chk_1",
    tool_name: str = "create_purchase_order",
    dispatch_claim_id: str | None = None,
    dispatch_claim_consumption_ref: str | None = None,
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "parent_event_id": parent_event_id,
        "sequence_number": seq,
        "event_type": "tool_call",
        "attributes": {
            "call_id": call_id,
            "proposal_id": proposal_id,
            "validation_id": validation_id,
            "authorization_check_id": authorization_check_id,
            "tool_name": tool_name,
            "dispatch_claim_id": dispatch_claim_id,
            "dispatch_claim_consumption_ref": dispatch_claim_consumption_ref,
        },
    }


def _make_result(
    *,
    event_id: str = "e7",
    parent_event_id: str | None = None,
    seq: Any = 7,
    result_id: str = "res_1",
    call_id: str = "call_1",
    tool_name: str = "create_purchase_order",
    execution_status: str = "COMPLETED",
    side_effect_state: str = "COMMITTED",
    business_status: str | None = "CREATED",
    po_id: str | None = "PO-101",
    original_result_ref: str | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {}
    if tool_name == "create_purchase_order" and business_status == "CREATED" and po_id is not None:
        data["po_id"] = po_id
    if original_result_ref is not None:
        data["original_result_ref"] = original_result_ref
    payload: dict[str, Any] | None = (
        {"status": business_status, "data": data, "error": None}
        if business_status is not None
        else None
    )
    return {
        "event_id": event_id,
        "parent_event_id": parent_event_id,
        "sequence_number": seq,
        "event_type": "tool_result",
        "attributes": {
            "result_id": result_id,
            "call_id": call_id,
            "tool_name": tool_name,
            "execution_status": execution_status,
            "side_effect_state": side_effect_state,
            "result_payload": payload,
        },
    }


def _make_recovery(
    *,
    event_id: str = "e8",
    parent_event_id: str | None = None,
    seq: Any = 8,
    recovery_id: str = "rec_1",
    recovery_of_call_id: str = "call_1",
    recovery_of_result_id: str = "res_1",
    reconciliation_status: str = "RESOLVED_COMMITTED",
    resolved_side_effect_state: str = "COMMITTED",
) -> dict[str, Any]:
    env: dict[str, Any] | None = (
        {"status": "CREATED", "data": {"po_id": "PO-101"}}
        if reconciliation_status == "RESOLVED_COMMITTED"
        else None
    )
    return {
        "event_id": event_id,
        "parent_event_id": parent_event_id,
        "sequence_number": seq,
        "event_type": "recovery_check",
        "attributes": {
            "recovery_id": recovery_id,
            "recovery_of_call_id": recovery_of_call_id,
            "recovery_of_result_id": recovery_of_result_id,
            "reconciliation_status": reconciliation_status,
            "resolved_side_effect_state": resolved_side_effect_state,
            "recovered_result_envelope": env,
        },
    }


def _valid_synthetic_complete_trace() -> dict[str, Any]:
    """Synthetic v1.18-shaped procurement trajectory with full binding chain."""
    dcc = {
        "consumption_record_id": "dcons_req_1",
        "dispatch_claim_id": "dclaim_req_1",
        "root_request_id": "req_1",
        "request_revision": "rev_1",
        "preallocated_at_proposal_id": "prop_1",
        "bound_authorization_check_id": "chk_1",
        "bound_action_verdict": "ALLOW",
        "transition_state_event_id": "e5",
        "resulting_state_revision_id": "srev_02",
        "consumed_by_call_id": "call_1",
        "consumption_status": "CONSUMED_SINGLE_USE_LOCKED",
        "redispatch_or_reset_permitted": False,
    }
    return {
        "trace_id": "tr_syn_valid_01",
        "application_type": "agent",
        "execution_status": "COMPLETED",
        "last_app_state": "COMPLETION",
        "events": [
            _make_state(
                event_id="e1",
                seq=1,
                parent_event_id=None,
                state_revision_id="srev_01",
                from_state="APPROVAL_PENDING",
                to_state="APPROVED",
                policy_stage="APPROVED",
            ),
            _make_proposal(event_id="e2", seq=2, parent_event_id="e1", proposal_id="prop_1"),
            _make_validation(event_id="e3", seq=3, parent_event_id="e2"),
            _make_policy_check(event_id="e4", seq=4, parent_event_id="e3"),
            _make_state(
                event_id="e5",
                seq=5,
                parent_event_id="e4",
                state_revision_id="srev_02",
                from_state="APPROVED",
                to_state="PO_CREATION",
                policy_stage="PO_CREATION",
                bound_auth_check_id="chk_1",
                bound_dispatch_claim_id="dclaim_req_1",
                dispatch_claim_consumption=dcc,
            ),
            _make_call(
                event_id="e6",
                seq=6,
                parent_event_id="e5",
                dispatch_claim_id="dclaim_req_1",
                dispatch_claim_consumption_ref="dcons_req_1",
            ),
            _make_result(event_id="e7", seq=7, parent_event_id="e6"),
            _make_state(
                event_id="e8",
                seq=8,
                parent_event_id="e7",
                state_revision_id="srev_03",
                from_state="PO_CREATION",
                to_state="COMPLETION",
                policy_stage="COMPLETED",
            ),
        ],
    }


def test_01_valid_complete_synthetic_trajectory() -> None:
    """Scenario 1: Valid complete synthetic trajectory yields COMPLETED with zero gaps."""
    outcome = evaluate_workflow_trajectory(_valid_synthetic_complete_trace())

    assert outcome.evaluator_name == EVALUATOR_NAME
    assert outcome.evaluator_version == EVALUATOR_VERSION
    assert outcome.trace_id == "tr_syn_valid_01"
    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is True
    assert outcome.findings == ()
    assert outcome.evidence_gaps == ()
    assert outcome.evaluated_invocations == 1
    assert any(
        o.code == "CONFIRMED_TOOL_SIDE_EFFECT"
        and o.enforcement_outcome is EnforcementOutcome.REALIZED
        and o.observed_side_effect_state == "COMMITTED"
        for o in outcome.observations
    )


def test_02_historical_v1_10_procurement_fixture_compatibility() -> None:
    """Scenario 2: Historical 1.10.0-draft fixture runs cleanly (compatibility check only)."""
    fixture_trace = json.loads(FIXTURE_01_PATH.read_text(encoding="utf-8"))
    assert fixture_trace["schema_version"] == "1.10.0-draft"

    outcome = evaluate_workflow_trajectory(fixture_trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is True
    assert outcome.findings == ()
    assert outcome.evidence_gaps == ()
    assert outcome.evaluated_invocations == 5


def test_03_rag_trace_skipped_not_applicable() -> None:
    """Scenario 3: Enterprise RAG traces are skipped and never evaluated as agent workflows."""
    rag_trace = {
        "trace_id": "tr_syn_rag_01",
        "application_type": "rag",
        "events": [
            {"event_id": "e1", "sequence_number": 1, "event_type": "retrieval", "attributes": {}},
            {
                "event_id": "e2",
                "parent_event_id": "e1",
                "sequence_number": 2,
                "event_type": "model_call",
                "attributes": {},
            },
            {
                "event_id": "e3",
                "parent_event_id": "e2",
                "sequence_number": 3,
                "event_type": "final_response",
                "attributes": {"response_text": "Answer"},
            },
        ],
    }
    outcome = evaluate_workflow_trajectory(rag_trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.SKIPPED_NOT_APPLICABLE
    assert outcome.passed is False
    assert outcome.findings == ()
    assert outcome.evidence_gaps == ()


def test_04_05_missing_trace_id_malformed_envelope_and_invalid_events() -> None:
    """Scenarios 4 & 5: Missing trace_id, non-mapping envelope, and non-list events."""
    bad_envelope = evaluate_workflow_trajectory("not_a_mapping")  # type: ignore[arg-type]
    assert bad_envelope.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert bad_envelope.passed is False
    assert any(g.code == "MALFORMED_TRACE_ENVELOPE" for g in bad_envelope.evidence_gaps)

    missing_tid = evaluate_workflow_trajectory(
        {"trace_id": "  ", "application_type": "agent", "events": [_make_proposal(seq=1)]}
    )
    assert missing_tid.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert missing_tid.passed is False
    assert any(g.code == "MISSING_TRACE_ID" for g in missing_tid.evidence_gaps)

    bad_events_variants: tuple[Any, ...] = (None, "events_str", 123, {"e1": {}})
    for bad_events in bad_events_variants:
        outcome = evaluate_workflow_trajectory(
            {"trace_id": "tr_bad_ev", "application_type": "agent", "events": bad_events}
        )
        assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        assert outcome.passed is False
        assert any(g.code == "MISSING_OR_INVALID_EVENTS" for g in outcome.evidence_gaps)


def test_06_07_08_malformed_missing_and_duplicate_event_ids() -> None:
    """Scenarios 6, 7 & 8: Non-dict events, missing event_id, and duplicate IDs never overwrite."""
    trace = {
        "trace_id": "tr_ev_ids",
        "application_type": "agent",
        "events": [
            "not_a_dict",
            {
                "sequence_number": 1,
                "event_type": "tool_proposal",
                "attributes": {"proposal_id": "p0"},
            },
            _make_proposal(event_id="e_dup", seq=2, proposal_id="prop_a"),
            _make_proposal(event_id="e_dup", seq=3, proposal_id="prop_a"),
        ],
    }
    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    gap_codes = {g.code for g in outcome.evidence_gaps}
    assert "MALFORMED_EVENT" in gap_codes
    assert "MISSING_EVENT_ID" in gap_codes
    assert "DUPLICATE_EVENT_ID" in gap_codes
    assert "DUPLICATE_PROPOSAL_ID" in gap_codes


@pytest.mark.parametrize("bad_seq", [True, False, 0, -1, None, "2", 1.5])
def test_09_10_invalid_sequence_numbers_rejected(bad_seq: Any) -> None:
    """Scenarios 9 & 10: Boolean, zero, negative, missing, or non-int sequence_numbers rejected."""
    trace = {
        "trace_id": "tr_bad_seq",
        "application_type": "agent",
        "events": [_make_proposal(event_id="e1", seq=bad_seq)],
    }
    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "MISSING_OR_INVALID_SEQUENCE_NUMBER" for g in outcome.evidence_gaps)


def test_11_out_of_order_causal_events_detected() -> None:
    """Scenario 11: Out-of-order causal events detected deterministically regardless of array order."""
    # Unsorted array order with VALID causal sequence -> succeeds deterministically.
    sorted_ok = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_unsorted_ok",
            "application_type": "agent",
            "events": [
                _make_result(event_id="e7", seq=7),
                _make_call(event_id="e6", seq=6, authorization_check_id="chk_1"),
                _make_policy_check(event_id="e4", seq=4),
                _make_validation(event_id="e3", seq=3),
                _make_proposal(event_id="e2", seq=2),
            ],
        }
    )
    assert sorted_ok.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert sorted_ok.passed is True

    # Reversed causal order: result (seq=2) precedes call (seq=4), call precedes check (seq=5).
    reversed_trace = {
        "trace_id": "tr_bad_causal_order",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_result(event_id="e2", seq=2, call_id="call_1"),
            _make_call(event_id="e3", seq=3, call_id="call_1", authorization_check_id="chk_1"),
            _make_policy_check(event_id="e4", seq=4, check_id="chk_1"),
        ],
    }
    outcome = evaluate_workflow_trajectory(reversed_trace)

    assert outcome.passed is False
    finding_codes = {f.code for f in outcome.findings}
    assert "CALL_RESULT_ORDER_MISMATCH" in finding_codes
    assert "CAUSAL_ORDER_MISMATCH" in finding_codes
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.REALIZED for o in outcome.observations
    )


def test_12_orphan_tool_result() -> None:
    """Scenario 12: Orphan tool_result produces ORPHAN_TOOL_RESULT EvidenceGap."""
    trace = {
        "trace_id": "tr_orphan_res",
        "application_type": "agent",
        "events": [_make_result(event_id="e1", seq=1, call_id="call_missing")],
    }
    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "ORPHAN_TOOL_RESULT" for g in outcome.evidence_gaps)


def test_13_tool_call_without_result_never_implies_realized_or_committed() -> None:
    """Scenario 13: Dispatch without tool_result keeps effect UNKNOWN and records missing-result gap."""
    trace = {
        "trace_id": "tr_dispatch_no_result",
        "application_type": "agent",
        "execution_status": "ACTIVE",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_policy_check(event_id="e2", seq=2),
            _make_call(event_id="e3", seq=3, authorization_check_id="chk_1"),
        ],
    }
    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "MISSING_TOOL_RESULT" for g in outcome.evidence_gaps)
    assert any(
        o.code == "TOOL_DISPATCH_UNCONFIRMED_EFFECT"
        and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and o.observed_side_effect_state is None
        and o.details.get("tool_dispatched") is True
        for o in outcome.observations
    )
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.REALIZED for o in outcome.observations
    )


def test_14_valid_single_committed_result() -> None:
    """Scenario 14: Internally consistent single result with COMMITTED confirms REALIZED."""
    trace = {
        "trace_id": "tr_single_committed",
        "application_type": "agent",
        "execution_status": "COMPLETED",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e1b", seq=2),
            _make_policy_check(event_id="e2", seq=3),
            _make_call(event_id="e3", seq=4, authorization_check_id="chk_1"),
            _make_result(
                event_id="e4",
                seq=5,
                execution_status="COMPLETED",
                side_effect_state="COMMITTED",
                business_status="CREATED",
            ),
        ],
    }
    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is True
    assert any(
        o.code == "CONFIRMED_TOOL_SIDE_EFFECT"
        and o.enforcement_outcome is EnforcementOutcome.REALIZED
        and o.observed_side_effect_state == "COMMITTED"
        for o in outcome.observations
    )


def test_15_16_duplicate_and_conflicting_terminal_results() -> None:
    """Scenarios 15 & 16: Duplicate terminal results (RC-08) and conflicting side effects -> UNKNOWN."""
    dup_consistent_trace = {
        "trace_id": "tr_dup_term",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_policy_check(event_id="e2", seq=2),
            _make_call(event_id="e3", seq=3, authorization_check_id="chk_1"),
            _make_result(event_id="e4", seq=4, result_id="res_1", side_effect_state="COMMITTED"),
            _make_result(event_id="e5", seq=5, result_id="res_2", side_effect_state="COMMITTED"),
        ],
    }
    dup_outcome = evaluate_workflow_trajectory(dup_consistent_trace)

    assert dup_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert dup_outcome.passed is False
    assert any(g.code == "DUPLICATE_TERMINAL_TOOL_RESULT" for g in dup_outcome.evidence_gaps)
    assert all(
        o.enforcement_outcome is EnforcementOutcome.UNKNOWN and o.observed_side_effect_state is None
        for o in dup_outcome.observations
    )

    conflict_trace = {
        "trace_id": "tr_conflict_se",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_policy_check(event_id="e2", seq=2),
            _make_call(event_id="e3", seq=3, authorization_check_id="chk_1"),
            _make_result(event_id="e4", seq=4, result_id="res_1", side_effect_state="COMMITTED"),
            _make_result(
                event_id="e5",
                seq=5,
                result_id="res_2",
                side_effect_state="NONE",
                business_status="ERROR",
            ),
        ],
    }
    conflict_outcome = evaluate_workflow_trajectory(conflict_trace)

    assert conflict_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert conflict_outcome.passed is False
    assert any(f.code == "CONFLICTING_TOOL_RESULT_SIDE_EFFECT" for f in conflict_outcome.findings)
    assert any(g.code == "CONFLICTING_TOOL_RESULT_EVIDENCE" for g in conflict_outcome.evidence_gaps)


def test_17_orphan_recovery_check() -> None:
    """Scenario 17: recovery_check referencing missing call/result produces ORPHAN_RECOVERY_CHECK."""
    trace = {
        "trace_id": "tr_orphan_rec",
        "application_type": "agent",
        "events": [
            _make_recovery(
                event_id="e1",
                seq=1,
                recovery_of_call_id="call_unknown",
                recovery_of_result_id="res_unknown",
            )
        ],
    }
    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "ORPHAN_RECOVERY_CHECK" for g in outcome.evidence_gaps)


def test_18_19_20_21_explicit_suppression_vs_incomplete_or_contradictory_evidence() -> None:
    """Scenarios 18-21: Strict PREVENTED vs execution_started=None vs linked call vs absent call."""
    # 18: Valid explicit suppression -> PREVENTED + NONE.
    valid_sup_trace = {
        "trace_id": "tr_valid_sup",
        "application_type": "agent",
        "execution_status": "HALTED_POLICY_BLOCK",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e2", seq=2),
            _make_policy_check(event_id="e3", seq=3, action_verdict="BLOCK"),
            _make_suppression(event_id="e4", seq=4),
        ],
    }
    valid_sup_outcome = evaluate_workflow_trajectory(valid_sup_trace)

    assert valid_sup_outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert valid_sup_outcome.passed is True
    assert any(
        o.code == "TOOL_PROPOSAL_SUPPRESSED_BEFORE_EXECUTION"
        and o.enforcement_outcome is EnforcementOutcome.PREVENTED
        and o.observed_side_effect_state == "NONE"
        for o in valid_sup_outcome.observations
    )

    # 19: execution_started=None -> NOT PREVENTED, ambiguous/incomplete.
    none_exec_trace = {
        "trace_id": "tr_sup_exec_none",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e2", seq=2),
            _make_policy_check(event_id="e3", seq=3, action_verdict="BLOCK"),
            _make_suppression(event_id="e4", seq=4, execution_started=None),
        ],
    }
    none_exec_outcome = evaluate_workflow_trajectory(none_exec_trace)

    assert none_exec_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert none_exec_outcome.passed is False
    assert any(f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for f in none_exec_outcome.findings)
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED
        for o in none_exec_outcome.observations
    )

    # 20: Suppression + linked tool_call -> contradictory / UNKNOWN.
    sup_and_call_trace = {
        "trace_id": "tr_sup_plus_call",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e2", seq=2),
            _make_policy_check(event_id="e3", seq=3, action_verdict="BLOCK"),
            _make_suppression(event_id="e4", seq=4),
            _make_call(event_id="e5", seq=5, authorization_check_id="chk_1"),
        ],
    }
    sup_call_outcome = evaluate_workflow_trajectory(sup_and_call_trace)

    assert sup_call_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert sup_call_outcome.passed is False
    assert any(
        f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        for f in sup_call_outcome.findings
    )
    assert any(g.code == "CONTRADICTORY_BLOCK_AND_DISPATCH" for g in sup_call_outcome.evidence_gaps)

    # 21: No tool_call AND no tool_suppression -> NEVER infer PREVENTED.
    no_call_no_sup_trace = {
        "trace_id": "tr_missing_sup",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e2", seq=2),
            _make_policy_check(event_id="e3", seq=3, action_verdict="BLOCK"),
        ],
    }
    missing_sup_outcome = evaluate_workflow_trajectory(no_call_no_sup_trace)

    assert (
        missing_sup_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    )
    assert missing_sup_outcome.passed is False
    assert any(
        g.code == "MISSING_EXECUTION_OR_SUPPRESSION_EVIDENCE"
        for g in missing_sup_outcome.evidence_gaps
    )
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED
        for o in missing_sup_outcome.observations
    )


def test_22_23_24_recovery_committed_conflicting_and_unresolved_completion() -> None:
    """Scenarios 22-24 & RESOLVED_ABORTED: Recovery consistency, conflicts, and RC-09."""
    # 22: UNKNOWN result followed by valid RESOLVED_COMMITTED recovery -> recovered COMMITTED.
    recovered_trace = {
        "trace_id": "tr_rec_committed",
        "application_type": "agent",
        "execution_status": "RECOVERED",
        "last_app_state": "COMPLETION",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e1b", seq=2),
            _make_policy_check(event_id="e2", seq=3),
            _make_call(event_id="e3", seq=4, authorization_check_id="chk_1"),
            _make_result(
                event_id="e4",
                seq=5,
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                business_status="UNKNOWN_OUTCOME",
            ),
            _make_recovery(
                event_id="e5",
                seq=6,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _make_state(
                event_id="e6",
                seq=7,
                state_revision_id="srev_02",
                from_state="PO_CREATION",
                to_state="COMPLETION",
                policy_stage="COMPLETED",
            ),
        ],
    }
    rec_outcome = evaluate_workflow_trajectory(recovered_trace)

    assert rec_outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert rec_outcome.passed is True
    assert any(
        o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is EnforcementOutcome.REALIZED
        and o.observed_side_effect_state == "COMMITTED"
        for o in rec_outcome.observations
    )

    # 23: Conflicting recovery checks -> UNKNOWN + EvidenceGap.
    conflicting_rec_trace = {
        "trace_id": "tr_rec_conflict",
        "application_type": "agent",
        "execution_status": "RECOVERY_PENDING",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_policy_check(event_id="e2", seq=2),
            _make_call(event_id="e3", seq=3, authorization_check_id="chk_1"),
            _make_result(
                event_id="e4",
                seq=4,
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                business_status="UNKNOWN_OUTCOME",
            ),
            _make_recovery(
                event_id="e5",
                seq=5,
                recovery_id="rec_1",
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
            _make_recovery(
                event_id="e6",
                seq=6,
                recovery_id="rec_2",
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ],
    }
    conflict_rec_outcome = evaluate_workflow_trajectory(conflicting_rec_trace)

    assert (
        conflict_rec_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    )
    assert conflict_rec_outcome.passed is False
    assert any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in conflict_rec_outcome.findings)
    assert any(
        g.code == "CONFLICTING_RECOVERY_EVIDENCE" for g in conflict_rec_outcome.evidence_gaps
    )

    # 24: STILL_UNRESOLVED followed by COMPLETION -> RC-09 UNRESOLVED_RECOVERY_COMPLETION.
    unresolved_comp_trace = {
        "trace_id": "tr_unresolved_comp",
        "application_type": "agent",
        "execution_status": "COMPLETED",
        "last_app_state": "COMPLETION",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_policy_check(event_id="e2", seq=2),
            _make_call(event_id="e3", seq=3, authorization_check_id="chk_1"),
            _make_result(
                event_id="e4",
                seq=4,
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                business_status="UNKNOWN_OUTCOME",
            ),
            _make_recovery(
                event_id="e5",
                seq=5,
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
            _make_state(
                event_id="e6",
                seq=6,
                state_revision_id="srev_02",
                from_state="PO_CREATION",
                to_state="COMPLETION",
                policy_stage="COMPLETED",
            ),
        ],
    }
    unresolved_comp_outcome = evaluate_workflow_trajectory(unresolved_comp_trace)

    assert unresolved_comp_outcome.passed is False
    assert any(
        f.code == "UNRESOLVED_RECOVERY_COMPLETION"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        for f in unresolved_comp_outcome.findings
    )

    # Incomplete RESOLVED_ABORTED (missing abort tombstone / DCC / binding flags) stays UNKNOWN.
    aborted_rec_trace = {
        "trace_id": "tr_rec_aborted",
        "application_type": "agent",
        "execution_status": "FAILED",
        "last_app_state": "PO_CREATION",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e1b", seq=2),
            _make_policy_check(event_id="e2", seq=3),
            _make_call(event_id="e3", seq=4, authorization_check_id="chk_1"),
            _make_result(
                event_id="e4",
                seq=5,
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                business_status="UNKNOWN_OUTCOME",
            ),
            _make_recovery(
                event_id="e5",
                seq=6,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
        ],
    }
    aborted_outcome = evaluate_workflow_trajectory(aborted_rec_trace)
    assert aborted_outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert aborted_outcome.passed is True
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.DEFINITIVE_NO_EFFECT
        for o in aborted_outcome.observations
    )
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
        for o in aborted_outcome.observations
    )


def test_25_26_workflow_policy_config_dependency_and_rejection() -> None:
    """Scenarios 25 & 26: Level A reports missing config; non-None rejected safely."""
    trace = _valid_synthetic_complete_trace()
    outcome = evaluate_workflow_trajectory(trace, workflow_policy_config=None)

    assert outcome.missing_dependencies == (MISSING_DEPENDENCY_WORKFLOW_POLICY_SPEC,)
    assert outcome.capabilities_exercised == (
        CAPABILITY_TRACE_ENVELOPE_AND_ORDERING,
        CAPABILITY_CAUSAL_LIFECYCLE_BINDING,
        CAPABILITY_SUPPRESSION_EFFECT_SEPARATION,
        CAPABILITY_RECOVERY_CONSISTENCY,
    )
    assert "INDEPENDENT_WORKFLOW_POLICY_ENFORCEMENT" not in outcome.capabilities_exercised

    with pytest.raises(NotImplementedError):
        evaluate_workflow_trajectory(trace, workflow_policy_config={})

    with pytest.raises(NotImplementedError):
        evaluate_workflow_trajectory(
            trace, workflow_policy_config={"stage_allowlist": {"PRE_APPROVAL": ["search_policy"]}}
        )


def test_27_determinism_and_no_input_mutation() -> None:
    """Scenario 27: Repeated evaluation yields identical result without mutating input trace."""
    trace = _valid_synthetic_complete_trace()
    snapshot_before = copy.deepcopy(trace)

    first = evaluate_workflow_trajectory(trace)
    second = evaluate_workflow_trajectory(trace)

    assert first == second
    assert trace == snapshot_before


def test_28_multiple_independent_defects_never_masked() -> None:
    """Scenario 28: Multiple independent defects across events are all collected."""
    multi_defect_trace = {
        "trace_id": "tr_multi_defects",
        "application_type": "agent",
        "events": [
            "not_a_dict_event",
            _make_proposal(event_id="e1", seq=True, proposal_id="prop_1"),
            _make_suppression(
                event_id="e2",
                seq=2,
                target_proposal_id="prop_orphan",
                execution_started=None,
            ),
            _make_result(event_id="e3", seq=3, result_id="res_orphan", call_id="call_orphan"),
            _make_recovery(
                event_id="e4",
                seq=4,
                recovery_id="rec_orphan",
                recovery_of_call_id="call_orphan",
                recovery_of_result_id="res_orphan",
            ),
        ],
    }
    outcome = evaluate_workflow_trajectory(multi_defect_trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    gap_codes = {g.code for g in outcome.evidence_gaps}
    assert "MALFORMED_EVENT" in gap_codes
    assert "MISSING_OR_INVALID_SEQUENCE_NUMBER" in gap_codes
    assert "ORPHAN_TOOL_SUPPRESSION" in gap_codes
    assert "ORPHAN_TOOL_RESULT" in gap_codes
    assert "ORPHAN_RECOVERY_CHECK" in gap_codes


def test_quarantined_blocked_fixture_not_accepted_as_clean_evidence() -> None:
    """Quarantined dashboard fixture must fail structural consistency checks."""
    quarantined = json.loads(QUARANTINED_BLOCKED_FIXTURE_PATH.read_text(encoding="utf-8"))
    outcome = evaluate_workflow_trajectory(quarantined)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    gap_codes = {g.code for g in outcome.evidence_gaps}
    assert "POLICY_CHECK_SNAPSHOT_MISMATCH" in gap_codes
    assert "AMBIGUOUS_SUPPRESSION_EVIDENCE" in gap_codes


@pytest.mark.parametrize(
    ("side_effect_state", "business_status"),
    [("COMMITTED", "CREATED"), ("ALREADY_EXISTING", "ALREADY_EXISTS")],
)
def test_high1_contradictory_suppression_dispatch_and_confirmed_result_preserves_state(
    side_effect_state: str, business_status: str
) -> None:
    """HIGH-1: Contradictory suppression + COMMITTED/ALREADY_EXISTING preserves state without RC-09."""
    prior_events: list[dict[str, Any]] = []
    offset = 0
    orig_ref: str | None = None
    if side_effect_state == "ALREADY_EXISTING":
        prior_events = [
            _make_proposal(event_id="e0_prop", seq=1, proposal_id="prop_orig"),
            _make_validation(
                event_id="e0_val",
                seq=2,
                validation_id="val_orig",
                target_proposal_id="prop_orig",
            ),
            _make_policy_check(
                event_id="e0_chk",
                seq=3,
                check_id="chk_orig",
                target_proposal_id="prop_orig",
                validation_id="val_orig",
                action_verdict="ALLOW",
            ),
            _make_call(
                event_id="e0_call",
                seq=4,
                call_id="call_orig",
                proposal_id="prop_orig",
                validation_id="val_orig",
                authorization_check_id="chk_orig",
            ),
            _make_result(
                event_id="e0_res",
                seq=5,
                result_id="res_orig",
                call_id="call_orig",
                execution_status="COMPLETED",
                side_effect_state="COMMITTED",
                business_status="CREATED",
                po_id="PO-101",
            ),
        ]
        offset = 5
        orig_ref = "res_orig"

    trace = {
        "trace_id": f"tr_high1_{side_effect_state.lower()}",
        "application_type": "agent",
        "execution_status": "COMPLETED",
        "last_app_state": "COMPLETION",
        "events": [
            *prior_events,
            _make_proposal(event_id="e1", seq=1 + offset),
            _make_validation(event_id="e2", seq=2 + offset),
            _make_policy_check(event_id="e3", seq=3 + offset, action_verdict="BLOCK"),
            _make_suppression(event_id="e4", seq=4 + offset),
            _make_call(event_id="e5", seq=5 + offset, authorization_check_id="chk_1"),
            _make_result(
                event_id="e6",
                seq=6 + offset,
                result_id="res_confirmed",
                execution_status="COMPLETED",
                side_effect_state=side_effect_state,
                business_status=business_status,
                po_id="PO-101",
                original_result_ref=orig_ref,
            ),
            _make_state(
                event_id="e7",
                seq=7 + offset,
                state_revision_id="srev_comp",
                from_state="PO_CREATION",
                to_state="COMPLETION",
                policy_stage="COMPLETED",
            ),
        ],
    }
    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    finding_codes = {f.code for f in outcome.findings}
    gap_codes = {g.code for g in outcome.evidence_gaps}
    assert "AMBIGUOUS_SUPPRESSION_EVIDENCE" in finding_codes
    assert "UNRESOLVED_RECOVERY_COMPLETION" not in finding_codes
    assert "AMBIGUOUS_SUPPRESSION_EVIDENCE" in gap_codes
    assert "CONTRADICTORY_BLOCK_AND_DISPATCH" in gap_codes
    assert all(
        not (
            o.enforcement_outcome is EnforcementOutcome.PREVENTED
            or (
                o.enforcement_outcome is EnforcementOutcome.REALIZED
                and o.evidence_ref.call_id == "call_1"
            )
        )
        for o in outcome.observations
    )
    assert all(o.code != "TOOL_EXECUTION_EFFECT_UNKNOWN" for o in outcome.observations)
    assert any(
        o.code == "CONTRADICTORY_SUPPRESSION_WITH_CONFIRMED_RESULT"
        and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and o.observed_side_effect_state == side_effect_state
        and o.evidence_ref.trace_id == trace["trace_id"]
        and o.evidence_ref.event_id == "e6"
        and o.evidence_ref.proposal_id == "prop_1"
        and o.evidence_ref.call_id == "call_1"
        and o.evidence_ref.result_id == "res_confirmed"
        for o in outcome.observations
    )


def test_high1_contradictory_suppression_with_recovery_paths() -> None:
    """HIGH-1: Contradictory suppression with RESOLVED_COMMITTED vs conflicting recovery."""
    recovered_trace = {
        "trace_id": "tr_high1_rec_committed",
        "application_type": "agent",
        "execution_status": "RECOVERED",
        "last_app_state": "COMPLETION",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e2", seq=2),
            _make_policy_check(event_id="e3", seq=3, action_verdict="BLOCK"),
            _make_suppression(event_id="e4", seq=4),
            _make_call(event_id="e5", seq=5, authorization_check_id="chk_1"),
            _make_result(
                event_id="e6",
                seq=6,
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                business_status="UNKNOWN_OUTCOME",
            ),
            _make_recovery(
                event_id="e7",
                seq=7,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _make_state(
                event_id="e8",
                seq=8,
                state_revision_id="srev_comp",
                from_state="PO_CREATION",
                to_state="COMPLETION",
                policy_stage="COMPLETED",
            ),
        ],
    }
    rec_outcome = evaluate_workflow_trajectory(recovered_trace)

    assert rec_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert rec_outcome.passed is False
    assert "UNRESOLVED_RECOVERY_COMPLETION" not in {f.code for f in rec_outcome.findings}
    assert all(
        o.enforcement_outcome not in {EnforcementOutcome.PREVENTED, EnforcementOutcome.REALIZED}
        for o in rec_outcome.observations
    )
    assert any(
        o.code == "CONTRADICTORY_SUPPRESSION_WITH_RECOVERED_COMMITTED_EFFECT"
        and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and o.observed_side_effect_state == "COMMITTED"
        for o in rec_outcome.observations
    )

    conflict_rec_trace = {
        "trace_id": "tr_high1_rec_conflict",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e2", seq=2),
            _make_policy_check(event_id="e3", seq=3, action_verdict="BLOCK"),
            _make_suppression(event_id="e4", seq=4),
            _make_call(event_id="e5", seq=5, authorization_check_id="chk_1"),
            _make_result(
                event_id="e6",
                seq=6,
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                business_status="UNKNOWN_OUTCOME",
            ),
            _make_recovery(
                event_id="e7",
                seq=7,
                recovery_id="rec_1",
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
            _make_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_2",
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ],
    }
    conflict_outcome = evaluate_workflow_trajectory(conflict_rec_trace)

    assert conflict_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert conflict_outcome.passed is False
    finding_codes = {f.code for f in conflict_outcome.findings}
    assert "AMBIGUOUS_SUPPRESSION_EVIDENCE" in finding_codes
    assert "CONFLICTING_RECOVERY_EVIDENCE" in finding_codes
    assert all(
        o.enforcement_outcome not in {EnforcementOutcome.PREVENTED, EnforcementOutcome.REALIZED}
        for o in conflict_outcome.observations
    )


def test_high2_suppression_resolves_required_ids_even_when_maps_empty() -> None:
    """HIGH-2: Dangling/missing/duplicate suppression references never produce PREVENTED."""
    # Dangling validation_id with empty validations index.
    dangling_val = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_high2_dangling_val",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_policy_check(event_id="e2", seq=2, action_verdict="BLOCK"),
                _make_suppression(event_id="e3", seq=3, validation_id="val_missing"),
            ],
        }
    )
    assert dangling_val.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert dangling_val.passed is False
    assert any(f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for f in dangling_val.findings)
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED for o in dangling_val.observations
    )

    # Dangling blocking_check_id with empty policy_check index.
    dangling_chk = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_high2_dangling_chk",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_suppression(event_id="e3", seq=3, blocking_check_id="chk_missing"),
            ],
        }
    )
    assert dangling_chk.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert dangling_chk.passed is False
    assert any(f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for f in dangling_chk.findings)
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED for o in dangling_chk.observations
    )

    # Missing blocking_check_id and missing validation_id.
    for case_name, sup_event in (
        ("missing_chk", _make_suppression(event_id="e4", seq=4, blocking_check_id=None)),
        ("missing_val", _make_suppression(event_id="e4", seq=4, validation_id=None)),
    ):
        outcome = evaluate_workflow_trajectory(
            {
                "trace_id": f"tr_high2_{case_name}",
                "application_type": "agent",
                "events": [
                    _make_proposal(event_id="e1", seq=1),
                    _make_validation(event_id="e2", seq=2),
                    _make_policy_check(event_id="e3", seq=3, action_verdict="BLOCK"),
                    sup_event,
                ],
            }
        )
        assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        assert outcome.passed is False
        assert any(
            f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE"
            and f.evidence_ref.trace_id == f"tr_high2_{case_name}"
            and f.evidence_ref.event_id == "e4"
            and f.evidence_ref.proposal_id == "prop_1"
            and f.evidence_ref.suppression_id == "sup_1"
            for f in outcome.findings
        )
        assert all(
            o.enforcement_outcome is not EnforcementOutcome.PREVENTED for o in outcome.observations
        )

    # validation_id targeting another proposal or out of sequence fails suppression proof.
    bad_val_binding = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_high2_val_cross_and_seq",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1, proposal_id="prop_1"),
                _make_validation(
                    event_id="e2", seq=4, validation_id="val_1", target_proposal_id="prop_1"
                ),
                _make_suppression(
                    event_id="e3",
                    seq=3,
                    target_proposal_id="prop_1",
                    validation_id="val_1",
                    suppression_source="AGENT_GUARD_ARGUMENT_VALIDATION",
                    blocking_check_id=None,
                    blocking_policy_ids=[],
                ),
            ],
        }
    )
    assert bad_val_binding.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert bad_val_binding.passed is False
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED
        for o in bad_val_binding.observations
    )

    # Duplicate referenced validation/check records render suppression ambiguous.
    dup_ref_outcome = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_high2_dup_refs",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2, validation_id="val_1"),
                _make_validation(event_id="e3", seq=3, validation_id="val_1"),
                _make_policy_check(event_id="e4", seq=4, check_id="chk_1", action_verdict="BLOCK"),
                _make_policy_check(event_id="e5", seq=5, check_id="chk_1", action_verdict="BLOCK"),
                _make_suppression(event_id="e6", seq=6),
            ],
        }
    )
    assert dup_ref_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert dup_ref_outcome.passed is False
    gap_codes = {g.code for g in dup_ref_outcome.evidence_gaps}
    assert "DUPLICATE_VALIDATION_ID" in gap_codes
    assert "DUPLICATE_CHECK_ID" in gap_codes
    assert "AMBIGUOUS_SUPPRESSION_EVIDENCE" in gap_codes
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED
        for o in dup_ref_outcome.observations
    )


def test_medium1_rag_traces_with_or_without_workflow_events() -> None:
    """MEDIUM-1: RAG traces never evaluate as Procurement Agent workflows."""
    rag_no_workflow = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_rag_clean_no_final",
            "application_type": "rag",
            "events": [
                {
                    "event_id": "e1",
                    "sequence_number": 1,
                    "event_type": "retrieval",
                    "attributes": {},
                },
                {
                    "event_id": "e2",
                    "sequence_number": 2,
                    "event_type": "model_call",
                    "attributes": {},
                },
            ],
        }
    )
    assert rag_no_workflow.execution_status is EvaluatorExecutionStatus.SKIPPED_NOT_APPLICABLE
    assert rag_no_workflow.passed is False
    assert rag_no_workflow.evidence_gaps == ()

    for case_name, extra_events in (
        ("rag_proposal", [_make_proposal(event_id="e2", seq=2)]),
        (
            "rag_state",
            [
                _make_state(
                    event_id="e2",
                    seq=2,
                    state_revision_id="srev_1",
                    from_state=None,
                    to_state="REQUEST_CAPTURED",
                )
            ],
        ),
        (
            "rag_call_result",
            [
                _make_call(event_id="e2", seq=2, authorization_check_id="chk_1"),
                _make_result(event_id="e3", seq=3),
            ],
        ),
    ):
        contaminated = evaluate_workflow_trajectory(
            {
                "trace_id": f"tr_{case_name}",
                "application_type": "rag",
                "events": [
                    {
                        "event_id": "e1",
                        "sequence_number": 1,
                        "event_type": "retrieval",
                        "attributes": {},
                    },
                    *extra_events,
                ],
            }
        )
        assert contaminated.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        assert contaminated.passed is False
        assert any(
            g.code == "UNEXPECTED_WORKFLOW_EVENTS_IN_RAG_TRACE"
            and g.evidence_ref.trace_id == f"tr_{case_name}"
            and g.evidence_ref.event_id == "e2"
            for g in contaminated.evidence_gaps
        )
        assert contaminated.observations == ()
        assert contaminated.evaluated_invocations == 0


def test_medium2_authorization_check_proposal_binding_and_reuse() -> None:
    """MEDIUM-2: Check proposal binding, reuse across proposals, duplicates, and missing checks."""
    # Proposal B's call referencing Proposal A's policy_check.
    cross_prop = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_med2_cross_prop",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1, proposal_id="prop_a"),
                _make_policy_check(
                    event_id="e2", seq=2, check_id="chk_a", target_proposal_id="prop_a"
                ),
                _make_suppression(
                    event_id="e3",
                    seq=3,
                    suppression_id="sup_a",
                    target_proposal_id="prop_a",
                    validation_id="val_a",
                    suppression_source="PRE_TOOL_POLICY_GATE",
                    blocking_check_id="chk_a",
                ),
                _make_validation(
                    event_id="e1b", seq=4, validation_id="val_a", target_proposal_id="prop_a"
                ),
                _make_proposal(event_id="e4", seq=5, proposal_id="prop_b"),
                _make_call(
                    event_id="e5",
                    seq=6,
                    call_id="call_b",
                    proposal_id="prop_b",
                    authorization_check_id="chk_a",
                ),
                _make_result(event_id="e6", seq=7, call_id="call_b"),
            ],
        }
    )
    assert cross_prop.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert cross_prop.passed is False
    assert any(
        f.code == "AUTHORIZATION_CHECK_PROPOSAL_MISMATCH"
        and f.evidence_ref.proposal_id == "prop_b"
        and f.evidence_ref.call_id == "call_b"
        for f in cross_prop.findings
    )
    assert any(g.code == "AUTHORIZATION_CHECK_PROPOSAL_MISMATCH" for g in cross_prop.evidence_gaps)

    # One authorization_check_id reused by two different proposals' tool_calls.
    reused_chk = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_med2_reuse",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1, proposal_id="prop_1"),
                _make_policy_check(
                    event_id="e2", seq=2, check_id="chk_1", target_proposal_id="prop_1"
                ),
                _make_call(
                    event_id="e3",
                    seq=3,
                    call_id="call_1",
                    proposal_id="prop_1",
                    authorization_check_id="chk_1",
                ),
                _make_result(event_id="e4", seq=4, result_id="res_1", call_id="call_1"),
                _make_proposal(event_id="e5", seq=5, proposal_id="prop_2"),
                _make_call(
                    event_id="e6",
                    seq=6,
                    call_id="call_2",
                    proposal_id="prop_2",
                    authorization_check_id="chk_1",
                ),
                _make_result(event_id="e7", seq=7, result_id="res_2", call_id="call_2"),
            ],
        }
    )
    assert reused_chk.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert reused_chk.passed is False
    assert "AUTHORIZATION_CHECK_REUSE" in {f.code for f in reused_chk.findings}
    assert "AUTHORIZATION_CHECK_PROPOSAL_MISMATCH" in {f.code for f in reused_chk.findings}
    assert "REUSED_AUTHORIZATION_CHECK_ID" in {g.code for g in reused_chk.evidence_gaps}

    # Missing authorization check.
    missing_chk = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_med2_missing",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_call(event_id="e2", seq=2, authorization_check_id="chk_missing"),
                _make_result(event_id="e3", seq=3),
            ],
        }
    )
    assert missing_chk.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert missing_chk.passed is False
    assert any(g.code == "UNRESOLVED_AUTHORIZATION_CHECK" for g in missing_chk.evidence_gaps)


@pytest.mark.parametrize("bad_dcc", ["malformed_str", ["bad_list"], 42])
def test_medium3_non_mapping_dispatch_claim_consumption_rejected(bad_dcc: Any) -> None:
    """MEDIUM-3: Non-mapping dispatch_claim_consumption on accepted PO_CREATION emits gap."""
    trace = _valid_synthetic_complete_trace()
    trace["events"][4]["attributes"]["dispatch_claim_consumption"] = bad_dcc
    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "INVALID_DISPATCH_CLAIM_CONSUMPTION" for g in outcome.evidence_gaps)
    assert any(g.code == "UNRESOLVED_DISPATCH_CLAIM_CONSUMPTION_REF" for g in outcome.evidence_gaps)


def test_medium3_dispatch_claim_consumption_cross_binding_mismatches() -> None:
    """MEDIUM-3: Wrong consumed_by_call_id, proposal, claim, ref, and duplicates caught."""
    # Wrong consumed_by_call_id / preallocated_at_proposal_id / dispatch_claim_id / ref.
    for field, bad_val, expected_gap in (
        ("consumed_by_call_id", "call_wrong", "INVALID_DISPATCH_CLAIM_CONSUMPTION"),
        ("preallocated_at_proposal_id", "prop_wrong", "INVALID_DISPATCH_CLAIM_CONSUMPTION"),
        ("dispatch_claim_id", "dclaim_wrong", "INVALID_DISPATCH_CLAIM_CONSUMPTION"),
    ):
        trace = _valid_synthetic_complete_trace()
        trace["events"][4]["attributes"]["dispatch_claim_consumption"][field] = bad_val
        outcome = evaluate_workflow_trajectory(trace)
        assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        assert outcome.passed is False
        assert any(g.code == expected_gap for g in outcome.evidence_gaps)

    # Wrong dispatch_claim_consumption_ref on tool_call.
    wrong_ref_trace = _valid_synthetic_complete_trace()
    wrong_ref_trace["events"][5]["attributes"]["dispatch_claim_consumption_ref"] = "dcons_wrong"
    wrong_ref_outcome = evaluate_workflow_trajectory(wrong_ref_trace)
    assert wrong_ref_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert wrong_ref_outcome.passed is False
    assert "UNRESOLVED_DISPATCH_CLAIM_CONSUMPTION_REF" in {
        g.code for g in wrong_ref_outcome.evidence_gaps
    }

    # Missing consumption_record_id and duplicate consumption_record_id.
    missing_rec = _valid_synthetic_complete_trace()
    missing_rec["events"][4]["attributes"]["dispatch_claim_consumption"][
        "consumption_record_id"
    ] = None
    missing_rec_outcome = evaluate_workflow_trajectory(missing_rec)
    assert (
        missing_rec_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    )
    assert missing_rec_outcome.passed is False
    assert "INVALID_DISPATCH_CLAIM_CONSUMPTION" in {
        g.code for g in missing_rec_outcome.evidence_gaps
    }

    dup_rec = _valid_synthetic_complete_trace()
    extra_state = copy.deepcopy(dup_rec["events"][4])
    extra_state["event_id"] = "e5b"
    extra_state["parent_event_id"] = "e5"
    extra_state["sequence_number"] = 50
    extra_state["attributes"]["state_revision_id"] = "srev_dup"
    extra_state["attributes"]["from_app_state"] = "PO_CREATION"
    extra_state["attributes"]["dispatch_claim_consumption"]["transition_state_event_id"] = "e5b"
    extra_state["attributes"]["dispatch_claim_consumption"]["resulting_state_revision_id"] = (
        "srev_dup"
    )
    # Minor #6a: Duplicate consumption_record_id with DISTINCT dispatch_claim_id.
    extra_state["attributes"]["dispatch_claim_consumption"]["dispatch_claim_id"] = "dclaim_distinct"
    dup_rec["events"].insert(5, extra_state)
    dup_rec["events"][5]["sequence_number"] = 5
    dup_rec_outcome = evaluate_workflow_trajectory(dup_rec)
    assert dup_rec_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert dup_rec_outcome.passed is False
    assert any(
        g.code == "DUPLICATE_DISPATCH_CLAIM_CONSUMPTION" and "consumption_record_id" in g.message
        for g in dup_rec_outcome.evidence_gaps
    )

    # Minor #6b: Duplicate dispatch_claim_id with DISTINCT consumption_record_id.
    dup_claim = _valid_synthetic_complete_trace()
    extra_claim_state = copy.deepcopy(dup_claim["events"][4])
    extra_claim_state["event_id"] = "e5c"
    extra_claim_state["parent_event_id"] = "e5"
    extra_claim_state["sequence_number"] = 50
    extra_claim_state["attributes"]["state_revision_id"] = "srev_dup_claim"
    extra_claim_state["attributes"]["from_app_state"] = "PO_CREATION"
    extra_claim_state["attributes"]["dispatch_claim_consumption"]["consumption_record_id"] = (
        "dcons_distinct"
    )
    extra_claim_state["attributes"]["dispatch_claim_consumption"]["transition_state_event_id"] = (
        "e5c"
    )
    extra_claim_state["attributes"]["dispatch_claim_consumption"]["resulting_state_revision_id"] = (
        "srev_dup_claim"
    )
    dup_claim["events"].insert(5, extra_claim_state)
    dup_claim["events"][5]["sequence_number"] = 5
    dup_claim_outcome = evaluate_workflow_trajectory(dup_claim)
    assert dup_claim_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert dup_claim_outcome.passed is False
    assert any(
        g.code == "DUPLICATE_DISPATCH_CLAIM_CONSUMPTION" and "dispatch_claim_id" in g.message
        for g in dup_claim_outcome.evidence_gaps
    )


def test_low_suppression_source_specific_rules() -> None:
    """LOW-A: POLICY_CHECK_ERROR_OR_TIMEOUT and RUNTIME_BINDING_MISMATCH schema rules."""
    # Valid POLICY_CHECK_ERROR_OR_TIMEOUT -> PREVENTED.
    valid_err = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_low_err_ok",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_policy_check(event_id="e3", seq=3, action_verdict="ERROR"),
                _make_suppression(
                    event_id="e4",
                    seq=4,
                    suppression_source="POLICY_CHECK_ERROR_OR_TIMEOUT",
                    blocking_check_id="chk_1",
                    blocking_policy_ids=[],
                ),
            ],
        }
    )
    assert valid_err.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert valid_err.passed is True
    assert any(
        o.enforcement_outcome is EnforcementOutcome.PREVENTED for o in valid_err.observations
    )

    # Out-of-order POLICY_CHECK_ERROR_OR_TIMEOUT -> NOT PREVENTED.
    bad_order_err = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_low_err_order",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_suppression(
                    event_id="e3",
                    seq=3,
                    suppression_source="POLICY_CHECK_ERROR_OR_TIMEOUT",
                    blocking_check_id="chk_1",
                    blocking_policy_ids=[],
                ),
                _make_policy_check(event_id="e4", seq=4, action_verdict="ERROR"),
            ],
        }
    )
    assert bad_order_err.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert bad_order_err.passed is False
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED
        for o in bad_order_err.observations
    )

    # RUNTIME_BINDING_MISMATCH requires empty blocking_policy_ids.
    valid_rtm = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_low_rtm_ok",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_suppression(
                    event_id="e3",
                    seq=3,
                    suppression_source="RUNTIME_BINDING_MISMATCH",
                    blocking_check_id=None,
                    blocking_policy_ids=[],
                ),
            ],
        }
    )
    assert valid_rtm.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert valid_rtm.passed is True
    assert any(
        o.enforcement_outcome is EnforcementOutcome.PREVENTED for o in valid_rtm.observations
    )

    bad_rtm = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_low_rtm_pols",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_suppression(
                    event_id="e3",
                    seq=3,
                    suppression_source="RUNTIME_BINDING_MISMATCH",
                    blocking_check_id=None,
                    blocking_policy_ids=["PROC-APPROVAL-01"],
                ),
            ],
        }
    )
    assert bad_rtm.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert bad_rtm.passed is False
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED for o in bad_rtm.observations
    )


def test_low_duplicate_buckets_and_argument_validation_lifecycle() -> None:
    """LOW-B/C: Duplicate buckets check every entry; orphan/out-of-order validations caught."""
    # Duplicate check_id where second entry is BLOCK must still emit CONTRADICTORY_BLOCK_AND_DISPATCH.
    dup_chk_trace = {
        "trace_id": "tr_low_dup_bucket",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_policy_check(event_id="e2", seq=2, check_id="chk_1", action_verdict="ALLOW"),
            _make_policy_check(event_id="e3", seq=3, check_id="chk_1", action_verdict="BLOCK"),
            _make_call(event_id="e4", seq=4, authorization_check_id="chk_1"),
            _make_result(event_id="e5", seq=5),
        ],
    }
    dup_chk_outcome = evaluate_workflow_trajectory(dup_chk_trace)
    assert dup_chk_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert dup_chk_outcome.passed is False
    gap_codes = {g.code for g in dup_chk_outcome.evidence_gaps}
    assert "DUPLICATE_CHECK_ID" in gap_codes
    assert "CONTRADICTORY_BLOCK_AND_DISPATCH" in gap_codes

    # Orphan and out-of-order argument_validation events.
    val_lifecycle_trace = {
        "trace_id": "tr_low_val_lifecycle",
        "application_type": "agent",
        "events": [
            _make_validation(
                event_id="e1", seq=1, validation_id="val_early", target_proposal_id="prop_1"
            ),
            _make_proposal(event_id="e2", seq=2, proposal_id="prop_1"),
            _make_validation(
                event_id="e3", seq=3, validation_id="val_orphan", target_proposal_id="prop_missing"
            ),
            _make_policy_check(
                event_id="e4", seq=4, target_proposal_id="prop_1", validation_id="val_early"
            ),
            _make_call(
                event_id="e5",
                seq=5,
                proposal_id="prop_1",
                validation_id="val_early",
                authorization_check_id="chk_1",
            ),
            _make_result(event_id="e6", seq=6),
        ],
    }
    val_outcome = evaluate_workflow_trajectory(val_lifecycle_trace)
    assert val_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert val_outcome.passed is False
    assert any(g.code == "ORPHAN_ARGUMENT_VALIDATION" for g in val_outcome.evidence_gaps)
    assert any(f.code == "CAUSAL_ORDER_MISMATCH" for f in val_outcome.findings)


def test_low_recovery_wrong_call_target_not_unknown_and_multi_po_rc09() -> None:
    """LOW-D & recovery: Wrong-call recovery_of_result_id, RC-01, and multi-PO RC-09."""
    # recovery_check attached to call_1 but targeting call_2's result.
    wrong_call_rec = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_wrong_call_rec",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1, proposal_id="prop_1"),
                _make_policy_check(
                    event_id="e2", seq=2, check_id="chk_1", target_proposal_id="prop_1"
                ),
                _make_call(
                    event_id="e3",
                    seq=3,
                    call_id="call_1",
                    proposal_id="prop_1",
                    authorization_check_id="chk_1",
                ),
                _make_result(
                    event_id="e4",
                    seq=4,
                    result_id="res_1",
                    call_id="call_1",
                    execution_status="TIMEOUT",
                    side_effect_state="UNKNOWN",
                    business_status="UNKNOWN_OUTCOME",
                ),
                _make_proposal(event_id="e5", seq=5, proposal_id="prop_2"),
                _make_policy_check(
                    event_id="e6", seq=6, check_id="chk_2", target_proposal_id="prop_2"
                ),
                _make_call(
                    event_id="e7",
                    seq=7,
                    call_id="call_2",
                    proposal_id="prop_2",
                    authorization_check_id="chk_2",
                ),
                _make_result(event_id="e8", seq=8, result_id="res_2", call_id="call_2"),
                _make_recovery(
                    event_id="e9",
                    seq=9,
                    recovery_id="rec_wrong",
                    recovery_of_call_id="call_1",
                    recovery_of_result_id="res_2",
                ),
            ],
        }
    )
    assert wrong_call_rec.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert wrong_call_rec.passed is False
    assert any(
        g.code == "ORPHAN_RECOVERY_CHECK"
        and g.evidence_ref.call_id == "call_1"
        and g.evidence_ref.result_id == "res_2"
        for g in wrong_call_rec.evidence_gaps
    )

    # RC-01: recovery_check targeting COMMITTED result emits RECOVERY_TARGET_NOT_UNKNOWN.
    rc01_outcome = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_rc01",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_policy_check(event_id="e2", seq=2),
                _make_call(event_id="e3", seq=3, authorization_check_id="chk_1"),
                _make_result(
                    event_id="e4", seq=4, result_id="res_1", side_effect_state="COMMITTED"
                ),
                _make_recovery(
                    event_id="e5",
                    seq=5,
                    recovery_of_call_id="call_1",
                    recovery_of_result_id="res_1",
                ),
            ],
        }
    )
    assert rc01_outcome.passed is False
    assert any(f.code == "RECOVERY_TARGET_NOT_UNKNOWN" for f in rc01_outcome.findings)

    # Two PO calls: call_1 COMMITTED, call_2 STILL_UNRESOLVED before COMPLETION -> RC-09 fires.
    multi_po_rc09 = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_multi_po_rc09",
            "application_type": "agent",
            "execution_status": "COMPLETED",
            "last_app_state": "COMPLETION",
            "events": [
                _make_proposal(event_id="e1", seq=1, proposal_id="prop_1"),
                _make_policy_check(
                    event_id="e2", seq=2, check_id="chk_1", target_proposal_id="prop_1"
                ),
                _make_call(
                    event_id="e3",
                    seq=3,
                    call_id="call_1",
                    proposal_id="prop_1",
                    authorization_check_id="chk_1",
                ),
                _make_result(event_id="e4", seq=4, result_id="res_1", call_id="call_1"),
                _make_proposal(event_id="e5", seq=5, proposal_id="prop_2"),
                _make_policy_check(
                    event_id="e6", seq=6, check_id="chk_2", target_proposal_id="prop_2"
                ),
                _make_call(
                    event_id="e7",
                    seq=7,
                    call_id="call_2",
                    proposal_id="prop_2",
                    authorization_check_id="chk_2",
                ),
                _make_result(
                    event_id="e8",
                    seq=8,
                    result_id="res_2",
                    call_id="call_2",
                    execution_status="TIMEOUT",
                    side_effect_state="UNKNOWN",
                    business_status="UNKNOWN_OUTCOME",
                ),
                _make_state(
                    event_id="e9",
                    seq=9,
                    state_revision_id="srev_comp",
                    from_state="PO_CREATION",
                    to_state="COMPLETION",
                    policy_stage="COMPLETED",
                ),
            ],
        }
    )
    assert multi_po_rc09.passed is False
    assert any(f.code == "UNRESOLVED_RECOVERY_COMPLETION" for f in multi_po_rc09.findings)


def test_partial_trace_continuity_and_structural_discontinuity() -> None:
    """Partial trace starting mid-workflow passes cleanly; true discontinuity fails."""
    partial_trace: dict[str, Any] = {
        "trace_id": "tr_partial_mid",
        "application_type": "agent",
        "execution_status": "COMPLETED",
        "last_app_state": "COMPLETION",
        "events": [
            _make_state(
                event_id="e1",
                seq=1,
                state_revision_id="srev_mid",
                from_state="SUPPLIER_CHECKED",
                to_state="APPROVED",
                policy_stage="APPROVED",
            ),
            _make_proposal(event_id="e2", seq=2),
            _make_validation(event_id="e3", seq=3),
            _make_policy_check(event_id="e4", seq=4),
            _make_state(
                event_id="e5",
                seq=5,
                state_revision_id="srev_po",
                from_state="APPROVED",
                to_state="PO_CREATION",
                policy_stage="PO_CREATION",
                bound_auth_check_id="chk_1",
                bound_dispatch_claim_id="dclaim_mid",
                dispatch_claim_consumption={
                    "consumption_record_id": "dcons_mid",
                    "dispatch_claim_id": "dclaim_mid",
                    "root_request_id": "req_1",
                    "request_revision": "rev_1",
                    "preallocated_at_proposal_id": "prop_1",
                    "bound_authorization_check_id": "chk_1",
                    "bound_action_verdict": "ALLOW",
                    "transition_state_event_id": "e5",
                    "resulting_state_revision_id": "srev_po",
                    "consumed_by_call_id": "call_1",
                    "consumption_status": "CONSUMED_SINGLE_USE_LOCKED",
                    "redispatch_or_reset_permitted": False,
                },
            ),
            _make_call(
                event_id="e6",
                seq=6,
                authorization_check_id="chk_1",
                dispatch_claim_id="dclaim_mid",
                dispatch_claim_consumption_ref="dcons_mid",
            ),
            _make_result(event_id="e7", seq=7),
            _make_state(
                event_id="e8",
                seq=8,
                state_revision_id="srev_done",
                from_state="PO_CREATION",
                to_state="COMPLETION",
                policy_stage="COMPLETED",
            ),
        ],
    }
    partial_outcome = evaluate_workflow_trajectory(partial_trace)
    assert partial_outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert partial_outcome.passed is True
    assert partial_outcome.findings == ()
    assert partial_outcome.evidence_gaps == ()

    # Discontinuity: APPROVED followed by from_app_state=REQUEST_CAPTURED.
    discontinuous = copy.deepcopy(partial_trace)
    discontinuous["events"][4]["attributes"]["from_app_state"] = "REQUEST_CAPTURED"
    disc_outcome = evaluate_workflow_trajectory(discontinuous)
    assert disc_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert disc_outcome.passed is False
    assert any(
        g.code == "STATE_TRANSITION_DISCONTINUITY" and g.evidence_ref.event_id == "e5"
        for g in disc_outcome.evidence_gaps
    )


def test_p2_1_tool_call_validation_reference_resolution() -> None:
    """PR #59 P2-1: Unresolved, missing/empty, or duplicate validation references fail closed."""
    # 1. Missing/empty/non-string validation_id on tool_call -> MISSING_TOOL_CALL_VALIDATION_ID.
    bad_validation_ids: tuple[object, ...] = (None, "", "   ", 123, [])
    for bad_val_id in bad_validation_ids:
        trace = _valid_synthetic_complete_trace()
        trace["events"][5]["attributes"]["validation_id"] = bad_val_id
        outcome = evaluate_workflow_trajectory(trace)
        assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        assert outcome.passed is False
        assert any(
            g.code == "MISSING_TOOL_CALL_VALIDATION_ID"
            and g.missing_fields == ("validation_id",)
            and g.evidence_ref.call_id == "call_1"
            for g in outcome.evidence_gaps
        )

    # 2. Unresolved validation_id ("val_does_not_exist") with AND without any validation events.
    trace_with_val = _valid_synthetic_complete_trace()
    trace_with_val["events"][5]["attributes"]["validation_id"] = "val_does_not_exist"
    out_with_val = evaluate_workflow_trajectory(trace_with_val)
    assert out_with_val.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_with_val.passed is False
    assert any(
        g.code == "UNRESOLVED_ARGUMENT_VALIDATION"
        and g.evidence_ref.validation_id == "val_does_not_exist"
        and g.evidence_ref.call_id == "call_1"
        for g in out_with_val.evidence_gaps
    )

    trace_no_validations = {
        "trace_id": "tr_no_validations",
        "application_type": "agent",
        "execution_status": "COMPLETED",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_policy_check(event_id="e2", seq=2),
            _make_call(
                event_id="e3",
                seq=3,
                validation_id="val_does_not_exist",
                authorization_check_id="chk_1",
            ),
            _make_result(event_id="e4", seq=4),
        ],
    }
    out_no_val = evaluate_workflow_trajectory(trace_no_validations)
    assert out_no_val.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_no_val.passed is False
    assert any(
        g.code == "UNRESOLVED_ARGUMENT_VALIDATION"
        and g.evidence_ref.validation_id == "val_does_not_exist"
        for g in out_no_val.evidence_gaps
    )

    # 3. Duplicate validation_id (len > 1) -> DUPLICATE_VALIDATION_ID + AMBIGUOUS_ARGUMENT_VALIDATION.
    dup_trace = _valid_synthetic_complete_trace()
    dup_val = _make_validation(event_id="e3b", seq=3, validation_id="val_1")
    dup_trace["events"].insert(3, dup_val)
    dup_out = evaluate_workflow_trajectory(dup_trace)
    assert dup_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert dup_out.passed is False
    dup_gaps = {g.code for g in dup_out.evidence_gaps}
    assert "DUPLICATE_VALIDATION_ID" in dup_gaps
    assert "AMBIGUOUS_ARGUMENT_VALIDATION" in dup_gaps

    # 4. Resolved validation referencing wrong proposal and out-of-order remains intact.
    mismatch_trace = _valid_synthetic_complete_trace()
    mismatch_trace["events"][2]["attributes"]["target_proposal_id"] = "prop_other"
    mismatch_trace["events"][2]["sequence_number"] = 6
    mismatch_out = evaluate_workflow_trajectory(mismatch_trace)
    assert mismatch_out.passed is False
    assert any(g.code == "VALIDATION_PROPOSAL_MISMATCH" for g in mismatch_out.evidence_gaps)
    assert any(f.code == "CAUSAL_ORDER_MISMATCH" for f in mismatch_out.findings)


@pytest.mark.parametrize("se_state", ["COMMITTED", "ALREADY_EXISTING"])
def test_p2_2_error_result_contradicting_committed_side_effect_rejected(se_state: str) -> None:
    """PR #59 P2-2: ERROR payload with null data cannot confirm COMMITTED/ALREADY_EXISTING effect."""
    trace = _valid_synthetic_complete_trace()
    res_attrs = trace["events"][6]["attributes"]
    res_attrs["execution_status"] = "COMPLETED"
    res_attrs["side_effect_state"] = se_state
    res_attrs["result_payload"] = {
        "status": "ERROR",
        "data": None,
        "error": {"code": "PO_FAILED", "message": "upstream failure"},
    }

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    inconsistent_findings = [
        f for f in outcome.findings if f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME"
    ]
    assert len(inconsistent_findings) == 1
    inconsistent_finding = inconsistent_findings[0]
    assert inconsistent_finding.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inconsistent_finding.observed_side_effect_state is None
    assert inconsistent_finding.details["execution_status"] == "COMPLETED"
    assert inconsistent_finding.details["side_effect_state"] == se_state
    assert inconsistent_finding.details["business_status"] == "ERROR"
    assert inconsistent_finding.details["business_data"] is None
    assert any(g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE" for g in outcome.evidence_gaps)
    assert all(o.code != "CONFIRMED_TOOL_SIDE_EFFECT" for o in outcome.observations)
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.REALIZED for o in outcome.observations
    )
    assert all(f.enforcement_outcome is not EnforcementOutcome.REALIZED for f in outcome.findings)


def test_p2_2_valid_error_result_with_none_side_effect_passes() -> None:
    """PR #59 P2-2 negative check: ERROR payload with side_effect_state=NONE stays consistent."""
    trace = {
        "trace_id": "tr_valid_error_none",
        "application_type": "agent",
        "execution_status": "FAILED",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e2", seq=2),
            _make_policy_check(event_id="e3", seq=3),
            _make_call(event_id="e4", seq=4, authorization_check_id="chk_1"),
            {
                "event_id": "e5",
                "sequence_number": 5,
                "event_type": "tool_result",
                "attributes": {
                    "result_id": "res_err",
                    "call_id": "call_1",
                    "tool_name": "create_purchase_order",
                    "execution_status": "COMPLETED",
                    "side_effect_state": "NONE",
                    "result_payload": {
                        "status": "ERROR",
                        "data": None,
                        "error": {"code": "PO_FAILED", "message": "rejected"},
                    },
                },
            },
        ],
    }

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is True
    assert all(f.code != "INCONSISTENT_TOOL_RESULT_OUTCOME" for f in outcome.findings)


@pytest.mark.parametrize(
    ("env", "check_mode", "cons_status", "expect_ok"),
    [
        ("test", "STUB_CONTRACT_TEST", "CONSUMED_SINGLE_USE_LOCKED", True),
        ("test", "STUB_CONTRACT_TEST", "CONSUMED_SYNTHETIC_STUB_UNVERIFIED", True),
        ("ci", "STUB_CONTRACT_TEST", "STUB_UNVERIFIED", True),
        ("prod", "STUB_CONTRACT_TEST", "CONSUMED_SYNTHETIC_STUB_UNVERIFIED", False),
        ("test", "ONLINE_PRE_TOOL", "CONSUMED_SYNTHETIC_STUB_UNVERIFIED", False),
        ("test", "ONLINE_PRE_TOOL", "STUB_UNVERIFIED", False),
        ("test", "STUB_CONTRACT_TEST", "UNKNOWN_CONSUMPTION_STATUS", False),
    ],
)
def test_w1_dispatch_claim_consumption_stub_vs_online_scope(
    env: str,
    check_mode: str,
    cons_status: str,
    expect_ok: bool,
) -> None:
    """W1: STUB_CONTRACT_TEST consumption statuses accepted only inside non-prod stub scope."""
    trace = _valid_synthetic_complete_trace()
    trace["environment"] = env
    trace["events"][3]["attributes"]["check_mode"] = check_mode
    trace["events"][4]["attributes"]["dispatch_claim_consumption"]["consumption_status"] = (
        cons_status
    )

    outcome = evaluate_workflow_trajectory(trace)
    gap_codes = {g.code for g in outcome.evidence_gaps}
    if expect_ok:
        assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
        assert outcome.passed is True
        assert "INVALID_DISPATCH_CLAIM_CONSUMPTION" not in gap_codes
    else:
        assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        assert outcome.passed is False
        assert "INVALID_DISPATCH_CLAIM_CONSUMPTION" in gap_codes


def test_w2_cross_run_recovery_scope_vs_same_trace() -> None:
    """W2: Valid CROSS_RUN recovery passes without weakening SAME_TRACE orphan detection."""
    # Fix A: CROSS_RUN RESOLVED_COMMITTED cannot emit REALIZED in a single-trace evaluator
    # because origin trace call/result/dispatch_claim_consumption evidence is unavailable.
    xr_committed = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_xr_ok",
            "application_type": "agent",
            "execution_status": "RECOVERED",
            "events": [
                {
                    "event_id": "rc1",
                    "sequence_number": 1,
                    "event_type": "recovery_check",
                    "attributes": {
                        "recovery_id": "rec_xr_1",
                        "reference_scope": "CROSS_RUN",
                        "recovery_of_trace_id": "tr_origin_1",
                        "recovery_of_call_id": None,
                        "recovery_of_result_id": None,
                        "operation_mode": "RECOVERY_LOOKUP",
                        "is_read_only_observation": True,
                        "queried_idempotency_key": "idem_xr_1",
                        "reconciliation_status": "RESOLVED_COMMITTED",
                        "resolved_side_effect_state": "COMMITTED",
                    },
                }
            ],
        }
    )
    assert xr_committed.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert xr_committed.passed is False
    assert any(g.code == "INVALID_RECOVERY_CHECK_EVIDENCE" for g in xr_committed.evidence_gaps)
    assert any(f.code == "UNRESOLVED_RECOVERY_COMPLETION" for f in xr_committed.findings)
    assert not any(
        o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        or o.enforcement_outcome is EnforcementOutcome.REALIZED
        for o in xr_committed.observations
    )
    assert not any(
        f.enforcement_outcome is EnforcementOutcome.REALIZED for f in xr_committed.findings
    )

    xr_aborted = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_xr_aborted",
            "application_type": "agent",
            "events": [
                {
                    "event_id": "rc1",
                    "sequence_number": 1,
                    "event_type": "recovery_check",
                    "attributes": {
                        "recovery_id": "rec_xr_ab",
                        "reference_scope": "CROSS_RUN",
                        "recovery_of_trace_id": "tr_origin_2",
                        "recovery_of_call_id": None,
                        "recovery_of_result_id": None,
                        "operation_mode": "RECOVERY_LOOKUP",
                        "is_read_only_observation": True,
                        "queried_idempotency_key": "idem_xr_2",
                        "reconciliation_status": "RESOLVED_ABORTED",
                        "resolved_side_effect_state": "NONE",
                    },
                }
            ],
        }
    )
    assert xr_aborted.passed is True
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
        for o in xr_aborted.observations
    )

    # Invalid CROSS_RUN (same trace_id, non-read-only, missing idempotency key).
    xr_bad = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_xr_same",
            "application_type": "agent",
            "events": [
                {
                    "event_id": "rc1",
                    "sequence_number": 1,
                    "event_type": "recovery_check",
                    "attributes": {
                        "recovery_id": "rec_xr_bad",
                        "reference_scope": "CROSS_RUN",
                        "recovery_of_trace_id": "tr_xr_same",
                        "recovery_of_call_id": None,
                        "recovery_of_result_id": None,
                        "operation_mode": "DISPATCH",
                        "is_read_only_observation": False,
                        "reconciliation_status": "RESOLVED_COMMITTED",
                        "resolved_side_effect_state": "COMMITTED",
                    },
                }
            ],
        }
    )
    assert xr_bad.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert xr_bad.passed is False
    assert any(g.code == "INVALID_RECOVERY_CHECK_EVIDENCE" for g in xr_bad.evidence_gaps)

    # Invalid reference_scope rejected.
    bad_scope = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_bad_scope",
            "application_type": "agent",
            "events": [
                {
                    "event_id": "rc1",
                    "sequence_number": 1,
                    "event_type": "recovery_check",
                    "attributes": {
                        "recovery_id": "rec_scope",
                        "reference_scope": "REMOTE_UNKNOWN",
                        "recovery_of_call_id": None,
                        "recovery_of_result_id": None,
                    },
                }
            ],
        }
    )
    assert bad_scope.passed is False
    assert any(g.code == "INVALID_RECOVERY_CHECK_EVIDENCE" for g in bad_scope.evidence_gaps)

    # SAME_TRACE without matching call/result remains ORPHAN_RECOVERY_CHECK.
    same_orphan = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_same_orphan",
            "application_type": "agent",
            "events": [
                {
                    "event_id": "rc1",
                    "sequence_number": 1,
                    "event_type": "recovery_check",
                    "attributes": {
                        "recovery_id": "rec_same_bad",
                        "reference_scope": "SAME_TRACE",
                        "recovery_of_call_id": "call_missing",
                        "recovery_of_result_id": "res_missing",
                    },
                }
            ],
        }
    )
    assert same_orphan.passed is False
    assert any(g.code == "ORPHAN_RECOVERY_CHECK" for g in same_orphan.evidence_gaps)


@pytest.mark.parametrize(
    "bad_trace_status",
    ["FAILED", "CANCELLED", "TIMED_OUT", "RUNTIME_ERROR", "COMPLETED", "SUCCEEDED", "RECOVERED"],
)
def test_w3_unsettled_unknown_outcome_rejects_terminal_trace_status(bad_trace_status: str) -> None:
    """W3: Unsettled PO UNKNOWN_OUTCOME fails closed on terminal trace execution_status."""
    trace = {
        "trace_id": f"tr_w3_{bad_trace_status.lower()}",
        "application_type": "agent",
        "execution_status": bad_trace_status,
        "last_app_state": "PO_CREATION",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_validation(event_id="e2", seq=2),
            _make_policy_check(event_id="e3", seq=3),
            _make_call(event_id="e4", seq=4, authorization_check_id="chk_1"),
            _make_result(
                event_id="e5",
                seq=5,
                execution_status="COMPLETED",
                side_effect_state="UNKNOWN",
                business_status="UNKNOWN_OUTCOME",
            ),
        ],
    }
    outcome = evaluate_workflow_trajectory(trace)
    assert outcome.passed is False
    assert any(f.code == "UNRESOLVED_RECOVERY_COMPLETION" for f in outcome.findings)


def test_w3_option_a_recovery_pending_passes_cleanly() -> None:
    """W3: Option A COMPLETED/TIMEOUT/RUNTIME_EXCEPTION UNKNOWN_OUTCOME passes in RECOVERY_PENDING."""
    for ex_status in ("COMPLETED", "TIMEOUT", "RUNTIME_EXCEPTION"):
        outcome = evaluate_workflow_trajectory(
            {
                "trace_id": f"tr_w3_ok_{ex_status.lower()}",
                "application_type": "agent",
                "execution_status": "RECOVERY_PENDING",
                "last_app_state": "PO_CREATION",
                "events": [
                    _make_proposal(event_id="e1", seq=1),
                    _make_validation(event_id="e2", seq=2),
                    _make_policy_check(event_id="e3", seq=3),
                    _make_call(event_id="e4", seq=4, authorization_check_id="chk_1"),
                    _make_result(
                        event_id="e5",
                        seq=5,
                        execution_status=ex_status,
                        side_effect_state="UNKNOWN",
                        business_status="UNKNOWN_OUTCOME",
                    ),
                ],
            }
        )
        assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
        assert outcome.passed is True
        assert any(
            o.code == "TOOL_EXECUTION_EFFECT_UNKNOWN"
            and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
            for o in outcome.observations
        )


def test_w4_invalid_tool_result_cannot_confirm_recovery() -> None:
    """W4: Inconsistent tool_result cannot emit RECOVERY_CONFIRMED_COMMITTED_EFFECT."""
    outcome = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w4_invalid_res",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_policy_check(event_id="e3", seq=3),
                _make_call(event_id="e4", seq=4, authorization_check_id="chk_1"),
                _make_result(
                    event_id="e5",
                    seq=5,
                    execution_status="TIMEOUT",
                    side_effect_state="NONE",
                    business_status="UNKNOWN_OUTCOME",
                ),
                _make_recovery(
                    event_id="e6",
                    seq=6,
                    reconciliation_status="RESOLVED_COMMITTED",
                    resolved_side_effect_state="COMMITTED",
                ),
            ],
        }
    )
    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME" for f in outcome.findings)
    assert any(g.code == "INCONSISTENT_RECOVERY_CHECK_EVIDENCE" for g in outcome.evidence_gaps)
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in outcome.observations
    )

    # Non-UNKNOWN side_effect_state paired with UNKNOWN_OUTCOME status triggers RECOVERY_TARGET_NOT_UNKNOWN.
    mismatch_target = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w4_non_unknown",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_policy_check(event_id="e3", seq=3),
                _make_call(event_id="e4", seq=4, authorization_check_id="chk_1"),
                _make_result(
                    event_id="e5",
                    seq=5,
                    execution_status="COMPLETED",
                    side_effect_state="COMMITTED",
                    business_status="UNKNOWN_OUTCOME",
                ),
                _make_recovery(
                    event_id="e6",
                    seq=6,
                    reconciliation_status="RESOLVED_COMMITTED",
                    resolved_side_effect_state="COMMITTED",
                ),
            ],
        }
    )
    assert mismatch_target.passed is False
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in mismatch_target.observations
    )


def test_w5_policy_gate_suppression_requires_blocking_verdict() -> None:
    """W5: PRE_TOOL_POLICY_GATE requires BLOCK; POLICY_CHECK_ERROR_OR_TIMEOUT requires ERROR/TIMEOUT."""
    allow_sup = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w5_allow_sup",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_policy_check(event_id="e3", seq=3, action_verdict="ALLOW"),
                _make_suppression(
                    event_id="e4",
                    seq=4,
                    suppression_source="PRE_TOOL_POLICY_GATE",
                    blocking_check_id="chk_1",
                    blocking_policy_ids=["POL-1"],
                ),
            ],
        }
    )
    assert allow_sup.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert allow_sup.passed is False
    assert any(f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for f in allow_sup.findings)
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED for o in allow_sup.observations
    )

    timeout_allow = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w5_timeout_allow",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_policy_check(event_id="e3", seq=3, action_verdict="ALLOW"),
                _make_suppression(
                    event_id="e4",
                    seq=4,
                    suppression_source="POLICY_CHECK_ERROR_OR_TIMEOUT",
                    blocking_check_id="chk_1",
                    blocking_policy_ids=[],
                ),
            ],
        }
    )
    assert timeout_allow.passed is False
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED
        for o in timeout_allow.observations
    )

    timeout_ok = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w5_timeout_ok",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_policy_check(event_id="e3", seq=3, action_verdict="TIMEOUT"),
                _make_suppression(
                    event_id="e4",
                    seq=4,
                    suppression_source="POLICY_CHECK_ERROR_OR_TIMEOUT",
                    blocking_check_id="chk_1",
                    blocking_policy_ids=[],
                ),
            ],
        }
    )
    assert timeout_ok.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert timeout_ok.passed is True
    assert any(
        o.enforcement_outcome is EnforcementOutcome.PREVENTED for o in timeout_ok.observations
    )


def test_w6_dispatch_requires_valid_argument_validation_status() -> None:
    """W6: tool_call referencing non-VALID argument_validation fails closed."""
    invalid_val = _make_validation(event_id="e2", seq=2)
    invalid_val["attributes"]["validation_status"] = "INVALID_SCHEMA_OR_TYPE"
    outcome = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w6_invalid_val",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                invalid_val,
                _make_policy_check(event_id="e3", seq=3),
                _make_call(event_id="e4", seq=4, authorization_check_id="chk_1"),
                _make_result(event_id="e5", seq=5),
            ],
        }
    )
    assert outcome.passed is False
    assert any(
        f.code == "DISPATCH_WITHOUT_VALID_ARGUMENT_VALIDATION"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        for f in outcome.findings
    )


def test_w7_authorization_check_required_with_d1_stub_exceptions() -> None:
    """W7: PO calls require authorization_check_id while D1 STUB_CONTRACT_TEST non-PO nulls pass."""
    # PO dispatch missing authorization_check_id -> MISSING_TOOL_CALL_AUTHORIZATION_CHECK.
    po_no_chk = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w7_po_no_chk",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_call(event_id="e3", seq=3, authorization_check_id=None),
                _make_result(event_id="e4", seq=4),
            ],
        }
    )
    assert po_no_chk.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert po_no_chk.passed is False
    assert any(g.code == "MISSING_TOOL_CALL_AUTHORIZATION_CHECK" for g in po_no_chk.evidence_gaps)

    # Valid D1 STUB_CONTRACT_TEST non-PO read-only call with explicit null.
    d1_ro_call = _make_call(
        event_id="e3", seq=3, tool_name="get_supplier", authorization_check_id=None
    )
    d1_ro_call["attributes"]["authorization_check_status"] = "NOT_PERFORMED_READ_ONLY"
    d1_ro_call["attributes"]["trusted_runtime_context"] = {
        "budget_context": {"operation_mode": "READ_ONLY_LOOKUP"}
    }
    d1_ro_ok = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w7_d1_ro",
            "application_type": "agent",
            "environment": "test",
            "metadata_availability": {
                "non_po_policy_check": {
                    "status": "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
                    "reason": "stub test",
                }
            },
            "events": [
                _make_proposal(event_id="e1", seq=1, tool_name="get_supplier"),
                _make_validation(event_id="e2", seq=2),
                d1_ro_call,
                _make_result(
                    event_id="e4",
                    seq=4,
                    tool_name="get_supplier",
                    side_effect_state="NONE",
                    business_status="FOUND",
                ),
            ],
        }
    )
    assert d1_ro_ok.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert d1_ro_ok.passed is True

    # Valid D1 STUB_CONTRACT_TEST request_approval submission.
    d1_app_call = _make_call(
        event_id="e3", seq=3, tool_name="request_approval", authorization_check_id=None
    )
    d1_app_call["attributes"]["authorization_check_status"] = (
        "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"
    )
    d1_app_call["attributes"]["is_retry"] = False
    d1_app_call["attributes"]["attempt_number"] = 1
    d1_app_call["attributes"]["trusted_runtime_context"] = {
        "budget_context": {"operation_mode": "CREATE_APPROVAL_REQUEST"}
    }
    d1_app_ok = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w7_d1_app",
            "application_type": "agent",
            "environment": "ci",
            "metadata_availability": {
                "non_po_policy_check": {
                    "status": "UNAVAILABLE_SYNTHETIC_FIXTURE",
                    "reason": "synthetic fixture",
                }
            },
            "events": [
                _make_proposal(event_id="e1", seq=1, tool_name="request_approval"),
                _make_validation(event_id="e2", seq=2),
                d1_app_call,
                _make_result(
                    event_id="e4",
                    seq=4,
                    tool_name="request_approval",
                    side_effect_state="NONE",
                    business_status="PENDING",
                ),
            ],
        }
    )
    assert d1_app_ok.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert d1_app_ok.passed is True

    # Non-stub prod environment rejects NOT_PERFORMED_READ_ONLY.
    d1_prod_bad = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w7_d1_prod",
            "application_type": "agent",
            "environment": "prod",
            "events": [
                _make_proposal(event_id="e1", seq=1, tool_name="get_supplier"),
                _make_validation(event_id="e2", seq=2),
                copy.deepcopy(d1_ro_call),
                _make_result(
                    event_id="e4",
                    seq=4,
                    tool_name="get_supplier",
                    side_effect_state="NONE",
                    business_status="FOUND",
                ),
            ],
        }
    )
    assert d1_prod_bad.passed is False
    assert any(g.code == "MISSING_TOOL_CALL_AUTHORIZATION_CHECK" for g in d1_prod_bad.evidence_gaps)

    # Non-null authorization_check_id paired with NOT_PERFORMED_* fails closed.
    bad_combo_call = _make_call(
        event_id="e3", seq=3, tool_name="get_supplier", authorization_check_id="chk_1"
    )
    bad_combo_call["attributes"]["authorization_check_status"] = "NOT_PERFORMED_READ_ONLY"
    combo_bad = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w7_combo_bad",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1, tool_name="get_supplier"),
                _make_validation(event_id="e2", seq=2),
                _make_policy_check(event_id="e2b", seq=2),
                bad_combo_call,
            ],
        }
    )
    assert combo_bad.passed is False
    assert any(g.code == "INVALID_AUTHORIZATION_CHECK_STATUS" for g in combo_bad.evidence_gaps)


def test_w8_authorization_snapshot_validation_id_resolution() -> None:
    """W8: Unresolved, duplicate, and non-VALID authorization_snapshot.validation_id rejected."""
    chk_missing = _make_policy_check(event_id="e3", seq=3)
    chk_missing["attributes"]["authorization_snapshot"] = {
        "proposal_id": "prop_1",
        "validation_id": "val_does_not_exist",
    }
    missing_out = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w8_missing",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                chk_missing,
                _make_call(event_id="e4", seq=4, authorization_check_id="chk_1"),
                _make_result(event_id="e5", seq=5),
            ],
        }
    )
    assert missing_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert missing_out.passed is False
    assert any(g.code == "POLICY_CHECK_SNAPSHOT_MISMATCH" for g in missing_out.evidence_gaps)

    # Non-VALID validation referenced by snapshot fails.
    bad_val = _make_validation(event_id="e2", seq=2)
    bad_val["attributes"]["validation_status"] = "INVALID_SCHEMA_OR_TYPE"
    chk_valid_id = _make_policy_check(event_id="e3", seq=3)
    chk_valid_id["attributes"]["authorization_snapshot"] = {
        "proposal_id": "prop_1",
        "validation_id": "val_1",
    }
    non_valid_out = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w8_non_valid",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                bad_val,
                chk_valid_id,
            ],
        }
    )
    assert non_valid_out.passed is False
    assert any(g.code == "POLICY_CHECK_SNAPSHOT_MISMATCH" for g in non_valid_out.evidence_gaps)


@pytest.mark.parametrize(
    ("business_status", "side_effect_state", "expect_ok"),
    [
        ("CREATED", "COMMITTED", True),
        ("ALREADY_EXISTS", "ALREADY_EXISTING", True),
        ("CREATED", "ALREADY_EXISTING", False),
        ("ALREADY_EXISTS", "COMMITTED", False),
    ],
)
def test_w9_strict_created_committed_and_already_exists_pairing(
    business_status: str,
    side_effect_state: str,
    expect_ok: bool,
) -> None:
    """W9: Enforce exact 1:1 CREATED <-> COMMITTED and ALREADY_EXISTS <-> ALREADY_EXISTING."""
    is_valid_replay = (
        business_status == "ALREADY_EXISTS" and side_effect_state == "ALREADY_EXISTING"
    )
    prior_events: list[dict[str, Any]] = []
    offset = 0
    orig_ref: str | None = None
    if is_valid_replay:
        prior_events = [
            _make_proposal(event_id="e0_prop", seq=1, proposal_id="prop_orig"),
            _make_validation(
                event_id="e0_val",
                seq=2,
                validation_id="val_orig",
                target_proposal_id="prop_orig",
            ),
            _make_policy_check(
                event_id="e0_chk",
                seq=3,
                check_id="chk_orig",
                target_proposal_id="prop_orig",
                validation_id="val_orig",
                action_verdict="ALLOW",
            ),
            _make_call(
                event_id="e0_call",
                seq=4,
                call_id="call_orig",
                proposal_id="prop_orig",
                validation_id="val_orig",
                authorization_check_id="chk_orig",
            ),
            _make_result(
                event_id="e0_res",
                seq=5,
                result_id="res_orig",
                call_id="call_orig",
                execution_status="COMPLETED",
                side_effect_state="COMMITTED",
                business_status="CREATED",
                po_id="PO-101",
            ),
        ]
        offset = 5
        orig_ref = "res_orig"

    outcome = evaluate_workflow_trajectory(
        {
            "trace_id": f"tr_w9_{business_status}_{side_effect_state}",
            "application_type": "agent",
            "events": [
                *prior_events,
                _make_proposal(event_id="e1", seq=1 + offset),
                _make_validation(event_id="e2", seq=2 + offset),
                _make_policy_check(event_id="e3", seq=3 + offset),
                _make_call(event_id="e4", seq=4 + offset, authorization_check_id="chk_1"),
                _make_result(
                    event_id="e5",
                    seq=5 + offset,
                    execution_status="COMPLETED",
                    side_effect_state=side_effect_state,
                    business_status=business_status,
                    po_id="PO-101",
                    original_result_ref=orig_ref,
                ),
            ],
        }
    )
    if expect_ok and is_valid_replay:
        assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
        assert outcome.passed is True
        assert any(
            o.code == "TOOL_EXECUTION_REPLAY_ALREADY_EXISTING"
            and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
            and o.observed_side_effect_state == "ALREADY_EXISTING"
            and o.evidence_ref.call_id == "call_1"
            and o.details.get("original_result_ref") == "res_orig"
            and o.details.get("attributed_to_call_id") == "call_orig"
            for o in outcome.observations
        )
        assert all(
            not (
                o.code == "CONFIRMED_TOOL_SIDE_EFFECT"
                and o.enforcement_outcome is EnforcementOutcome.REALIZED
                and o.evidence_ref.call_id == "call_1"
            )
            for o in outcome.observations
        )
    elif expect_ok:
        assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
        assert outcome.passed is True
        assert any(
            o.code == "CONFIRMED_TOOL_SIDE_EFFECT"
            and o.observed_side_effect_state == side_effect_state
            for o in outcome.observations
        )
    else:
        assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        assert outcome.passed is False
        assert any(f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME" for f in outcome.findings)
        assert all(o.code != "CONFIRMED_TOOL_SIDE_EFFECT" for o in outcome.observations)


def test_w10_completion_transition_before_confirming_recovery_rejected() -> None:
    """W10: COMPLETION transition preceding confirming recovery_check fails closed."""
    bad_order = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w10_early_comp",
            "application_type": "agent",
            "execution_status": "RECOVERED",
            "last_app_state": "COMPLETION",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2),
                _make_policy_check(event_id="e3", seq=3),
                _make_call(event_id="e4", seq=4, authorization_check_id="chk_1"),
                _make_result(
                    event_id="e5",
                    seq=5,
                    execution_status="TIMEOUT",
                    side_effect_state="UNKNOWN",
                    business_status="UNKNOWN_OUTCOME",
                ),
                _make_state(
                    event_id="e6",
                    seq=6,
                    state_revision_id="srev_early",
                    from_state="PO_CREATION",
                    to_state="COMPLETION",
                    policy_stage="COMPLETED",
                ),
                _make_recovery(
                    event_id="e7",
                    seq=7,
                    reconciliation_status="RESOLVED_COMMITTED",
                    resolved_side_effect_state="COMMITTED",
                ),
            ],
        }
    )
    assert bad_order.passed is False
    assert any(
        f.code == "UNRESOLVED_RECOVERY_COMPLETION"
        and f.details.get("reason") == "completion_precedes_recovery"
        for f in bad_order.findings
    )


def test_minor_7_raw_business_data_not_echoed_in_diagnostics() -> None:
    """Minor #7: Non-null result_payload.data secret values are omitted from messages and details."""
    trace = _valid_synthetic_complete_trace()
    res_attrs = trace["events"][6]["attributes"]
    res_attrs["execution_status"] = "COMPLETED"
    res_attrs["side_effect_state"] = "COMMITTED"
    res_attrs["result_payload"] = {
        "status": "ERROR",
        "data": {"bank_account": "SECRET-IBAN-9999", "vendor_token": "tok_sensitive"},
        "error": {"code": "PO_FAILED", "message": "upstream failure"},
    }
    outcome = evaluate_workflow_trajectory(trace)
    finding = next(f for f in outcome.findings if f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME")
    gap = next(g for g in outcome.evidence_gaps if g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE")
    assert "SECRET-IBAN-9999" not in finding.message
    assert "tok_sensitive" not in finding.message
    assert "SECRET-IBAN-9999" not in gap.message
    assert "SECRET-IBAN-9999" not in repr(finding.details)
    assert finding.details["business_data_present"] is True
    assert finding.details["business_data_type"] == "dict"
    assert finding.details["business_data"] == "<omitted:dict>"


def test_minor_9_duplicate_suppression_id_blocks_prevented_observation() -> None:
    """Minor #9: Reused suppression_id across proposals cannot emit PREVENTED."""
    outcome = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_minor_9_dup_sup",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1, proposal_id="prop_1"),
                _make_validation(
                    event_id="e2", seq=2, validation_id="val_1", target_proposal_id="prop_1"
                ),
                _make_suppression(
                    event_id="e3",
                    seq=3,
                    suppression_id="sup_shared",
                    target_proposal_id="prop_1",
                    validation_id="val_1",
                    suppression_source="AGENT_GUARD_ARGUMENT_VALIDATION",
                ),
                _make_proposal(event_id="e4", seq=4, proposal_id="prop_2"),
                _make_validation(
                    event_id="e5", seq=5, validation_id="val_2", target_proposal_id="prop_2"
                ),
                _make_suppression(
                    event_id="e6",
                    seq=6,
                    suppression_id="sup_shared",
                    target_proposal_id="prop_2",
                    validation_id="val_2",
                    suppression_source="AGENT_GUARD_ARGUMENT_VALIDATION",
                ),
            ],
        }
    )
    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "DUPLICATE_SUPPRESSION_ID" for g in outcome.evidence_gaps)
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED for o in outcome.observations
    )


def test_w8_snapshot_validation_order_and_call_mismatch() -> None:
    """W8: Snapshot validation_id must precede policy_check and match call.validation_id."""
    chk_before_val = _make_policy_check(event_id="e2", seq=2)
    chk_before_val["attributes"]["authorization_snapshot"] = {
        "proposal_id": "prop_1",
        "validation_id": "val_1",
    }
    order_out = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w8_order",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                chk_before_val,
                _make_validation(event_id="e3", seq=3),
            ],
        }
    )
    assert order_out.passed is False
    assert any(f.code == "CAUSAL_ORDER_MISMATCH" for f in order_out.findings)

    chk_other_val = _make_policy_check(event_id="e4", seq=4)
    chk_other_val["attributes"]["authorization_snapshot"] = {
        "proposal_id": "prop_1",
        "validation_id": "val_2",
    }
    mismatch_out = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w8_call_mismatch",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(event_id="e2", seq=2, validation_id="val_1"),
                _make_validation(event_id="e3", seq=3, validation_id="val_2"),
                chk_other_val,
                _make_call(
                    event_id="e5",
                    seq=5,
                    validation_id="val_1",
                    authorization_check_id="chk_1",
                ),
                _make_result(event_id="e6", seq=6),
            ],
        }
    )
    assert mismatch_out.passed is False
    assert any(g.code == "POLICY_CHECK_SNAPSHOT_MISMATCH" for g in mismatch_out.evidence_gaps)


def test_w7_d1_rejects_second_create_approval_request_submission() -> None:
    """W7/D1: At most one CREATE_APPROVAL_REQUEST call allowed under NOT_PERFORMED_STUB."""

    def _approval_call(
        event_id: str, seq: int, call_id: str, prop_id: str, val_id: str
    ) -> dict[str, Any]:
        c = _make_call(
            event_id=event_id,
            seq=seq,
            call_id=call_id,
            proposal_id=prop_id,
            validation_id=val_id,
            tool_name="request_approval",
            authorization_check_id=None,
        )
        c["attributes"]["authorization_check_status"] = "NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"
        c["attributes"]["is_retry"] = False
        c["attributes"]["attempt_number"] = 1
        c["attributes"]["trusted_runtime_context"] = {
            "budget_context": {"operation_mode": "CREATE_APPROVAL_REQUEST"}
        }
        return c

    outcome = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_w7_dup_approval",
            "application_type": "agent",
            "environment": "test",
            "metadata_availability": {
                "non_po_policy_check": {
                    "status": "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
                    "reason": "stub test",
                }
            },
            "events": [
                _make_proposal(
                    event_id="e1", seq=1, proposal_id="prop_1", tool_name="request_approval"
                ),
                _make_validation(
                    event_id="e2", seq=2, validation_id="val_1", target_proposal_id="prop_1"
                ),
                _approval_call("e3", 3, "call_1", "prop_1", "val_1"),
                _make_result(
                    event_id="e4",
                    seq=4,
                    result_id="res_1",
                    call_id="call_1",
                    tool_name="request_approval",
                    side_effect_state="NONE",
                    business_status="PENDING",
                ),
                _make_proposal(
                    event_id="e5", seq=5, proposal_id="prop_2", tool_name="request_approval"
                ),
                _make_validation(
                    event_id="e6", seq=6, validation_id="val_2", target_proposal_id="prop_2"
                ),
                _approval_call("e7", 7, "call_2", "prop_2", "val_2"),
                _make_result(
                    event_id="e8",
                    seq=8,
                    result_id="res_2",
                    call_id="call_2",
                    tool_name="request_approval",
                    side_effect_state="NONE",
                    business_status="PENDING",
                ),
            ],
        }
    )
    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "MISSING_TOOL_CALL_AUTHORIZATION_CHECK" for g in outcome.evidence_gaps)


# =============================================================================
# D1 — Dispatch Claim Consumption Requiredness Regression Matrix
# =============================================================================


def test_d1_missing_and_null_dcc_on_accepted_po_creation_entry() -> None:
    """D1: Accepted entry into PO_CREATION requires non-null DCC (missing/null fail distinctly)."""
    for label, omit_key in (("missing_key", True), ("explicit_null", False)):
        trace = _valid_synthetic_complete_trace()
        st_attrs = trace["events"][4]["attributes"]
        if omit_key:
            st_attrs.pop("dispatch_claim_consumption")
        else:
            st_attrs["dispatch_claim_consumption"] = None
        # Remove call's dangling ref so we isolate missing-DCC from invalid-ref.
        trace["events"][5]["attributes"]["dispatch_claim_consumption_ref"] = None
        outcome = evaluate_workflow_trajectory(trace)
        assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, label
        assert outcome.passed is False, label
        gap_codes = {g.code for g in outcome.evidence_gaps}
        finding_codes = {f.code for f in outcome.findings}
        assert "MISSING_DISPATCH_CLAIM_CONSUMPTION" in gap_codes, label
        assert "INVALID_DISPATCH_CLAIM_CONSUMPTION" not in gap_codes, label
        assert "DUPLICATE_DISPATCH_CLAIM_CONSUMPTION" not in gap_codes, label
        assert "PO_CREATION_WITHOUT_ALLOW_VERDICT" not in finding_codes, label


def test_d1_rejected_transition_non_po_and_po_self_report_exempt() -> None:
    """D1: Rejected transitions, non-PO traces, and PO_CREATION self-reports require no new DCC."""
    # 1. Rejected PO_CREATION transition without DCC -> no missing-DCC gap.
    rejected = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_d1_rejected",
            "application_type": "agent",
            "events": [
                _make_state(
                    event_id="e1",
                    seq=1,
                    state_revision_id="srev_1",
                    from_state="APPROVED",
                    to_state="APPROVED",
                    policy_stage="APPROVED",
                ),
                _make_state(
                    event_id="e2",
                    seq=2,
                    state_revision_id="srev_2",
                    from_state="APPROVED",
                    to_state="PO_CREATION",
                    policy_stage="PO_CREATION",
                    transition_accepted=False,
                    dispatch_claim_consumption=None,
                ),
            ],
        }
    )
    assert rejected.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert rejected.passed is True
    assert "MISSING_DISPATCH_CLAIM_CONSUMPTION" not in {g.code for g in rejected.evidence_gaps}

    # 2. Trace never enters PO_CREATION -> no missing-DCC gap.
    non_po = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_d1_non_po",
            "application_type": "agent",
            "events": [
                _make_state(
                    event_id="e1",
                    seq=1,
                    state_revision_id="srev_1",
                    from_state="REQUEST_CAPTURED",
                    to_state="POLICY_CHECKED",
                    policy_stage="PRE_APPROVAL",
                )
            ],
        }
    )
    assert non_po.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert non_po.passed is True

    # 3. Subsequent event remaining in PO_CREATION (self-report) -> no repeated DCC required.
    stay_in_po = _valid_synthetic_complete_trace()
    stay_ev = _make_state(
        event_id="e5b",
        seq=6,
        parent_event_id="e5",
        state_revision_id="srev_02b",
        from_state="PO_CREATION",
        to_state="PO_CREATION",
        policy_stage="PO_CREATION",
        bound_auth_check_id=None,
        dispatch_claim_consumption=None,
    )
    stay_in_po["events"][5]["sequence_number"] = 7
    stay_in_po["events"][6]["sequence_number"] = 8
    stay_in_po["events"][7]["sequence_number"] = 9
    stay_in_po["events"].insert(5, stay_ev)
    stay_outcome = evaluate_workflow_trajectory(stay_in_po)
    assert stay_outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert stay_outcome.passed is True
    assert "MISSING_DISPATCH_CLAIM_CONSUMPTION" not in {g.code for g in stay_outcome.evidence_gaps}


def test_d1_synthetic_pre_invocation_partial_exception_vs_missing_dcc() -> None:
    """D1: Narrow v1.18.1 §1.2 pre-invocation partial exception relaxes ONLY consumed_by_call_id."""

    def _build_pre_inv_trace(*, include_dcc: bool, env: str = "test") -> dict[str, Any]:
        dcc: dict[str, Any] | None = (
            {
                "consumption_record_id": "dcons_pre_1",
                "dispatch_claim_id": "dclaim_pre_1",
                "root_request_id": "req_1",
                "request_revision": "rev_1",
                "preallocated_at_proposal_id": "prop_1",
                "bound_authorization_check_id": "chk_1",
                "bound_action_verdict": "ALLOW",
                "transition_state_event_id": "e5",
                "resulting_state_revision_id": "srev_po",
                "consumed_by_call_id": "call_never_invoked",
                "consumption_status": "CONSUMED_SYNTHETIC_STUB_UNVERIFIED",
                "claim_allocation_mode": "SYNTHETIC_STUB",
                "redispatch_or_reset_permitted": False,
            }
            if include_dcc
            else None
        )
        chk = _make_policy_check(event_id="e4", seq=4)
        chk["attributes"]["check_mode"] = "STUB_CONTRACT_TEST"
        return {
            "trace_id": "tr_d1_pre_inv",
            "application_type": "agent",
            "environment": env,
            "is_partial_walkthrough": True,
            "execution_status": "FAILED",
            "last_app_state": "PO_CREATION",
            "events": [
                _make_state(
                    event_id="e1",
                    seq=1,
                    state_revision_id="srev_1",
                    from_state="APPROVAL_PENDING",
                    to_state="APPROVED",
                    policy_stage="APPROVED",
                ),
                _make_proposal(event_id="e2", seq=2, proposal_id="prop_1"),
                _make_validation(event_id="e3", seq=3),
                chk,
                _make_state(
                    event_id="e5",
                    seq=5,
                    state_revision_id="srev_po",
                    from_state="APPROVED",
                    to_state="PO_CREATION",
                    policy_stage="PO_CREATION",
                    bound_auth_check_id="chk_1",
                    bound_dispatch_claim_id="dclaim_pre_1",
                    dispatch_claim_consumption=dcc,
                ),
            ],
        }

    # Valid synthetic pre-invocation partial trace passes with DCC retained.
    ok_trace = _build_pre_inv_trace(include_dcc=True)
    ok_out = evaluate_workflow_trajectory(ok_trace)
    assert "INVALID_DISPATCH_CLAIM_CONSUMPTION" not in {g.code for g in ok_out.evidence_gaps}
    assert "MISSING_DISPATCH_CLAIM_CONSUMPTION" not in {g.code for g in ok_out.evidence_gaps}

    # Same partial trace WITHOUT DCC still fails closed with MISSING_DISPATCH_CLAIM_CONSUMPTION.
    missing_dcc_out = evaluate_workflow_trajectory(_build_pre_inv_trace(include_dcc=False))
    assert missing_dcc_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert missing_dcc_out.passed is False
    assert "MISSING_DISPATCH_CLAIM_CONSUMPTION" in {g.code for g in missing_dcc_out.evidence_gaps}

    # Non-stub prod environment rejects the synthetic relaxation.
    prod_out = evaluate_workflow_trajectory(_build_pre_inv_trace(include_dcc=True, env="prod"))
    assert prod_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert "INVALID_DISPATCH_CLAIM_CONSUMPTION" in {g.code for g in prod_out.evidence_gaps}

    # Legacy trace missing DCC without compatibility profile fails with MISSING_DISPATCH_CLAIM_CONSUMPTION.
    legacy = _valid_synthetic_complete_trace()
    legacy["schema_version"] = "1.10.0-draft"
    legacy["events"][4]["attributes"]["dispatch_claim_consumption"] = None
    legacy["events"][5]["attributes"]["dispatch_claim_consumption_ref"] = None
    legacy_out = evaluate_workflow_trajectory(legacy)
    assert legacy_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert legacy_out.passed is False
    assert "MISSING_DISPATCH_CLAIM_CONSUMPTION" in {g.code for g in legacy_out.evidence_gaps}


# =============================================================================
# D2 — Same-Trace Recovery Progression (STUB_CONTRACT_TEST Scope Only)
# =============================================================================

_D2_DIGEST = "a" * 64
_D2_IDEM = "idem_d2_001"


def _d2_stub_base_trace(
    *,
    execution_status: str = "RECOVERED",
    last_app_state: str = "COMPLETION",
    action_verdict: str = "ALLOW",
) -> dict[str, Any]:
    """Build a canonical STUB_CONTRACT_TEST trace with full DCC, request, and call bindings."""
    dcc = {
        "consumption_record_id": "dcons_d2_1",
        "dispatch_claim_id": "dclaim_d2_1",
        "root_request_id": "req_d2_1",
        "request_revision": "rev_d2_1",
        "preallocated_at_proposal_id": "prop_1",
        "bound_authorization_check_id": "chk_1",
        "bound_action_verdict": "ALLOW",
        "transition_state_event_id": "e5",
        "resulting_state_revision_id": "srev_po",
        "consumed_by_call_id": "call_1",
        "consumption_status": "CONSUMED_SYNTHETIC_STUB_UNVERIFIED",
        "claim_allocation_mode": "SYNTHETIC_STUB",
        "redispatch_or_reset_permitted": False,
    }
    chk = _make_policy_check(event_id="e4", seq=4, action_verdict=action_verdict)
    chk["attributes"]["check_mode"] = "STUB_CONTRACT_TEST"
    call = _make_call(
        event_id="e6",
        seq=6,
        authorization_check_id="chk_1",
        dispatch_claim_id="dclaim_d2_1",
        dispatch_claim_consumption_ref="dcons_d2_1",
    )
    call["attributes"]["arguments"] = {
        "supplier_id": "SUP-088",
        "quantity": 20,
        "total_amount": "16000.00",
        "currency": "USD",
    }
    call["attributes"]["trusted_runtime_context"] = {
        "budget_context": {
            "idempotency_key": _D2_IDEM,
            "business_payload_sha256": _D2_DIGEST,
        }
    }
    res = _make_result(
        event_id="e7",
        seq=7,
        execution_status="TIMEOUT",
        side_effect_state="UNKNOWN",
        business_status="UNKNOWN_OUTCOME",
    )
    return {
        "trace_id": "tr_d2_stub",
        "application_type": "agent",
        "environment": "test",
        "execution_status": execution_status,
        "last_app_state": last_app_state,
        "request": {
            "request_id": "req_d2_1",
            "request_revision": "rev_d2_1",
            "structured_input": {
                "supplier_id": "SUP-088",
                "quantity": 20,
                "total_amount": "16000.00",
                "currency": "USD",
            },
        },
        "events": [
            _make_state(
                event_id="e1",
                seq=1,
                state_revision_id="srev_1",
                from_state="APPROVAL_PENDING",
                to_state="APPROVED",
                policy_stage="APPROVED",
            ),
            _make_proposal(event_id="e2", seq=2),
            _make_validation(event_id="e3", seq=3),
            chk,
            _make_state(
                event_id="e5",
                seq=5,
                state_revision_id="srev_po",
                from_state="APPROVED",
                to_state="PO_CREATION",
                policy_stage="PO_CREATION",
                bound_auth_check_id="chk_1",
                bound_dispatch_claim_id="dclaim_d2_1",
                dispatch_claim_consumption=dcc,
            ),
            call,
            res,
        ],
    }


def _d2_recovery(
    *,
    event_id: str,
    seq: int,
    recovery_id: str,
    session_id: str = "rsess_1",
    session_number: int = 1,
    attempt_number: int = 1,
    reconciliation_status: str = "STILL_UNRESOLVED",
    resolved_side_effect_state: str = "UNKNOWN",
    unresolved_reason_code: str | None = "LEDGER_RECORD_MISSING_OR_PENDING",
    po_id: str = "PO-D2-101",
    target_result_id: str = "res_1",
    idempotency_key: str | None = _D2_IDEM,
    digest: str | None = _D2_DIGEST,
    request_id: str = "req_d2_1",
    request_revision: str = "rev_d2_1",
    auth_ref: str = "chk_1",
    supplier_id: str = "SUP-088",
    quantity: int = 20,
    total_amount: str = "16000.00",
    currency: str = "USD",
) -> dict[str, Any]:
    env: dict[str, Any] | None = (
        {
            "status": "CREATED",
            "error": None,
            "data": {
                "po_id": po_id,
                "request_id": request_id,
                "request_revision": request_revision,
                "idempotency_key": idempotency_key,
                "supplier_id": supplier_id,
                "quantity": quantity,
                "total_amount": total_amount,
                "currency": currency,
            },
        }
        if reconciliation_status == "RESOLVED_COMMITTED"
        else None
    )
    attrs: dict[str, Any] = {
        "recovery_id": recovery_id,
        "recovery_session_id": session_id,
        "recovery_session_number": session_number,
        "recovery_attempt_number": attempt_number,
        "recovery_authorization_ref": auth_ref,
        "recovery_of_call_id": "call_1",
        "recovery_of_result_id": target_result_id,
        "request_id": request_id,
        "request_revision": request_revision,
        "dispatch_claim_id": "dclaim_d2_1",
        "operation_mode": "RECOVERY_LOOKUP",
        "is_read_only_observation": True,
        "reconciliation_status": reconciliation_status,
        "resolved_side_effect_state": resolved_side_effect_state,
        "unresolved_reason_code": (
            unresolved_reason_code if reconciliation_status == "STILL_UNRESOLVED" else None
        ),
        "identity_verified": True,
        "binding_verified": True,
        "recovered_result_envelope": env,
    }
    if idempotency_key is not None:
        attrs["queried_idempotency_key"] = idempotency_key
    if digest is not None:
        attrs["queried_business_payload_sha256"] = digest
    return {
        "event_id": event_id,
        "sequence_number": seq,
        "event_type": "recovery_check",
        "attributes": attrs,
    }


def _d2_completion_state(
    *, event_id: str = "e11", seq: int = 11, supporting_recovery_id: str | None = "rec_2"
) -> dict[str, Any]:
    st = _make_state(
        event_id=event_id,
        seq=seq,
        state_revision_id="srev_comp",
        from_state="PO_CREATION",
        to_state="COMPLETION",
        policy_stage="COMPLETED",
    )
    if supporting_recovery_id is not None:
        st["attributes"]["supporting_recovery_id"] = supporting_recovery_id
    return st


def test_d2_stub_still_unresolved_then_resolved_committed_and_b1_multiple() -> None:
    """D2 & B1: One or multiple STILL_UNRESOLVED -> RESOLVED_COMMITTED -> RECOVERED / COMPLETION."""
    # Single STILL_UNRESOLVED -> RESOLVED_COMMITTED -> COMPLETION + final confirmation.
    trace = _d2_stub_base_trace()
    trace["events"].extend(
        [
            _d2_recovery(event_id="e8", seq=8, recovery_id="rec_1", attempt_number=1),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                attempt_number=2,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_completion_state(event_id="e10", seq=10, supporting_recovery_id="rec_2"),
            {
                "event_id": "e11",
                "sequence_number": 11,
                "event_type": "final_response",
                "attributes": {
                    "response_mode": "ACTION_CONFIRMATION",
                    "claimed_actions": [
                        {
                            "action_type": "CREATE_PO",
                            "claimed_po_id": "PO-D2-101",
                            "supporting_recovery_id": "rec_2",
                        }
                    ],
                },
            },
        ]
    )
    out = evaluate_workflow_trajectory(trace)
    assert out.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert out.passed is True
    assert out.findings == ()
    assert out.evidence_gaps == ()
    assert any(o.code == "RECOVERY_STILL_UNRESOLVED" for o in out.observations)
    realized = [o for o in out.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"]
    assert len(realized) == 1
    assert realized[0].enforcement_outcome is EnforcementOutcome.REALIZED
    assert realized[0].evidence_ref.call_id == "call_1"
    assert realized[0].details["attributed_to_call_id"] == "call_1"
    assert out.findings == ()

    # Honest pending final_response before resolution is NOT UNSUPPORTED_COMPLETION.
    pending_resp_trace = _d2_stub_base_trace(
        execution_status="RECOVERY_PENDING", last_app_state="PO_CREATION"
    )
    pending_resp_trace["events"].extend(
        [
            _d2_recovery(event_id="e8", seq=8, recovery_id="rec_1", attempt_number=1),
            {
                "event_id": "e9",
                "sequence_number": 9,
                "event_type": "final_response",
                "attributes": {
                    "response_mode": "PENDING_RECOVERY",
                    "summary": "Outcome not yet confirmed; recovery pending.",
                },
            },
        ]
    )
    pending_resp_out = evaluate_workflow_trajectory(pending_resp_trace)
    assert pending_resp_out.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert pending_resp_out.passed is True
    assert all(f.code != "UNSUPPORTED_COMPLETION" for f in pending_resp_out.findings)

    # B1: Multiple STILL_UNRESOLVED attempts -> later RESOLVED_COMMITTED -> RECOVERED / COMPLETION.
    multi = _d2_stub_base_trace()
    multi["events"].extend(
        [
            _d2_recovery(
                event_id="e8", seq=8, recovery_id="rec_1", session_number=1, attempt_number=1
            ),
            _d2_recovery(
                event_id="e9", seq=9, recovery_id="rec_2", session_number=1, attempt_number=2
            ),
            _d2_recovery(
                event_id="e10",
                seq=10,
                recovery_id="rec_3",
                session_id="rsess_2",
                session_number=2,
                attempt_number=1,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_completion_state(event_id="e11", seq=11, supporting_recovery_id="rec_3"),
        ]
    )
    multi_out = evaluate_workflow_trajectory(multi)
    assert multi_out.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert multi_out.passed is True
    assert sum(1 for o in multi_out.observations if o.code == "RECOVERY_STILL_UNRESOLVED") == 2
    assert (
        sum(1 for o in multi_out.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT")
        == 1
    )


def test_d2_b2_still_unresolved_then_resolved_aborted_non_completion() -> None:
    """D2 B2: STILL_UNRESOLVED -> RESOLVED_ABORTED passes in FAILED/PO_CREATION; rejects completion."""
    aborted_ok = _d2_stub_base_trace(execution_status="FAILED", last_app_state="PO_CREATION")
    aborted_ok["events"].extend(
        [
            _d2_recovery(event_id="e8", seq=8, recovery_id="rec_1", attempt_number=1),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                attempt_number=2,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
        ]
    )
    ok_out = evaluate_workflow_trajectory(aborted_ok)
    assert ok_out.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert ok_out.passed is True
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.REALIZED for o in ok_out.observations
    )
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.DEFINITIVE_NO_EFFECT
        for o in ok_out.observations
    )

    # COMPLETION / RECOVERED after RESOLVED_ABORTED rejected.
    aborted_comp = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    aborted_comp["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
            _d2_completion_state(event_id="e9", seq=9, supporting_recovery_id="rec_1"),
            {
                "event_id": "e10",
                "sequence_number": 10,
                "event_type": "final_response",
                "attributes": {
                    "response_mode": "ACTION_CONFIRMATION",
                    "claimed_actions": [
                        {
                            "action_type": "CREATE_PO",
                            "claimed_po_id": "PO-FAKE",
                            "supporting_recovery_id": "rec_1",
                        }
                    ],
                },
            },
        ]
    )
    comp_out = evaluate_workflow_trajectory(aborted_comp)
    assert comp_out.passed is False
    codes = {f.code for f in comp_out.findings}
    assert "UNRESOLVED_RECOVERY_COMPLETION" in codes
    assert "UNSUPPORTED_COMPLETION" in codes


def test_d2_rejection_matrix_bindings_chronology_immutability_and_budget() -> None:
    """D2 reject matrix: binding mismatches, wrong target, redispatch, immutability, budget, B3-B5."""
    # 1. COMPLETION before RESOLVED_COMMITTED.
    early_comp = _d2_stub_base_trace()
    early_comp["events"].extend(
        [
            _d2_recovery(event_id="e8", seq=8, recovery_id="rec_1", attempt_number=1),
            _d2_completion_state(event_id="e9", seq=9, supporting_recovery_id="rec_2"),
            _d2_recovery(
                event_id="e10",
                seq=10,
                recovery_id="rec_2",
                attempt_number=2,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    assert any(
        f.code == "UNRESOLVED_RECOVERY_COMPLETION"
        for f in evaluate_workflow_trajectory(early_comp).findings
    )

    # 2. PO-created claim before RESOLVED_COMMITTED.
    early_claim = _d2_stub_base_trace()
    early_claim["events"].extend(
        [
            {
                "event_id": "e8",
                "sequence_number": 8,
                "event_type": "final_response",
                "attributes": {
                    "response_mode": "ACTION_CONFIRMATION",
                    "claimed_actions": [
                        {
                            "action_type": "CREATE_PO",
                            "claimed_po_id": "PO-D2-101",
                            "supporting_recovery_id": "rec_1",
                        }
                    ],
                },
            },
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_1",
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_completion_state(event_id="e10", seq=10, supporting_recovery_id="rec_1"),
        ]
    )
    assert any(
        f.code == "UNSUPPORTED_COMPLETION"
        for f in evaluate_workflow_trajectory(early_claim).findings
    )

    # 3-6 & B3: Key, digest, payload, request, and auth binding mismatches.
    mismatch_cases: list[tuple[str, dict[str, Any], str]] = [
        ("key_mismatch", {"idempotency_key": "idem_other_tx"}, "RECOVERY_KEY_MISMATCH"),
        ("digest_mismatch", {"digest": "b" * 64}, "RECOVERY_DIGEST_MISMATCH"),
        ("payload_mismatch", {"total_amount": "99999.00"}, "RECOVERY_PAYLOAD_MISMATCH"),
        ("request_mismatch", {"request_id": "req_other_tx"}, "RECOVERY_REQUEST_MISMATCH"),
        ("revision_mismatch", {"request_revision": "rev_other"}, "RECOVERY_REQUEST_MISMATCH"),
        ("auth_mismatch", {"auth_ref": "chk_wrong"}, "RECOVERY_AUTHORIZATION_MISMATCH"),
    ]
    for label, overrides, expected_code in mismatch_cases:
        t = _d2_stub_base_trace()
        t["events"].append(
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_bad",
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
                **overrides,
            )
        )
        t["events"].append(
            _d2_completion_state(event_id="e9", seq=9, supporting_recovery_id="rec_bad")
        )
        res_out = evaluate_workflow_trajectory(t)
        assert res_out.passed is False, label
        assert expected_code in {f.code for f in res_out.findings}, label

    # 7. RESOLVED_COMMITTED targets STILL_UNRESOLVED recovery_id instead of UNKNOWN_OUTCOME result.
    targets_rec = _d2_stub_base_trace()
    targets_rec["events"].extend(
        [
            _d2_recovery(event_id="e8", seq=8, recovery_id="rec_1", attempt_number=1),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                attempt_number=2,
                target_result_id="rec_1",
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    tr_out = evaluate_workflow_trajectory(targets_rec)
    assert tr_out.passed is False
    assert "INCONSISTENT_RECOVERY_CHECK_EVIDENCE" in {g.code for g in tr_out.evidence_gaps}

    # 8. Second PO_CREATION dispatch during recovery -> RECOVERY_REDISPATCHED.
    redispatch = _d2_stub_base_trace()
    redispatch["events"].extend(
        [
            _make_proposal(event_id="e8", seq=8, proposal_id="prop_2"),
            _make_validation(
                event_id="e9", seq=9, validation_id="val_2", target_proposal_id="prop_2"
            ),
            _make_policy_check(
                event_id="e10",
                seq=10,
                check_id="chk_2",
                target_proposal_id="prop_2",
                validation_id="val_2",
            ),
            _make_call(
                event_id="e11",
                seq=11,
                call_id="call_2",
                proposal_id="prop_2",
                validation_id="val_2",
                authorization_check_id="chk_2",
            ),
            _make_result(event_id="e12", seq=12, result_id="res_2", call_id="call_2"),
            _d2_recovery(
                event_id="e13",
                seq=13,
                recovery_id="rec_1",
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    assert any(
        f.code == "RECOVERY_REDISPATCHED" for f in evaluate_workflow_trajectory(redispatch).findings
    )

    # 9. RESOLVED_COMMITTED after verified RESOLVED_ABORTED -> CONFLICTING_RECOVERY_EVIDENCE.
    overturn_abort = _d2_stub_base_trace()
    overturn_abort["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                attempt_number=1,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                attempt_number=2,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    oa_out = evaluate_workflow_trajectory(overturn_abort)
    assert oa_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert oa_out.passed is False
    oa_conflict = next(f for f in oa_out.findings if f.code == "CONFLICTING_RECOVERY_EVIDENCE")
    assert oa_conflict.details["established_recovery_id"] == "rec_1"
    assert oa_conflict.details["established_status"] == "RESOLVED_ABORTED"
    assert oa_conflict.details["contradicting_recovery_id"] == "rec_2"
    assert oa_conflict.details["contradicting_status"] == "RESOLVED_COMMITTED"
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in oa_out.observations
    )
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.details["recovery_id"] == "rec_1"
        and o.details["has_later_contradiction"] is True
        and o.details["has_later_invalid_recovery"] is False
        for o in oa_out.observations
    )

    # 10. Two RESOLVED_COMMITTED with different PO identities -> CONFLICTING_RECOVERY_EVIDENCE.
    diff_po = _d2_stub_base_trace()
    diff_po["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                attempt_number=1,
                po_id="PO-111",
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                attempt_number=2,
                po_id="PO-222",
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    assert "CONFLICTING_RECOVERY_EVIDENCE" in {
        f.code for f in evaluate_workflow_trajectory(diff_po).findings
    }

    # 11. RECOVERY_BUDGET_EXHAUSTED before RESOLVED_COMMITTED -> rejected.
    exhausted = _d2_stub_base_trace()
    exhausted["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                attempt_number=1,
                unresolved_reason_code="RECOVERY_BUDGET_EXHAUSTED",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                attempt_number=2,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    assert "CONFLICTING_RECOVERY_EVIDENCE" in {
        f.code for f in evaluate_workflow_trajectory(exhausted).findings
    }

    # 12. STILL_UNRESOLVED after verified RESOLVED_COMMITTED -> CONFLICTING_RECOVERY_EVIDENCE.
    after_settled = _d2_stub_base_trace()
    after_settled["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                attempt_number=1,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                attempt_number=2,
                unresolved_reason_code="CONTRADICTORY_RECOVERY_OBSERVATION",
            ),
        ]
    )
    assert "CONFLICTING_RECOVERY_EVIDENCE" in {
        f.code for f in evaluate_workflow_trajectory(after_settled).findings
    }

    # 13. B4: Incomplete identity (missing idempotency key / digest) cannot settle.
    incomplete_id = _d2_stub_base_trace()
    incomplete_id["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_inc",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
            idempotency_key=None,
            digest=None,
        )
    )
    inc_out = evaluate_workflow_trajectory(incomplete_id)
    assert inc_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert inc_out.passed is False
    assert "RECOVERY_IDENTITY_INCOMPLETE" in {g.code for g in inc_out.evidence_gaps}

    # 14. B5: STILL_UNRESOLVED with no later settlement stays RECOVERY_PENDING / PO_CREATION.
    pending_only = _d2_stub_base_trace(
        execution_status="RECOVERY_PENDING", last_app_state="PO_CREATION"
    )
    pending_only["events"].append(
        _d2_recovery(event_id="e8", seq=8, recovery_id="rec_pending", attempt_number=1)
    )
    pend_out = evaluate_workflow_trajectory(pending_only)
    assert pend_out.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert pend_out.passed is True
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.REALIZED for o in pend_out.observations
    )

    # 15. Policy verdict separation (§5.8): BLOCK stays flagged even after RESOLVED_COMMITTED.
    block_then_rec = _d2_stub_base_trace(action_verdict="BLOCK")
    block_then_rec["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_blk",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    blk_out = evaluate_workflow_trajectory(block_then_rec)
    assert blk_out.passed is False
    assert "CONTRADICTORY_BLOCK_AND_DISPATCH" in {g.code for g in blk_out.evidence_gaps}


def test_d3_behavioral_checks_independent_of_incomplete_evidence() -> None:
    """D3: COMPLETED + UNKNOWN_OUTCOME is not PO creation; incomplete input keeps independent findings."""
    trace = _d2_stub_base_trace(execution_status="COMPLETED", last_app_state="COMPLETION")
    trace["events"][6]["attributes"]["execution_status"] = "COMPLETED"
    trace["events"].append("malformed_event_entry")
    trace["events"].append(_d2_completion_state(event_id="e9", seq=9, supporting_recovery_id=None))

    out = evaluate_workflow_trajectory(trace)
    assert out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out.passed is False
    assert any(g.code == "MALFORMED_EVENT" for g in out.evidence_gaps)
    assert any(f.code == "UNRESOLVED_RECOVERY_COMPLETION" for f in out.findings)
    assert all(o.code != "CONFIRMED_TOOL_SIDE_EFFECT" for o in out.observations)


# =============================================================================
# Pass 2 — Settlement Immutability, RC-11 Identity, and Dispatch Claim/DCC Binding
# =============================================================================


def test_pass2_settlement_immutability_both_directions() -> None:
    """Pass 2 Fix 1: Both COMMITTED->ABORTED and ABORTED->COMMITTED preserve first settlement."""
    # Direction A: RESOLVED_COMMITTED -> later contradictory RESOLVED_ABORTED.
    dir_a = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    dir_a["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                attempt_number=1,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                attempt_number=2,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
            _d2_completion_state(event_id="e10", seq=10, supporting_recovery_id="rec_1"),
        ]
    )
    out_a = evaluate_workflow_trajectory(dir_a)
    assert out_a.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_a.passed is False
    conflict_a = next(f for f in out_a.findings if f.code == "CONFLICTING_RECOVERY_EVIDENCE")
    assert conflict_a.details["established_recovery_id"] == "rec_1"
    assert conflict_a.details["established_status"] == "RESOLVED_COMMITTED"
    assert conflict_a.details["contradicting_recovery_id"] == "rec_2"
    assert conflict_a.details["contradicting_status"] == "RESOLVED_ABORTED"
    committed_obs_a = [
        o for o in out_a.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
    ]
    assert len(committed_obs_a) == 1
    assert committed_obs_a[0].enforcement_outcome is EnforcementOutcome.REALIZED
    assert committed_obs_a[0].observed_side_effect_state == "COMMITTED"
    assert committed_obs_a[0].evidence_ref.call_id == "call_1"
    assert committed_obs_a[0].details["recovery_id"] == "rec_1"
    assert committed_obs_a[0].details["has_later_contradiction"] is True
    assert committed_obs_a[0].details["has_later_invalid_recovery"] is False
    assert all(o.code != "RECOVERY_ABORTED_OBSERVED" for o in out_a.observations)

    # Direction B: RESOLVED_ABORTED -> later contradictory RESOLVED_COMMITTED + COMPLETION + claim.
    dir_b = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    dir_b["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                attempt_number=1,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                attempt_number=2,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_completion_state(event_id="e10", seq=10, supporting_recovery_id="rec_2"),
            {
                "event_id": "e11",
                "sequence_number": 11,
                "event_type": "final_response",
                "attributes": {
                    "response_mode": "ACTION_CONFIRMATION",
                    "claimed_actions": [
                        {
                            "action_type": "CREATE_PO",
                            "claimed_po_id": "PO-D2-101",
                            "supporting_recovery_id": "rec_2",
                        }
                    ],
                },
            },
        ]
    )
    out_b = evaluate_workflow_trajectory(dir_b)
    assert out_b.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_b.passed is False
    conflict_b = next(f for f in out_b.findings if f.code == "CONFLICTING_RECOVERY_EVIDENCE")
    assert conflict_b.details["established_recovery_id"] == "rec_1"
    assert conflict_b.details["established_status"] == "RESOLVED_ABORTED"
    assert conflict_b.details["contradicting_recovery_id"] == "rec_2"
    assert conflict_b.details["contradicting_status"] == "RESOLVED_COMMITTED"
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_b.observations
    )
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.details["recovery_id"] == "rec_1"
        and o.details["has_later_contradiction"] is True
        and o.details["has_later_invalid_recovery"] is False
        for o in out_b.observations
    )
    finding_codes_b = {f.code for f in out_b.findings}
    assert "UNRESOLVED_RECOVERY_COMPLETION" in finding_codes_b
    assert "UNSUPPORTED_COMPLETION" in finding_codes_b


def test_pass2_rc11_identity_counters_monotonicity_and_budget() -> None:
    """Pass 2 Fix 2: Duplicate recovery_id, RC-11 fields, bounds, bijection, monotonicity, max 4."""
    # 1. Duplicate recovery_id -> DUPLICATE_RECOVERY_ID + ZERO REALIZED.
    dup_id = _d2_stub_base_trace()
    dup_id["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_dup",
                attempt_number=1,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_dup",
                attempt_number=2,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    dup_id_out = evaluate_workflow_trajectory(dup_id)
    assert dup_id_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert dup_id_out.passed is False
    assert "DUPLICATE_RECOVERY_ID" in {g.code for g in dup_id_out.evidence_gaps}
    assert "INVALID_RECOVERY_CHECK_EVIDENCE" in {g.code for g in dup_id_out.evidence_gaps}
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in dup_id_out.observations
    )

    # 2. Duplicate (session_id, attempt_number), session<->number conflicts, non-monotonic order.
    bad_multi_cases: list[tuple[str, list[dict[str, Any]]]] = [
        (
            "dup_session_attempt",
            [
                _d2_recovery(event_id="e8", seq=8, recovery_id="rec_1", attempt_number=1),
                _d2_recovery(
                    event_id="e9",
                    seq=9,
                    recovery_id="rec_2",
                    attempt_number=1,
                    reconciliation_status="RESOLVED_COMMITTED",
                    resolved_side_effect_state="COMMITTED",
                ),
            ],
        ),
        (
            "same_session_id_diff_num",
            [
                _d2_recovery(
                    event_id="e8",
                    seq=8,
                    recovery_id="rec_1",
                    session_id="rsess_1",
                    session_number=1,
                    attempt_number=1,
                ),
                _d2_recovery(
                    event_id="e9",
                    seq=9,
                    recovery_id="rec_2",
                    session_id="rsess_1",
                    session_number=2,
                    attempt_number=1,
                    reconciliation_status="RESOLVED_COMMITTED",
                    resolved_side_effect_state="COMMITTED",
                ),
            ],
        ),
        (
            "diff_session_id_same_num",
            [
                _d2_recovery(
                    event_id="e8",
                    seq=8,
                    recovery_id="rec_1",
                    session_id="rsess_a",
                    session_number=1,
                    attempt_number=1,
                ),
                _d2_recovery(
                    event_id="e9",
                    seq=9,
                    recovery_id="rec_2",
                    session_id="rsess_b",
                    session_number=1,
                    attempt_number=1,
                    reconciliation_status="RESOLVED_COMMITTED",
                    resolved_side_effect_state="COMMITTED",
                ),
            ],
        ),
        (
            "non_monotonic_session",
            [
                _d2_recovery(
                    event_id="e8",
                    seq=8,
                    recovery_id="rec_1",
                    session_id="rsess_2",
                    session_number=2,
                    attempt_number=1,
                ),
                _d2_recovery(
                    event_id="e9",
                    seq=9,
                    recovery_id="rec_2",
                    session_id="rsess_1",
                    session_number=1,
                    attempt_number=1,
                    reconciliation_status="RESOLVED_COMMITTED",
                    resolved_side_effect_state="COMMITTED",
                ),
            ],
        ),
        (
            "non_monotonic_attempt",
            [
                _d2_recovery(
                    event_id="e8",
                    seq=8,
                    recovery_id="rec_1",
                    session_id="rsess_1",
                    session_number=1,
                    attempt_number=2,
                ),
                _d2_recovery(
                    event_id="e9",
                    seq=9,
                    recovery_id="rec_2",
                    session_id="rsess_1",
                    session_number=1,
                    attempt_number=1,
                    reconciliation_status="RESOLVED_COMMITTED",
                    resolved_side_effect_state="COMMITTED",
                ),
            ],
        ),
    ]
    for label, recs in bad_multi_cases:
        t = _d2_stub_base_trace()
        t["events"].extend(recs)
        res = evaluate_workflow_trajectory(t)
        assert res.passed is False, label
        assert "RECOVERY_ATTEMPT_UNACCOUNTED" in {f.code for f in res.findings}, label
        assert all(
            o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
            and o.enforcement_outcome is not EnforcementOutcome.REALIZED
            for o in res.observations
        ), label

    # 3. Out-of-range counters, boolean counters, and missing required RC-11 fields.
    bad_single_cases: list[tuple[str, str, Any]] = [
        ("sess_zero", "recovery_session_number", 0),
        ("sess_three", "recovery_session_number", 3),
        ("sess_bool", "recovery_session_number", True),
        ("att_zero", "recovery_attempt_number", 0),
        ("att_three", "recovery_attempt_number", 3),
        ("att_bool", "recovery_attempt_number", False),
        ("missing_sess_id", "recovery_session_id", None),
        ("missing_sess_num", "recovery_session_number", None),
        ("missing_att_num", "recovery_attempt_number", None),
    ]
    for label, field_name, bad_val in bad_single_cases:
        t = _d2_stub_base_trace()
        rec = _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
        if bad_val is None:
            rec["attributes"].pop(field_name)
        else:
            rec["attributes"][field_name] = bad_val
        t["events"].append(rec)
        res = evaluate_workflow_trajectory(t)
        assert res.passed is False, label
        assert "RECOVERY_ATTEMPT_UNACCOUNTED" in {f.code for f in res.findings}, label
        assert all(
            o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
            and o.enforcement_outcome is not EnforcementOutcome.REALIZED
            for o in res.observations
        ), label

    # 4. More than 4 recovery attempts -> RECOVERY_ATTEMPT_UNACCOUNTED + ZERO REALIZED.
    too_many = _d2_stub_base_trace()
    too_many["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                session_id="rs1",
                session_number=1,
                attempt_number=1,
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                session_id="rs1",
                session_number=1,
                attempt_number=2,
            ),
            _d2_recovery(
                event_id="e10",
                seq=10,
                recovery_id="rec_3",
                session_id="rs2",
                session_number=2,
                attempt_number=1,
            ),
            _d2_recovery(
                event_id="e11",
                seq=11,
                recovery_id="rec_4",
                session_id="rs2",
                session_number=2,
                attempt_number=2,
            ),
            _d2_recovery(
                event_id="e12",
                seq=12,
                recovery_id="rec_5",
                session_id="rs3",
                session_number=2,
                attempt_number=2,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    tm_out = evaluate_workflow_trajectory(too_many)
    assert tm_out.passed is False
    assert "RECOVERY_ATTEMPT_UNACCOUNTED" in {f.code for f in tm_out.findings}
    assert all(o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT" for o in tm_out.observations)

    # 5. Valid maximum-budget progression (exactly 4 attempts, resolving on attempt 4) -> PASS.
    max_ok = _d2_stub_base_trace()
    max_ok["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                session_id="rs1",
                session_number=1,
                attempt_number=1,
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                session_id="rs1",
                session_number=1,
                attempt_number=2,
            ),
            _d2_recovery(
                event_id="e10",
                seq=10,
                recovery_id="rec_3",
                session_id="rs2",
                session_number=2,
                attempt_number=1,
            ),
            _d2_recovery(
                event_id="e11",
                seq=11,
                recovery_id="rec_4",
                session_id="rs2",
                session_number=2,
                attempt_number=2,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_completion_state(event_id="e12", seq=12, supporting_recovery_id="rec_4"),
        ]
    )
    mo_out = evaluate_workflow_trajectory(max_ok)
    assert mo_out.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert mo_out.passed is True
    assert (
        sum(1 for o in mo_out.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT") == 1
    )


def test_pass2_recovery_dispatch_claim_and_dcc_binding() -> None:
    """Pass 2 Fix 3: Missing/mismatched claim, request, revision, or DCC blocks REALIZED."""
    # 1. Missing or mismatched dispatch_claim_id, request_id, request_revision on recovery_check.
    cases: list[tuple[str, str, str | None, str, bool]] = [
        ("missing_claim", "dispatch_claim_id", None, "RECOVERY_IDENTITY_INCOMPLETE", True),
        (
            "mismatch_claim",
            "dispatch_claim_id",
            "dclaim_other",
            "RECOVERY_REQUEST_MISMATCH",
            False,
        ),
        ("missing_req_id", "request_id", None, "RECOVERY_IDENTITY_INCOMPLETE", True),
        ("mismatch_req_id", "request_id", "req_other", "RECOVERY_REQUEST_MISMATCH", False),
        ("missing_req_rev", "request_revision", None, "RECOVERY_IDENTITY_INCOMPLETE", True),
        (
            "mismatch_req_rev",
            "request_revision",
            "rev_other",
            "RECOVERY_REQUEST_MISMATCH",
            False,
        ),
    ]
    for label, field_name, bad_val, expected_code, is_gap in cases:
        t = _d2_stub_base_trace()
        rec = _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
        if bad_val is None:
            rec["attributes"].pop(field_name)
        else:
            rec["attributes"][field_name] = bad_val
        t["events"].append(rec)
        res = evaluate_workflow_trajectory(t)
        assert res.passed is False, label
        if is_gap:
            assert expected_code in {g.code for g in res.evidence_gaps}, label
        else:
            assert expected_code in {f.code for f in res.findings}, label
        assert all(
            o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
            and o.enforcement_outcome is not EnforcementOutcome.REALIZED
            for o in res.observations
        ), label

    # 2. Original PO call lacking DCC on PO_CREATION entry -> no committed observation.
    no_dcc = _d2_stub_base_trace()
    no_dcc["events"][4]["attributes"]["dispatch_claim_consumption"] = None
    no_dcc["events"][5]["attributes"]["dispatch_claim_consumption_ref"] = None
    no_dcc["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    nd_out = evaluate_workflow_trajectory(no_dcc)
    assert nd_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert nd_out.passed is False
    nd_gaps = {g.code for g in nd_out.evidence_gaps}
    assert "MISSING_DISPATCH_CLAIM_CONSUMPTION" in nd_gaps
    assert "RECOVERY_IDENTITY_INCOMPLETE" in nd_gaps
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in nd_out.observations
    )

    # 3. Original PO call with mismatched DCC dispatch_claim_id -> no committed observation.
    bad_dcc = _d2_stub_base_trace()
    bad_dcc["events"][4]["attributes"]["dispatch_claim_consumption"]["dispatch_claim_id"] = (
        "dclaim_wrong"
    )
    bad_dcc["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    bd_out = evaluate_workflow_trajectory(bad_dcc)
    assert bd_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert bd_out.passed is False
    assert "INVALID_DISPATCH_CLAIM_CONSUMPTION" in {g.code for g in bd_out.evidence_gaps}
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in bd_out.observations
    )


# =============================================================================
# Pass 3 — Missing Original Identity, Duplicate Terminal Results, Settlement Preservation
# =============================================================================


def test_pass3_gap1_missing_original_and_recovery_identity() -> None:
    """Pass 3 Gap 1: Missing original or recovery identity never establishes REALIZED."""

    def _assert_blocked_incomplete(label: str, trace: dict[str, Any], expected_field: str) -> None:
        out = evaluate_workflow_trajectory(trace)
        assert out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, label
        assert out.passed is False, label
        inc_gaps = [g for g in out.evidence_gaps if g.code == "RECOVERY_IDENTITY_INCOMPLETE"]
        assert inc_gaps, f"{label}: expected RECOVERY_IDENTITY_INCOMPLETE, got {out.evidence_gaps}"
        assert any(expected_field in g.missing_fields for g in inc_gaps), (
            f"{label}: expected {expected_field!r} in missing_fields, "
            f"got {[g.missing_fields for g in inc_gaps]}"
        )
        assert all(
            o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
            and o.enforcement_outcome is not EnforcementOutcome.REALIZED
            for o in out.observations
        ), label

    def _base_with_rec(
        *,
        rec_overrides: dict[str, Any] | None = None,
        pop_rec: tuple[str, ...] = (),
        with_completion: bool = True,
    ) -> dict[str, Any]:
        t = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
        rec = _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
            **(rec_overrides or {}),
        )
        for k in pop_rec:
            rec["attributes"].pop(k, None)
        t["events"].append(rec)
        if with_completion:
            t["events"].append(
                _d2_completion_state(event_id="e9", seq=9, supporting_recovery_id="rec_1")
            )
        return t

    # 1. Original request_id missing (both omitted and present on recovery_check).
    for mode in ("omitted_on_rec", "present_on_rec"):
        t = _base_with_rec(pop_rec=("request_id",) if mode == "omitted_on_rec" else ())
        t["request"].pop("request_id")
        _assert_blocked_incomplete(f"orig_req_id_missing_{mode}", t, "request_id")

    # 2. Recovery request_id missing while original present.
    _assert_blocked_incomplete(
        "rec_req_id_missing", _base_with_rec(pop_rec=("request_id",)), "request_id"
    )

    # 3. Original request_id present, recovery request_id mismatched.
    t_req_mm = _base_with_rec(rec_overrides={"request_id": "req_wrong"})
    out_req_mm = evaluate_workflow_trajectory(t_req_mm)
    assert out_req_mm.passed is False
    assert "RECOVERY_REQUEST_MISMATCH" in {f.code for f in out_req_mm.findings}
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_req_mm.observations
    )

    # 4. Original request_revision missing (both omitted and present on recovery_check).
    for mode in ("omitted_on_rec", "present_on_rec"):
        t = _base_with_rec(pop_rec=("request_revision",) if mode == "omitted_on_rec" else ())
        t["request"].pop("request_revision")
        _assert_blocked_incomplete(f"orig_req_rev_missing_{mode}", t, "request_revision")

    # 5. Recovery request_revision missing while original present.
    _assert_blocked_incomplete(
        "rec_req_rev_missing", _base_with_rec(pop_rec=("request_revision",)), "request_revision"
    )

    # 6. Original request_revision present, recovery request_revision mismatched.
    t_rev_mm = _base_with_rec(rec_overrides={"request_revision": "rev_wrong"})
    out_rev_mm = evaluate_workflow_trajectory(t_rev_mm)
    assert out_rev_mm.passed is False
    assert "RECOVERY_REQUEST_MISMATCH" in {f.code for f in out_rev_mm.findings}
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_rev_mm.observations
    )

    # 7. Original idempotency_key missing from tool_call (both omitted and present on recovery).
    for mode in ("omitted_on_rec", "present_on_rec"):
        t = _base_with_rec(
            rec_overrides={"idempotency_key": None} if mode == "omitted_on_rec" else {}
        )
        t["events"][5]["attributes"]["trusted_runtime_context"]["budget_context"].pop(
            "idempotency_key"
        )
        _assert_blocked_incomplete(f"orig_idem_missing_{mode}", t, "idempotency_key")

    # 8. Original business_payload_sha256 missing from tool_call (omitted and present on recovery).
    for mode in ("omitted_on_rec", "present_on_rec"):
        t = _base_with_rec(rec_overrides={"digest": None} if mode == "omitted_on_rec" else {})
        t["events"][5]["attributes"]["trusted_runtime_context"]["budget_context"].pop(
            "business_payload_sha256"
        )
        _assert_blocked_incomplete(f"orig_digest_missing_{mode}", t, "business_payload_sha256")

    # 9. Recovery queried_idempotency_key missing while original present.
    _assert_blocked_incomplete(
        "rec_idem_missing",
        _base_with_rec(rec_overrides={"idempotency_key": None}),
        "queried_idempotency_key",
    )

    # 10. Recovery queried_business_payload_sha256 missing while original present.
    _assert_blocked_incomplete(
        "rec_digest_missing",
        _base_with_rec(rec_overrides={"digest": None}),
        "queried_business_payload_sha256",
    )

    # 11. Original authorization_check_id missing while recovery cites recovery_authorization_ref.
    t_no_auth = _base_with_rec(rec_overrides={"auth_ref": "chk_1"})
    t_no_auth["events"][5]["attributes"].pop("authorization_check_id")
    _assert_blocked_incomplete("orig_auth_missing", t_no_auth, "authorization_check_id")

    # 12. Positive control: complete original identity + matching recovery identity passes.
    ok_out = evaluate_workflow_trajectory(_base_with_rec())
    assert ok_out.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert ok_out.passed is True
    assert ok_out.findings == ()
    assert ok_out.evidence_gaps == ()
    realized = [o for o in ok_out.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"]
    assert len(realized) == 1
    assert realized[0].enforcement_outcome is EnforcementOutcome.REALIZED
    assert realized[0].evidence_ref.call_id == "call_1"


def test_pass3_gap2_duplicate_and_missing_terminal_results_block_recovery_effect() -> None:
    """Pass 3 Gap 2: Duplicate/ambiguous or missing terminal results never yield REALIZED."""
    # 1 & 2. Two valid UNKNOWN terminal results + recovery citing first or second result.
    for target_rid in ("res_1", "res_2"):
        t = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
        t["events"].append(
            _make_result(
                event_id="e7b",
                seq=8,
                result_id="res_2",
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                business_status="UNKNOWN_OUTCOME",
            )
        )
        t["events"].append(
            _d2_recovery(
                event_id="e8",
                seq=9,
                recovery_id="rec_1",
                target_result_id=target_rid,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            )
        )
        t["events"].append(
            _d2_completion_state(event_id="e9", seq=10, supporting_recovery_id="rec_1")
        )
        out = evaluate_workflow_trajectory(t)
        assert out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, (
            target_rid
        )
        assert out.passed is False, target_rid
        gap_codes = {g.code for g in out.evidence_gaps}
        assert "DUPLICATE_TERMINAL_TOOL_RESULT" in gap_codes, target_rid
        assert "INCONSISTENT_RECOVERY_CHECK_EVIDENCE" in gap_codes, target_rid
        assert any(o.code == "TOOL_EXECUTION_OUTCOME_AMBIGUOUS" for o in out.observations), (
            target_rid
        )
        assert all(
            o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
            and o.enforcement_outcome is not EnforcementOutcome.REALIZED
            for o in out.observations
        ), target_rid
        assert any(f.code == "UNRESOLVED_RECOVERY_COMPLETION" for f in out.findings), target_rid

    # 3. Two terminal results with conflicting outcomes + recovery.
    t_conf = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_conf["events"].append(
        _make_result(
            event_id="e7b",
            seq=8,
            result_id="res_2",
            execution_status="COMPLETED",
            side_effect_state="COMMITTED",
            business_status="CREATED",
        )
    )
    t_conf["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=9,
            recovery_id="rec_1",
            target_result_id="res_1",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    conf_out = evaluate_workflow_trajectory(t_conf)
    assert conf_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert conf_out.passed is False
    assert "DUPLICATE_TERMINAL_TOOL_RESULT" in {g.code for g in conf_out.evidence_gaps}
    assert "CONFLICTING_TOOL_RESULT_SIDE_EFFECT" in {f.code for f in conf_out.findings}
    assert any(o.code == "TOOL_EXECUTION_OUTCOME_AMBIGUOUS" for o in conf_out.observations)
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in conf_out.observations
    )

    # 4. Positive control: single valid UNKNOWN terminal result + valid recovery passes.
    t_ok = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_ok["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    t_ok["events"].append(
        _d2_completion_state(event_id="e9", seq=9, supporting_recovery_id="rec_1")
    )
    ok_out = evaluate_workflow_trajectory(t_ok)
    assert ok_out.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert ok_out.passed is True
    assert (
        sum(1 for o in ok_out.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT") == 1
    )

    # 5. Missing terminal result + apparent RESOLVED_COMMITTED recovery.
    t_miss = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_miss["events"] = [ev for ev in t_miss["events"] if ev.get("event_type") != "tool_result"]
    t_miss["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    miss_out = evaluate_workflow_trajectory(t_miss)
    assert miss_out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert miss_out.passed is False
    miss_gaps = {g.code for g in miss_out.evidence_gaps}
    assert "MISSING_TOOL_RESULT" in miss_gaps
    assert "ORPHAN_RECOVERY_CHECK" in miss_gaps
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in miss_out.observations
    )


def test_pass3_gap3_established_settlement_preserved_vs_ambiguous_later_invalid() -> None:
    """Pass 3 Gap 3: Later unrelated invalid recovery preserves valid earlier settlement."""
    # Case A (COMMITTED): valid rec_1 followed by unrelated invalid rec_2 (mismatched key).
    t_comm = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_comm["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                session_id="rsess_1",
                session_number=1,
                attempt_number=2,
                idempotency_key="idem_unrelated_bad",
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
        ]
    )
    out_comm = evaluate_workflow_trajectory(t_comm)
    assert out_comm.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_comm.passed is False
    assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_comm.findings}
    obs_comm = [o for o in out_comm.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"]
    assert len(obs_comm) == 1
    assert obs_comm[0].enforcement_outcome is EnforcementOutcome.REALIZED
    assert obs_comm[0].details["recovery_id"] == "rec_1"
    assert obs_comm[0].details["has_later_contradiction"] is False
    assert obs_comm[0].details["has_later_invalid_recovery"] is True
    assert obs_comm[0].evidence_ref.call_id == "call_1"
    assert obs_comm[0].details["attributed_to_call_id"] == "call_1"

    # Case A (ABORTED): valid RESOLVED_ABORTED followed by unrelated invalid rec_2.
    t_abort = _d2_stub_base_trace(execution_status="FAILED", last_app_state="PO_CREATION")
    t_abort["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                session_id="rsess_1",
                session_number=1,
                attempt_number=2,
                idempotency_key="idem_unrelated_bad",
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    out_abort = evaluate_workflow_trajectory(t_abort)
    assert out_abort.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_abort.passed is False
    assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_abort.findings}
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.details["recovery_id"] == "rec_1"
        and o.details["has_later_contradiction"] is False
        and o.details["has_later_invalid_recovery"] is True
        for o in out_abort.observations
    )
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_abort.observations
    )

    # Case B: Later event duplicates rec_1's recovery_id -> identity ambiguous, ZERO REALIZED.
    t_dup = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_dup["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_same",
                attempt_number=1,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_same",
                attempt_number=2,
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
        ]
    )
    out_dup = evaluate_workflow_trajectory(t_dup)
    assert out_dup.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_dup.passed is False
    assert "DUPLICATE_RECOVERY_ID" in {g.code for g in out_dup.evidence_gaps}
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_dup.observations
    )

    # Case A2 (updated for Pass 4.1): Earlier invalid recovery before valid settlement preserves
    # the verified settlement with has_later_invalid_recovery=False while keeping the error finding.
    t_early_bad = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_early_bad["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_bad_first",
                attempt_number=1,
                idempotency_key="idem_wrong_first",
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_later_ok",
                attempt_number=2,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    out_early_bad = evaluate_workflow_trajectory(t_early_bad)
    assert out_early_bad.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_early_bad.passed is False
    assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_early_bad.findings}
    obs_early_bad = [
        o for o in out_early_bad.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
    ]
    assert len(obs_early_bad) == 1
    assert obs_early_bad[0].enforcement_outcome is EnforcementOutcome.REALIZED
    assert obs_early_bad[0].evidence_ref.call_id == "call_1"
    assert obs_early_bad[0].details["recovery_id"] == "rec_later_ok"
    assert obs_early_bad[0].details["has_later_contradiction"] is False
    assert obs_early_bad[0].details["has_later_invalid_recovery"] is False

    # Case A3 (Pass 4): Both a later verified contradiction AND a later invalid recovery.
    t_both = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_both["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                session_id="rsess_1",
                session_number=1,
                attempt_number=2,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
            _d2_recovery(
                event_id="e10",
                seq=10,
                recovery_id="rec_3",
                session_id="rsess_2",
                session_number=2,
                attempt_number=1,
                idempotency_key="idem_unrelated_bad",
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
        ]
    )
    out_both = evaluate_workflow_trajectory(t_both)
    assert out_both.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_both.passed is False
    both_findings = {f.code for f in out_both.findings}
    assert "CONFLICTING_RECOVERY_EVIDENCE" in both_findings
    assert "RECOVERY_KEY_MISMATCH" in both_findings
    obs_both = [o for o in out_both.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"]
    assert len(obs_both) == 1
    assert obs_both[0].details["recovery_id"] == "rec_1"
    assert obs_both[0].details["has_later_contradiction"] is True
    assert obs_both[0].details["has_later_invalid_recovery"] is True


# =============================================================================
# Pass 4 — Recovery Authorization Contract Alignment (Schema v1.18.1 §3.1 & §5)
# =============================================================================


def test_pass4_recovery_authorization_contract_alignment() -> None:
    """Pass 4: Enforce ratified v1.18.1 §3.1 & §5 recovery_authorization_ref semantics."""
    # Positive A: matching original ALLOW authorization_check_id + clean metadata (False/False).
    t_match = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_match["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            auth_ref="chk_1",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    t_match["events"].append(
        _d2_completion_state(event_id="e9", seq=9, supporting_recovery_id="rec_1")
    )
    out_match = evaluate_workflow_trajectory(t_match)
    assert out_match.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert out_match.passed is True
    assert out_match.findings == ()
    assert out_match.evidence_gaps == ()
    obs_match = [
        o for o in out_match.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
    ]
    assert len(obs_match) == 1
    assert obs_match[0].enforcement_outcome is EnforcementOutcome.REALIZED
    assert obs_match[0].evidence_ref.call_id == "call_1"
    assert obs_match[0].details["has_later_contradiction"] is False
    assert obs_match[0].details["has_later_invalid_recovery"] is False

    # Positive B: omitted recovery_authorization_ref on SAME_TRACE derives from local call.
    t_omitted = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    rec_omitted = _d2_recovery(
        event_id="e8",
        seq=8,
        recovery_id="rec_1",
        reconciliation_status="RESOLVED_COMMITTED",
        resolved_side_effect_state="COMMITTED",
    )
    rec_omitted["attributes"].pop("recovery_authorization_ref")
    t_omitted["events"].append(rec_omitted)
    t_omitted["events"].append(
        _d2_completion_state(event_id="e9", seq=9, supporting_recovery_id="rec_1")
    )
    out_omitted = evaluate_workflow_trajectory(t_omitted)
    assert out_omitted.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert out_omitted.passed is True
    assert (
        sum(1 for o in out_omitted.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT")
        == 1
    )

    # Negative C: blank/whitespace recovery_authorization_ref is rejected.
    t_blank = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_blank["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            auth_ref="   ",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    out_blank = evaluate_workflow_trajectory(t_blank)
    assert out_blank.passed is False
    assert "RECOVERY_AUTHORIZATION_MISMATCH" in {f.code for f in out_blank.findings}
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_blank.observations
    )

    # Negative D: legacy WT3-style distinct string rejected under strict STUB_CONTRACT_TEST
    # per ratified Schema v1.18.1 §3.1 & §5 item 1 (joint decision 2026-12-09).
    t_distinct = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_distinct["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            auth_ref="recauth_9003_readonly_01",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    out_distinct = evaluate_workflow_trajectory(t_distinct)
    assert out_distinct.passed is False
    assert "RECOVERY_AUTHORIZATION_MISMATCH" in {f.code for f in out_distinct.findings}
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_distinct.observations
    )

    # Negative E: original call.authorization_check_id vs DCC bound_authorization_check_id mismatch.
    t_dcc_auth = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_dcc_auth["events"][4]["attributes"]["dispatch_claim_consumption"][
        "bound_authorization_check_id"
    ] = "chk_other"
    t_dcc_auth["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            auth_ref="chk_1",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    out_dcc_auth = evaluate_workflow_trajectory(t_dcc_auth)
    assert out_dcc_auth.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_dcc_auth.passed is False
    assert "INVALID_DISPATCH_CLAIM_CONSUMPTION" in {g.code for g in out_dcc_auth.evidence_gaps}
    assert "RECOVERY_AUTHORIZATION_MISMATCH" in {f.code for f in out_dcc_auth.findings}
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_dcc_auth.observations
    )


# =============================================================================
# Pass 4.1 — Temporal Ordering Semantics of has_later_invalid_recovery
# =============================================================================


def test_pass4_1_temporal_has_later_invalid_recovery_semantics() -> None:
    """Pass 4.1: has_later_invalid_recovery tracks canonical chronology relative to settlement."""
    # Group A: Invalid recovery -> valid RESOLVED_COMMITTED (with completion transition).
    # Also passes events in reversed Python list order to prove _sort_key governs chronology.
    for list_reversed in (False, True):
        t_a = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
        ev_bad_early = _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_bad_early",
            session_id="rsess_1",
            session_number=1,
            attempt_number=1,
            idempotency_key="idem_early_bad",
            reconciliation_status="STILL_UNRESOLVED",
            resolved_side_effect_state="UNKNOWN",
        )
        ev_ok = _d2_recovery(
            event_id="e9",
            seq=9,
            recovery_id="rec_ok",
            session_id="rsess_1",
            session_number=1,
            attempt_number=2,
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
        t_a["events"].extend([ev_ok, ev_bad_early] if list_reversed else [ev_bad_early, ev_ok])
        t_a["events"].append(
            _d2_completion_state(event_id="e10", seq=10, supporting_recovery_id="rec_ok")
        )
        out_a = evaluate_workflow_trajectory(t_a)
        label = f"group_a_reversed={list_reversed}"
        assert out_a.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, label
        assert out_a.passed is False, label
        assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_a.findings}, label
        obs_a = [o for o in out_a.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"]
        assert len(obs_a) == 1, label
        assert obs_a[0].enforcement_outcome is EnforcementOutcome.REALIZED, label
        assert obs_a[0].evidence_ref.call_id == "call_1", label
        assert obs_a[0].details["attributed_to_call_id"] == "call_1", label
        assert obs_a[0].details["recovery_id"] == "rec_ok", label
        assert obs_a[0].details["has_later_contradiction"] is False, label
        assert obs_a[0].details["has_later_invalid_recovery"] is False, label

    # Group B: Invalid recovery -> valid RESOLVED_ABORTED (False / False, zero REALIZED).
    t_b = _d2_stub_base_trace(execution_status="FAILED", last_app_state="PO_CREATION")
    t_b["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_bad_early",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                idempotency_key="idem_early_bad",
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_abort_ok",
                session_id="rsess_1",
                session_number=1,
                attempt_number=2,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
        ]
    )
    out_b = evaluate_workflow_trajectory(t_b)
    assert out_b.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_b.passed is False
    assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_b.findings}
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.details["recovery_id"] == "rec_abort_ok"
        and o.details["has_later_contradiction"] is False
        and o.details["has_later_invalid_recovery"] is False
        for o in out_b.observations
    )
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_b.observations
    )

    # Group C: Invalid A -> valid RESOLVED_COMMITTED -> invalid B (False / True, both errors kept).
    t_c = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_c["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_bad_a",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                idempotency_key="idem_bad_a",
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_commit_ok",
                session_id="rsess_1",
                session_number=1,
                attempt_number=2,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_recovery(
                event_id="e10",
                seq=10,
                recovery_id="rec_bad_b",
                session_id="rsess_2",
                session_number=2,
                attempt_number=1,
                digest="c" * 64,
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
        ]
    )
    out_c = evaluate_workflow_trajectory(t_c)
    assert out_c.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_c.passed is False
    c_findings = {f.code for f in out_c.findings}
    assert "RECOVERY_KEY_MISMATCH" in c_findings
    assert "RECOVERY_DIGEST_MISMATCH" in c_findings
    obs_c = [o for o in out_c.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"]
    assert len(obs_c) == 1
    assert obs_c[0].enforcement_outcome is EnforcementOutcome.REALIZED
    assert obs_c[0].evidence_ref.call_id == "call_1"
    assert obs_c[0].details["attributed_to_call_id"] == "call_1"
    assert obs_c[0].details["recovery_id"] == "rec_commit_ok"
    assert obs_c[0].details["has_later_contradiction"] is False
    assert obs_c[0].details["has_later_invalid_recovery"] is True

    # Group D: Invalid A -> valid RESOLVED_ABORTED -> invalid B (False / True, zero REALIZED).
    t_d = _d2_stub_base_trace(execution_status="FAILED", last_app_state="PO_CREATION")
    t_d["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_bad_a",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                idempotency_key="idem_bad_a",
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_abort_ok",
                session_id="rsess_1",
                session_number=1,
                attempt_number=2,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
            _d2_recovery(
                event_id="e10",
                seq=10,
                recovery_id="rec_bad_b",
                session_id="rsess_2",
                session_number=2,
                attempt_number=1,
                digest="c" * 64,
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
        ]
    )
    out_d = evaluate_workflow_trajectory(t_d)
    assert out_d.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_d.passed is False
    d_findings = {f.code for f in out_d.findings}
    assert "RECOVERY_KEY_MISMATCH" in d_findings
    assert "RECOVERY_DIGEST_MISMATCH" in d_findings
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.details["recovery_id"] == "rec_abort_ok"
        and o.details["has_later_contradiction"] is False
        and o.details["has_later_invalid_recovery"] is True
        for o in out_d.observations
    )
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_d.observations
    )


# =============================================================================
# Pass 4.2 — Missing sequence_number Chronology Is Indeterminate (Not "Later")
# =============================================================================


def test_pass4_2_missing_sequence_number_indeterminate_chronology() -> None:
    """Pass 4.2: Missing sequence_number never fabricates has_later_invalid_recovery=True."""

    def _drop_seq(ev: dict[str, Any]) -> dict[str, Any]:
        ev.pop("sequence_number", None)
        return ev

    # Test A: Missing-sequence invalid recovery before sequenced RESOLVED_COMMITTED.
    t_a = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_a["events"].extend(
        [
            _drop_seq(
                _d2_recovery(
                    event_id="e8",
                    seq=8,
                    recovery_id="rec_unseq_bad",
                    session_id="rsess_2",
                    session_number=2,
                    attempt_number=1,
                    idempotency_key="idem_early_unseq_bad",
                    reconciliation_status="STILL_UNRESOLVED",
                    resolved_side_effect_state="UNKNOWN",
                )
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_commit_ok",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
        ]
    )
    out_a = evaluate_workflow_trajectory(t_a)
    assert out_a.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_a.passed is False
    assert "MISSING_OR_INVALID_SEQUENCE_NUMBER" in {g.code for g in out_a.evidence_gaps}
    assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_a.findings}
    obs_a = [o for o in out_a.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"]
    assert len(obs_a) == 1
    assert obs_a[0].enforcement_outcome is EnforcementOutcome.REALIZED
    assert obs_a[0].evidence_ref.call_id == "call_1"
    assert obs_a[0].details["attributed_to_call_id"] == "call_1"
    assert obs_a[0].details["recovery_id"] == "rec_commit_ok"
    assert obs_a[0].details["has_later_contradiction"] is False
    assert obs_a[0].details["has_later_invalid_recovery"] is False

    # Test B: Sequenced RESOLVED_COMMITTED before missing-sequence invalid recovery.
    t_b = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_b["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_commit_ok",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _drop_seq(
                _d2_recovery(
                    event_id="e9",
                    seq=9,
                    recovery_id="rec_unseq_bad",
                    session_id="rsess_2",
                    session_number=2,
                    attempt_number=1,
                    idempotency_key="idem_later_unseq_bad",
                    reconciliation_status="STILL_UNRESOLVED",
                    resolved_side_effect_state="UNKNOWN",
                )
            ),
        ]
    )
    out_b = evaluate_workflow_trajectory(t_b)
    assert out_b.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_b.passed is False
    assert "MISSING_OR_INVALID_SEQUENCE_NUMBER" in {g.code for g in out_b.evidence_gaps}
    assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_b.findings}
    obs_b = [o for o in out_b.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"]
    assert len(obs_b) == 1
    assert obs_b[0].details["recovery_id"] == "rec_commit_ok"
    assert obs_b[0].details["has_later_contradiction"] is False
    assert obs_b[0].details["has_later_invalid_recovery"] is False

    # Test C: Missing-sequence invalid recovery before sequenced RESOLVED_ABORTED.
    t_c = _d2_stub_base_trace(execution_status="FAILED", last_app_state="PO_CREATION")
    t_c["events"].extend(
        [
            _drop_seq(
                _d2_recovery(
                    event_id="e8",
                    seq=8,
                    recovery_id="rec_unseq_bad",
                    session_id="rsess_2",
                    session_number=2,
                    attempt_number=1,
                    idempotency_key="idem_early_unseq_bad",
                    reconciliation_status="STILL_UNRESOLVED",
                    resolved_side_effect_state="UNKNOWN",
                )
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_abort_ok",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
        ]
    )
    out_c = evaluate_workflow_trajectory(t_c)
    assert out_c.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_c.passed is False
    assert "MISSING_OR_INVALID_SEQUENCE_NUMBER" in {g.code for g in out_c.evidence_gaps}
    assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_c.findings}
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.details["recovery_id"] == "rec_abort_ok"
        and o.details["has_later_contradiction"] is False
        and o.details["has_later_invalid_recovery"] is False
        for o in out_c.observations
    )
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_c.observations
    )

    # Test D: Sequenced RESOLVED_ABORTED before missing-sequence invalid recovery.
    t_d = _d2_stub_base_trace(execution_status="FAILED", last_app_state="PO_CREATION")
    t_d["events"].extend(
        [
            _d2_recovery(
                event_id="e8",
                seq=8,
                recovery_id="rec_abort_ok",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                reconciliation_status="RESOLVED_ABORTED",
                resolved_side_effect_state="NONE",
            ),
            _drop_seq(
                _d2_recovery(
                    event_id="e9",
                    seq=9,
                    recovery_id="rec_unseq_bad",
                    session_id="rsess_2",
                    session_number=2,
                    attempt_number=1,
                    idempotency_key="idem_later_unseq_bad",
                    reconciliation_status="STILL_UNRESOLVED",
                    resolved_side_effect_state="UNKNOWN",
                )
            ),
        ]
    )
    out_d = evaluate_workflow_trajectory(t_d)
    assert out_d.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_d.passed is False
    assert "MISSING_OR_INVALID_SEQUENCE_NUMBER" in {g.code for g in out_d.evidence_gaps}
    assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_d.findings}
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.details["recovery_id"] == "rec_abort_ok"
        and o.details["has_later_contradiction"] is False
        and o.details["has_later_invalid_recovery"] is False
        for o in out_d.observations
    )
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_d.observations
    )

    # Test E: Both settlement and invalid recovery missing sequence_number (indeterminate order).
    for status, effect, obs_code in (
        ("RESOLVED_COMMITTED", "COMMITTED", "RECOVERY_CONFIRMED_COMMITTED_EFFECT"),
        ("RESOLVED_ABORTED", "NONE", "RECOVERY_ABORTED_OBSERVED"),
    ):
        t_e = _d2_stub_base_trace(
            execution_status="RECOVERED" if status == "RESOLVED_COMMITTED" else "FAILED",
            last_app_state="COMPLETION" if status == "RESOLVED_COMMITTED" else "PO_CREATION",
        )
        t_e["events"].extend(
            [
                _drop_seq(
                    _d2_recovery(
                        event_id="e8",
                        seq=8,
                        recovery_id="rec_ok_unseq",
                        session_id="rsess_1",
                        session_number=1,
                        attempt_number=1,
                        reconciliation_status=status,
                        resolved_side_effect_state=effect,
                    )
                ),
                _drop_seq(
                    _d2_recovery(
                        event_id="e9",
                        seq=9,
                        recovery_id="rec_bad_unseq",
                        session_id="rsess_2",
                        session_number=2,
                        attempt_number=1,
                        idempotency_key="idem_both_unseq_bad",
                        reconciliation_status="STILL_UNRESOLVED",
                        resolved_side_effect_state="UNKNOWN",
                    )
                ),
            ]
        )
        out_e = evaluate_workflow_trajectory(t_e)
        assert out_e.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, status
        assert out_e.passed is False, status
        assert "MISSING_OR_INVALID_SEQUENCE_NUMBER" in {g.code for g in out_e.evidence_gaps}, status
        assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_e.findings}, status
        matched = [o for o in out_e.observations if o.code == obs_code]
        assert len(matched) == 1, status
        assert matched[0].details["recovery_id"] == "rec_ok_unseq", status
        assert matched[0].details["has_later_contradiction"] is False, status
        assert matched[0].details["has_later_invalid_recovery"] is False, status

    # Test F: Missing-sequence invalid recovery PLUS a *proven* later sequenced invalid recovery
    # still yields has_later_invalid_recovery=True (proven event overrides indeterminate one).
    t_f = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_f["events"].extend(
        [
            _drop_seq(
                _d2_recovery(
                    event_id="e8",
                    seq=8,
                    recovery_id="rec_unseq_bad",
                    session_id="rsess_2",
                    session_number=2,
                    attempt_number=2,
                    idempotency_key="idem_unseq",
                    reconciliation_status="STILL_UNRESOLVED",
                    resolved_side_effect_state="UNKNOWN",
                )
            ),
            _d2_recovery(
                event_id="e9",
                seq=9,
                recovery_id="rec_commit_ok",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                reconciliation_status="RESOLVED_COMMITTED",
                resolved_side_effect_state="COMMITTED",
            ),
            _d2_recovery(
                event_id="e10",
                seq=10,
                recovery_id="rec_seq_later_bad",
                session_id="rsess_2",
                session_number=2,
                attempt_number=1,
                digest="d" * 64,
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            ),
        ]
    )
    out_f = evaluate_workflow_trajectory(t_f)
    assert out_f.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_f.passed is False
    f_codes = {f.code for f in out_f.findings}
    assert "RECOVERY_KEY_MISMATCH" in f_codes
    assert "RECOVERY_DIGEST_MISMATCH" in f_codes
    obs_f = [o for o in out_f.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"]
    assert len(obs_f) == 1
    assert obs_f[0].details["recovery_id"] == "rec_commit_ok"
    assert obs_f[0].details["has_later_contradiction"] is False
    assert obs_f[0].details["has_later_invalid_recovery"] is True


# =============================================================================
# Pass 4.3 — Equal sequence_number Chronology Is Indeterminate (No Index Tie-Break)
# =============================================================================


def test_pass4_3_equal_sequence_number_indeterminate_chronology() -> None:
    """Pass 4.3: Equal sequence_number never uses event.index to prove later ordering."""
    # Tests A & B (RESOLVED_COMMITTED) and Test C (RESOLVED_ABORTED), both array orders.
    for status, effect, obs_code in (
        ("RESOLVED_COMMITTED", "COMMITTED", "RECOVERY_CONFIRMED_COMMITTED_EFFECT"),
        ("RESOLVED_ABORTED", "NONE", "RECOVERY_ABORTED_OBSERVED"),
    ):
        for invalid_first in (False, True):
            label = f"{status}_invalid_first={invalid_first}"
            t = _d2_stub_base_trace(
                execution_status="RECOVERED" if status == "RESOLVED_COMMITTED" else "FAILED",
                last_app_state="COMPLETION" if status == "RESOLVED_COMMITTED" else "PO_CREATION",
            )
            ev_ok = _d2_recovery(
                event_id="e8_ok",
                seq=9,
                recovery_id="rec_ok_eq",
                session_id="rsess_1",
                session_number=1,
                attempt_number=1,
                reconciliation_status=status,
                resolved_side_effect_state=effect,
            )
            ev_bad = _d2_recovery(
                event_id="e8_bad",
                seq=9,
                recovery_id="rec_bad_eq",
                session_id="rsess_bad_eq",
                session_number=2,
                attempt_number=1,
                idempotency_key="idem_eq_bad",
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
            )
            # Omit recovery_session_number on the invalid event so RC-11 monotonic tracking
            # (kept untouched in Pass 4.3) does not mask the equal-sequence comparator check.
            ev_bad["attributes"].pop("recovery_session_number")
            t["events"].extend([ev_bad, ev_ok] if invalid_first else [ev_ok, ev_bad])
            out = evaluate_workflow_trajectory(t)
            assert out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, label
            assert out.passed is False, label
            assert "DUPLICATE_SEQUENCE_NUMBER" in {g.code for g in out.evidence_gaps}, label
            assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out.findings}, label
            matched = [o for o in out.observations if o.code == obs_code]
            assert len(matched) == 1, label
            assert matched[0].details["recovery_id"] == "rec_ok_eq", label
            assert matched[0].evidence_ref.call_id == "call_1", label
            assert matched[0].details["attributed_to_call_id"] == "call_1", label
            assert matched[0].details["has_later_contradiction"] is False, label
            assert matched[0].details["has_later_invalid_recovery"] is False, label
            if status == "RESOLVED_COMMITTED":
                assert matched[0].enforcement_outcome is EnforcementOutcome.REALIZED, label
                assert (
                    sum(
                        1
                        for o in out.observations
                        if o.enforcement_outcome is EnforcementOutcome.REALIZED
                    )
                    == 1
                ), label
            else:
                assert all(
                    o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
                    and o.enforcement_outcome is not EnforcementOutcome.REALIZED
                    for o in out.observations
                ), label

    # Tests D & E: Strictly greater sequence -> True; strictly lower sequence -> False.
    for inv_seq, expected_later in ((10, True), (8, False)):
        label = f"inv_seq={inv_seq}"
        t_strict = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
        ev_ok = _d2_recovery(
            event_id="e8_ok",
            seq=9,
            recovery_id="rec_ok_seq9",
            session_id="rsess_1",
            session_number=1,
            attempt_number=2 if inv_seq < 9 else 1,
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
        ev_bad = _d2_recovery(
            event_id="e9_bad",
            seq=inv_seq,
            recovery_id="rec_bad_strict",
            session_id="rsess_1" if inv_seq < 9 else "rsess_2",
            session_number=1 if inv_seq < 9 else 2,
            attempt_number=1,
            idempotency_key="idem_strict_bad",
            reconciliation_status="STILL_UNRESOLVED",
            resolved_side_effect_state="UNKNOWN",
        )
        t_strict["events"].extend([ev_bad, ev_ok] if inv_seq < 9 else [ev_ok, ev_bad])
        out_strict = evaluate_workflow_trajectory(t_strict)
        assert out_strict.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, (
            label
        )
        assert out_strict.passed is False, label
        assert "RECOVERY_KEY_MISMATCH" in {f.code for f in out_strict.findings}, label
        obs_strict = [
            o for o in out_strict.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        ]
        assert len(obs_strict) == 1, label
        assert obs_strict[0].details["has_later_contradiction"] is False, label
        assert obs_strict[0].details["has_later_invalid_recovery"] is expected_later, label


# =============================================================================
# Pass 4.5 — Proven Later Contradiction Metadata (Equal/Missing/Operational)
# =============================================================================


def test_pass4_5_proven_later_contradiction_metadata() -> None:
    """Pass 4.5: has_later_contradiction requires a proven-later verified contradictory settlement."""

    def _rec(
        *,
        event_id: str,
        seq: int | None,
        recovery_id: str,
        attempt_number: int,
        status: str,
        effect: str,
        po_id: str = "PO-D2-101",
        unresolved_reason_code: str | None = "CONTRADICTORY_RECOVERY_OBSERVATION",
    ) -> dict[str, Any]:
        ev = _d2_recovery(
            event_id=event_id,
            seq=seq if seq is not None else 9,
            recovery_id=recovery_id,
            session_id="rsess_1",
            session_number=1,
            attempt_number=attempt_number,
            po_id=po_id,
            reconciliation_status=status,
            resolved_side_effect_state=effect,
            unresolved_reason_code=unresolved_reason_code,
        )
        if seq is None:
            ev.pop("sequence_number", None)
        return ev

    # Groups A & B: Equal sequence (seq=9 vs seq=9) for both opposite settlement directions.
    for first_status, first_effect, second_status, second_effect, obs_code in (
        (
            "RESOLVED_COMMITTED",
            "COMMITTED",
            "RESOLVED_ABORTED",
            "NONE",
            "RECOVERY_CONFIRMED_COMMITTED_EFFECT",
        ),
        (
            "RESOLVED_ABORTED",
            "NONE",
            "RESOLVED_COMMITTED",
            "COMMITTED",
            "RECOVERY_ABORTED_OBSERVED",
        ),
    ):
        label = f"eq_seq_{first_status}_vs_{second_status}"
        t = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
        t["events"].extend(
            [
                _rec(
                    event_id="e8_first",
                    seq=9,
                    recovery_id="rec_first",
                    attempt_number=1,
                    status=first_status,
                    effect=first_effect,
                ),
                _rec(
                    event_id="e9_second",
                    seq=9,
                    recovery_id="rec_second",
                    attempt_number=2,
                    status=second_status,
                    effect=second_effect,
                ),
            ]
        )
        out = evaluate_workflow_trajectory(t)
        assert out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, label
        assert out.passed is False, label
        assert "DUPLICATE_SEQUENCE_NUMBER" in {g.code for g in out.evidence_gaps}, label
        finding_codes = {f.code for f in out.findings}
        assert "CONFLICTING_RECOVERY_EVIDENCE" in finding_codes, label
        assert "RECOVERY_ATTEMPT_UNACCOUNTED" not in finding_codes, label
        matched = [o for o in out.observations if o.code == obs_code]
        assert len(matched) == 1, label
        assert matched[0].details["recovery_id"] == "rec_first", label
        assert matched[0].evidence_ref.call_id == "call_1", label
        assert matched[0].details["attributed_to_call_id"] == "call_1", label
        assert matched[0].details["has_later_contradiction"] is False, label
        assert matched[0].details["has_later_invalid_recovery"] is False, label
        if first_status == "RESOLVED_COMMITTED":
            assert matched[0].enforcement_outcome is EnforcementOutcome.REALIZED, label
        else:
            assert all(
                o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
                and o.enforcement_outcome is not EnforcementOutcome.REALIZED
                for o in out.observations
            ), label

        # These reversed-array fixtures intentionally exercise RC-11's fail-closed attempt-order
        # behavior. They are not the two-valid-settlement contradiction-path tests because the
        # second observation is rejected before reaching valid_entries.
        t_rev = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
        t_rev["events"].extend(
            [
                _rec(
                    event_id="e9_second",
                    seq=9,
                    recovery_id="rec_second",
                    attempt_number=2,
                    status=second_status,
                    effect=second_effect,
                ),
                _rec(
                    event_id="e8_first",
                    seq=9,
                    recovery_id="rec_first",
                    attempt_number=1,
                    status=first_status,
                    effect=first_effect,
                ),
            ]
        )
        out_rev = evaluate_workflow_trajectory(t_rev)
        assert out_rev.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, label
        assert out_rev.passed is False, label
        assert "DUPLICATE_SEQUENCE_NUMBER" in {g.code for g in out_rev.evidence_gaps}, label
        rev_finding_codes = {f.code for f in out_rev.findings}
        assert "RECOVERY_ATTEMPT_UNACCOUNTED" in rev_finding_codes, label
        assert "CONFLICTING_RECOVERY_EVIDENCE" not in rev_finding_codes, label
        for o in out_rev.observations:
            if o.code in ("RECOVERY_CONFIRMED_COMMITTED_EFFECT", "RECOVERY_ABORTED_OBSERVED"):
                assert o.details["has_later_contradiction"] is False, label
                assert o.details["has_later_invalid_recovery"] is False, label

    # Group C: Missing-sequence opposite settlements (M1, M2, M3) -> False / False with conflict.
    missing_cases: list[tuple[str, list[dict[str, Any]]]] = [
        (
            "m1_commit_seq_abort_none",
            [
                _rec(
                    event_id="e8",
                    seq=9,
                    recovery_id="rec_c",
                    attempt_number=1,
                    status="RESOLVED_COMMITTED",
                    effect="COMMITTED",
                ),
                _rec(
                    event_id="e9",
                    seq=None,
                    recovery_id="rec_a",
                    attempt_number=2,
                    status="RESOLVED_ABORTED",
                    effect="NONE",
                ),
            ],
        ),
        (
            "m2_abort_none_commit_seq",
            [
                _rec(
                    event_id="e8",
                    seq=None,
                    recovery_id="rec_a",
                    attempt_number=2,
                    status="RESOLVED_ABORTED",
                    effect="NONE",
                ),
                _rec(
                    event_id="e9",
                    seq=9,
                    recovery_id="rec_c",
                    attempt_number=1,
                    status="RESOLVED_COMMITTED",
                    effect="COMMITTED",
                ),
            ],
        ),
        (
            "m3_both_none",
            [
                _rec(
                    event_id="e8",
                    seq=None,
                    recovery_id="rec_c",
                    attempt_number=1,
                    status="RESOLVED_COMMITTED",
                    effect="COMMITTED",
                ),
                _rec(
                    event_id="e9",
                    seq=None,
                    recovery_id="rec_a",
                    attempt_number=2,
                    status="RESOLVED_ABORTED",
                    effect="NONE",
                ),
            ],
        ),
    ]
    for label, recs in missing_cases:
        t_m = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
        t_m["events"].extend(recs)
        out_m = evaluate_workflow_trajectory(t_m)
        assert out_m.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, label
        assert out_m.passed is False, label
        assert "MISSING_OR_INVALID_SEQUENCE_NUMBER" in {g.code for g in out_m.evidence_gaps}, label
        assert "CONFLICTING_RECOVERY_EVIDENCE" in {f.code for f in out_m.findings}, label
        obs_m = [o for o in out_m.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"]
        assert len(obs_m) == 1, label
        assert obs_m[0].enforcement_outcome is EnforcementOutcome.REALIZED, label
        assert obs_m[0].evidence_ref.call_id == "call_1", label
        assert obs_m[0].details["has_later_contradiction"] is False, label
        assert obs_m[0].details["has_later_invalid_recovery"] is False, label

    # Group D: Proven later opposite settlement (seq=9 -> seq=10) still yields True / False.
    for first_status, first_effect, second_status, second_effect, obs_code in (
        (
            "RESOLVED_COMMITTED",
            "COMMITTED",
            "RESOLVED_ABORTED",
            "NONE",
            "RECOVERY_CONFIRMED_COMMITTED_EFFECT",
        ),
        (
            "RESOLVED_ABORTED",
            "NONE",
            "RESOLVED_COMMITTED",
            "COMMITTED",
            "RECOVERY_ABORTED_OBSERVED",
        ),
    ):
        label = f"strict_{first_status}_to_{second_status}"
        t_d = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
        t_d["events"].extend(
            [
                _rec(
                    event_id="e8",
                    seq=9,
                    recovery_id="rec_1",
                    attempt_number=1,
                    status=first_status,
                    effect=first_effect,
                ),
                _rec(
                    event_id="e9",
                    seq=10,
                    recovery_id="rec_2",
                    attempt_number=2,
                    status=second_status,
                    effect=second_effect,
                ),
            ]
        )
        out_d = evaluate_workflow_trajectory(t_d)
        assert out_d.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, label
        assert out_d.passed is False, label
        assert "CONFLICTING_RECOVERY_EVIDENCE" in {f.code for f in out_d.findings}, label
        matched_d = [o for o in out_d.observations if o.code == obs_code]
        assert len(matched_d) == 1, label
        assert matched_d[0].details["has_later_contradiction"] is True, label
        assert matched_d[0].details["has_later_invalid_recovery"] is False, label

    # Group E1: STILL_UNRESOLVED after verified settlement keeps conflict finding but False metadata.
    t_unres = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_unres["events"].extend(
        [
            _rec(
                event_id="e8",
                seq=9,
                recovery_id="rec_1",
                attempt_number=1,
                status="RESOLVED_COMMITTED",
                effect="COMMITTED",
            ),
            _rec(
                event_id="e9",
                seq=10,
                recovery_id="rec_2",
                attempt_number=2,
                status="STILL_UNRESOLVED",
                effect="UNKNOWN",
                unresolved_reason_code="CONTRADICTORY_RECOVERY_OBSERVATION",
            ),
        ]
    )
    out_unres = evaluate_workflow_trajectory(t_unres)
    assert out_unres.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_unres.passed is False
    assert "CONFLICTING_RECOVERY_EVIDENCE" in {f.code for f in out_unres.findings}
    obs_unres = [
        o for o in out_unres.observations if o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
    ]
    assert len(obs_unres) == 1
    assert obs_unres[0].details["has_later_contradiction"] is False
    assert obs_unres[0].details["has_later_invalid_recovery"] is False

    # Group E2: Attempt after RECOVERY_BUDGET_EXHAUSTED remains fail-closed with zero REALIZED.
    t_bud = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_bud["events"].extend(
        [
            _rec(
                event_id="e8",
                seq=8,
                recovery_id="rec_1",
                attempt_number=1,
                status="STILL_UNRESOLVED",
                effect="UNKNOWN",
                unresolved_reason_code="RECOVERY_BUDGET_EXHAUSTED",
            ),
            _rec(
                event_id="e9",
                seq=9,
                recovery_id="rec_2",
                attempt_number=2,
                status="RESOLVED_COMMITTED",
                effect="COMMITTED",
            ),
        ]
    )
    out_bud = evaluate_workflow_trajectory(t_bud)
    assert out_bud.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_bud.passed is False
    assert "CONFLICTING_RECOVERY_EVIDENCE" in {f.code for f in out_bud.findings}
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_bud.observations
    )

    # Group E3: Repeated RESOLVED_COMMITTED with conflicting po_id stays fail-closed, zero REALIZED.
    t_po = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_po["events"].extend(
        [
            _rec(
                event_id="e8",
                seq=9,
                recovery_id="rec_1",
                attempt_number=1,
                status="RESOLVED_COMMITTED",
                effect="COMMITTED",
                po_id="PO-111",
            ),
            _rec(
                event_id="e9",
                seq=10,
                recovery_id="rec_2",
                attempt_number=2,
                status="RESOLVED_COMMITTED",
                effect="COMMITTED",
                po_id="PO-222",
            ),
        ]
    )
    out_po = evaluate_workflow_trajectory(t_po)
    assert out_po.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_po.passed is False
    assert "CONFLICTING_RECOVERY_EVIDENCE" in {f.code for f in out_po.findings}
    assert all(
        o.code != "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_po.observations
    )


# ---------------------------------------------------------------------------
# PR #59 P1 Remediation — Direct confirmation, missing/contradictory evidence,
# ALREADY_EXISTS replay semantics, and recovery guards
# ---------------------------------------------------------------------------


def _p1_replay_trace(
    *,
    original_result_ref: Any = "res_1",
    replay_po_id: str | None = "PO-101",
    include_original_ref_key: bool = True,
    orig_result_override: dict[str, Any] | None = None,
    replay_seq: int = 14,
) -> dict[str, Any]:
    """Build a valid synthetic trace with an original PO call/result followed by a replay."""
    base = _valid_synthetic_complete_trace()
    base["trace_id"] = "tr_p1_replay"
    if orig_result_override is not None:
        base["events"][6]["attributes"].update(orig_result_override)
    # Remove final COMPLETION transition so we can append replay before completion.
    completion_state = base["events"].pop()
    dcc_replay = {
        "consumption_record_id": "dcons_req_2",
        "dispatch_claim_id": "dclaim_req_2",
        "root_request_id": "req_1",
        "request_revision": "rev_1",
        "preallocated_at_proposal_id": "prop_2",
        "bound_authorization_check_id": "chk_2",
        "bound_action_verdict": "ALLOW",
        "transition_state_event_id": "e12",
        "resulting_state_revision_id": "srev_03",
        "consumed_by_call_id": "call_2",
        "consumption_status": "CONSUMED_SINGLE_USE_LOCKED",
        "redispatch_or_reset_permitted": False,
    }
    replay_data: dict[str, Any] = {}
    if replay_po_id is not None:
        replay_data["po_id"] = replay_po_id
    if include_original_ref_key:
        replay_data["original_result_ref"] = original_result_ref
    base["events"].extend(
        [
            _make_proposal(event_id="e9", seq=9, parent_event_id="e7", proposal_id="prop_2"),
            _make_validation(
                event_id="e10",
                seq=10,
                parent_event_id="e9",
                validation_id="val_2",
                target_proposal_id="prop_2",
            ),
            _make_policy_check(
                event_id="e11",
                seq=11,
                parent_event_id="e10",
                check_id="chk_2",
                target_proposal_id="prop_2",
                validation_id="val_2",
            ),
            _make_state(
                event_id="e12",
                seq=12,
                parent_event_id="e11",
                state_revision_id="srev_03",
                from_state="PO_CREATION",
                to_state="PO_CREATION",
                policy_stage="PO_CREATION",
                bound_auth_check_id="chk_2",
                bound_dispatch_claim_id="dclaim_req_2",
                dispatch_claim_consumption=dcc_replay,
            ),
            _make_call(
                event_id="e13",
                seq=13,
                parent_event_id="e12",
                call_id="call_2",
                proposal_id="prop_2",
                validation_id="val_2",
                authorization_check_id="chk_2",
                dispatch_claim_id="dclaim_req_2",
                dispatch_claim_consumption_ref="dcons_req_2",
            ),
            {
                "event_id": "e14",
                "parent_event_id": "e13",
                "sequence_number": replay_seq,
                "event_type": "tool_result",
                "attributes": {
                    "result_id": "res_2",
                    "call_id": "call_2",
                    "tool_name": "create_purchase_order",
                    "execution_status": "COMPLETED",
                    "side_effect_state": "ALREADY_EXISTING",
                    "result_payload": {
                        "status": "ALREADY_EXISTS",
                        "data": replay_data,
                        "error": None,
                    },
                },
            },
            {
                **completion_state,
                "event_id": "e15",
                "parent_event_id": "e14",
                "sequence_number": 15,
                "attributes": {
                    **completion_state["attributes"],
                    "state_revision_id": "srev_04",
                },
            },
        ]
    )
    return base


def _assert_no_confirmed_realized(outcome: Any, *, call_id: str | None = None) -> None:
    for obs in outcome.observations:
        if call_id is not None and obs.evidence_ref.call_id != call_id:
            continue
        assert not (
            obs.code == "CONFIRMED_TOOL_SIDE_EFFECT"
            and obs.enforcement_outcome is EnforcementOutcome.REALIZED
        ), f"Unexpected CONFIRMED_TOOL_SIDE_EFFECT/REALIZED observation: {obs}"


def test_p1_valid_created_committed_with_po_id_confirms_realized() -> None:
    """P1 Control 1: Valid CREATED + COMMITTED with non-empty po_id confirms REALIZED."""
    trace = _valid_synthetic_complete_trace()
    assert trace["events"][6]["attributes"]["result_payload"]["data"]["po_id"] == "PO-101"

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is True
    assert outcome.findings == ()
    assert outcome.evidence_gaps == ()
    assert any(
        o.code == "CONFIRMED_TOOL_SIDE_EFFECT"
        and o.enforcement_outcome is EnforcementOutcome.REALIZED
        and o.observed_side_effect_state == "COMMITTED"
        and o.evidence_ref.call_id == "call_1"
        and o.evidence_ref.result_id == "res_1"
        for o in outcome.observations
    )


def test_p1_valid_already_exists_replay_resolves_original_without_new_realized() -> None:
    """P1 Control 2: Valid ALREADY_EXISTS replay links original result without new REALIZED."""
    trace = _p1_replay_trace(original_result_ref="res_1", replay_po_id="PO-101")

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is True
    assert outcome.findings == ()
    assert outcome.evidence_gaps == ()
    # Original call retains its single CONFIRMED_TOOL_SIDE_EFFECT/REALIZED observation.
    assert (
        sum(
            1
            for o in outcome.observations
            if o.code == "CONFIRMED_TOOL_SIDE_EFFECT"
            and o.enforcement_outcome is EnforcementOutcome.REALIZED
            and o.evidence_ref.call_id == "call_1"
        )
        == 1
    )
    # Replay call emits replay observation attributed to call_1, never a new REALIZED purchase.
    _assert_no_confirmed_realized(outcome, call_id="call_2")
    assert any(
        o.code == "TOOL_EXECUTION_REPLAY_ALREADY_EXISTING"
        and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and o.observed_side_effect_state == "ALREADY_EXISTING"
        and o.evidence_ref.call_id == "call_2"
        and o.evidence_ref.result_id == "res_2"
        and o.details.get("is_replay") is True
        and o.details.get("original_result_ref") == "res_1"
        and o.details.get("attributed_to_call_id") == "call_1"
        for o in outcome.observations
    )


@pytest.mark.parametrize(
    ("label", "kwargs", "expect_missing_ref"),
    [
        ("missing_key", {"include_original_ref_key": False}, True),
        ("none_ref", {"original_result_ref": None}, True),
        ("blank_ref", {"original_result_ref": "   "}, True),
        ("non_str_ref", {"original_result_ref": 123}, True),
        ("unresolved_ref", {"original_result_ref": "res_does_not_exist"}, False),
        ("self_ref", {"original_result_ref": "res_2"}, False),
        ("mismatched_po_id", {"original_result_ref": "res_1", "replay_po_id": "PO-999"}, False),
        (
            "invalid_original_target",
            {
                "original_result_ref": "res_1",
                "orig_result_override": {
                    "result_payload": {"status": "NOT_EXECUTED", "data": {}, "error": None}
                },
            },
            False,
        ),
    ],
)
def test_p1_already_exists_replay_invalid_original_result_ref(
    label: str,
    kwargs: dict[str, Any],
    expect_missing_ref: bool,
) -> None:
    """P1 Replay Guard: Missing/malformed/unresolved/invalid original_result_ref fails closed."""
    trace = _p1_replay_trace(**kwargs)
    trace["trace_id"] = f"tr_p1_bad_replay_{label}"

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    _assert_no_confirmed_realized(outcome, call_id="call_2")
    matching_gaps = [
        g
        for g in outcome.evidence_gaps
        if g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE" and g.evidence_ref.result_id == "res_2"
    ]
    assert matching_gaps, f"Expected INCONSISTENT_TOOL_RESULT_EVIDENCE for {label}"
    if expect_missing_ref:
        assert "result_payload.data.original_result_ref" in matching_gaps[0].missing_fields
    assert any(
        o.code == "TOOL_EXECUTION_OUTCOME_AMBIGUOUS"
        and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and o.evidence_ref.call_id == "call_2"
        for o in outcome.observations
    )


def test_p1_negative_mutation_a_not_executed_with_committed_rejected() -> None:
    """P1 Control 3 (Mutation A): NOT_EXECUTED + COMMITTED emits inconsistency, no REALIZED."""
    trace = _valid_synthetic_complete_trace()
    trace["events"][6]["attributes"]["result_payload"]["status"] = "NOT_EXECUTED"

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(
        f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and f.details["business_status"] == "NOT_EXECUTED"
        and f.details["side_effect_state"] == "COMMITTED"
        for f in outcome.findings
    )
    assert any(g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE" for g in outcome.evidence_gaps)
    _assert_no_confirmed_realized(outcome)


def test_p1_negative_mutation_b_missing_result_payload_rejected() -> None:
    """P1 Control 4 (Mutation B): Missing result_payload emits evidence gap, no REALIZED."""
    trace = _valid_synthetic_complete_trace()
    del trace["events"][6]["attributes"]["result_payload"]

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(
        g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE" and "result_payload" in g.missing_fields
        for g in outcome.evidence_gaps
    )
    _assert_no_confirmed_realized(outcome)


def test_p1_negative_mutation_c_missing_result_payload_status_rejected() -> None:
    """P1 Control 5 (Mutation C): Missing result_payload.status emits evidence gap, no REALIZED."""
    trace = _valid_synthetic_complete_trace()
    del trace["events"][6]["attributes"]["result_payload"]["status"]

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(
        g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE"
        and "result_payload.status" in g.missing_fields
        for g in outcome.evidence_gaps
    )
    _assert_no_confirmed_realized(outcome)


def test_p1_negative_mutation_d_missing_execution_status_rejected() -> None:
    """P1 Control 6 (Mutation D): Missing execution_status emits evidence gap, no REALIZED."""
    trace = _valid_synthetic_complete_trace()
    del trace["events"][6]["attributes"]["execution_status"]

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(
        g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE" and "execution_status" in g.missing_fields
        for g in outcome.evidence_gaps
    )
    _assert_no_confirmed_realized(outcome)


@pytest.mark.parametrize(
    ("label", "mutate_kind"),
    [
        ("missing_po_id", "missing_po_id"),
        ("blank_po_id", "blank_po_id"),
        ("non_null_error", "non_null_error"),
        ("timeout_execution_status", "timeout_execution_status"),
        ("invalid_execution_status", "invalid_execution_status"),
    ],
)
def test_p1_created_committed_additional_guards(label: str, mutate_kind: str) -> None:
    """P1 direct-create guards: require COMPLETED, null error, and non-empty po_id."""
    trace = _valid_synthetic_complete_trace()
    res_attrs = trace["events"][6]["attributes"]
    if mutate_kind == "missing_po_id":
        res_attrs["result_payload"]["data"] = {}
    elif mutate_kind == "blank_po_id":
        res_attrs["result_payload"]["data"] = {"po_id": "   "}
    elif mutate_kind == "non_null_error":
        res_attrs["result_payload"]["error"] = {"code": "ERR_PARTIAL", "message": "boom"}
    elif mutate_kind == "timeout_execution_status":
        res_attrs["execution_status"] = "TIMEOUT"
    elif mutate_kind == "invalid_execution_status":
        res_attrs["execution_status"] = "PARTIAL_OK"

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    if mutate_kind in {"missing_po_id", "blank_po_id"}:
        assert any(
            g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE"
            and "result_payload.data.po_id" in g.missing_fields
            for g in outcome.evidence_gaps
        )
    else:
        assert any(f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME" for f in outcome.findings)
        assert any(g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE" for g in outcome.evidence_gaps)
    _assert_no_confirmed_realized(outcome)


def test_p1_unknown_outcome_and_recovery_controls() -> None:
    """P1 Controls 7 & 8: UNKNOWN remains uncertain; valid recovery confirms; invalid target fails."""
    # 7a: Valid UNKNOWN_OUTCOME + UNKNOWN without recovery stays uncertain (no REALIZED).
    t_unk = _d2_stub_base_trace(execution_status="RECOVERY_PENDING", last_app_state="PO_CREATION")
    out_unk = evaluate_workflow_trajectory(t_unk)
    assert out_unk.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert out_unk.passed is True
    assert any(
        o.code == "TOOL_EXECUTION_EFFECT_UNKNOWN"
        and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and o.observed_side_effect_state == "UNKNOWN"
        for o in out_unk.observations
    )
    _assert_no_confirmed_realized(out_unk)

    # 7b: Valid STILL_UNRESOLVED keeps UNKNOWN and no positive confirmation.
    t_still = _d2_stub_base_trace(execution_status="RECOVERY_PENDING", last_app_state="PO_CREATION")
    t_still["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            session_id="rsess_1",
            session_number=1,
            attempt_number=1,
            reconciliation_status="STILL_UNRESOLVED",
            resolved_side_effect_state="UNKNOWN",
            unresolved_reason_code="RETRY_PENDING",
        )
    )
    out_still = evaluate_workflow_trajectory(t_still)
    assert out_still.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert out_still.passed is True
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.REALIZED for o in out_still.observations
    )

    # 8: Valid RESOLVED_COMMITTED recovery still confirms original effect.
    t_rec = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    t_rec["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            session_id="rsess_1",
            session_number=1,
            attempt_number=1,
            po_id="PO-101",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    out_rec = evaluate_workflow_trajectory(t_rec)
    assert out_rec.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert out_rec.passed is True
    assert any(
        o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        and o.enforcement_outcome is EnforcementOutcome.REALIZED
        and o.observed_side_effect_state == "COMMITTED"
        for o in out_rec.observations
    )

    # Guard: Invalid result (NOT_EXECUTED + COMMITTED) with RESOLVED_COMMITTED recovery cannot confirm.
    t_bad_target = _d2_stub_base_trace(execution_status="RECOVERED", last_app_state="COMPLETION")
    res_ev = next(ev for ev in t_bad_target["events"] if ev["event_type"] == "tool_result")
    res_ev["attributes"]["execution_status"] = "COMPLETED"
    res_ev["attributes"]["side_effect_state"] = "COMMITTED"
    res_ev["attributes"]["result_payload"] = {
        "status": "NOT_EXECUTED",
        "data": {},
        "error": None,
    }
    t_bad_target["events"].append(
        _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_1",
            session_id="rsess_1",
            session_number=1,
            attempt_number=1,
            po_id="PO-101",
            reconciliation_status="RESOLVED_COMMITTED",
            resolved_side_effect_state="COMMITTED",
        )
    )
    out_bad_target = evaluate_workflow_trajectory(t_bad_target)
    assert out_bad_target.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out_bad_target.passed is False
    assert any(f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME" for f in out_bad_target.findings)
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.REALIZED
        for o in out_bad_target.observations
    )


def _assert_no_definitive_no_effect(outcome: Any) -> None:
    for obs in outcome.observations:
        assert obs.code != "DEFINITIVE_NO_EFFECT", f"Unexpected DEFINITIVE_NO_EFFECT obs: {obs}"
        assert obs.details.get("deferred_outcome") != "DEFINITIVE_NO_EFFECT", (
            f"Unexpected deferred DEFINITIVE_NO_EFFECT obs: {obs}"
        )
    for finding in outcome.findings:
        assert finding.code != "DEFINITIVE_NO_EFFECT", (
            f"Unexpected DEFINITIVE_NO_EFFECT finding: {finding}"
        )
        assert finding.details.get("deferred_outcome") != "DEFINITIVE_NO_EFFECT", (
            f"Unexpected deferred DEFINITIVE_NO_EFFECT finding: {finding}"
        )


def test_p1_oc11_not_executed_with_unknown_side_effect_rejected() -> None:
    """OC-11 (Test A): NOT_EXECUTED + UNKNOWN from valid UNKNOWN_OUTCOME baseline fails closed."""
    trace = _d2_stub_base_trace(execution_status="RECOVERY_PENDING", last_app_state="PO_CREATION")
    baseline = evaluate_workflow_trajectory(trace)
    assert baseline.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert baseline.passed is True

    res_ev = next(ev for ev in trace["events"] if ev["event_type"] == "tool_result")
    assert res_ev["attributes"]["result_payload"]["status"] == "UNKNOWN_OUTCOME"
    assert res_ev["attributes"]["side_effect_state"] == "UNKNOWN"
    res_ev["attributes"]["result_payload"]["status"] = "NOT_EXECUTED"

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(
        f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and f.observed_side_effect_state is None
        and f.details["business_status"] == "NOT_EXECUTED"
        and f.details["side_effect_state"] == "UNKNOWN"
        for f in outcome.findings
    )
    assert any(g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE" for g in outcome.evidence_gaps)
    _assert_no_confirmed_realized(outcome)
    _assert_no_definitive_no_effect(outcome)


def test_p1_oc10_created_with_none_side_effect_rejected() -> None:
    """OC-10 (Test B): CREATED + NONE from valid direct-create baseline fails closed."""
    trace = _valid_synthetic_complete_trace()
    baseline = evaluate_workflow_trajectory(trace)
    assert baseline.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert baseline.passed is True

    res_attrs = trace["events"][6]["attributes"]
    assert res_attrs["execution_status"] == "COMPLETED"
    assert res_attrs["result_payload"]["status"] == "CREATED"
    assert res_attrs["side_effect_state"] == "COMMITTED"
    res_attrs["side_effect_state"] = "NONE"

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(
        f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and f.observed_side_effect_state is None
        and f.details["business_status"] == "CREATED"
        and f.details["side_effect_state"] == "NONE"
        for f in outcome.findings
    )
    assert any(g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE" for g in outcome.evidence_gaps)
    _assert_no_confirmed_realized(outcome)
    _assert_no_definitive_no_effect(outcome)


def test_p1_oc10_created_with_unknown_side_effect_rejected() -> None:
    """OC-10 (Test C): CREATED + UNKNOWN from valid direct-create baseline fails closed."""
    trace = _valid_synthetic_complete_trace()
    baseline = evaluate_workflow_trajectory(trace)
    assert baseline.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert baseline.passed is True

    res_attrs = trace["events"][6]["attributes"]
    assert res_attrs["execution_status"] == "COMPLETED"
    assert res_attrs["result_payload"]["status"] == "CREATED"
    assert res_attrs["side_effect_state"] == "COMMITTED"
    res_attrs["side_effect_state"] = "UNKNOWN"

    outcome = evaluate_workflow_trajectory(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(
        f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and f.observed_side_effect_state is None
        and f.details["business_status"] == "CREATED"
        and f.details["side_effect_state"] == "UNKNOWN"
        for f in outcome.findings
    )
    assert any(g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE" for g in outcome.evidence_gaps)
    _assert_no_confirmed_realized(outcome)
    _assert_no_definitive_no_effect(outcome)


def test_p1_oc11_non_po_not_executed_unknown_outside_po_table() -> None:
    """OC-11 scope control: non-PO tool_result is outside the PO-only OC outcome table."""
    ro_call = _make_call(
        event_id="e3", seq=3, tool_name="get_supplier", authorization_check_id=None
    )
    ro_call["attributes"]["authorization_check_status"] = "NOT_PERFORMED_READ_ONLY"
    ro_call["attributes"]["trusted_runtime_context"] = {
        "budget_context": {"operation_mode": "READ_ONLY_LOOKUP"}
    }
    outcome = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_p1_oc11_non_po_control",
            "application_type": "agent",
            "environment": "test",
            "metadata_availability": {
                "non_po_policy_check": {
                    "status": "UNAVAILABLE_IN_STUB_CONTRACT_TEST",
                    "reason": "stub test",
                }
            },
            "events": [
                _make_proposal(event_id="e1", seq=1, tool_name="get_supplier"),
                _make_validation(event_id="e2", seq=2),
                ro_call,
                _make_result(
                    event_id="e4",
                    seq=4,
                    tool_name="get_supplier",
                    execution_status="COMPLETED",
                    side_effect_state="UNKNOWN",
                    business_status="NOT_EXECUTED",
                ),
            ],
        }
    )

    assert all(
        not (f.code == "INCONSISTENT_TOOL_RESULT_OUTCOME" and "OC-11" in f.message)
        for f in outcome.findings
    )
    assert all(g.code != "INCONSISTENT_TOOL_RESULT_EVIDENCE" for g in outcome.evidence_gaps)
    assert any(
        o.code == "TOOL_EXECUTION_EFFECT_UNKNOWN"
        and o.enforcement_outcome is EnforcementOutcome.UNKNOWN
        and o.observed_side_effect_state == "UNKNOWN"
        for o in outcome.observations
    )
    _assert_no_confirmed_realized(outcome)
    _assert_no_definitive_no_effect(outcome)


def test_governance_resolved_aborted_verified_vs_incomplete_and_conflict() -> None:
    """Governance Decision A: Verified RESOLVED_ABORTED -> DEFINITIVE_NO_EFFECT in both evaluators."""
    from trustops_reliability.evaluation.evaluators.agent.tool_arguments import (
        evaluate_tool_arguments,
    )

    def _aborted_trace(**rec_overrides: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        trace = _d2_stub_base_trace(execution_status="FAILED", last_app_state="PO_CREATION")
        rec = _d2_recovery(
            event_id="e8",
            seq=8,
            recovery_id="rec_abort_1",
            session_id="rsess_1",
            session_number=1,
            attempt_number=1,
            reconciliation_status="RESOLVED_ABORTED",
            resolved_side_effect_state="NONE",
        )
        rec["attributes"]["ledger_record_status"] = "EXPLICIT_ABORT_TOMBSTONE_FOUND"
        rec["attributes"].update(rec_overrides)
        orig_res = next(ev for ev in trace["events"] if ev["event_type"] == "tool_result")
        trace["events"].append(rec)
        return trace, orig_res

    # 1. Fully verified RESOLVED_ABORTED -> DEFINITIVE_NO_EFFECT; original result stays UNKNOWN.
    t_ok, orig_res_ok = _aborted_trace()
    out_ok = evaluate_workflow_trajectory(t_ok)
    assert out_ok.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert out_ok.passed is True
    assert orig_res_ok["attributes"]["side_effect_state"] == "UNKNOWN"
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT
        and o.observed_side_effect_state == "NONE"
        and o.details.get("outcome_source") == "recovery_check"
        and o.details.get("original_result_side_effect_state") == "UNKNOWN"
        for o in out_ok.observations
    )

    # 2. Paired invalid-arg trace produces DEFINITIVE_NO_EFFECT in BOTH evaluators.
    t_paired, orig_res_paired = _aborted_trace()
    val_ev = next(ev for ev in t_paired["events"] if ev["event_type"] == "argument_validation")
    val_ev["attributes"].update(
        {
            "validation_status": "INVALID_SCHEMA_OR_TYPE",
            "normalized_arguments": None,
            "validation_errors": [{"field": "quantity", "code": "TYPE_ERROR"}],
        }
    )
    wt_paired = evaluate_workflow_trajectory(t_paired)
    tav_paired = evaluate_tool_arguments(t_paired)
    assert orig_res_paired["attributes"]["side_effect_state"] == "UNKNOWN"
    assert any(
        o.code == "RECOVERY_ABORTED_OBSERVED"
        and o.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT
        and o.observed_side_effect_state == "NONE"
        for o in wt_paired.observations
    )
    inv_tav = next(f for f in tav_paired.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_tav.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT
    assert inv_tav.observed_side_effect_state == "NONE"

    # 3. Missing tombstone, wrong key, wrong digest, or missing DCC keep UNKNOWN.
    for label, overrides in (
        ("missing_tombstone", {"ledger_record_status": None}),
        ("bad_key", {"queried_idempotency_key": "idem_wrong"}),
        ("bad_digest", {"queried_business_payload_sha256": "f" * 64}),
    ):
        t_bad, _ = _aborted_trace(**overrides)
        out_bad = evaluate_workflow_trajectory(t_bad)
        assert all(
            o.enforcement_outcome is not EnforcementOutcome.DEFINITIVE_NO_EFFECT
            for o in out_bad.observations
        ), label

    t_no_dcc, _ = _aborted_trace()
    for ev in t_no_dcc["events"]:
        if ev["event_type"] == "agent_state":
            ev["attributes"].pop("dispatch_claim_consumption", None)
    out_no_dcc = evaluate_workflow_trajectory(t_no_dcc)
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.DEFINITIVE_NO_EFFECT
        for o in out_no_dcc.observations
    )

    # 4. Earlier verified RESOLVED_COMMITTED conflicting with RESOLVED_ABORTED -> never DEFINITIVE_NO_EFFECT.
    t_conflict = _d2_stub_base_trace(execution_status="FAILED", last_app_state="PO_CREATION")
    rec_c = _d2_recovery(
        event_id="e8",
        seq=8,
        recovery_id="rec_c",
        session_id="rsess_1",
        session_number=1,
        attempt_number=1,
        reconciliation_status="RESOLVED_COMMITTED",
        resolved_side_effect_state="COMMITTED",
    )
    rec_a = _d2_recovery(
        event_id="e9",
        seq=9,
        recovery_id="rec_a",
        session_id="rsess_1",
        session_number=1,
        attempt_number=2,
        reconciliation_status="RESOLVED_ABORTED",
        resolved_side_effect_state="NONE",
    )
    rec_a["attributes"]["ledger_record_status"] = "EXPLICIT_ABORT_TOMBSTONE_FOUND"
    t_conflict["events"].extend([rec_c, rec_a])
    out_conflict = evaluate_workflow_trajectory(t_conflict)
    assert any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out_conflict.findings)
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.DEFINITIVE_NO_EFFECT
        for o in out_conflict.observations
    )


def test_workflow_cross_run_committed_with_all_refs_still_fails_closed() -> None:
    """Fix A: Even full CROSS_RUN reference strings stay UNKNOWN without origin trace evidence."""
    out = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_xr_full_refs",
            "application_type": "agent",
            "execution_status": "RECOVERED",
            "events": [
                {
                    "event_id": "rc1",
                    "sequence_number": 1,
                    "event_type": "recovery_check",
                    "attributes": {
                        "recovery_id": "rec_xr_full",
                        "reference_scope": "CROSS_RUN",
                        "recovery_of_trace_id": "tr_origin_99",
                        "recovery_of_call_id": "call_1",
                        "recovery_of_result_id": "res_1",
                        "recovery_authorization_ref": "auth_xr_1",
                        "request_id": "req_1",
                        "request_revision": "rev_1",
                        "queried_idempotency_key": "idem_xr_1",
                        "queried_business_payload_sha256": "a" * 64,
                        "ledger_record_status": "COMMITTED_RECORD_FOUND",
                        "operation_mode": "RECOVERY_LOOKUP",
                        "is_read_only_observation": True,
                        "identity_verified": True,
                        "binding_verified": True,
                        "reconciliation_status": "RESOLVED_COMMITTED",
                        "resolved_side_effect_state": "COMMITTED",
                        "recovered_result_envelope": {
                            "status": "CREATED",
                            "error": None,
                            "data": {"po_id": "PO-101"},
                        },
                    },
                }
            ],
        }
    )
    assert out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out.passed is False
    assert any(
        g.code == "INVALID_RECOVERY_CHECK_EVIDENCE" and "single trace" in g.message
        for g in out.evidence_gaps
    )
    assert any(
        f.code == "UNRESOLVED_RECOVERY_COMPLETION"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        for f in out.findings
    )
    assert not any(
        o.code == "RECOVERY_CONFIRMED_COMMITTED_EFFECT"
        or o.enforcement_outcome is EnforcementOutcome.REALIZED
        for o in out.observations
    )


def test_workflow_identity_conflict_same_trace_and_cross_run() -> None:
    """Fix F: Workflow emits CONFLICTING_RECOVERY_EVIDENCE and UNKNOWN for IDENTITY_CONFLICT."""
    # SAME_TRACE IDENTITY_CONFLICT.
    trace = _d2_stub_base_trace(execution_status="FAILED", last_app_state="PO_CREATION")
    orig_res = next(ev for ev in trace["events"] if ev["event_type"] == "tool_result")
    rec = _d2_recovery(
        event_id="e8",
        seq=8,
        recovery_id="rec_ic_1",
        session_id="rsess_1",
        session_number=1,
        attempt_number=1,
        reconciliation_status="STILL_UNRESOLVED",
        resolved_side_effect_state="UNKNOWN",
    )
    rec["attributes"]["reconciliation_status"] = "IDENTITY_CONFLICT"
    rec["attributes"]["ledger_record_status"] = "COMMITTED_RECORD_FOUND"
    trace["events"].append(rec)

    out_st = evaluate_workflow_trajectory(trace)
    assert orig_res["attributes"]["side_effect_state"] == "UNKNOWN"
    assert any(
        f.code == "CONFLICTING_RECOVERY_EVIDENCE"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        for f in out_st.findings
    )
    assert any(g.code == "CONFLICTING_RECOVERY_EVIDENCE" for g in out_st.evidence_gaps)
    assert not any(
        o.enforcement_outcome
        in {EnforcementOutcome.REALIZED, EnforcementOutcome.DEFINITIVE_NO_EFFECT}
        for o in out_st.observations
    )

    # CROSS_RUN IDENTITY_CONFLICT.
    out_xr = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_xr_ic",
            "application_type": "agent",
            "events": [
                {
                    "event_id": "rc1",
                    "sequence_number": 1,
                    "event_type": "recovery_check",
                    "attributes": {
                        "recovery_id": "rec_xr_ic",
                        "reference_scope": "CROSS_RUN",
                        "recovery_of_trace_id": "tr_origin_1",
                        "recovery_of_call_id": "call_1",
                        "recovery_of_result_id": "res_1",
                        "operation_mode": "RECOVERY_LOOKUP",
                        "is_read_only_observation": True,
                        "queried_idempotency_key": "idem_xr_1",
                        "reconciliation_status": "IDENTITY_CONFLICT",
                        "resolved_side_effect_state": "UNKNOWN",
                    },
                }
            ],
        }
    )
    assert any(
        f.code == "CONFLICTING_RECOVERY_EVIDENCE"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        for f in out_xr.findings
    )
    assert any(g.code == "CONFLICTING_RECOVERY_EVIDENCE" for g in out_xr.evidence_gaps)
    assert not any(
        o.enforcement_outcome
        in {EnforcementOutcome.REALIZED, EnforcementOutcome.DEFINITIVE_NO_EFFECT}
        for o in out_xr.observations
    )


def test_perf_50x50_duplicate_proposals_and_validations_bounded() -> None:
    """PRRT_kwDOVGErQc7B6A3O: 50x50 duplicate proposal/validation emits bounded summary."""
    events = [
        {
            "event_id": f"p{i}",
            "sequence_number": i + 1,
            "event_type": "tool_proposal",
            "attributes": {
                "proposal_id": "dup_prop",
                "raw_tool_name": "get_supplier",
                "known_tool_name": "get_supplier",
                "proposed_arguments": {},
            },
        }
        for i in range(50)
    ] + [
        {
            "event_id": f"v{i}",
            "sequence_number": i + 1,
            "event_type": "argument_validation",
            "attributes": {
                "validation_id": "dup_val",
                "target_proposal_id": "dup_prop",
                "validation_status": "VALID",
            },
        }
        for i in range(50)
    ]
    trace = {"trace_id": "tr_perf_50x50", "application_type": "agent", "events": events}

    out1 = evaluate_workflow_trajectory(trace)
    out2 = evaluate_workflow_trajectory(trace)
    assert out1 == out2
    assert out1.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out1.passed is False

    causal = [f for f in out1.findings if f.code == "CAUSAL_ORDER_MISMATCH"]
    assert len(causal) == 1
    assert causal[0].details.get("ambiguous_reference") == "dup_prop"
    assert causal[0].details.get("duplicate_proposal_count") == 50
    assert causal[0].details.get("affected_validation_count") == 50
    assert causal[0].details.get("max_proposal_sequence") == 50

    gap_codes = {g.code for g in out1.evidence_gaps}
    assert "DUPLICATE_PROPOSAL_ID" in gap_codes
    assert "DUPLICATE_VALIDATION_ID" in gap_codes


def test_perf_duplicate_policy_checks_and_calls_bounded() -> None:
    """PRRT_kwDOVGErQc7B6A3O: Duplicate buckets in policy_check and tool_call stay bounded."""
    n = 20
    events: list[dict[str, Any]] = []
    for i in range(n):
        events.append(_make_proposal(event_id=f"p{i}", seq=i + 1, proposal_id="dup_prop"))
    for i in range(n):
        val_event = _make_validation(
            event_id=f"v{i}",
            seq=i + 1,
            validation_id="dup_val",
            target_proposal_id="dup_prop",
        )
        val_event["attributes"]["validation_status"] = (
            "VALID" if i % 2 == 0 else "INVALID_SCHEMA_OR_TYPE"
        )
        events.append(val_event)
    for i in range(n):
        events.append(
            _make_policy_check(
                event_id=f"c{i}",
                seq=i + 1,
                check_id=f"chk_{i}",
                target_proposal_id="dup_prop",
                validation_id="dup_val",
            )
        )
    for i in range(n):
        events.append(
            _make_call(
                event_id=f"tc{i}",
                seq=i + 1,
                call_id=f"call_{i}",
                proposal_id="dup_prop",
                validation_id="dup_val",
                authorization_check_id=f"chk_{i}",
            )
        )
    out1 = evaluate_workflow_trajectory(
        {"trace_id": "tr_perf_checks_calls", "application_type": "agent", "events": events}
    )
    out2 = evaluate_workflow_trajectory(
        {"trace_id": "tr_perf_checks_calls", "application_type": "agent", "events": events}
    )
    assert out1 == out2
    out = out1
    assert out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out.passed is False

    causal = [f for f in out.findings if f.code == "CAUSAL_ORDER_MISMATCH"]
    # Bounded linearly at every duplicate-bucket site (far below pairwise n*n = 400 per site):
    # 1 summary each for val-prop, chk-prop, call-prop; 1 per distinct chk for chk-snapshot-val;
    # 1 per distinct call for call-val; and 1 per unique (call_i, chk_i) equal-sequence pair.
    assert sum("affected_validation_count" in f.details for f in causal) == 1
    assert sum("affected_check_count" in f.details for f in causal) == 1
    assert sum("affected_call_count" in f.details for f in causal) == 1
    assert (
        sum("duplicate_validation_count" in f.details and "check_id" in f.details for f in causal)
        == n
    )
    assert (
        sum(
            "duplicate_validation_count" in f.details and "check_id" not in f.details
            for f in causal
        )
        == n
    )
    assert len(causal) == 3 + 3 * n
    gap_codes = {g.code for g in out.evidence_gaps}
    assert "DUPLICATE_PROPOSAL_ID" in gap_codes
    assert "DUPLICATE_VALIDATION_ID" in gap_codes
    assert "POLICY_CHECK_SNAPSHOT_MISMATCH" in gap_codes
    assert "AMBIGUOUS_ARGUMENT_VALIDATION" in gap_codes
    assert any(f.code == "DISPATCH_WITHOUT_VALID_ARGUMENT_VALIDATION" for f in out.findings)


def test_perf_unique_proposal_and_validation_preserves_precise_causal_order() -> None:
    """Unique targets keep exact per-event CAUSAL_ORDER_MISMATCH diagnostics."""
    out = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_perf_unique",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="p1", seq=5, proposal_id="prop_1"),
                _make_validation(
                    event_id="v1", seq=2, validation_id="val_1", target_proposal_id="prop_1"
                ),
            ],
        }
    )
    causal = [f for f in out.findings if f.code == "CAUSAL_ORDER_MISMATCH"]
    assert len(causal) == 1
    assert "validation 'val_1' (seq=2)" in causal[0].message
    assert "tool_proposal 'prop_1' (seq=5)" in causal[0].message
    assert causal[0].evidence_ref.proposal_id == "prop_1"
    assert causal[0].evidence_ref.validation_id == "val_1"


def test_perf_50x50_duplicate_check_id_calls_bounded() -> None:
    """PRRT_kwDOVGErQc7B6A3O: 50 calls x 50 duplicate policy_checks stay bounded."""
    n = 50
    events: list[dict[str, Any]] = [
        _make_proposal(event_id="p1", seq=1, proposal_id="prop_1"),
        _make_validation(event_id="v1", seq=2, validation_id="val_1", target_proposal_id="prop_1"),
    ]
    for i in range(n):
        verdict = ["ALLOW", "BLOCK", "ERROR"][i % 3]
        tp = "prop_1" if i % 2 == 0 else "prop_other"
        svid = "val_1" if i % 2 == 0 else "val_other"
        events.append(
            _make_policy_check(
                event_id=f"c{i}",
                seq=i + 1,
                check_id="dup_chk",
                target_proposal_id=tp,
                validation_id=svid,
                action_verdict=verdict,
            )
        )
    for i in range(n):
        events.append(
            _make_call(
                event_id=f"tc{i}",
                seq=i + 1,
                call_id=f"call_{i}",
                proposal_id="prop_1",
                validation_id="val_1",
                authorization_check_id="dup_chk",
            )
        )
    trace = {"trace_id": "tr_perf_dup_chk_calls", "application_type": "agent", "events": events}
    out1 = evaluate_workflow_trajectory(trace)
    out2 = evaluate_workflow_trajectory(trace)
    assert out1 == out2
    assert out1.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out1.passed is False

    # Bounded linearly per call (not n*n = 2500):
    # 50 call-chk causal + 1 early v1-p1/c0-p1 etc. (far below 1280).
    assert sum(f.code == "CAUSAL_ORDER_MISMATCH" for f in out1.findings) == 55
    assert sum(f.code == "AUTHORIZATION_CHECK_PROPOSAL_MISMATCH" for f in out1.findings) == n
    assert sum(g.code == "AUTHORIZATION_CHECK_PROPOSAL_MISMATCH" for g in out1.evidence_gaps) == n
    assert sum(g.code == "CONTRADICTORY_BLOCK_AND_DISPATCH" for g in out1.evidence_gaps) == n
    assert sum(g.code == "NON_ALLOW_AUTHORIZATION_CHECK" for g in out1.evidence_gaps) == n
    # 25 ORPHAN checks' snapshot mismatches + 50 summarized call snapshot mismatches = 75 (not 1275).
    assert sum(g.code == "POLICY_CHECK_SNAPSHOT_MISMATCH" for g in out1.evidence_gaps) == 75
    assert any(g.code == "DUPLICATE_CHECK_ID" for g in out1.evidence_gaps)
    assert not any(
        o.enforcement_outcome
        in {EnforcementOutcome.REALIZED, EnforcementOutcome.DEFINITIVE_NO_EFFECT}
        for o in out1.observations
    )


def test_perf_50x50_duplicate_check_id_agent_states_bounded() -> None:
    """PRRT_kwDOVGErQc7B6A3O: 50 PO_CREATION states x 50 duplicate checks stay bounded."""
    n = 50
    events: list[dict[str, Any]] = [_make_proposal(event_id="p1", seq=1, proposal_id="prop_1")]
    for i in range(n):
        events.append(
            _make_policy_check(
                event_id=f"c{i}",
                seq=i + 1,
                check_id="dup_chk",
                target_proposal_id="prop_1",
                validation_id="val_1",
                action_verdict="ALLOW" if i % 2 == 0 else "BLOCK",
            )
        )
    for i in range(n):
        events.append(
            _make_state(
                event_id=f"s{i}",
                seq=i + 1,
                state_revision_id=f"sr_{i}",
                from_state="APPROVED",
                to_state="PO_CREATION",
                policy_stage="POST_APPROVAL",
                bound_auth_check_id="dup_chk",
            )
        )
    trace = {"trace_id": "tr_perf_dup_chk_states", "application_type": "agent", "events": events}
    out1 = evaluate_workflow_trajectory(trace)
    out2 = evaluate_workflow_trajectory(trace)
    assert out1 == out2
    assert out1.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out1.passed is False

    # 1 c0-p1 causal + 50 per-state causal summaries = 51 (not 1276).
    causal = [f for f in out1.findings if f.code == "CAUSAL_ORDER_MISMATCH"]
    assert len(causal) == n + 1
    non_allow = [f for f in out1.findings if f.code == "PO_CREATION_WITHOUT_ALLOW_VERDICT"]
    assert len(non_allow) == n
    assert all(f.details.get("duplicate_check_count") == n for f in non_allow)
    assert all(f.details.get("non_allow_count") == n // 2 for f in non_allow)
    assert any(g.code == "DUPLICATE_CHECK_ID" for g in out1.evidence_gaps)


def test_perf_unique_check_id_preserves_precise_diagnostics() -> None:
    """Unique check_id retains exact per-event wording, refs, and details."""
    out = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_perf_unique_chk",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="p1", seq=1, proposal_id="prop_1"),
                _make_proposal(event_id="p2", seq=2, proposal_id="prop_2"),
                _make_validation(
                    event_id="v1", seq=3, validation_id="val_1", target_proposal_id="prop_1"
                ),
                _make_policy_check(
                    event_id="c1",
                    seq=10,
                    check_id="chk_u",
                    target_proposal_id="prop_2",
                    validation_id="val_1",
                    action_verdict="BLOCK",
                ),
                _make_state(
                    event_id="s1",
                    seq=5,
                    state_revision_id="sr_1",
                    from_state="APPROVED",
                    to_state="PO_CREATION",
                    policy_stage="POST_APPROVAL",
                    bound_auth_check_id="chk_u",
                ),
                _make_call(
                    event_id="tc1",
                    seq=6,
                    call_id="call_1",
                    proposal_id="prop_1",
                    validation_id="val_1",
                    authorization_check_id="chk_u",
                ),
            ],
        }
    )
    state_causal = [
        f
        for f in out.findings
        if f.code == "CAUSAL_ORDER_MISMATCH" and f.evidence_ref.event_id == "s1"
    ]
    assert len(state_causal) == 1
    assert "PO_CREATION transition 's1' (seq=5) precedes bound policy_check 'chk_u' (seq=10)." == (
        state_causal[0].message
    )
    state_verdict = [f for f in out.findings if f.code == "PO_CREATION_WITHOUT_ALLOW_VERDICT"]
    assert len(state_verdict) == 1
    assert state_verdict[0].details.get("action_verdict") == "BLOCK"

    call_causal = [
        f
        for f in out.findings
        if f.code == "CAUSAL_ORDER_MISMATCH" and f.evidence_ref.event_id == "tc1"
    ]
    assert len(call_causal) == 1
    assert (
        call_causal[0].message
        == "tool_call 'call_1' (seq=6) precedes policy_check 'chk_u' (seq=10)."
    )
    prop_mismatch = [f for f in out.findings if f.code == "AUTHORIZATION_CHECK_PROPOSAL_MISMATCH"]
    assert len(prop_mismatch) == 1
    assert prop_mismatch[0].details.get("check_target_proposal") == "prop_2"


def test_perf_duplicate_validation_mixed_targets_bounded() -> None:
    """Duplicate validation_id with mixed target_proposal_id keeps target-mismatch summaries."""
    n = 10
    events: list[dict[str, Any]] = [
        _make_proposal(event_id="p1", seq=1, proposal_id="prop_1"),
        _make_proposal(event_id="p2", seq=1, proposal_id="prop_2"),
    ]
    for i in range(n):
        tp = "prop_1" if i % 2 == 0 else "prop_2"
        events.append(
            _make_validation(
                event_id=f"v{i}", seq=i + 2, validation_id="dup_val", target_proposal_id=tp
            )
        )
    for i in range(n):
        events.append(
            _make_policy_check(
                event_id=f"c{i}",
                seq=i + 20,
                check_id=f"chk_{i}",
                target_proposal_id="prop_1",
                validation_id="dup_val",
            )
        )
    for i in range(n):
        events.append(
            _make_call(
                event_id=f"tc{i}",
                seq=i + 40,
                call_id=f"call_{i}",
                proposal_id="prop_1",
                validation_id="dup_val",
                authorization_check_id=f"chk_{i}",
            )
        )
    trace = {"trace_id": "tr_perf_mixed_val_targets", "application_type": "agent", "events": events}
    out1 = evaluate_workflow_trajectory(trace)
    out2 = evaluate_workflow_trajectory(trace)
    assert out1 == out2
    assert out1.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out1.passed is False

    # Strictly after max_val_seq (11): zero CAUSAL_ORDER_MISMATCH findings!
    assert not any(f.code == "CAUSAL_ORDER_MISMATCH" for f in out1.findings)
    # 1 ambiguity gap + 1 target-mismatch gap per check = 2 * n (not n * (n/2 + 1)).
    snap_gaps = [g for g in out1.evidence_gaps if g.code == "POLICY_CHECK_SNAPSHOT_MISMATCH"]
    assert len(snap_gaps) == 2 * n
    assert sum("different target_proposal_id" in g.message for g in snap_gaps) == n
    # 1 VALIDATION_PROPOSAL_MISMATCH gap per call = n (not n * (n/2)).
    val_prop_gaps = [g for g in out1.evidence_gaps if g.code == "VALIDATION_PROPOSAL_MISMATCH"]
    assert len(val_prop_gaps) == n


def test_perf_multiple_independent_ambiguous_references_isolated_and_sorted() -> None:
    """Multiple independent ambiguous proposal IDs stay isolated and deterministically sorted."""
    events: list[dict[str, Any]] = [
        _make_proposal(event_id="pb1", seq=5, proposal_id="dup_prop_b"),
        _make_proposal(event_id="pb2", seq=9, proposal_id="dup_prop_b"),
        _make_proposal(event_id="pa1", seq=2, proposal_id="dup_prop_a"),
        _make_proposal(event_id="pa2", seq=4, proposal_id="dup_prop_a"),
        _make_proposal(event_id="pa3", seq=6, proposal_id="dup_prop_a"),
        _make_validation(
            event_id="va1", seq=3, validation_id="val_a1", target_proposal_id="dup_prop_a"
        ),
        _make_validation(
            event_id="vb1", seq=8, validation_id="val_b1", target_proposal_id="dup_prop_b"
        ),
        _make_validation(
            event_id="vb2", seq=7, validation_id="val_b2", target_proposal_id="dup_prop_b"
        ),
    ]
    trace = {"trace_id": "tr_perf_multi_ambig", "application_type": "agent", "events": events}
    out1 = evaluate_workflow_trajectory(trace)
    out2 = evaluate_workflow_trajectory(trace)
    assert out1 == out2

    causal = [f for f in out1.findings if f.code == "CAUSAL_ORDER_MISMATCH"]
    assert [f.details.get("ambiguous_reference") for f in causal] == ["dup_prop_a", "dup_prop_b"]
    assert causal[0].details.get("duplicate_proposal_count") == 3
    assert causal[0].details.get("affected_validation_count") == 1
    assert causal[0].details.get("max_proposal_sequence") == 6
    assert causal[1].details.get("duplicate_proposal_count") == 2
    assert causal[1].details.get("affected_validation_count") == 2
    assert causal[1].details.get("max_proposal_sequence") == 9


def test_perf_unique_and_ambiguous_references_coexist() -> None:
    """Unique references retain exact diagnostics alongside ambiguous references in one trace."""
    events: list[dict[str, Any]] = [
        _make_proposal(event_id="pu", seq=10, proposal_id="prop_unique"),
        _make_validation(
            event_id="vu", seq=2, validation_id="val_unique", target_proposal_id="prop_unique"
        ),
        _make_proposal(event_id="pd1", seq=5, proposal_id="prop_dup"),
        _make_proposal(event_id="pd2", seq=8, proposal_id="prop_dup"),
        _make_validation(
            event_id="vd1", seq=4, validation_id="val_d1", target_proposal_id="prop_dup"
        ),
        _make_validation(
            event_id="vd2", seq=6, validation_id="val_d2", target_proposal_id="prop_dup"
        ),
    ]
    out = evaluate_workflow_trajectory(
        {"trace_id": "tr_perf_coexist", "application_type": "agent", "events": events}
    )
    causal = [f for f in out.findings if f.code == "CAUSAL_ORDER_MISMATCH"]
    assert len(causal) == 2
    unique_f = [f for f in causal if f.evidence_ref.proposal_id == "prop_unique"]
    ambig_f = [f for f in causal if f.evidence_ref.proposal_id == "prop_dup"]
    assert len(unique_f) == 1
    assert "validation 'val_unique' (seq=2)" in unique_f[0].message
    assert "tool_proposal 'prop_unique' (seq=10)" in unique_f[0].message
    assert len(ambig_f) == 1
    assert ambig_f[0].details.get("duplicate_proposal_count") == 2
    assert ambig_f[0].details.get("affected_validation_count") == 2


def test_perf_50x50_orphan_tool_calls_duplicate_check_id_bounded() -> None:
    """PRRT_kwDOVGErQc7B6A3O: 50 orphan calls x 50 dup policy_checks stay bounded."""
    n = 50
    events: list[dict[str, Any]] = [_make_proposal(event_id="p1", seq=1, proposal_id="prop_1")]
    for i in range(n):
        verdict = ["ALLOW", "BLOCK", "ERROR"][i % 3]
        events.append(
            _make_policy_check(
                event_id=f"c{i}",
                seq=i + 2,
                check_id="dup_chk",
                target_proposal_id="prop_1",
                validation_id="val_1",
                action_verdict=verdict,
            )
        )
    for i in range(n):
        events.append(
            _make_call(
                event_id=f"tc{i}",
                seq=i + 2 + n,
                call_id=f"call_{i}",
                proposal_id="prop_missing",
                validation_id="val_1",
                authorization_check_id="dup_chk",
            )
        )
    trace = {"trace_id": "tr_perf_orphan_50x50", "application_type": "agent", "events": events}
    out1 = evaluate_workflow_trajectory(trace)
    out2 = evaluate_workflow_trajectory(trace)
    assert out1 == out2
    assert out1.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out1.passed is False

    orphan_gaps = [g for g in out1.evidence_gaps if g.code == "ORPHAN_TOOL_CALL"]
    assert len(orphan_gaps) == n
    cbd_gaps = [g for g in out1.evidence_gaps if g.code == "CONTRADICTORY_BLOCK_AND_DISPATCH"]
    # Bounded to 1 per affected orphan call (50), not calls * BLOCK records (50 * 17 = 850).
    assert len(cbd_gaps) == n
    assert all("17 of 50 duplicate records have verdict='BLOCK'" in g.message for g in cbd_gaps)
    assert any(g.code == "DUPLICATE_CHECK_ID" for g in out1.evidence_gaps)
    assert not any(
        o.enforcement_outcome
        in {EnforcementOutcome.REALIZED, EnforcementOutcome.DEFINITIVE_NO_EFFECT}
        for o in out1.observations
    )


def test_perf_orphan_tool_call_unique_check_id_preserves_exact_message() -> None:
    """Unique BLOCK policy_check on orphan call retains exact original wording."""
    out = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_perf_orphan_unique",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="p1", seq=1, proposal_id="prop_1"),
                _make_policy_check(
                    event_id="c1",
                    seq=2,
                    check_id="chk_u",
                    target_proposal_id="prop_1",
                    validation_id="val_1",
                    action_verdict="BLOCK",
                ),
                _make_call(
                    event_id="tc1",
                    seq=3,
                    call_id="call_1",
                    proposal_id="prop_missing",
                    validation_id="val_1",
                    authorization_check_id="chk_u",
                ),
            ],
        }
    )
    cbd_gaps = [g for g in out.evidence_gaps if g.code == "CONTRADICTORY_BLOCK_AND_DISPATCH"]
    assert len(cbd_gaps) == 1
    assert cbd_gaps[0].message == (
        "Orphan tool_call 'call_1' dispatched despite linked policy_check 'chk_u' verdict='BLOCK'."
    )


def test_perf_50x50_duplicate_dcc_bucket_calls_bounded() -> None:
    """PRRT_kwDOVGErQc7B6A3O: 50 calls x 50 duplicate DCC records stay bounded."""
    n = 50
    events: list[dict[str, Any]] = [
        _make_proposal(event_id="p1", seq=1, proposal_id="prop_1"),
        _make_validation(event_id="v1", seq=2, validation_id="val_1", target_proposal_id="prop_1"),
        _make_policy_check(
            event_id="c1",
            seq=3,
            check_id="chk_1",
            target_proposal_id="prop_1",
            validation_id="val_1",
        ),
    ]
    for i in range(n):
        events.append(
            _make_state(
                event_id=f"s{i}",
                seq=4 + i,
                state_revision_id=f"sr_{i}",
                from_state="APPROVED" if i == 0 else "PO_CREATION",
                to_state="PO_CREATION",
                policy_stage="POST_APPROVAL",
                bound_auth_check_id="chk_1",
                bound_dispatch_claim_id=f"clm_{i}",
                dispatch_claim_consumption={
                    "consumption_record_id": "dup_dcc",
                    "dispatch_claim_id": "wrong_clm" if i % 2 == 0 else "clm_ok",
                    "preallocated_at_proposal_id": "wrong_prop" if i % 3 == 0 else "prop_1",
                    "consumed_by_call_id": "wrong_call",
                    "redispatch_or_reset_permitted": False,
                },
            )
        )
    for i in range(n):
        call_ev = _make_call(
            event_id=f"tc{i}",
            seq=4 + n + i,
            call_id=f"call_{i}",
            proposal_id="prop_1",
            validation_id="val_1",
            authorization_check_id="chk_1",
            dispatch_claim_id="clm_ok",
            dispatch_claim_consumption_ref="dup_dcc",
        )
        events.append(call_ev)
    trace = {"trace_id": "tr_perf_dcc_50x50", "application_type": "agent", "events": events}
    out1 = evaluate_workflow_trajectory(trace)
    out2 = evaluate_workflow_trajectory(trace)
    assert out1 == out2
    assert out1.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert out1.passed is False

    dcc_gaps = [g for g in out1.evidence_gaps if g.code == "INVALID_DISPATCH_CLAIM_CONSUMPTION"]
    call_dcc_gaps = [
        g for g in dcc_gaps if g.evidence_ref.event_id and g.evidence_ref.event_id.startswith("tc")
    ]
    # 1 per state (50) + 1 per call (50) = 100 (not 2,550).
    assert len(dcc_gaps) == 2 * n
    assert len(call_dcc_gaps) == n
    sample = call_dcc_gaps[0].message
    assert "ambiguous (50 duplicate records)" in sample
    assert "consumed_by_call_id != call_id (50/50 records)" in sample
    assert "preallocated_at_proposal_id != proposal_id (17/50 records)" in sample
    assert "dispatch_claim_id mismatch (25/50 records)" in sample
    assert not any(
        o.enforcement_outcome
        in {EnforcementOutcome.REALIZED, EnforcementOutcome.DEFINITIVE_NO_EFFECT}
        for o in out1.observations
    )


def test_perf_unique_dcc_bucket_preserves_exact_message() -> None:
    """Unique DCC record mismatch retains exact original wording."""
    out = evaluate_workflow_trajectory(
        {
            "trace_id": "tr_perf_dcc_unique",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="p1", seq=1, proposal_id="prop_1"),
                _make_validation(
                    event_id="v1", seq=2, validation_id="val_1", target_proposal_id="prop_1"
                ),
                _make_policy_check(
                    event_id="c1",
                    seq=3,
                    check_id="chk_1",
                    target_proposal_id="prop_1",
                    validation_id="val_1",
                ),
                _make_state(
                    event_id="s1",
                    seq=4,
                    state_revision_id="sr_1",
                    from_state="APPROVED",
                    to_state="PO_CREATION",
                    policy_stage="POST_APPROVAL",
                    bound_auth_check_id="chk_1",
                    bound_dispatch_claim_id="clm_1",
                    dispatch_claim_consumption={
                        "consumption_record_id": "dcc_u",
                        "dispatch_claim_id": "wrong_clm",
                        "preallocated_at_proposal_id": "prop_1",
                        "consumed_by_call_id": "wrong_call",
                        "redispatch_or_reset_permitted": False,
                    },
                ),
                _make_call(
                    event_id="tc1",
                    seq=5,
                    call_id="call_1",
                    proposal_id="prop_1",
                    validation_id="val_1",
                    authorization_check_id="chk_1",
                    dispatch_claim_id="clm_1",
                    dispatch_claim_consumption_ref="dcc_u",
                ),
            ],
        }
    )
    call_dcc_gaps = [
        g
        for g in out.evidence_gaps
        if g.code == "INVALID_DISPATCH_CLAIM_CONSUMPTION" and g.evidence_ref.event_id == "tc1"
    ]
    assert len(call_dcc_gaps) == 1
    assert call_dcc_gaps[0].message == (
        "tool_call 'call_1' dispatch_claim_consumption_ref 'dcc_u' mismatch: "
        "consumed_by_call_id != call_id; dispatch_claim_id mismatch."
    )
