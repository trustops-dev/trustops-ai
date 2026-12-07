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
) -> dict[str, Any]:
    payload: dict[str, Any] | None = (
        {"status": business_status, "data": {}, "error": None}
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

    # RESOLVED_ABORTED must NOT emit DEFINITIVE_NO_EFFECT without owner confirmation.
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
    trace = {
        "trace_id": f"tr_high1_{side_effect_state.lower()}",
        "application_type": "agent",
        "execution_status": "COMPLETED",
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
                result_id="res_confirmed",
                execution_status="COMPLETED",
                side_effect_state=side_effect_state,
                business_status=business_status,
            ),
            _make_state(
                event_id="e7",
                seq=7,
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
        o.enforcement_outcome not in {EnforcementOutcome.PREVENTED, EnforcementOutcome.REALIZED}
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
    dup_rec["events"].insert(5, extra_state)
    dup_rec["events"][5]["sequence_number"] = 5
    dup_rec_outcome = evaluate_workflow_trajectory(dup_rec)
    assert dup_rec_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert dup_rec_outcome.passed is False
    assert "DUPLICATE_DISPATCH_CLAIM_CONSUMPTION" in {g.code for g in dup_rec_outcome.evidence_gaps}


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
            ),
            _make_call(event_id="e6", seq=6, authorization_check_id="chk_1"),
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
