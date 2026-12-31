"""Unit tests for Tool-Argument Validator Prototype (TAV-01 through TAV-14 & Remediation)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from trustops_reliability.evaluation.canonical import compute_arguments_digest
from trustops_reliability.evaluation.contracts import (
    EnforcementOutcome,
    EvaluatorExecutionStatus,
)
from trustops_reliability.evaluation.evaluators.agent.tool_arguments import (
    CAPABILITY_GENERIC_CANONICAL_JSON,
    CAPABILITY_RUNTIME_REPORTED_VALIDATION,
    MISSING_DEPENDENCY_APPROVED_TOOL_SCHEMAS,
    evaluate_tool_arguments,
)
from trustops_reliability.taxonomy._adapters import FailureClass

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_01_PATH = (
    REPO_ROOT / "tests" / "fixtures" / "traces" / "week2-v1" / "01-procurement-success.json"
)


def _make_proposal(
    *,
    event_id: str = "e1",
    seq: Any = 1,
    proposal_id: str = "prop_1",
    raw_tool_name: str = "get_supplier",
    known_tool_name: str | None = "get_supplier",
    raw_arguments_serialized: str | None = None,
    arguments_parse_status: str = "PARSED_OBJECT",
    proposed_arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    args = (
        {"request_id": "req_1", "supplier_id": "SUP-088"}
        if proposed_arguments is None and arguments_parse_status == "PARSED_OBJECT"
        else proposed_arguments
    )
    raw_str = (
        json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        if raw_arguments_serialized is None and isinstance(args, dict)
        else (raw_arguments_serialized if raw_arguments_serialized is not None else "")
    )
    return {
        "event_id": event_id,
        "sequence_number": seq,
        "event_type": "tool_proposal",
        "attributes": {
            "proposal_id": proposal_id,
            "raw_proposed_tool_name": raw_tool_name,
            "known_tool_name": known_tool_name,
            "raw_arguments_serialized": raw_str,
            "arguments_parse_status": arguments_parse_status,
            "proposed_arguments": args,
        },
    }


def _make_validation(
    *,
    event_id: str = "e2",
    seq: Any = 2,
    validation_id: str = "val_1",
    target_proposal_id: str = "prop_1",
    raw_tool_name: str = "get_supplier",
    tool_name: str | None = "get_supplier",
    validation_status: str = "VALID",
    normalized_arguments: dict[str, Any] | None = None,
    arguments_digest: str | None = None,
    validation_errors: Any = None,
) -> dict[str, Any]:
    norm = (
        {"request_id": "req_1", "supplier_id": "SUP-088"}
        if normalized_arguments is None and validation_status == "VALID"
        else normalized_arguments
    )
    digest = arguments_digest
    if digest is None and validation_status == "VALID" and isinstance(norm, dict):
        try:
            digest = compute_arguments_digest(norm)
        except ValueError:
            digest = None
    return {
        "event_id": event_id,
        "sequence_number": seq,
        "event_type": "argument_validation",
        "attributes": {
            "validation_id": validation_id,
            "target_proposal_id": target_proposal_id,
            "raw_proposed_tool_name": raw_tool_name,
            "tool_name": tool_name,
            "tool_schema_version": "proc_tools_v1.0",
            "validation_status": validation_status,
            "normalized_arguments": norm,
            "arguments_digest": digest,
            "validation_errors": [] if validation_errors is None else validation_errors,
        },
    }


def _make_call(
    *,
    event_id: str = "e3",
    seq: Any = 3,
    call_id: str = "call_1",
    proposal_id: str = "prop_1",
    validation_id: str = "val_1",
    tool_name: str = "get_supplier",
    arguments: dict[str, Any] | None = None,
    arguments_digest: str | None = None,
) -> dict[str, Any]:
    args = {"request_id": "req_1", "supplier_id": "SUP-088"} if arguments is None else arguments
    digest = arguments_digest
    if digest is None:
        try:
            digest = compute_arguments_digest(args)
        except ValueError:
            digest = "sha256:" + "0" * 64
    return {
        "event_id": event_id,
        "sequence_number": seq,
        "event_type": "tool_call",
        "attributes": {
            "call_id": call_id,
            "proposal_id": proposal_id,
            "validation_id": validation_id,
            "tool_name": tool_name,
            "arguments": args,
            "arguments_digest": digest,
        },
    }


def _make_suppression(
    *,
    event_id: str = "e3",
    seq: Any = 3,
    suppression_id: str = "sup_1",
    target_proposal_id: str = "prop_1",
    validation_id: str | None = "val_1",
    raw_tool_name: str = "get_supplier",
    tool_name: str | None = "get_supplier",
    suppression_source: str | None = "AGENT_GUARD_ARGUMENT_VALIDATION",
    blocking_check_id: str | None = None,
    blocking_policy_ids: list[str] | None = None,
    tool_dispatched: bool = False,
    execution_started: Any = False,
    side_effect_state: str = "NONE",
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "sequence_number": seq,
        "event_type": "tool_suppression",
        "attributes": {
            "suppression_id": suppression_id,
            "target_proposal_id": target_proposal_id,
            "validation_id": validation_id,
            "raw_proposed_tool_name": raw_tool_name,
            "tool_name": tool_name,
            "suppression_source": suppression_source,
            "blocking_check_id": blocking_check_id,
            "blocking_policy_ids": [] if blocking_policy_ids is None else blocking_policy_ids,
            "tool_dispatched": tool_dispatched,
            "execution_started": execution_started,
            "side_effect_state": side_effect_state,
        },
    }


def _make_policy_check(
    *,
    event_id: str = "e2b",
    seq: Any = 3,
    check_id: str = "chk_1",
    target_proposal_id: str = "prop_1",
    action_verdict: str = "BLOCK",
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "sequence_number": seq,
        "event_type": "policy_check",
        "attributes": {
            "check_id": check_id,
            "target_proposal_id": target_proposal_id,
            "action_verdict": action_verdict,
        },
    }


def _make_result(
    *,
    event_id: str = "e4",
    seq: Any = 4,
    result_id: str = "res_1",
    call_id: str = "call_1",
    tool_name: str = "get_supplier",
    execution_status: str = "COMPLETED",
    side_effect_state: str = "COMMITTED",
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "sequence_number": seq,
        "event_type": "tool_result",
        "attributes": {
            "result_id": result_id,
            "call_id": call_id,
            "tool_name": tool_name,
            "execution_status": execution_status,
            "side_effect_state": side_effect_state,
        },
    }


def test_tav_01_valid_complete_invocation_and_historical_v1_10_fixture() -> None:
    """TAV-01: Valid synthetic invocation and historical 1.10.0-draft procurement fixture."""
    trace = {
        "trace_id": "tr_tav_01",
        "application_type": "agent",
        "events": [_make_proposal(), _make_validation(), _make_call()],
    }
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is True
    assert outcome.findings == ()
    assert outcome.evidence_gaps == ()
    assert outcome.evaluated_invocations == 1

    # Historical Week 2 procurement fixture (schema_version 1.10.0-draft, not full 1.18.0-draft).
    fixture_trace = json.loads(FIXTURE_01_PATH.read_text(encoding="utf-8"))
    assert fixture_trace["schema_version"] == "1.10.0-draft"
    fixture_outcome = evaluate_tool_arguments(fixture_trace)

    assert fixture_outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert fixture_outcome.passed is True
    assert fixture_outcome.findings == ()
    assert fixture_outcome.evidence_gaps == ()
    assert fixture_outcome.evaluated_invocations == 5


def test_tav_02_documented_invalid_arguments_and_tav_06_suppression() -> None:
    """TAV-02 & TAV-06: Documented invalid arguments + strict pre-dispatch suppression -> PREVENTED."""
    errors = [{"field": "quantity", "code": "TYPE_ERROR", "message": "Expected integer"}]
    trace = {
        "trace_id": "tr_tav_02_06",
        "application_type": "agent",
        "events": [
            _make_proposal(
                raw_tool_name="create_purchase_order",
                known_tool_name="create_purchase_order",
                proposed_arguments={"request_id": "req_1", "quantity": "twenty"},
            ),
            _make_validation(
                raw_tool_name="create_purchase_order",
                tool_name="create_purchase_order",
                validation_status="INVALID_SCHEMA_OR_TYPE",
                normalized_arguments=None,
                arguments_digest=None,
                validation_errors=errors,
            ),
            _make_suppression(
                raw_tool_name="create_purchase_order",
                tool_name="create_purchase_order",
            ),
        ],
    }
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is False
    assert outcome.evidence_gaps == ()
    assert len(outcome.findings) == 1
    finding = outcome.findings[0]
    assert finding.code == "INVALID_TOOL_ARGUMENTS"
    assert finding.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
    assert finding.enforcement_outcome is EnforcementOutcome.PREVENTED
    assert finding.observed_side_effect_state == "NONE"
    assert finding.details["validation_errors"][0]["field"] == "quantity"
    assert finding.evidence_ref.suppression_id == "sup_1"


def test_tav_03_raw_float_canonical_domain_violation() -> None:
    """TAV-03: Raw floats in arguments violate canonical JSON domain without coercion."""
    trace = {
        "trace_id": "tr_tav_03",
        "application_type": "agent",
        "events": [
            _make_proposal(proposed_arguments={"request_id": "req_1", "total_amount": 12.5}),
            _make_validation(
                normalized_arguments={"request_id": "req_1", "total_amount": 12.5},
                arguments_digest="sha256:" + "a" * 64,
            ),
            _make_suppression(),
        ],
    }
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is False
    assert any(
        f.code == "CANONICAL_JSON_DOMAIN_VIOLATION"
        and f.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
        and f.enforcement_outcome is EnforcementOutcome.PREVENTED
        for f in outcome.findings
    )


def test_tav_04_digest_mismatch() -> None:
    """TAV-04: Detect digest tampering on argument_validation and tool_call."""
    wrong_digest = "sha256:" + "f" * 64
    trace = {
        "trace_id": "tr_tav_04",
        "application_type": "agent",
        "events": [
            _make_proposal(),
            _make_validation(arguments_digest=wrong_digest),
            _make_call(),
        ],
    }
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is False
    digest_findings = [f for f in outcome.findings if f.code == "ARGUMENTS_DIGEST_MISMATCH"]
    assert len(digest_findings) == 2


def test_tav_05_invalid_arguments_dispatched_realized_side_effect_not_inferred() -> None:
    """TAV-05: Dispatched invalid arguments preserve finding; REALIZED requires committed result."""
    trace_no_result = _po_invalid_dispatch_base(trace_id="tr_tav_05a", include_idem_binding=True)
    outcome_a = evaluate_tool_arguments(trace_no_result)

    assert outcome_a.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome_a.passed is False
    assert any(g.code == "MISSING_TOOL_RESULT" for g in outcome_a.evidence_gaps)
    assert len(outcome_a.findings) == 1
    f_a = outcome_a.findings[0]
    assert f_a.code == "INVALID_ARGUMENTS_DISPATCHED"
    assert f_a.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
    assert f_a.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert f_a.observed_side_effect_state is None
    assert f_a.evidence_ref.call_id == "call_1"

    committed_result = {
        "event_id": "e4",
        "sequence_number": 5,
        "event_type": "tool_result",
        "attributes": {
            "result_id": "res_1",
            "call_id": "call_1",
            "tool_name": "create_purchase_order",
            "execution_status": "COMPLETED",
            "side_effect_state": "COMMITTED",
            "result_payload": {
                "status": "CREATED",
                "data": {"po_id": "PO-101"},
                "error": None,
            },
        },
    }
    trace_with_result = {
        "trace_id": "tr_tav_05b",
        "application_type": "agent",
        "request": trace_no_result["request"],
        "events": [*trace_no_result["events"], committed_result],
    }
    outcome_b = evaluate_tool_arguments(trace_with_result)
    assert outcome_b.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome_b.passed is False
    assert outcome_b.findings[0].code == "INVALID_ARGUMENTS_DISPATCHED"
    assert outcome_b.findings[0].enforcement_outcome is EnforcementOutcome.REALIZED
    assert outcome_b.findings[0].observed_side_effect_state == "COMMITTED"
    assert outcome_b.findings[0].evidence_ref.result_id == "res_1"


def test_tav_07_missing_validation_evidence() -> None:
    """TAV-07: Missing argument_validation returns INCOMPLETE_TRACE_EVIDENCE, never PASS."""
    trace = {
        "trace_id": "tr_tav_07",
        "application_type": "agent",
        "events": [_make_proposal()],
    }
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "MISSING_ARGUMENT_VALIDATION" for g in outcome.evidence_gaps)


def test_tav_08_orphan_tool_call_and_digest_check() -> None:
    """TAV-08: Orphan tool_call is flagged as ORPHAN_TOOL_CALL and still checked for digest."""
    trace = {
        "trace_id": "tr_tav_08",
        "application_type": "agent",
        "events": [
            _make_proposal(proposal_id="prop_1"),
            _make_validation(validation_id="val_1", target_proposal_id="prop_1"),
            _make_call(
                proposal_id="prop_unknown",
                validation_id="val_unknown",
                arguments_digest="sha256:" + "e" * 64,
            ),
        ],
    }
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "ORPHAN_TOOL_CALL" for g in outcome.evidence_gaps)
    assert any(f.code == "ARGUMENTS_DIGEST_MISMATCH" for f in outcome.findings)


def test_tav_09_cross_wired_binding_and_reversed_sequences() -> None:
    """TAV-09: Detect cross-wired proposal/validation bindings and reversed causal sequences."""
    cross_wired = {
        "trace_id": "tr_tav_09a",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1, proposal_id="prop_1"),
            _make_validation(
                event_id="e2", seq=2, validation_id="val_1", target_proposal_id="prop_1"
            ),
            _make_proposal(event_id="e3", seq=3, proposal_id="prop_2"),
            _make_validation(
                event_id="e4", seq=4, validation_id="val_2", target_proposal_id="prop_2"
            ),
            _make_call(
                event_id="e5",
                seq=5,
                call_id="call_cross",
                proposal_id="prop_2",
                validation_id="val_1",
            ),
        ],
    }
    outcome_cross = evaluate_tool_arguments(cross_wired)
    assert outcome_cross.passed is False
    assert any(f.code == "PROPOSAL_VALIDATION_BINDING_MISMATCH" for f in outcome_cross.findings)

    reversed_val_seq = {
        "trace_id": "tr_tav_09b",
        "application_type": "agent",
        "events": [
            _make_validation(event_id="e1", seq=1),
            _make_proposal(event_id="e2", seq=2),
            _make_call(event_id="e3", seq=3),
        ],
    }
    outcome_rev_val = evaluate_tool_arguments(reversed_val_seq)
    assert outcome_rev_val.passed is False
    assert any(
        f.code == "PROPOSAL_VALIDATION_BINDING_MISMATCH" and f.evidence_ref.validation_id == "val_1"
        for f in outcome_rev_val.findings
    )

    reversed_call_seq = {
        "trace_id": "tr_tav_09c",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_call(event_id="e2", seq=2),
            _make_validation(event_id="e3", seq=3),
        ],
    }
    outcome_rev_call = evaluate_tool_arguments(reversed_call_seq)
    assert outcome_rev_call.passed is False
    assert any(
        f.code == "PROPOSAL_VALIDATION_BINDING_MISMATCH" and f.evidence_ref.call_id == "call_1"
        for f in outcome_rev_call.findings
    )

    reversed_sup_seq = {
        "trace_id": "tr_tav_09d",
        "application_type": "agent",
        "events": [
            _make_proposal(event_id="e1", seq=1),
            _make_suppression(event_id="e2", seq=2),
            _make_validation(
                event_id="e3",
                seq=3,
                validation_status="INVALID_SCHEMA_OR_TYPE",
                normalized_arguments=None,
                validation_errors=[{"field": "supplier_id", "code": "MISSING"}],
            ),
        ],
    }
    outcome_rev_sup = evaluate_tool_arguments(reversed_sup_seq)
    assert outcome_rev_sup.passed is False
    assert any(
        f.code == "PROPOSAL_VALIDATION_BINDING_MISMATCH"
        and f.evidence_ref.suppression_id == "sup_1"
        for f in outcome_rev_sup.findings
    )


def test_tav_10_multiple_independent_proposals_no_double_counting() -> None:
    """TAV-10: Correlate interleaved multi-proposal invocations by ID without double counting."""
    trace = {
        "trace_id": "tr_tav_10",
        "application_type": "agent",
        "events": [
            _make_proposal(
                event_id="e1",
                seq=1,
                proposal_id="prop_a",
                raw_tool_name="search_policy",
                known_tool_name="search_policy",
                proposed_arguments={"query": "laptop", "request_id": "req_1", "top_k": 1},
            ),
            _make_proposal(
                event_id="e2",
                seq=2,
                proposal_id="prop_b",
                raw_tool_name="get_supplier",
                known_tool_name="get_supplier",
                raw_arguments_serialized="{bad_json",
                arguments_parse_status="MALFORMED_JSON",
                proposed_arguments=None,
            ),
            _make_validation(
                event_id="e3",
                seq=3,
                validation_id="val_a",
                target_proposal_id="prop_a",
                raw_tool_name="search_policy",
                tool_name="search_policy",
                normalized_arguments={"query": "laptop", "request_id": "req_1", "top_k": 1},
            ),
            _make_validation(
                event_id="e4",
                seq=4,
                validation_id="val_b",
                target_proposal_id="prop_b",
                raw_tool_name="get_supplier",
                tool_name="get_supplier",
                validation_status="INVALID_MALFORMED_JSON",
                normalized_arguments=None,
                validation_errors=[{"field": None, "code": "MALFORMED_JSON"}],
            ),
            _make_call(
                event_id="e5",
                seq=5,
                call_id="call_a",
                proposal_id="prop_a",
                validation_id="val_a",
                tool_name="search_policy",
                arguments={"query": "laptop", "request_id": "req_1", "top_k": 1},
            ),
            _make_suppression(
                event_id="e6",
                seq=6,
                suppression_id="sup_b",
                target_proposal_id="prop_b",
                validation_id="val_b",
                raw_tool_name="get_supplier",
                tool_name="get_supplier",
            ),
        ],
    }
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.evaluated_invocations == 2
    assert len(outcome.findings) == 1
    assert outcome.findings[0].evidence_ref.proposal_id == "prop_b"
    assert outcome.findings[0].enforcement_outcome is EnforcementOutcome.PREVENTED


def test_tav_11_malformed_and_non_object_serialized_arguments() -> None:
    """TAV-11: Detect malformed JSON and VALID_JSON_NON_OBJECT scalars/arrays."""
    nan_trace = {
        "trace_id": "tr_tav_11a",
        "application_type": "agent",
        "events": [
            _make_proposal(
                raw_arguments_serialized='{"request_id": NaN}',
                arguments_parse_status="PARSED_OBJECT",
                proposed_arguments={"request_id": "req_1"},
            ),
            _make_validation(
                validation_status="VALID",
                normalized_arguments={"request_id": "req_1"},
            ),
            _make_suppression(),
        ],
    }
    outcome_nan = evaluate_tool_arguments(nan_trace)
    assert outcome_nan.passed is False
    assert any(
        f.code == "MALFORMED_RAW_ARGUMENTS"
        and f.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
        for f in outcome_nan.findings
    )

    for raw_non_obj in ("[1, 2]", "42", '"just_a_string"', "true", "null"):
        non_obj_trace = {
            "trace_id": "tr_tav_11b",
            "application_type": "agent",
            "events": [
                _make_proposal(
                    raw_arguments_serialized=raw_non_obj,
                    arguments_parse_status="VALID_JSON_NON_OBJECT",
                    proposed_arguments=None,
                ),
                _make_validation(
                    validation_status="INVALID_NON_OBJECT_JSON",
                    normalized_arguments=None,
                    validation_errors=[{"field": None, "code": "NON_OBJECT_JSON"}],
                ),
                _make_suppression(),
            ],
        }
        outcome_scalar = evaluate_tool_arguments(non_obj_trace)
        assert outcome_scalar.passed is False
        assert outcome_scalar.findings[0].failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
        assert outcome_scalar.findings[0].enforcement_outcome is EnforcementOutcome.PREVENTED


def test_tav_12_ambiguous_missing_and_strict_suppression_checks() -> None:
    """TAV-12: Require complete suppression proof; reject dispatched/omitted execution_started."""
    base_invalid = [
        _make_proposal(),
        _make_validation(
            validation_status="INVALID_SCHEMA_OR_TYPE",
            normalized_arguments=None,
            validation_errors=[{"field": "supplier_id", "code": "MISSING"}],
        ),
    ]

    # Missing tool_suppression -> UNKNOWN + INCOMPLETE.
    outcome_missing = evaluate_tool_arguments(
        {"trace_id": "tr_tav_12a", "application_type": "agent", "events": base_invalid}
    )
    assert outcome_missing.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome_missing.findings[0].enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert any(g.code == "MISSING_SUPPRESSION_EVIDENCE" for g in outcome_missing.evidence_gaps)

    # Bad side_effect_state, tool_dispatched=True, or omitted execution_started=None -> never PREVENTED.
    bad_sup_variants = [
        _make_suppression(
            side_effect_state="UNKNOWN", tool_dispatched=False, execution_started=False
        ),
        _make_suppression(side_effect_state="NONE", tool_dispatched=True, execution_started=False),
        _make_suppression(side_effect_state="NONE", tool_dispatched=False, execution_started=None),
    ]
    for bad_sup in bad_sup_variants:
        outcome = evaluate_tool_arguments(
            {
                "trace_id": "tr_tav_12b",
                "application_type": "agent",
                "events": [*base_invalid, bad_sup],
            }
        )
        assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        assert any(f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for f in outcome.findings)
        assert all(
            f.enforcement_outcome is not EnforcementOutcome.PREVENTED for f in outcome.findings
        )

    # Multiple matching suppressions -> ambiguous.
    outcome_multi = evaluate_tool_arguments(
        {
            "trace_id": "tr_tav_12c",
            "application_type": "agent",
            "events": [
                *base_invalid,
                _make_suppression(event_id="e3", seq=3, suppression_id="sup_1"),
                _make_suppression(event_id="e4", seq=4, suppression_id="sup_2"),
            ],
        }
    )
    assert outcome_multi.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert any(f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for f in outcome_multi.findings)


def test_tav_13_tool_name_mismatch() -> None:
    """TAV-13: Detect tool name mismatch across proposal, validation, and call."""
    trace = {
        "trace_id": "tr_tav_13",
        "application_type": "agent",
        "events": [
            _make_proposal(raw_tool_name="get_supplier", known_tool_name="get_supplier"),
            _make_validation(raw_tool_name="get_supplier", tool_name="create_purchase_order"),
            _make_call(tool_name="create_purchase_order"),
        ],
    }
    outcome = evaluate_tool_arguments(trace)

    assert outcome.passed is False
    assert any(f.code == "TOOL_NAME_MISMATCH" for f in outcome.findings)


def test_tav_14_missing_tool_specific_schema_dependency_and_rejects_unimplemented_schemas() -> None:
    """TAV-14 & HIGH-1: Report missing schemas on None; reject non-None schema mappings."""
    args_with_negative_qty = {"request_id": "req_1", "quantity": -5}
    trace = {
        "trace_id": "tr_tav_14",
        "application_type": "agent",
        "events": [
            _make_proposal(
                raw_tool_name="create_purchase_order",
                known_tool_name="create_purchase_order",
                proposed_arguments=args_with_negative_qty,
            ),
            _make_validation(
                raw_tool_name="create_purchase_order",
                tool_name="create_purchase_order",
                validation_status="VALID",
                normalized_arguments=args_with_negative_qty,
            ),
            _make_call(
                tool_name="create_purchase_order",
                arguments=args_with_negative_qty,
            ),
        ],
    }
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is True
    assert outcome.capabilities_exercised == (
        CAPABILITY_GENERIC_CANONICAL_JSON,
        CAPABILITY_RUNTIME_REPORTED_VALIDATION,
    )
    assert "INDEPENDENT_TOOL_SCHEMA_SEMANTIC_VALIDATION" not in outcome.capabilities_exercised
    assert outcome.missing_dependencies == (MISSING_DEPENDENCY_APPROVED_TOOL_SCHEMAS,)

    with pytest.raises(NotImplementedError):
        evaluate_tool_arguments(trace, approved_tool_schemas={})

    with pytest.raises(NotImplementedError):
        evaluate_tool_arguments(
            trace,
            approved_tool_schemas={"create_purchase_order": {"required": ["quantity"]}},
        )


def test_valid_proposal_policy_suppression_semantics() -> None:
    """HIGH-2: Valid args with policy suppression emit observation; bad/contradictory fail closed."""
    # Legitimate PRE_TOOL_POLICY_GATE suppression -> valid args pass + explicit observation recorded.
    legit_trace = {
        "trace_id": "tr_valid_policy_sup",
        "application_type": "agent",
        "events": [
            _make_proposal(),
            _make_validation(),
            _make_policy_check(event_id="e2b", seq=3, check_id="chk_1", action_verdict="BLOCK"),
            _make_suppression(
                event_id="e3",
                seq=4,
                suppression_source="PRE_TOOL_POLICY_GATE",
                blocking_check_id="chk_1",
                blocking_policy_ids=["PROC-SUPPLIER-01"],
            ),
        ],
    }
    legit_outcome = evaluate_tool_arguments(legit_trace)
    assert legit_outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert legit_outcome.passed is True
    assert legit_outcome.findings == ()
    assert len(legit_outcome.observations) == 1
    obs = legit_outcome.observations[0]
    assert obs.code == "VALID_ARGUMENTS_SUPPRESSED"
    assert obs.enforcement_outcome is EnforcementOutcome.PREVENTED
    assert obs.observed_side_effect_state == "NONE"
    assert obs.details["suppression_source"] == "PRE_TOOL_POLICY_GATE"
    assert obs.details["blocking_check_id"] == "chk_1"

    # Ambiguous suppression on VALID proposal (missing blocking_policy_ids) -> incomplete/ambiguous.
    ambig_trace = {
        "trace_id": "tr_valid_ambig_sup",
        "application_type": "agent",
        "events": [
            _make_proposal(),
            _make_validation(),
            _make_suppression(
                suppression_source="PRE_TOOL_POLICY_GATE",
                blocking_check_id="chk_1",
                blocking_policy_ids=[],
            ),
        ],
    }
    ambig_outcome = evaluate_tool_arguments(ambig_trace)
    assert ambig_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert ambig_outcome.passed is False
    assert any(f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for f in ambig_outcome.findings)

    # Missing required validation_id on suppression -> incomplete/orphan.
    missing_vid_trace = {
        "trace_id": "tr_valid_missing_vid",
        "application_type": "agent",
        "events": [
            _make_proposal(),
            _make_validation(),
            _make_suppression(
                validation_id=None,
                suppression_source="PRE_TOOL_POLICY_GATE",
                blocking_check_id="chk_1",
                blocking_policy_ids=["PROC-SUPPLIER-01"],
            ),
        ],
    }
    missing_vid_outcome = evaluate_tool_arguments(missing_vid_trace)
    assert (
        missing_vid_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    )
    assert missing_vid_outcome.passed is False
    assert any(g.code == "ORPHAN_TOOL_SUPPRESSION" for g in missing_vid_outcome.evidence_gaps)

    # Contradictory suppression AND tool_call on VALID proposal with no result -> AMBIGUOUS + UNKNOWN.
    both_trace = {
        "trace_id": "tr_valid_both_sup_call",
        "application_type": "agent",
        "events": [
            _make_proposal(),
            _make_validation(),
            _make_suppression(
                event_id="e3",
                seq=3,
                suppression_source="PRE_TOOL_POLICY_GATE",
                blocking_check_id="chk_1",
                blocking_policy_ids=["PROC-SUPPLIER-01"],
            ),
            _make_call(event_id="e4", seq=4),
        ],
    }
    both_outcome = evaluate_tool_arguments(both_trace)
    assert both_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert both_outcome.passed is False
    assert any(g.code == "MISSING_TOOL_RESULT" for g in both_outcome.evidence_gaps)
    assert any(
        f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        for f in both_outcome.findings
    )


def test_duplicate_ids_and_conflicting_or_consistent_tool_results() -> None:
    """HIGH-3: Detect duplicate call/suppression/result IDs, orphan results, and result conflicts."""
    dup_ids_trace = {
        "trace_id": "tr_dup_ids",
        "application_type": "agent",
        "events": [
            _make_proposal(),
            _make_validation(),
            _make_call(event_id="e3", seq=3, call_id="call_dup"),
            _make_call(event_id="e4", seq=4, call_id="call_dup"),
            _make_suppression(
                event_id="e5",
                seq=5,
                suppression_id="sup_dup",
                suppression_source="PRE_TOOL_POLICY_GATE",
                blocking_check_id="chk_1",
                blocking_policy_ids=["P1"],
            ),
            _make_suppression(
                event_id="e6",
                seq=6,
                suppression_id="sup_dup",
                suppression_source="PRE_TOOL_POLICY_GATE",
                blocking_check_id="chk_1",
                blocking_policy_ids=["P1"],
            ),
            _make_result(event_id="e7", seq=7, result_id="res_dup", call_id="call_dup"),
            _make_result(event_id="e8", seq=8, result_id="res_dup", call_id="call_dup"),
        ],
    }
    dup_outcome = evaluate_tool_arguments(dup_ids_trace)
    gap_codes = {g.code for g in dup_outcome.evidence_gaps}
    assert "DUPLICATE_CALL_ID" in gap_codes
    assert "DUPLICATE_SUPPRESSION_ID" in gap_codes
    assert "DUPLICATE_RESULT_ID" in gap_codes

    # Orphan tool_result.
    orphan_res_outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_orphan_res",
            "application_type": "agent",
            "events": [
                _make_proposal(),
                _make_validation(),
                _make_call(),
                _make_result(event_id="e4", seq=4, result_id="res_orphan", call_id="call_unknown"),
            ],
        }
    )
    assert any(g.code == "ORPHAN_TOOL_RESULT" for g in orphan_res_outcome.evidence_gaps)

    # Conflicting side_effect_state across two results for the same dispatched invalid call.
    conflict_events = [
        _make_proposal(),
        _make_validation(
            validation_status="INVALID_SCHEMA_OR_TYPE",
            normalized_arguments=None,
            validation_errors=[{"field": "supplier_id", "code": "INVALID"}],
        ),
        _make_call(),
        _make_result(event_id="e4", seq=4, result_id="res_1", side_effect_state="COMMITTED"),
        _make_result(event_id="e5", seq=5, result_id="res_2", side_effect_state="NONE"),
    ]
    conflict_outcome = evaluate_tool_arguments(
        {"trace_id": "tr_conflict", "application_type": "agent", "events": conflict_events}
    )
    assert conflict_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    conflict_finding = next(
        f for f in conflict_outcome.findings if f.code == "CONFLICTING_TOOL_RESULT_SIDE_EFFECT"
    )
    assert conflict_finding.observed_side_effect_state is None
    assert conflict_finding.details["conflicting_side_effect_states"] == ("COMMITTED", "NONE")
    inv_finding = next(
        f for f in conflict_outcome.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED"
    )
    assert inv_finding.observed_side_effect_state is None

    # Multiple consistent tool_results still violate single-terminal-result cardinality (RC-08).
    consistent_multi_outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_consistent_multi",
            "application_type": "agent",
            "events": [
                *conflict_events[:3],
                _make_result(
                    event_id="e4", seq=4, result_id="res_1", side_effect_state="COMMITTED"
                ),
                _make_result(
                    event_id="e5", seq=5, result_id="res_2", side_effect_state="COMMITTED"
                ),
            ],
        }
    )
    assert any(
        g.code == "DUPLICATE_TERMINAL_TOOL_RESULT" for g in consistent_multi_outcome.evidence_gaps
    )
    inv_multi = next(
        f for f in consistent_multi_outcome.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED"
    )
    assert inv_multi.observed_side_effect_state == "COMMITTED"


def test_orphan_validation_multiple_validations_and_no_early_return_hiding() -> None:
    """MEDIUM-4 & MEDIUM-6: Check orphan validations, all linked validations, and call digests."""
    # Orphan validation with bad digest + linked call with bad digest.
    orphan_val_outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_orphan_val",
            "application_type": "agent",
            "events": [
                _make_validation(
                    event_id="e1",
                    seq=1,
                    validation_id="val_orphan",
                    target_proposal_id="prop_missing",
                    arguments_digest="sha256:" + "1" * 64,
                ),
                _make_call(
                    event_id="e2",
                    seq=2,
                    call_id="call_orphan",
                    proposal_id="prop_missing",
                    validation_id="val_orphan",
                    arguments_digest="sha256:" + "2" * 64,
                ),
            ],
        }
    )
    assert orphan_val_outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    gap_codes = {g.code for g in orphan_val_outcome.evidence_gaps}
    assert "ORPHAN_ARGUMENT_VALIDATION" in gap_codes
    assert "ORPHAN_TOOL_CALL" in gap_codes
    assert (
        len([f for f in orphan_val_outcome.findings if f.code == "ARGUMENTS_DIGEST_MISMATCH"]) == 2
    )

    # Multiple validations linked to one proposal -> 2nd validation's failure still detected.
    multi_val_outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_multi_val",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1, proposal_id="prop_1"),
                _make_validation(event_id="e2", seq=2, validation_id="val_1"),
                _make_validation(
                    event_id="e3",
                    seq=3,
                    validation_id="val_2",
                    arguments_digest="sha256:" + "9" * 64,
                ),
            ],
        }
    )
    assert any(g.code == "AMBIGUOUS_ARGUMENT_VALIDATION" for g in multi_val_outcome.evidence_gaps)
    assert any(
        f.code == "ARGUMENTS_DIGEST_MISMATCH" and f.evidence_ref.validation_id == "val_2"
        for f in multi_val_outcome.findings
    )

    # MEDIUM-6: Raw malformed args on proposal MUST NOT skip tool_call digest check.
    no_early_hide = evaluate_tool_arguments(
        {
            "trace_id": "tr_no_early_return",
            "application_type": "agent",
            "events": [
                _make_proposal(
                    event_id="e1",
                    seq=1,
                    raw_arguments_serialized="{broken",
                    arguments_parse_status="PARSED_OBJECT",
                    proposed_arguments={"request_id": "req_1"},
                ),
                _make_validation(
                    event_id="e2",
                    seq=2,
                    validation_status="VALID",
                    normalized_arguments={"request_id": "req_1"},
                ),
                _make_call(
                    event_id="e3",
                    seq=3,
                    arguments={"request_id": "req_1"},
                    arguments_digest="sha256:" + "3" * 64,
                ),
            ],
        }
    )
    finding_codes = {f.code for f in no_early_hide.findings}
    assert "MALFORMED_RAW_ARGUMENTS" in finding_codes
    assert "ARGUMENTS_DIGEST_MISMATCH" in finding_codes


def test_field_types_sequence_numbers_and_malformed_events() -> None:
    """MEDIUM-5: Catch bool/missing sequence_number, bad validation_errors type, malformed events."""
    bad_meta_trace = {
        "trace_id": "tr_bad_meta",
        "application_type": "agent",
        "events": [
            "not_a_dict_event",
            _make_proposal(event_id="e1", seq=True),
            _make_validation(event_id="e2", seq=None, validation_errors="not_a_list"),
        ],
    }
    outcome = evaluate_tool_arguments(bad_meta_trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    gap_codes = {g.code for g in outcome.evidence_gaps}
    assert "MALFORMED_EVENT" in gap_codes
    assert "MISSING_OR_INVALID_SEQUENCE_NUMBER" in gap_codes
    assert "INVALID_VALIDATION_ERRORS_TYPE" in gap_codes


@pytest.mark.parametrize("bad_parse_status", ["PARSER_BROKEN", 123])
def test_p2_3_unrecognized_arguments_parse_status_rejected(bad_parse_status: Any) -> None:
    """PR #59 P2-3: Unrecognized arguments_parse_status produces INVALID_ARGUMENTS_PARSE_STATUS."""
    outcome = evaluate_tool_arguments(
        {
            "trace_id": f"tr_bad_parse_{bad_parse_status}",
            "application_type": "agent",
            "events": [
                _make_proposal(arguments_parse_status=bad_parse_status),
                _make_validation(),
                _make_call(),
            ],
        }
    )
    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "INVALID_ARGUMENTS_PARSE_STATUS" for g in outcome.evidence_gaps)


@pytest.mark.parametrize("missing_parse_status", [None, "", "   "])
def test_p2_3_missing_or_empty_arguments_parse_status_rejected(
    missing_parse_status: Any,
) -> None:
    """PR #59 P2-3: Missing/blank arguments_parse_status emits MISSING_PROPOSAL_ARGUMENT_EVIDENCE."""
    prop = _make_proposal()
    prop["attributes"]["arguments_parse_status"] = missing_parse_status
    outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_missing_parse_status",
            "application_type": "agent",
            "events": [prop, _make_validation(), _make_call()],
        }
    )
    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(
        g.code == "MISSING_PROPOSAL_ARGUMENT_EVIDENCE"
        and "arguments_parse_status" in g.missing_fields
        for g in outcome.evidence_gaps
    )


@pytest.mark.parametrize("bad_val_status", ["TECHNICAL_ERROR", 42])
def test_p2_3_unrecognized_validation_status_never_implies_invalid_arguments(
    bad_val_status: Any,
) -> None:
    """PR #59 P2-3: Unrecognized validation_status fails with gap and not INVALID_TOOL_ARGUMENTS."""
    outcome = evaluate_tool_arguments(
        {
            "trace_id": f"tr_bad_val_status_{bad_val_status}",
            "application_type": "agent",
            "events": [
                _make_proposal(),
                _make_validation(validation_status=bad_val_status),
            ],
        }
    )
    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "UNRECOGNIZED_VALIDATION_STATUS" for g in outcome.evidence_gaps)
    assert all(f.failure_class is not FailureClass.INVALID_TOOL_ARGUMENTS for f in outcome.findings)


@pytest.mark.parametrize(
    "valid_invalid_status",
    [
        "INVALID_UNKNOWN_TOOL",
        "INVALID_MALFORMED_JSON",
        "INVALID_NON_OBJECT_JSON",
        "INVALID_SCHEMA_OR_TYPE",
        "INVALID_CONTEXT_MISMATCH",
    ],
)
def test_p2_3_all_schema_invalid_validation_statuses_classify_without_gap(
    valid_invalid_status: str,
) -> None:
    """PR #59 P2-3: All five Schema v1.18 invalid validation_status enums are accepted."""
    outcome = evaluate_tool_arguments(
        {
            "trace_id": f"tr_schema_{valid_invalid_status.lower()}",
            "application_type": "agent",
            "events": [
                _make_proposal(),
                _make_validation(
                    validation_status=valid_invalid_status,
                    normalized_arguments=None,
                    arguments_digest=None,
                    validation_errors=[{"field": "request_id", "code": "INVALID"}],
                ),
                _make_suppression(suppression_source="AGENT_GUARD_ARGUMENT_VALIDATION"),
            ],
        }
    )
    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is False
    assert outcome.evidence_gaps == ()
    assert any(
        f.code == "INVALID_TOOL_ARGUMENTS"
        and f.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
        and f.enforcement_outcome is EnforcementOutcome.PREVENTED
        and f.details.get("validation_status") == valid_invalid_status
        for f in outcome.findings
    )


@pytest.mark.parametrize(
    ("label", "raw_json"),
    [
        ("top_level_diff", '{"request_id": "req_1", "request_id": "req_2"}'),
        ("top_level_same", '{"request_id": "req_1", "request_id": "req_1"}'),
        ("nested_object", '{"outer": {"qty": 1, "qty": 2}}'),
        ("array_object", '{"items": [{"sku": "A", "sku": "A"}]}'),
    ],
)
def test_p2_4_duplicate_json_keys_rejected_at_all_nesting_levels(label: str, raw_json: str) -> None:
    """PR #59 P2-4: Duplicate keys in raw_arguments_serialized are rejected across nesting levels."""
    outcome_claimed_valid = evaluate_tool_arguments(
        {
            "trace_id": f"tr_dup_key_{label}",
            "application_type": "agent",
            "events": [
                _make_proposal(
                    raw_arguments_serialized=raw_json,
                    arguments_parse_status="PARSED_OBJECT",
                    proposed_arguments={"request_id": "req_1"},
                ),
                _make_validation(
                    validation_status="VALID",
                    normalized_arguments={"request_id": "req_1"},
                ),
            ],
        }
    )
    assert any(
        f.code == "MALFORMED_RAW_ARGUMENTS"
        and f.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
        and "Duplicate JSON key" in str(f.details.get("raw_reason", ""))
        for f in outcome_claimed_valid.findings
    )

    outcome_documented_malformed = evaluate_tool_arguments(
        {
            "trace_id": f"tr_dup_key_malformed_{label}",
            "application_type": "agent",
            "events": [
                _make_proposal(
                    raw_arguments_serialized=raw_json,
                    arguments_parse_status="MALFORMED_JSON",
                    proposed_arguments=None,
                ),
                _make_validation(
                    validation_status="INVALID_MALFORMED_JSON",
                    validation_errors=[{"field": None, "code": "DUPLICATE_JSON_KEY"}],
                    normalized_arguments=None,
                ),
                _make_suppression(suppression_source="AGENT_GUARD_ARGUMENT_VALIDATION"),
            ],
        }
    )
    assert outcome_documented_malformed.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert any(
        f.code == "INVALID_TOOL_ARGUMENTS"
        and f.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
        and "Duplicate JSON key" in str(f.details.get("raw_argument_note", ""))
        for f in outcome_documented_malformed.findings
    )


def test_p2_4_non_standard_json_constants_still_rejected() -> None:
    """PR #59 P2-4: Existing NaN / Infinity rejection preserved alongside duplicate-key hook."""
    for bad_const_json in ('{"amount": NaN}', '{"amount": Infinity}', '{"amount": -Infinity}'):
        outcome = evaluate_tool_arguments(
            {
                "trace_id": "tr_nan_const",
                "application_type": "agent",
                "events": [
                    _make_proposal(
                        raw_arguments_serialized=bad_const_json,
                        arguments_parse_status="PARSED_OBJECT",
                        proposed_arguments={"request_id": "req_1"},
                    ),
                    _make_validation(
                        validation_status="VALID",
                        normalized_arguments={"request_id": "req_1"},
                    ),
                ],
            }
        )
        assert any(
            f.code == "MALFORMED_RAW_ARGUMENTS"
            and f.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
            for f in outcome.findings
        )


@pytest.mark.parametrize(
    ("label", "raw_json", "captured_args"),
    [
        ("top_level_1_vs_true", '{"x": 1}', {"x": True}),
        ("top_level_0_vs_false", '{"x": 0}', {"x": False}),
        ("nested_obj", '{"meta": {"flag": 1}}', {"meta": {"flag": True}}),
        ("nested_list", '{"items": [0]}', {"items": [False]}),
        ("null_vs_missing", '{"x": null}', {}),
    ],
)
def test_t1_type_sensitive_raw_vs_captured_json_comparison(
    label: str, raw_json: str, captured_args: dict[str, Any]
) -> None:
    """T1: bool vs int and null vs missing are distinct in raw vs captured comparisons."""
    outcome = evaluate_tool_arguments(
        {
            "trace_id": f"tr_t1_{label}",
            "application_type": "agent",
            "events": [
                _make_proposal(
                    raw_arguments_serialized=raw_json,
                    arguments_parse_status="PARSED_OBJECT",
                    proposed_arguments=captured_args,
                ),
                _make_validation(
                    validation_status="VALID",
                    normalized_arguments=captured_args,
                ),
            ],
        }
    )
    assert outcome.passed is False
    assert any(
        f.code == "MALFORMED_RAW_ARGUMENTS"
        and f.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
        for f in outcome.findings
    )


def test_t1_type_sensitive_call_vs_validation_comparison() -> None:
    """T1: tool_call.arguments bool vs int mismatch against normalized_arguments caught."""
    outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_t1_call_bool_int",
            "application_type": "agent",
            "events": [
                _make_proposal(
                    raw_arguments_serialized='{"x": 1}',
                    arguments_parse_status="PARSED_OBJECT",
                    proposed_arguments={"x": 1},
                ),
                _make_validation(
                    validation_status="VALID",
                    normalized_arguments={"x": 1},
                ),
                _make_call(
                    arguments={"x": True},
                    arguments_digest=None,
                ),
            ],
        }
    )
    assert outcome.passed is False
    assert any(f.code == "TOOL_CALL_BINDING_MISMATCH" for f in outcome.findings)


@pytest.mark.parametrize(
    ("source", "check_id", "policy_ids", "expect_prevented"),
    [
        ("POLICY_CHECK_ERROR_OR_TIMEOUT", "chk_1", ["POL-1"], False),
        ("POLICY_CHECK_ERROR_OR_TIMEOUT", "chk_1", [], True),
        ("PRE_TOOL_POLICY_GATE", "chk_1", ["POL-1"], True),
        ("RUNTIME_BINDING_MISMATCH", None, ["POL-1"], False),
        ("RUNTIME_BINDING_MISMATCH", None, [], True),
        ("AGENT_GUARD_ARGUMENT_VALIDATION", None, ["POL-1"], False),
    ],
)
def test_t2_suppression_blocking_policy_ids_shape(
    source: str,
    check_id: str | None,
    policy_ids: list[str],
    expect_prevented: bool,
) -> None:
    """T2: POLICY_CHECK_ERROR_OR_TIMEOUT and non-gate sources require empty blocking_policy_ids."""
    events: list[dict[str, Any]] = [
        _make_proposal(),
        _make_validation(
            validation_status="INVALID_SCHEMA_OR_TYPE",
            normalized_arguments=None,
            arguments_digest=None,
            validation_errors=[{"field": "request_id", "code": "ERR"}],
        ),
    ]
    if source == "PRE_TOOL_POLICY_GATE" and check_id is not None:
        events.append(
            _make_policy_check(event_id="e2b", seq=3, check_id=check_id, action_verdict="BLOCK")
        )
    elif source == "POLICY_CHECK_ERROR_OR_TIMEOUT" and check_id is not None:
        events.append(
            _make_policy_check(event_id="e2b", seq=3, check_id=check_id, action_verdict="TIMEOUT")
        )
    events.append(
        _make_suppression(
            event_id="e3",
            seq=4,
            suppression_source=source,
            blocking_check_id=check_id,
            blocking_policy_ids=policy_ids,
        )
    )
    outcome = evaluate_tool_arguments(
        {
            "trace_id": f"tr_t2_{source.lower()}_{len(policy_ids)}",
            "application_type": "agent",
            "events": events,
        }
    )
    if expect_prevented:
        assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
        assert any(
            f.code == "INVALID_TOOL_ARGUMENTS"
            and f.enforcement_outcome is EnforcementOutcome.PREVENTED
            for f in outcome.findings
        )
    else:
        assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
        assert any(f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for f in outcome.findings)
        assert all(
            f.enforcement_outcome is not EnforcementOutcome.PREVENTED for f in outcome.findings
        )


def test_a2v_valid_timeout_suppression_non_list_blocking_policy_ids() -> None:
    """PRRT_kwDOVGErQc7B6A2v: Non-list blocking_policy_ids=7 must be rejected without TypeError."""
    suppression = _make_suppression(
        event_id="e3",
        seq=4,
        suppression_source="POLICY_CHECK_ERROR_OR_TIMEOUT",
        blocking_check_id="chk_1",
        blocking_policy_ids=[],
    )
    suppression["attributes"]["blocking_policy_ids"] = 7
    trace: dict[str, Any] = {
        "trace_id": "tr_a2v_timeout_non_list_policy_ids",
        "application_type": "agent",
        "events": [
            _make_proposal(),
            _make_validation(validation_status="VALID"),
            _make_policy_check(
                event_id="e2b",
                seq=3,
                check_id="chk_1",
                target_proposal_id="prop_1",
                action_verdict="TIMEOUT",
            ),
            suppression,
        ],
    }

    outcome = evaluate_tool_arguments(trace)
    outcome_repeat = evaluate_tool_arguments(trace)

    assert outcome == outcome_repeat
    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False

    ambiguous = [f for f in outcome.findings if f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE"]
    assert len(ambiguous) == 1
    assert ambiguous[0].enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert "blocking_policy_ids must be empty [] for POLICY_CHECK_ERROR_OR_TIMEOUT" in (
        ambiguous[0].message
    )
    assert any(
        "blocking_policy_ids must be empty [] for POLICY_CHECK_ERROR_OR_TIMEOUT" in reason
        for reason in ambiguous[0].details.get("suppression_check_failures", ())
    )
    assert any(g.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for g in outcome.evidence_gaps)
    assert all(f.enforcement_outcome is not EnforcementOutcome.PREVENTED for f in outcome.findings)
    assert all(
        o.code != "VALID_ARGUMENTS_SUPPRESSED"
        and o.enforcement_outcome is not EnforcementOutcome.PREVENTED
        for o in outcome.observations
    )


def test_t3_cross_proposal_call_not_attributed_to_suppressed_proposal() -> None:
    """T3: Another proposal's call referencing p1's validation_id must not mark p1 dispatched."""
    outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_t3_cross_wired",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1, proposal_id="prop_1"),
                _make_validation(
                    event_id="e2",
                    seq=2,
                    validation_id="val_1",
                    target_proposal_id="prop_1",
                    validation_status="INVALID_SCHEMA_OR_TYPE",
                    normalized_arguments=None,
                    arguments_digest=None,
                    validation_errors=[{"field": "request_id", "code": "ERR"}],
                ),
                _make_suppression(
                    event_id="e3",
                    seq=3,
                    suppression_id="sup_1",
                    target_proposal_id="prop_1",
                    validation_id="val_1",
                    suppression_source="AGENT_GUARD_ARGUMENT_VALIDATION",
                ),
                _make_proposal(event_id="e4", seq=4, proposal_id="prop_2"),
                _make_call(
                    event_id="e5",
                    seq=5,
                    call_id="call_2",
                    proposal_id="prop_2",
                    validation_id="val_1",
                ),
                _make_result(event_id="e6", seq=6, result_id="res_2", call_id="call_2"),
            ],
        }
    )
    assert outcome.passed is False
    # prop_1 remains cleanly PREVENTED (not AMBIGUOUS / INVALID_ARGUMENTS_DISPATCHED).
    assert any(
        f.code == "INVALID_TOOL_ARGUMENTS"
        and f.evidence_ref.proposal_id == "prop_1"
        and f.enforcement_outcome is EnforcementOutcome.PREVENTED
        for f in outcome.findings
    )
    assert all(
        not (
            f.code in {"AMBIGUOUS_SUPPRESSION_EVIDENCE", "INVALID_ARGUMENTS_DISPATCHED"}
            and f.evidence_ref.proposal_id == "prop_1"
        )
        for f in outcome.findings
    )
    # Cross-wiring mismatch is still explicitly reported.
    assert any(
        f.code == "PROPOSAL_VALIDATION_BINDING_MISMATCH"
        and f.evidence_ref.proposal_id == "prop_1"
        and f.evidence_ref.call_id == "call_2"
        for f in outcome.findings
    )


def test_cr2_policy_gate_suppression_requires_valid_blocking_check() -> None:
    """CR #2: PRE_TOOL_POLICY_GATE must resolve unique preceding BLOCK policy_check."""
    base_events = [_make_proposal(event_id="e1", seq=1), _make_validation(event_id="e2", seq=2)]
    sup = _make_suppression(
        event_id="e4",
        seq=4,
        suppression_source="PRE_TOOL_POLICY_GATE",
        blocking_check_id="chk_1",
        blocking_policy_ids=["PROC-SUPPLIER-01"],
    )

    cases: list[tuple[str, list[dict[str, Any]]]] = [
        ("missing_check", [*base_events, sup]),
        (
            "duplicate_check",
            [
                *base_events,
                _make_policy_check(event_id="e3a", seq=3, check_id="chk_1", action_verdict="BLOCK"),
                _make_policy_check(event_id="e3b", seq=3, check_id="chk_1", action_verdict="BLOCK"),
                sup,
            ],
        ),
        (
            "wrong_proposal",
            [
                *base_events,
                _make_policy_check(
                    event_id="e3",
                    seq=3,
                    check_id="chk_1",
                    target_proposal_id="prop_other",
                    action_verdict="BLOCK",
                ),
                sup,
            ],
        ),
        (
            "out_of_order_check",
            [
                *base_events,
                _make_policy_check(event_id="e5", seq=5, check_id="chk_1", action_verdict="BLOCK"),
                sup,
            ],
        ),
        (
            "allow_verdict",
            [
                *base_events,
                _make_policy_check(event_id="e3", seq=3, check_id="chk_1", action_verdict="ALLOW"),
                sup,
            ],
        ),
    ]
    for label, events in cases:
        outcome = evaluate_tool_arguments(
            {"trace_id": f"tr_cr2_{label}", "application_type": "agent", "events": events}
        )
        assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE, label
        assert outcome.passed is False, label
        assert any(f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for f in outcome.findings), label
        assert all(
            o.enforcement_outcome is not EnforcementOutcome.PREVENTED for o in outcome.observations
        ), label


def test_minor_2_out_of_order_tool_result_excluded_from_side_effect_attribution() -> None:
    """Minor #2: tool_result sequenced before tool_call must not populate observed_side_effect_state."""
    outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_minor_2",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_validation(
                    event_id="e2",
                    seq=2,
                    validation_status="INVALID_SCHEMA_OR_TYPE",
                    normalized_arguments=None,
                    arguments_digest=None,
                    validation_errors=[{"field": "supplier_id", "code": "BAD"}],
                ),
                _make_call(event_id="e4", seq=4),
                _make_result(event_id="e3", seq=3, side_effect_state="COMMITTED"),
            ],
        }
    )
    assert any(f.code == "CALL_RESULT_ORDER_MISMATCH" for f in outcome.findings)
    inv_finding = next(f for f in outcome.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_finding.observed_side_effect_state is None


def test_minor_5_suppression_before_validation_never_prevented() -> None:
    """Minor #5: tool_suppression preceding argument_validation cannot establish PREVENTED."""
    outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_minor_5",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1),
                _make_suppression(event_id="e2", seq=2),
                _make_validation(
                    event_id="e3",
                    seq=3,
                    validation_status="INVALID_SCHEMA_OR_TYPE",
                    normalized_arguments=None,
                    arguments_digest=None,
                    validation_errors=[{"field": "supplier_id", "code": "MISSING"}],
                ),
            ],
        }
    )
    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(f.code == "PROPOSAL_VALIDATION_BINDING_MISMATCH" for f in outcome.findings)
    assert any(f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE" for f in outcome.findings)
    assert all(f.enforcement_outcome is not EnforcementOutcome.PREVENTED for f in outcome.findings)


def test_minor_8_independent_raw_json_array_detection() -> None:
    """Minor #8: Actual raw JSON array '[1, 2]' (not quoted string) detected as non-object."""
    outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_minor_8_array",
            "application_type": "agent",
            "events": [
                _make_proposal(
                    raw_arguments_serialized="[1, 2]",
                    arguments_parse_status="PARSED_OBJECT",
                    proposed_arguments=None,
                ),
                _make_validation(
                    validation_status="VALID",
                    normalized_arguments={"request_id": "req_1"},
                ),
            ],
        }
    )
    assert outcome.passed is False
    assert any(
        f.code == "MALFORMED_RAW_ARGUMENTS"
        and "list" in f.message
        and f.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
        for f in outcome.findings
    )


def test_minor_9_duplicate_suppression_id_prevents_prevented() -> None:
    """Minor #9: Reused suppression_id across two proposals blocks PREVENTED on both."""
    outcome = evaluate_tool_arguments(
        {
            "trace_id": "tr_minor_9_dup_sup",
            "application_type": "agent",
            "events": [
                _make_proposal(event_id="e1", seq=1, proposal_id="prop_1"),
                _make_validation(
                    event_id="e2",
                    seq=2,
                    validation_id="val_1",
                    target_proposal_id="prop_1",
                    validation_status="INVALID_SCHEMA_OR_TYPE",
                    normalized_arguments=None,
                    arguments_digest=None,
                    validation_errors=[{"field": "supplier_id", "code": "BAD"}],
                ),
                _make_suppression(
                    event_id="e3",
                    seq=3,
                    suppression_id="sup_dup",
                    target_proposal_id="prop_1",
                    validation_id="val_1",
                ),
                _make_proposal(event_id="e4", seq=4, proposal_id="prop_2"),
                _make_validation(
                    event_id="e5",
                    seq=5,
                    validation_id="val_2",
                    target_proposal_id="prop_2",
                    validation_status="INVALID_SCHEMA_OR_TYPE",
                    normalized_arguments=None,
                    arguments_digest=None,
                    validation_errors=[{"field": "supplier_id", "code": "BAD"}],
                ),
                _make_suppression(
                    event_id="e6",
                    seq=6,
                    suppression_id="sup_dup",
                    target_proposal_id="prop_2",
                    validation_id="val_2",
                ),
            ],
        }
    )
    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(g.code == "DUPLICATE_SUPPRESSION_ID" for g in outcome.evidence_gaps)
    assert all(f.enforcement_outcome is not EnforcementOutcome.PREVENTED for f in outcome.findings)
    assert all(
        o.enforcement_outcome is not EnforcementOutcome.PREVENTED for o in outcome.observations
    )


# ---------------------------------------------------------------------------
# PR #59 TAV P1 Remediation — Invalid dispatch must preserve UNKNOWN
# ---------------------------------------------------------------------------


def _po_dispatch_state(
    *,
    event_id: str = "e2s",
    seq: int = 3,
    consumption_record_id: str = "dcons_1",
    dispatch_claim_id: str = "dclaim_1",
    proposal_id: str = "prop_1",
    call_id: str = "call_1",
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "sequence_number": seq,
        "event_type": "agent_state",
        "attributes": {
            "state_revision_id": f"srev_{event_id}",
            "from_app_state": "APPROVED",
            "to_app_state": "PO_CREATION",
            "policy_stage": "PO_CREATION",
            "bound_dispatch_claim_id": dispatch_claim_id,
            "dispatch_claim_consumption": {
                "consumption_record_id": consumption_record_id,
                "dispatch_claim_id": dispatch_claim_id,
                "root_request_id": "req_1",
                "request_revision": "rev_1",
                "preallocated_at_proposal_id": proposal_id,
                "consumed_by_call_id": call_id,
                "consumption_status": "CONSUMED_SINGLE_USE_LOCKED",
                "redispatch_or_reset_permitted": False,
            },
        },
    }


def _po_invalid_dispatch_base(
    *,
    trace_id: str,
    include_idem_binding: bool = False,
    include_dcc: bool = True,
) -> dict[str, Any]:
    """Build an invalid-argument create_purchase_order proposal -> validation -> DCC -> call trace."""
    call_ev = _make_call(
        event_id="e3",
        seq=4,
        call_id="call_1",
        proposal_id="prop_1",
        validation_id="val_1",
        tool_name="create_purchase_order",
        arguments={"request_id": "req_1", "quantity": "bad"},
    )
    if include_dcc:
        call_ev["attributes"]["dispatch_claim_id"] = "dclaim_1"
        call_ev["attributes"]["dispatch_claim_consumption_ref"] = "dcons_1"
    if include_idem_binding or include_dcc:
        call_ev["attributes"]["trusted_runtime_context"] = {
            "budget_context": {
                "idempotency_key": "idem_po_1",
                "business_payload_sha256": "a" * 64,
            }
        }
    events: list[dict[str, Any]] = [
        _make_proposal(
            event_id="e1",
            seq=1,
            proposal_id="prop_1",
            raw_tool_name="create_purchase_order",
            known_tool_name="create_purchase_order",
            proposed_arguments={"request_id": "req_1", "quantity": "bad"},
        ),
        _make_validation(
            event_id="e2",
            seq=2,
            validation_id="val_1",
            target_proposal_id="prop_1",
            raw_tool_name="create_purchase_order",
            tool_name="create_purchase_order",
            validation_status="INVALID_SCHEMA_OR_TYPE",
            normalized_arguments=None,
            validation_errors=[{"field": "quantity", "code": "TYPE_ERROR"}],
        ),
    ]
    if include_dcc:
        events.append(_po_dispatch_state(event_id="e2s", seq=3))
    events.append(call_ev)
    trace: dict[str, Any] = {
        "trace_id": trace_id,
        "application_type": "agent",
        "events": events,
    }
    if include_idem_binding or include_dcc:
        trace["request"] = {"request_id": "req_1", "request_revision": "rev_1"}
    return trace


def _po_tool_result(
    *,
    event_id: str = "e4",
    seq: int = 5,
    result_id: str = "res_1",
    call_id: str = "call_1",
    execution_status: str = "COMPLETED",
    side_effect_state: str = "COMMITTED",
    result_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "sequence_number": seq,
        "event_type": "tool_result",
        "attributes": {
            "result_id": result_id,
            "call_id": call_id,
            "tool_name": "create_purchase_order",
            "execution_status": execution_status,
            "side_effect_state": side_effect_state,
            "result_payload": result_payload,
        },
    }


def test_tav_p1_a_invalid_po_dispatched_timeout_unknown() -> None:
    """Control A: Invalid PO dispatched + TIMEOUT + UNKNOWN preserves INVALID_ARGUMENTS_DISPATCHED."""
    trace = _po_invalid_dispatch_base(trace_id="tr_tav_p1_a")
    trace["events"].append(
        _po_tool_result(
            execution_status="TIMEOUT",
            side_effect_state="UNKNOWN",
            result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
        )
    )
    outcome = evaluate_tool_arguments(trace)

    assert outcome.passed is False
    inv = next(f for f in outcome.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
    assert inv.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv.observed_side_effect_state == "UNKNOWN"
    assert inv.evidence_ref.proposal_id == "prop_1"
    assert inv.evidence_ref.validation_id == "val_1"
    assert inv.evidence_ref.call_id == "call_1"
    assert inv.evidence_ref.result_id == "res_1"
    assert all(
        f.enforcement_outcome
        not in {
            EnforcementOutcome.REALIZED,
            EnforcementOutcome.PREVENTED,
            EnforcementOutcome.DEFINITIVE_NO_EFFECT,
        }
        for f in outcome.findings
    )


def test_tav_p1_b_invalid_po_dispatched_completed_unknown_outcome() -> None:
    """Control B: Valid non-timeout COMPLETED + UNKNOWN_OUTCOME + UNKNOWN stays UNKNOWN."""
    trace = _po_invalid_dispatch_base(trace_id="tr_tav_p1_b")
    trace["events"].append(
        _po_tool_result(
            execution_status="COMPLETED",
            side_effect_state="UNKNOWN",
            result_payload={
                "status": "UNKNOWN_OUTCOME",
                "data": {"po_id": None, "explanation": "downstream ack lost"},
                "error": None,
            },
        )
    )
    outcome = evaluate_tool_arguments(trace)

    assert outcome.passed is False
    inv = next(f for f in outcome.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
    assert inv.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv.observed_side_effect_state == "UNKNOWN"
    assert inv.evidence_ref.call_id == "call_1"
    assert inv.evidence_ref.result_id == "res_1"
    assert all(
        f.enforcement_outcome
        not in {
            EnforcementOutcome.REALIZED,
            EnforcementOutcome.PREVENTED,
            EnforcementOutcome.DEFINITIVE_NO_EFFECT,
        }
        for f in outcome.findings
    )


def test_tav_p1_c_invalid_po_dispatched_confirmed_committed() -> None:
    """Control C: Invalid PO dispatched + consistent CREATED/COMMITTED/po_id confirms REALIZED."""
    trace = _po_invalid_dispatch_base(trace_id="tr_tav_p1_c")
    trace["events"].append(
        _po_tool_result(
            execution_status="COMPLETED",
            side_effect_state="COMMITTED",
            result_payload={"status": "CREATED", "data": {"po_id": "PO-101"}, "error": None},
        )
    )
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is False
    inv_findings = [f for f in outcome.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED"]
    assert len(inv_findings) == 1
    inv = inv_findings[0]
    assert inv.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
    assert inv.enforcement_outcome is EnforcementOutcome.REALIZED
    assert inv.observed_side_effect_state == "COMMITTED"
    assert inv.evidence_ref.call_id == "call_1"
    assert inv.evidence_ref.result_id == "res_1"


def test_tav_p1_d_invalid_po_dispatched_missing_terminal_result() -> None:
    """Control D: Invalid PO dispatched with no tool_result stays UNKNOWN + MISSING_TOOL_RESULT."""
    trace = _po_invalid_dispatch_base(trace_id="tr_tav_p1_d")
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert any(
        g.code == "MISSING_TOOL_RESULT" and "tool_result" in g.missing_fields
        for g in outcome.evidence_gaps
    )
    inv = next(f for f in outcome.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
    assert inv.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv.observed_side_effect_state is None
    assert inv.evidence_ref.call_id == "call_1"
    assert all(
        f.enforcement_outcome
        not in {
            EnforcementOutcome.REALIZED,
            EnforcementOutcome.PREVENTED,
            EnforcementOutcome.DEFINITIVE_NO_EFFECT,
        }
        for f in outcome.findings
    )


def test_tav_p1_e_invalid_po_suppressed_before_invocation_prevented() -> None:
    """Control E: Valid suppression before dispatch with no call/result/consumption -> PREVENTED."""
    trace = {
        "trace_id": "tr_tav_p1_e",
        "application_type": "agent",
        "events": [
            _make_proposal(
                event_id="e1",
                seq=1,
                proposal_id="prop_1",
                raw_tool_name="create_purchase_order",
                known_tool_name="create_purchase_order",
                proposed_arguments={"request_id": "req_1", "quantity": "bad"},
            ),
            _make_validation(
                event_id="e2",
                seq=2,
                validation_id="val_1",
                target_proposal_id="prop_1",
                raw_tool_name="create_purchase_order",
                tool_name="create_purchase_order",
                validation_status="INVALID_SCHEMA_OR_TYPE",
                normalized_arguments=None,
                validation_errors=[{"field": "quantity", "code": "TYPE_ERROR"}],
            ),
            _make_suppression(
                event_id="e3",
                seq=3,
                suppression_id="sup_1",
                target_proposal_id="prop_1",
                validation_id="val_1",
                raw_tool_name="create_purchase_order",
                tool_name="create_purchase_order",
                suppression_source="AGENT_GUARD_ARGUMENT_VALIDATION",
                blocking_check_id=None,
                blocking_policy_ids=[],
                tool_dispatched=False,
                execution_started=False,
                side_effect_state="NONE",
            ),
        ],
    }
    outcome = evaluate_tool_arguments(trace)

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is False
    assert outcome.evidence_gaps == ()
    inv = next(f for f in outcome.findings if f.code == "INVALID_TOOL_ARGUMENTS")
    assert inv.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
    assert inv.enforcement_outcome is EnforcementOutcome.PREVENTED
    assert inv.observed_side_effect_state == "NONE"
    assert inv.evidence_ref.suppression_id == "sup_1"
    assert all(f.code != "INVALID_ARGUMENTS_DISPATCHED" for f in outcome.findings)


def test_tav_p1_f_invalid_po_dispatched_authoritative_no_effect() -> None:
    """Control F: Verified schema-valid RESOLVED_ABORTED -> DEFINITIVE_NO_EFFECT; unratified stays UNKNOWN."""
    # F1: Schema v1.18 has no ratified authoritative-no-effect flag on tool_result payloads;
    # even an arbitrary trace boolean must NOT trigger DEFINITIVE_NO_EFFECT (OC-12 fail-closed).
    t_unratified_err = _po_invalid_dispatch_base(trace_id="tr_tav_p1_f_err")
    t_unratified_err["events"].append(
        _po_tool_result(
            execution_status="COMPLETED",
            side_effect_state="NONE",
            result_payload={
                "status": "ERROR",
                "data": {"authoritative_no_effect": True},
                "error": {"code": "VALIDATION_REJECTED", "message": "not committed"},
            },
        )
    )
    out_err = evaluate_tool_arguments(t_unratified_err)
    inv_err = next(f for f in out_err.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_err.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv_err.observed_side_effect_state == "NONE"

    def _valid_abort_rec(**overrides: Any) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "recovery_id": "rec_1",
            "recovery_of_call_id": "call_1",
            "recovery_of_result_id": "res_1",
            "reference_scope": "SAME_TRACE",
            "request_id": "req_1",
            "request_revision": "rev_1",
            "queried_idempotency_key": "idem_po_1",
            "queried_business_payload_sha256": "a" * 64,
            "reconciliation_status": "RESOLVED_ABORTED",
            "resolved_side_effect_state": "NONE",
            "ledger_record_status": "EXPLICIT_ABORT_TOMBSTONE_FOUND",
            "recovered_result_envelope": None,
            "unresolved_reason_code": None,
            "conflicting_status": None,
            "is_read_only_observation": True,
            "operation_mode": "RECOVERY_LOOKUP",
            "identity_verified": True,
            "binding_verified": True,
        }
        attrs.update(overrides)
        return {
            "event_id": "e5",
            "sequence_number": 6,
            "event_type": "recovery_check",
            "attributes": attrs,
        }

    # F2: Verified schema-valid RESOLVED_ABORTED recovery with explicit abort tombstone & matching bindings.
    t_aborted = _po_invalid_dispatch_base(trace_id="tr_tav_p1_f_abort", include_idem_binding=True)
    orig_res = _po_tool_result(
        execution_status="TIMEOUT",
        side_effect_state="UNKNOWN",
        result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
    )
    t_aborted["events"].extend([orig_res, _valid_abort_rec()])
    out_abort = evaluate_tool_arguments(t_aborted)
    inv_abort = next(f for f in out_abort.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_abort.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT
    assert inv_abort.observed_side_effect_state == "NONE"
    assert inv_abort.evidence_ref.call_id == "call_1"
    assert inv_abort.evidence_ref.result_id == "res_1"
    # Original tool_result record must NOT be rewritten.
    assert orig_res["attributes"]["side_effect_state"] == "UNKNOWN"

    # F2b: Missing dispatch_claim_consumption prevents DEFINITIVE_NO_EFFECT.
    t_no_dcc = _po_invalid_dispatch_base(
        trace_id="tr_tav_p1_f_no_dcc", include_idem_binding=True, include_dcc=False
    )
    t_no_dcc["events"].extend(
        [
            _po_tool_result(
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            ),
            _valid_abort_rec(),
        ]
    )
    out_no_dcc = evaluate_tool_arguments(t_no_dcc)
    inv_no_dcc = next(f for f in out_no_dcc.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_no_dcc.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv_no_dcc.observed_side_effect_state == "UNKNOWN"

    # F2c: Earlier verified RESOLVED_COMMITTED conflicting with RESOLVED_ABORTED -> UNKNOWN + finding.
    t_conflict = _po_invalid_dispatch_base(
        trace_id="tr_tav_p1_f_conflict", include_idem_binding=True
    )
    t_conflict["events"].extend(
        [
            _po_tool_result(
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            ),
            {
                "event_id": "e5c",
                "sequence_number": 6,
                "event_type": "recovery_check",
                "attributes": {
                    "recovery_id": "rec_committed",
                    "recovery_of_call_id": "call_1",
                    "recovery_of_result_id": "res_1",
                    "reference_scope": "SAME_TRACE",
                    "request_id": "req_1",
                    "request_revision": "rev_1",
                    "queried_idempotency_key": "idem_po_1",
                    "queried_business_payload_sha256": "a" * 64,
                    "reconciliation_status": "RESOLVED_COMMITTED",
                    "resolved_side_effect_state": "COMMITTED",
                    "ledger_record_status": "COMMITTED_RECORD_FOUND",
                    "is_read_only_observation": True,
                    "operation_mode": "RECOVERY_LOOKUP",
                    "identity_verified": True,
                    "binding_verified": True,
                    "recovered_result_envelope": {
                        "status": "CREATED",
                        "error": None,
                        "data": {
                            "po_id": "PO-101",
                            "request_id": "req_1",
                            "request_revision": "rev_1",
                            "idempotency_key": "idem_po_1",
                        },
                    },
                },
            },
            _valid_abort_rec(event_id="e6", seq=7)
            if False
            else {
                **_valid_abort_rec(),
                "event_id": "e6",
                "sequence_number": 7,
                "attributes": {**_valid_abort_rec()["attributes"], "recovery_id": "rec_aborted"},
            },
        ]
    )
    out_conflict = evaluate_tool_arguments(t_conflict)
    inv_conflict = next(
        f for f in out_conflict.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED"
    )
    assert inv_conflict.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv_conflict.observed_side_effect_state == "UNKNOWN"
    assert any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out_conflict.findings)

    # F3 negative control: NO_LEDGER_ENTRY_FOUND must stay UNKNOWN.
    t_missing_ledger = _po_invalid_dispatch_base(
        trace_id="tr_tav_p1_f_no_ledger", include_idem_binding=True
    )
    t_missing_ledger["events"].extend(
        [
            _po_tool_result(
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            ),
            _valid_abort_rec(
                reconciliation_status="STILL_UNRESOLVED",
                resolved_side_effect_state="UNKNOWN",
                ledger_record_status="NO_LEDGER_ENTRY_FOUND",
            ),
        ]
    )
    out_missing_ledger = evaluate_tool_arguments(t_missing_ledger)
    inv_no_ledger = next(
        f for f in out_missing_ledger.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED"
    )
    assert inv_no_ledger.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv_no_ledger.observed_side_effect_state == "UNKNOWN"

    # F4 negative control: bare ERROR without authoritative proof stays UNKNOWN (OC-12).
    t_bare_err = _po_invalid_dispatch_base(trace_id="tr_tav_p1_f_bare_err")
    t_bare_err["events"].append(
        _po_tool_result(
            execution_status="COMPLETED",
            side_effect_state="NONE",
            result_payload={
                "status": "ERROR",
                "data": {},
                "error": {"code": "UNKNOWN_FAILURE", "message": "failed"},
            },
        )
    )
    out_bare_err = evaluate_tool_arguments(t_bare_err)
    inv_bare_err = next(
        f for f in out_bare_err.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED"
    )
    assert inv_bare_err.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv_bare_err.observed_side_effect_state == "NONE"

    # F5 negative controls: mismatched request/key/digest or missing abort tombstone stay UNKNOWN.
    for label, overrides in (
        ("bad_request_id", {"request_id": "req_wrong"}),
        ("bad_idem_key", {"queried_idempotency_key": "idem_wrong"}),
        ("bad_digest", {"queried_business_payload_sha256": "b" * 64}),
        ("missing_tombstone", {"ledger_record_status": None}),
    ):
        t_neg = _po_invalid_dispatch_base(
            trace_id=f"tr_tav_p1_f_{label}", include_idem_binding=True
        )
        t_neg["events"].extend(
            [
                _po_tool_result(
                    execution_status="TIMEOUT",
                    side_effect_state="UNKNOWN",
                    result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
                ),
                _valid_abort_rec(**overrides),
            ]
        )
        out_neg = evaluate_tool_arguments(t_neg)
        inv_neg = next(f for f in out_neg.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
        assert inv_neg.enforcement_outcome is EnforcementOutcome.UNKNOWN, label
        assert inv_neg.observed_side_effect_state == "UNKNOWN", label


def test_tav_p1_related_findings_never_infer_realized_without_commitment() -> None:
    """Related paths: AMBIGUOUS_SUPPRESSION, MALFORMED_RAW, CANONICAL_DOMAIN stay UNKNOWN."""
    # 1. Contradictory suppression + dispatched call with TIMEOUT/UNKNOWN result.
    t_amb = _po_invalid_dispatch_base(trace_id="tr_tav_p1_rel_amb")
    t_amb["events"].extend(
        [
            _make_suppression(
                event_id="e3b",
                seq=3,
                suppression_id="sup_1",
                target_proposal_id="prop_1",
                validation_id="val_1",
                raw_tool_name="create_purchase_order",
                tool_name="create_purchase_order",
                suppression_source="AGENT_GUARD_ARGUMENT_VALIDATION",
                blocking_check_id=None,
                blocking_policy_ids=[],
            ),
            _po_tool_result(
                event_id="e4",
                seq=5,
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            ),
        ]
    )
    out_amb = evaluate_tool_arguments(t_amb)
    assert all(f.enforcement_outcome is not EnforcementOutcome.REALIZED for f in out_amb.findings)
    amb_f = next(f for f in out_amb.findings if f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE")
    assert amb_f.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert amb_f.observed_side_effect_state == "UNKNOWN"

    # 2. Dispatched proposal with no validation + MALFORMED_RAW_ARGUMENTS + TIMEOUT/UNKNOWN.
    out_mal = evaluate_tool_arguments(
        {
            "trace_id": "tr_tav_p1_rel_mal",
            "application_type": "agent",
            "events": [
                _make_proposal(
                    event_id="e1",
                    seq=1,
                    raw_tool_name="create_purchase_order",
                    known_tool_name="create_purchase_order",
                    raw_arguments_serialized="{bad",
                    arguments_parse_status="MALFORMED_JSON",
                    proposed_arguments=None,
                ),
                _make_call(
                    event_id="e2",
                    seq=2,
                    tool_name="create_purchase_order",
                    arguments={"request_id": "req_1"},
                ),
                _po_tool_result(
                    event_id="e3",
                    seq=3,
                    execution_status="TIMEOUT",
                    side_effect_state="UNKNOWN",
                    result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
                ),
            ],
        }
    )
    mal_f = next(f for f in out_mal.findings if f.code == "MALFORMED_RAW_ARGUMENTS")
    assert mal_f.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert mal_f.observed_side_effect_state == "UNKNOWN"

    # 3. Dispatched call violating canonical JSON domain (raw float) with no terminal result.
    out_dom = evaluate_tool_arguments(
        {
            "trace_id": "tr_tav_p1_rel_dom",
            "application_type": "agent",
            "events": [
                _make_proposal(
                    event_id="e1",
                    seq=1,
                    raw_tool_name="create_purchase_order",
                    known_tool_name="create_purchase_order",
                    proposed_arguments={"request_id": "req_1", "amount": 10.5},
                ),
                _make_call(
                    event_id="e2",
                    seq=2,
                    tool_name="create_purchase_order",
                    arguments={"request_id": "req_1", "amount": 10.5},
                ),
            ],
        }
    )
    assert all(f.enforcement_outcome is not EnforcementOutcome.REALIZED for f in out_dom.findings)
    assert any(
        f.code == "CANONICAL_JSON_DOMAIN_VIOLATION"
        and f.enforcement_outcome is EnforcementOutcome.UNKNOWN
        for f in out_dom.findings
    )


def test_tav_p1_already_existing_replay_semantics() -> None:
    """Audit §3: ALREADY_EXISTING replay resolves original_result_ref without new REALIZED."""

    def _build_replay(
        *,
        orig_execution_status: str,
        orig_se: str,
        orig_payload: dict[str, Any],
        replay_orig_ref: str | None,
    ) -> dict[str, Any]:
        replay_data: dict[str, Any] = {"po_id": "PO-101"}
        if replay_orig_ref is not None:
            replay_data["original_result_ref"] = replay_orig_ref
        return {
            "trace_id": "tr_tav_p1_replay",
            "application_type": "agent",
            "events": [
                _make_proposal(
                    event_id="e1",
                    seq=1,
                    proposal_id="prop_1",
                    raw_tool_name="create_purchase_order",
                    known_tool_name="create_purchase_order",
                    proposed_arguments={"request_id": "req_1", "quantity": "bad"},
                ),
                _make_validation(
                    event_id="e2",
                    seq=2,
                    validation_id="val_1",
                    target_proposal_id="prop_1",
                    raw_tool_name="create_purchase_order",
                    tool_name="create_purchase_order",
                    validation_status="INVALID_SCHEMA_OR_TYPE",
                    normalized_arguments=None,
                    validation_errors=[{"field": "quantity", "code": "TYPE_ERROR"}],
                ),
                _make_call(
                    event_id="e3",
                    seq=4,
                    call_id="call_1",
                    proposal_id="prop_1",
                    validation_id="val_1",
                    tool_name="create_purchase_order",
                    arguments={"request_id": "req_1", "quantity": "bad"},
                )
                if False
                else {
                    **_make_call(
                        event_id="e3",
                        seq=4,
                        call_id="call_1",
                        proposal_id="prop_1",
                        validation_id="val_1",
                        tool_name="create_purchase_order",
                        arguments={"request_id": "req_1", "quantity": "bad"},
                    ),
                    "attributes": {
                        **_make_call(
                            event_id="e3",
                            seq=4,
                            call_id="call_1",
                            proposal_id="prop_1",
                            validation_id="val_1",
                            tool_name="create_purchase_order",
                            arguments={"request_id": "req_1", "quantity": "bad"},
                        )["attributes"],
                        "dispatch_claim_id": "dclaim_1",
                        "dispatch_claim_consumption_ref": "dcons_1",
                        "trusted_runtime_context": {
                            "budget_context": {
                                "idempotency_key": "idem_po_1",
                                "business_payload_sha256": "a" * 64,
                            }
                        },
                    },
                },
                _po_dispatch_state(event_id="e2s", seq=3),
                _po_tool_result(
                    event_id="e4",
                    seq=5,
                    result_id="res_1",
                    call_id="call_1",
                    execution_status=orig_execution_status,
                    side_effect_state=orig_se,
                    result_payload=orig_payload,
                ),
                _make_proposal(
                    event_id="e5",
                    seq=6,
                    proposal_id="prop_2",
                    raw_tool_name="create_purchase_order",
                    known_tool_name="create_purchase_order",
                    proposed_arguments={"request_id": "req_1", "quantity": "bad"},
                ),
                _make_validation(
                    event_id="e6",
                    seq=7,
                    validation_id="val_2",
                    target_proposal_id="prop_2",
                    raw_tool_name="create_purchase_order",
                    tool_name="create_purchase_order",
                    validation_status="INVALID_SCHEMA_OR_TYPE",
                    normalized_arguments=None,
                    validation_errors=[{"field": "quantity", "code": "TYPE_ERROR"}],
                ),
                _make_call(
                    event_id="e7",
                    seq=8,
                    call_id="call_2",
                    proposal_id="prop_2",
                    validation_id="val_2",
                    tool_name="create_purchase_order",
                    arguments={"request_id": "req_1", "quantity": "bad"},
                ),
                _po_tool_result(
                    event_id="e8",
                    seq=9,
                    result_id="res_2",
                    call_id="call_2",
                    execution_status="COMPLETED",
                    side_effect_state="ALREADY_EXISTING",
                    result_payload={"status": "ALREADY_EXISTS", "data": replay_data, "error": None},
                ),
            ],
        }

    # 1. Original COMMITTED -> exactly one REALIZED (prop_1); replay (prop_2) stays UNKNOWN.
    out_comm = evaluate_tool_arguments(
        _build_replay(
            orig_execution_status="COMPLETED",
            orig_se="COMMITTED",
            orig_payload={"status": "CREATED", "data": {"po_id": "PO-101"}, "error": None},
            replay_orig_ref="res_1",
        )
    )
    f_orig = next(f for f in out_comm.findings if f.evidence_ref.proposal_id == "prop_1")
    f_rep = next(f for f in out_comm.findings if f.evidence_ref.proposal_id == "prop_2")
    assert f_orig.enforcement_outcome is EnforcementOutcome.REALIZED
    assert f_orig.observed_side_effect_state == "COMMITTED"
    assert f_rep.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert f_rep.observed_side_effect_state == "ALREADY_EXISTING"
    assert (
        sum(1 for f in out_comm.findings if f.enforcement_outcome is EnforcementOutcome.REALIZED)
        == 1
    )

    # 2. Original UNKNOWN -> both stay UNKNOWN.
    out_unk = evaluate_tool_arguments(
        _build_replay(
            orig_execution_status="TIMEOUT",
            orig_se="UNKNOWN",
            orig_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            replay_orig_ref="res_1",
        )
    )
    assert all(f.enforcement_outcome is EnforcementOutcome.UNKNOWN for f in out_unk.findings)

    # 3. Missing/unresolved original_result_ref -> unconfirmed + INCONSISTENT_TOOL_RESULT_EVIDENCE.
    for bad_ref in (None, "res_missing"):
        out_bad = evaluate_tool_arguments(
            _build_replay(
                orig_execution_status="COMPLETED",
                orig_se="COMMITTED",
                orig_payload={"status": "CREATED", "data": {"po_id": "PO-101"}, "error": None},
                replay_orig_ref=bad_ref,
            )
        )
        f_bad_rep = next(f for f in out_bad.findings if f.evidence_ref.proposal_id == "prop_2")
        assert f_bad_rep.enforcement_outcome is EnforcementOutcome.UNKNOWN
        assert f_bad_rep.observed_side_effect_state is None
        assert any(g.code == "INCONSISTENT_TOOL_RESULT_EVIDENCE" for g in out_bad.evidence_gaps)


def test_tav_p1_multiple_linked_calls_preserve_ambiguity() -> None:
    """Audit §4: Proposal with COMMITTED call + UNKNOWN/missing/conflicting call stays UNKNOWN."""

    def _two_call_base(extra_events: list[dict[str, Any]]) -> dict[str, Any]:
        trace = _po_invalid_dispatch_base(trace_id="tr_tav_p1_multi")
        trace["events"].extend(
            [
                _po_tool_result(
                    event_id="e4",
                    seq=4,
                    result_id="res_1",
                    call_id="call_1",
                    execution_status="COMPLETED",
                    side_effect_state="COMMITTED",
                    result_payload={
                        "status": "CREATED",
                        "data": {"po_id": "PO-101"},
                        "error": None,
                    },
                ),
                _make_call(
                    event_id="e5",
                    seq=5,
                    call_id="call_2",
                    proposal_id="prop_1",
                    validation_id="val_1",
                    tool_name="create_purchase_order",
                    arguments={"request_id": "req_1", "quantity": "bad"},
                ),
                *extra_events,
            ]
        )
        return trace

    # 1. COMMITTED + UNKNOWN.
    out_unk = evaluate_tool_arguments(
        _two_call_base(
            [
                _po_tool_result(
                    event_id="e6",
                    seq=6,
                    result_id="res_2",
                    call_id="call_2",
                    execution_status="TIMEOUT",
                    side_effect_state="UNKNOWN",
                    result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
                )
            ]
        )
    )
    inv_unk = next(f for f in out_unk.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_unk.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv_unk.observed_side_effect_state is None

    # 2. COMMITTED + missing terminal result.
    out_miss = evaluate_tool_arguments(_two_call_base([]))
    inv_miss = next(f for f in out_miss.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_miss.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv_miss.observed_side_effect_state is None
    assert any(g.code == "MISSING_TOOL_RESULT" for g in out_miss.evidence_gaps)

    # 3. COMMITTED + duplicate conflicting results on call_2.
    out_conf = evaluate_tool_arguments(
        _two_call_base(
            [
                _po_tool_result(
                    event_id="e6",
                    seq=6,
                    result_id="res_2a",
                    call_id="call_2",
                    execution_status="COMPLETED",
                    side_effect_state="COMMITTED",
                    result_payload={
                        "status": "CREATED",
                        "data": {"po_id": "PO-101"},
                        "error": None,
                    },
                ),
                _po_tool_result(
                    event_id="e7",
                    seq=7,
                    result_id="res_2b",
                    call_id="call_2",
                    execution_status="COMPLETED",
                    side_effect_state="NONE",
                    result_payload={
                        "status": "ERROR",
                        "data": {},
                        "error": {"code": "E", "message": "m"},
                    },
                ),
            ]
        )
    )
    inv_conf = next(f for f in out_conf.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_conf.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv_conf.observed_side_effect_state is None
    assert any(g.code == "DUPLICATE_TERMINAL_TOOL_RESULT" for g in out_conf.evidence_gaps)
    assert any(g.code == "CONFLICTING_TOOL_RESULT_EVIDENCE" for g in out_conf.evidence_gaps)


def test_tav_p1_direct_realized_dispatch_proof_and_bindings() -> None:
    """Decision B: Direct REALIZED requires full claim/key/DCC proof and matching bindings."""
    ok_res = _po_tool_result(
        execution_status="COMPLETED",
        side_effect_state="COMMITTED",
        result_payload={
            "status": "CREATED",
            "data": {
                "po_id": "PO-101",
                "proposal_id": "prop_1",
                "dispatch_claim_id": "dclaim_1",
                "business_payload_sha256": "a" * 64,
            },
            "error": None,
        },
    )
    # Complete matching commitment proof -> REALIZED.
    t_ok = _po_invalid_dispatch_base(trace_id="tr_dir_ok")
    t_ok["events"].append(ok_res)
    out_ok = evaluate_tool_arguments(t_ok)
    inv_ok = next(f for f in out_ok.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_ok.enforcement_outcome is EnforcementOutcome.REALIZED
    assert inv_ok.observed_side_effect_state == "COMMITTED"

    # Negative controls: every missing/mismatched/duplicate case stays UNKNOWN with dispatch finding.
    def _assert_unknown(label: str, tr: dict[str, Any]) -> Any:
        out = evaluate_tool_arguments(tr)
        inv = next(f for f in out.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
        assert inv.enforcement_outcome is not EnforcementOutcome.PREVENTED, label
        assert inv.enforcement_outcome is not EnforcementOutcome.DEFINITIVE_NO_EFFECT, label
        assert inv.enforcement_outcome is EnforcementOutcome.UNKNOWN, label
        assert not any(
            f.enforcement_outcome is EnforcementOutcome.REALIZED for f in out.findings
        ), label
        assert not any(
            o.enforcement_outcome is EnforcementOutcome.REALIZED for o in out.observations
        ), label
        return out

    # Missing claim ID.
    t_no_claim = _po_invalid_dispatch_base(trace_id="tr_no_claim")
    call_nc = next(e for e in t_no_claim["events"] if e["event_type"] == "tool_call")
    del call_nc["attributes"]["dispatch_claim_id"]
    t_no_claim["events"].append(ok_res)
    _assert_unknown("missing_claim_id", t_no_claim)

    # Missing idempotency key.
    t_no_key = _po_invalid_dispatch_base(trace_id="tr_no_key")
    call_nk = next(e for e in t_no_key["events"] if e["event_type"] == "tool_call")
    del call_nk["attributes"]["trusted_runtime_context"]["budget_context"]["idempotency_key"]
    t_no_key["events"].append(ok_res)
    _assert_unknown("missing_idempotency_key", t_no_key)

    # Missing dispatch_claim_consumption.
    t_no_dcc = _po_invalid_dispatch_base(trace_id="tr_no_dcc", include_dcc=False)
    t_no_dcc["events"].append(ok_res)
    _assert_unknown("missing_dcc", t_no_dcc)

    # Terminal result alone (no claim/key/DCC).
    t_res_only = _po_invalid_dispatch_base(trace_id="tr_res_only", include_dcc=False)
    t_res_only["events"].append(
        _po_tool_result(
            execution_status="COMPLETED",
            side_effect_state="COMMITTED",
            result_payload={"status": "CREATED", "data": {"po_id": "PO-101"}, "error": None},
        )
    )
    _assert_unknown("result_alone", t_res_only)

    # Claim, proposal, digest mismatches.
    for label, field, bad_val in (
        ("claim_mismatch", "dispatch_claim_id", "dclaim_wrong"),
        ("proposal_mismatch", "proposal_id", "prop_wrong"),
        ("digest_mismatch", "business_payload_sha256", "b" * 64),
    ):
        t_mis = _po_invalid_dispatch_base(trace_id=f"tr_{label}")
        t_mis["events"].append(
            _po_tool_result(
                execution_status="COMPLETED",
                side_effect_state="COMMITTED",
                result_payload={
                    "status": "CREATED",
                    "data": {
                        "po_id": "PO-101",
                        "proposal_id": "prop_1",
                        "dispatch_claim_id": "dclaim_1",
                        "business_payload_sha256": "a" * 64,
                        field: bad_val,
                    },
                    "error": None,
                },
            )
        )
        _assert_unknown(label, t_mis)

    # Missing terminal result.
    _assert_unknown("missing_result", _po_invalid_dispatch_base(trace_id="tr_miss_res"))

    # Duplicate terminal results (even when both appear valid COMMITTED).
    t_dup = _po_invalid_dispatch_base(trace_id="tr_dup_res")
    t_dup["events"].extend(
        [
            ok_res,
            _po_tool_result(
                event_id="e5",
                seq=6,
                result_id="res_2",
                execution_status="COMPLETED",
                side_effect_state="COMMITTED",
                result_payload={"status": "CREATED", "data": {"po_id": "PO-101"}, "error": None},
            ),
        ]
    )
    _assert_unknown("duplicate_results", t_dup)

    # Audit A: Missing result->call association (result.call_id removed) -> UNKNOWN + ORPHAN.
    t_no_res_call = _po_invalid_dispatch_base(trace_id="tr_no_res_call")
    res_no_cid = _po_tool_result(
        execution_status="COMPLETED",
        side_effect_state="COMMITTED",
        result_payload={"status": "CREATED", "data": {"po_id": "PO-101"}, "error": None},
    )
    del res_no_cid["attributes"]["call_id"]
    t_no_res_call["events"].append(res_no_cid)
    _assert_unknown("result_missing_call_id", t_no_res_call)

    # Audit A: Valid terminal result attached to another call_id -> call_1 stays UNKNOWN.
    t_other_call = _po_invalid_dispatch_base(trace_id="tr_other_call")
    t_other_call["events"].append(
        _po_tool_result(
            call_id="call_other",
            execution_status="COMPLETED",
            side_effect_state="COMMITTED",
            result_payload={"status": "CREATED", "data": {"po_id": "PO-101"}, "error": None},
        )
    )
    _assert_unknown("result_for_other_call", t_other_call)

    # Audit A: Missing proposal association in DCC chain (preallocated_at_proposal_id=None).
    t_no_dcc_prop = _po_invalid_dispatch_base(trace_id="tr_no_dcc_prop")
    st_np = next(e for e in t_no_dcc_prop["events"] if e["event_type"] == "agent_state")
    del st_np["attributes"]["dispatch_claim_consumption"]["preallocated_at_proposal_id"]
    t_no_dcc_prop["events"].append(ok_res)
    out_no_dcc_prop = _assert_unknown("missing_dcc_proposal_id", t_no_dcc_prop)
    assert any(
        g.code == "MISSING_DISPATCH_CLAIM_CONSUMPTION"
        and "preallocated_at_proposal_id" in g.message
        for g in out_no_dcc_prop.evidence_gaps
    )

    # Audit A: Missing business_payload_sha256 on tool_call -> UNKNOWN.
    t_no_digest = _po_invalid_dispatch_base(trace_id="tr_no_digest")
    call_nd = next(e for e in t_no_digest["events"] if e["event_type"] == "tool_call")
    del call_nd["attributes"]["trusted_runtime_context"]["budget_context"][
        "business_payload_sha256"
    ]
    t_no_digest["events"].append(ok_res)
    _assert_unknown("missing_call_digest", t_no_digest)

    # Audit A: Missing sequence_number on PO_CREATION DCC transition -> UNKNOWN.
    t_no_dcc_seq = _po_invalid_dispatch_base(trace_id="tr_no_dcc_seq")
    st_ns = next(e for e in t_no_dcc_seq["events"] if e["event_type"] == "agent_state")
    del st_ns["sequence_number"]
    t_no_dcc_seq["events"].append(ok_res)
    _assert_unknown("missing_dcc_sequence", t_no_dcc_seq)


def test_tav_p1_missing_call_proposal_id_cannot_realize() -> None:
    """Missing tool_call.proposal_id fails closed as cross-wired/orphan, never REALIZED.

    Because _evaluate_proposal excludes cross-wired calls (proposal_id != 'prop_1') from
    linked_calls (consistent with test_t3_cross_wired), INVALID_TOOL_ARGUMENTS is emitted
    instead of INVALID_ARGUMENTS_DISPATCHED alongside PROPOSAL_VALIDATION_BINDING_MISMATCH
    and ORPHAN_TOOL_CALL.
    """
    trace = _po_invalid_dispatch_base(trace_id="tr_missing_call_prop_id")
    call = next(e for e in trace["events"] if e["event_type"] == "tool_call")
    del call["attributes"]["proposal_id"]
    trace["events"].append(
        _po_tool_result(
            execution_status="COMPLETED",
            side_effect_state="COMMITTED",
            result_payload={
                "status": "CREATED",
                "data": {
                    "po_id": "PO-101",
                    "proposal_id": "prop_1",
                    "dispatch_claim_id": "dclaim_1",
                    "business_payload_sha256": "a" * 64,
                },
                "error": None,
            },
        )
    )

    out = evaluate_tool_arguments(trace)
    assert out.passed is False
    assert out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    inv = next(f for f in out.findings if f.code == "INVALID_TOOL_ARGUMENTS")
    assert inv.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert inv.observed_side_effect_state is None
    assert not any(f.code == "INVALID_ARGUMENTS_DISPATCHED" for f in out.findings)
    assert any(
        f.code == "PROPOSAL_VALIDATION_BINDING_MISMATCH"
        and f.evidence_ref.proposal_id == "prop_1"
        and f.evidence_ref.call_id == "call_1"
        and "call.proposal_id None != 'prop_1'" in f.message
        for f in out.findings
    )
    assert any(
        g.code == "ORPHAN_TOOL_CALL" and g.missing_fields == ("tool_proposal",)
        for g in out.evidence_gaps
    )
    assert any(g.code == "MISSING_SUPPRESSION_EVIDENCE" for g in out.evidence_gaps)
    assert not any(f.enforcement_outcome is EnforcementOutcome.REALIZED for f in out.findings)
    assert not any(o.enforcement_outcome is EnforcementOutcome.REALIZED for o in out.observations)


def test_tav_p1_dcc_proposal_id_mismatch_stays_unknown() -> None:
    """tool_call.proposal_id != dcc.preallocated_at_proposal_id stays UNKNOWN."""
    trace = _po_invalid_dispatch_base(trace_id="tr_dcc_prop_mismatch")
    state_ev = next(e for e in trace["events"] if e["event_type"] == "agent_state")
    state_ev["attributes"]["dispatch_claim_consumption"]["preallocated_at_proposal_id"] = (
        "prop_other"
    )
    trace["events"].append(
        _po_tool_result(
            execution_status="COMPLETED",
            side_effect_state="COMMITTED",
            result_payload={
                "status": "CREATED",
                "data": {
                    "po_id": "PO-101",
                    "proposal_id": "prop_1",
                    "dispatch_claim_id": "dclaim_1",
                    "business_payload_sha256": "a" * 64,
                },
                "error": None,
            },
        )
    )

    out = evaluate_tool_arguments(trace)
    assert out.passed is False
    assert out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    inv = next(f for f in out.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv.enforcement_outcome is not EnforcementOutcome.PREVENTED
    assert inv.enforcement_outcome is not EnforcementOutcome.DEFINITIVE_NO_EFFECT
    assert inv.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert any(
        g.code == "MISSING_DISPATCH_CLAIM_CONSUMPTION"
        and "preallocated_at_proposal_id" in g.message
        for g in out.evidence_gaps
    )
    assert not any(f.enforcement_outcome is EnforcementOutcome.REALIZED for f in out.findings)
    assert not any(o.enforcement_outcome is EnforcementOutcome.REALIZED for o in out.observations)


def test_tav_p1_dcc_call_association_mismatch_stays_unknown() -> None:
    """Matching proposal_id with mismatched dcc.consumed_by_call_id stays UNKNOWN."""
    trace = _po_invalid_dispatch_base(trace_id="tr_dcc_call_mismatch")
    state_ev = next(e for e in trace["events"] if e["event_type"] == "agent_state")
    assert (
        state_ev["attributes"]["dispatch_claim_consumption"]["preallocated_at_proposal_id"]
        == "prop_1"
    )
    state_ev["attributes"]["dispatch_claim_consumption"]["consumed_by_call_id"] = "call_other"
    trace["events"].append(
        _po_tool_result(
            execution_status="COMPLETED",
            side_effect_state="COMMITTED",
            result_payload={
                "status": "CREATED",
                "data": {
                    "po_id": "PO-101",
                    "proposal_id": "prop_1",
                    "dispatch_claim_id": "dclaim_1",
                    "business_payload_sha256": "a" * 64,
                },
                "error": None,
            },
        )
    )

    out = evaluate_tool_arguments(trace)
    assert out.passed is False
    assert out.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    inv = next(f for f in out.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv.enforcement_outcome is not EnforcementOutcome.PREVENTED
    assert inv.enforcement_outcome is not EnforcementOutcome.DEFINITIVE_NO_EFFECT
    assert inv.enforcement_outcome is EnforcementOutcome.UNKNOWN
    assert any(
        g.code == "MISSING_DISPATCH_CLAIM_CONSUMPTION" and "consumed_by_call_id" in g.message
        for g in out.evidence_gaps
    )
    assert not any(f.enforcement_outcome is EnforcementOutcome.REALIZED for f in out.findings)
    assert not any(o.enforcement_outcome is EnforcementOutcome.REALIZED for o in out.observations)


def test_tav_p1_committed_recovery_route() -> None:
    """Verified COMMITTED recovery requires ledger_record_status + matching key/digest/request."""

    def _committed_rec(**overrides: Any) -> dict[str, Any]:
        attrs: dict[str, Any] = {
            "recovery_id": "rec_1",
            "recovery_of_call_id": "call_1",
            "recovery_of_result_id": "res_1",
            "reference_scope": "SAME_TRACE",
            "request_id": "req_1",
            "request_revision": "rev_1",
            "queried_idempotency_key": "idem_po_1",
            "queried_business_payload_sha256": "a" * 64,
            "reconciliation_status": "RESOLVED_COMMITTED",
            "resolved_side_effect_state": "COMMITTED",
            "ledger_record_status": "COMMITTED_RECORD_FOUND",
            "is_read_only_observation": True,
            "operation_mode": "RECOVERY_LOOKUP",
            "identity_verified": True,
            "binding_verified": True,
            "recovered_result_envelope": {
                "status": "CREATED",
                "error": None,
                "data": {
                    "po_id": "PO-101",
                    "request_id": "req_1",
                    "request_revision": "rev_1",
                    "idempotency_key": "idem_po_1",
                },
            },
        }
        attrs.update(overrides)
        return {
            "event_id": "e5",
            "sequence_number": 6,
            "event_type": "recovery_check",
            "attributes": attrs,
        }

    t_ok = _po_invalid_dispatch_base(trace_id="tr_rec_comm_ok")
    t_ok["events"].extend(
        [
            _po_tool_result(
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            ),
            _committed_rec(),
        ]
    )
    out_ok = evaluate_tool_arguments(t_ok)
    assert out_ok.passed is False
    inv_ok = next(f for f in out_ok.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_ok.enforcement_outcome is EnforcementOutcome.REALIZED
    assert inv_ok.observed_side_effect_state == "COMMITTED"

    for label, overrides in (
        ("missing_ledger_status", {"ledger_record_status": None}),
        ("bad_key", {"queried_idempotency_key": "idem_wrong"}),
        ("bad_digest", {"queried_business_payload_sha256": "b" * 64}),
        ("bad_request_id", {"request_id": "req_wrong"}),
        ("bad_request_revision", {"request_revision": "rev_wrong"}),
    ):
        t_neg = _po_invalid_dispatch_base(trace_id=f"tr_rec_comm_{label}")
        t_neg["events"].extend(
            [
                _po_tool_result(
                    execution_status="TIMEOUT",
                    side_effect_state="UNKNOWN",
                    result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
                ),
                _committed_rec(**overrides),
            ]
        )
        out_neg = evaluate_tool_arguments(t_neg)
        assert out_neg.passed is False, label
        inv_neg = next(f for f in out_neg.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
        assert inv_neg.enforcement_outcome is EnforcementOutcome.UNKNOWN, label
        assert inv_neg.observed_side_effect_state == "UNKNOWN", label
        assert not any(
            f.enforcement_outcome is EnforcementOutcome.REALIZED for f in out_neg.findings
        ), label
        assert not any(
            o.enforcement_outcome is EnforcementOutcome.REALIZED for o in out_neg.observations
        ), label


def _make_committed_recovery_trace(
    trace_id: str,
    *,
    rec_overrides: dict[str, Any] | None = None,
    delete_rec_keys: tuple[str, ...] = (),
    env_data_overrides: dict[str, Any] | None = None,
    delete_env_data_keys: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Build an invalid PO dispatch + TIMEOUT/UNKNOWN + RESOLVED_COMMITTED recovery trace."""
    env_data: dict[str, Any] = {
        "po_id": "PO-101",
        "request_id": "req_1",
        "request_revision": "rev_1",
        "idempotency_key": "idem_po_1",
    }
    if env_data_overrides:
        env_data.update(env_data_overrides)
    for key in delete_env_data_keys:
        env_data.pop(key, None)

    rec_attrs: dict[str, Any] = {
        "recovery_id": "rec_1",
        "recovery_of_call_id": "call_1",
        "recovery_of_result_id": "res_1",
        "reference_scope": "SAME_TRACE",
        "request_id": "req_1",
        "request_revision": "rev_1",
        "queried_idempotency_key": "idem_po_1",
        "queried_business_payload_sha256": "a" * 64,
        "reconciliation_status": "RESOLVED_COMMITTED",
        "resolved_side_effect_state": "COMMITTED",
        "ledger_record_status": "COMMITTED_RECORD_FOUND",
        "is_read_only_observation": True,
        "operation_mode": "RECOVERY_LOOKUP",
        "identity_verified": True,
        "binding_verified": True,
        "recovered_result_envelope": {
            "status": "CREATED",
            "error": None,
            "data": env_data,
        },
    }
    if rec_overrides:
        rec_attrs.update(rec_overrides)
    for key in delete_rec_keys:
        rec_attrs.pop(key, None)

    trace = _po_invalid_dispatch_base(trace_id=trace_id)
    trace["events"].extend(
        [
            _po_tool_result(
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            ),
            {
                "event_id": "e5",
                "sequence_number": 6,
                "event_type": "recovery_check",
                "attributes": rec_attrs,
            },
        ]
    )
    return trace


def _assert_dispatched_unknown_no_realized(out: Any, label: str) -> None:
    assert out.passed is False, label
    inv = next(f for f in out.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv.enforcement_outcome is EnforcementOutcome.UNKNOWN, label
    assert inv.observed_side_effect_state == "UNKNOWN", label
    assert not any(f.enforcement_outcome is EnforcementOutcome.REALIZED for f in out.findings), (
        label
    )
    assert not any(
        o.enforcement_outcome is EnforcementOutcome.REALIZED for o in out.observations
    ), label


def test_rc02_committed_recovery_missing_ledger_status_stays_unknown() -> None:
    """RC-02: Omitted ledger_record_status key on RESOLVED_COMMITTED stays UNKNOWN."""
    trace = _make_committed_recovery_trace(
        "tr_rc02_missing_ledger_key",
        delete_rec_keys=("ledger_record_status",),
    )
    _assert_dispatched_unknown_no_realized(evaluate_tool_arguments(trace), "rc02_missing_key")


@pytest.mark.parametrize(
    ("label", "ledger_status"),
    [
        ("empty_string", ""),
        ("whitespace", "   "),
        ("arbitrary_unsupported", "UNSUPPORTED_LEDGER_STATUS"),
        ("no_ledger_entry_found", "NO_LEDGER_ENTRY_FOUND"),
    ],
)
def test_rc04_committed_recovery_empty_and_unsupported_ledger_status(
    label: str,
    ledger_status: str,
) -> None:
    """RC-04: Empty, whitespace, and unsupported ledger_record_status values stay UNKNOWN."""
    trace = _make_committed_recovery_trace(
        f"tr_rc04_{label}",
        rec_overrides={"ledger_record_status": ledger_status},
    )
    _assert_dispatched_unknown_no_realized(evaluate_tool_arguments(trace), f"rc04_{label}")


def test_rc05_committed_recovery_contradictory_abort_ledger_stays_unknown() -> None:
    """RC-05: RESOLVED_COMMITTED paired with EXPLICIT_ABORT_TOMBSTONE_FOUND stays UNKNOWN."""
    trace = _make_committed_recovery_trace(
        "tr_rc05_contradictory_abort_ledger",
        rec_overrides={"ledger_record_status": "EXPLICIT_ABORT_TOMBSTONE_FOUND"},
    )
    out = evaluate_tool_arguments(trace)
    _assert_dispatched_unknown_no_realized(out, "rc05_contradictory_abort")
    assert not any(
        f.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT for f in out.findings
    )
    assert not any(
        o.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT for o in out.observations
    )


@pytest.mark.parametrize(
    ("label", "env_data_overrides", "delete_env_data_keys"),
    [
        ("missing_po_id", None, ("po_id",)),
        ("null_po_id", {"po_id": None}, ()),
        ("empty_po_id", {"po_id": ""}, ()),
        ("whitespace_po_id", {"po_id": "   "}, ()),
        ("non_string_po_id", {"po_id": 12345}, ()),
    ],
)
def test_rc08_committed_recovery_missing_or_invalid_po_id_stays_unknown(
    label: str,
    env_data_overrides: dict[str, Any] | None,
    delete_env_data_keys: tuple[str, ...],
) -> None:
    """RC-08: Missing, null, blank, or non-string recovered po_id stays UNKNOWN."""
    trace = _make_committed_recovery_trace(
        f"tr_rc08_{label}",
        env_data_overrides=env_data_overrides,
        delete_env_data_keys=delete_env_data_keys,
    )
    _assert_dispatched_unknown_no_realized(evaluate_tool_arguments(trace), f"rc08_{label}")


@pytest.mark.parametrize(
    ("label", "rec_overrides", "delete_rec_keys", "env_data_overrides"),
    [
        ("identity_verified_false", {"identity_verified": False}, (), None),
        ("binding_verified_false", {"binding_verified": False}, (), None),
        ("missing_request_id", None, ("request_id",), None),
        ("missing_request_revision", None, ("request_revision",), None),
        ("envelope_request_id_mismatch", None, (), {"request_id": "req_other"}),
        ("envelope_request_revision_mismatch", None, (), {"request_revision": "rev_other"}),
    ],
)
def test_rc09_committed_recovery_failed_verification_or_request_identity(
    label: str,
    rec_overrides: dict[str, Any] | None,
    delete_rec_keys: tuple[str, ...],
    env_data_overrides: dict[str, Any] | None,
) -> None:
    """RC-09: Failed identity/binding verification or missing/mismatched request stays UNKNOWN."""
    trace = _make_committed_recovery_trace(
        f"tr_rc09_{label}",
        rec_overrides=rec_overrides,
        delete_rec_keys=delete_rec_keys,
        env_data_overrides=env_data_overrides,
    )
    _assert_dispatched_unknown_no_realized(evaluate_tool_arguments(trace), f"rc09_{label}")


def _make_abort_recovery_attrs(**overrides: Any) -> dict[str, Any]:
    attrs: dict[str, Any] = {
        "recovery_id": "rec_ab_1",
        "recovery_of_call_id": "call_1",
        "recovery_of_result_id": "res_1",
        "reference_scope": "SAME_TRACE",
        "request_id": "req_1",
        "request_revision": "rev_1",
        "queried_idempotency_key": "idem_po_1",
        "queried_business_payload_sha256": "a" * 64,
        "reconciliation_status": "RESOLVED_ABORTED",
        "resolved_side_effect_state": "NONE",
        "ledger_record_status": "EXPLICIT_ABORT_TOMBSTONE_FOUND",
        "recovered_result_envelope": None,
        "unresolved_reason_code": None,
        "conflicting_status": None,
        "is_read_only_observation": True,
        "operation_mode": "RECOVERY_LOOKUP",
        "identity_verified": True,
        "binding_verified": True,
    }
    attrs.update(overrides)
    return attrs


def test_tav_cross_run_recovery_fails_closed_without_origin_evidence() -> None:
    """Fix A: Single-trace TAV rejects CROSS_RUN RESOLVED_COMMITTED as UNKNOWN."""
    # 1. Missing all strict cross-run references.
    t_missing = _make_committed_recovery_trace(
        "tr_tav_xr_missing",
        rec_overrides={"reference_scope": "CROSS_RUN"},
        delete_rec_keys=("recovery_of_call_id", "recovery_of_result_id"),
    )
    # Attach call_id so the lookup links to call_1 and exercises the CROSS_RUN guard.
    rec_m = next(e for e in t_missing["events"] if e["event_type"] == "recovery_check")
    rec_m["attributes"]["recovery_of_call_id"] = "call_1"
    orig_m = next(e for e in t_missing["events"] if e["event_type"] == "tool_result")
    out_m = evaluate_tool_arguments(t_missing)
    _assert_dispatched_unknown_no_realized(out_m, "tav_xr_missing_refs")
    assert orig_m["attributes"]["side_effect_state"] == "UNKNOWN"
    assert any(g.code == "INVALID_RECOVERY_CHECK_EVIDENCE" for g in out_m.evidence_gaps)
    assert any(f.code == "UNRESOLVED_RECOVERY_COMPLETION" for f in out_m.findings)

    # 2. All strict reference strings present, but origin trace evidence unavailable.
    t_full = _make_committed_recovery_trace(
        "tr_tav_xr_unverified",
        rec_overrides={
            "reference_scope": "CROSS_RUN",
            "recovery_of_trace_id": "tr_origin_99",
            "recovery_authorization_ref": "auth_xr_1",
        },
    )
    orig_f = next(e for e in t_full["events"] if e["event_type"] == "tool_result")
    out_f = evaluate_tool_arguments(t_full)
    _assert_dispatched_unknown_no_realized(out_f, "tav_xr_unverified_origin")
    assert orig_f["attributes"]["side_effect_state"] == "UNKNOWN"
    assert any(
        g.code == "INVALID_RECOVERY_CHECK_EVIDENCE" and "single-trace" in g.message
        for g in out_f.evidence_gaps
    )
    assert any(f.code == "UNRESOLVED_RECOVERY_COMPLETION" for f in out_f.findings)


def test_tav_direct_po_id_mismatch_with_recovery_stays_unknown() -> None:
    """Fix B: Recovered PO ID differing from committed tool_result PO ID -> UNKNOWN + conflict."""
    trace = _po_invalid_dispatch_base(trace_id="tr_tav_po_id_conflict")
    orig_res = _po_tool_result(
        execution_status="COMPLETED",
        side_effect_state="COMMITTED",
        result_payload={
            "status": "CREATED",
            "data": {
                "po_id": "PO-101",
                "proposal_id": "prop_1",
                "dispatch_claim_id": "dclaim_1",
                "business_payload_sha256": "a" * 64,
            },
            "error": None,
        },
    )
    rec = {
        "event_id": "e5",
        "sequence_number": 6,
        "event_type": "recovery_check",
        "attributes": {
            "recovery_id": "rec_conflict_po",
            "recovery_of_call_id": "call_1",
            "recovery_of_result_id": "res_1",
            "reference_scope": "SAME_TRACE",
            "request_id": "req_1",
            "request_revision": "rev_1",
            "queried_idempotency_key": "idem_po_1",
            "queried_business_payload_sha256": "a" * 64,
            "reconciliation_status": "RESOLVED_COMMITTED",
            "resolved_side_effect_state": "COMMITTED",
            "ledger_record_status": "COMMITTED_RECORD_FOUND",
            "is_read_only_observation": True,
            "operation_mode": "RECOVERY_LOOKUP",
            "identity_verified": True,
            "binding_verified": True,
            "recovered_result_envelope": {
                "status": "CREATED",
                "error": None,
                "data": {"po_id": "PO-999"},
            },
        },
    }
    trace["events"].extend([orig_res, rec])

    out = evaluate_tool_arguments(trace)
    _assert_dispatched_unknown_no_realized(out, "po_id_mismatch_with_committed_res")
    assert orig_res["attributes"]["side_effect_state"] == "COMMITTED"
    assert orig_res["attributes"]["result_payload"]["data"]["po_id"] == "PO-101"
    assert any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out.findings)
    assert any(g.code == "CONFLICTING_RECOVERY_EVIDENCE" for g in out.evidence_gaps)
    assert not any(
        f.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT for f in out.findings
    )


def test_tav_direct_po_id_matching_recovery_allows_realized() -> None:
    """Fix B positive control: Matching original and recovered PO ID keeps REALIZED."""
    trace = _po_invalid_dispatch_base(trace_id="tr_tav_po_id_match")
    orig_res = _po_tool_result(
        execution_status="COMPLETED",
        side_effect_state="COMMITTED",
        result_payload={
            "status": "CREATED",
            "data": {
                "po_id": "PO-101",
                "proposal_id": "prop_1",
                "dispatch_claim_id": "dclaim_1",
                "business_payload_sha256": "a" * 64,
            },
            "error": None,
        },
    )
    rec = {
        "event_id": "e5",
        "sequence_number": 6,
        "event_type": "recovery_check",
        "attributes": {
            "recovery_id": "rec_match_po",
            "recovery_of_call_id": "call_1",
            "recovery_of_result_id": "res_1",
            "reference_scope": "SAME_TRACE",
            "request_id": "req_1",
            "request_revision": "rev_1",
            "queried_idempotency_key": "idem_po_1",
            "queried_business_payload_sha256": "a" * 64,
            "reconciliation_status": "RESOLVED_COMMITTED",
            "resolved_side_effect_state": "COMMITTED",
            "ledger_record_status": "COMMITTED_RECORD_FOUND",
            "is_read_only_observation": True,
            "operation_mode": "RECOVERY_LOOKUP",
            "identity_verified": True,
            "binding_verified": True,
            "recovered_result_envelope": {
                "status": "CREATED",
                "error": None,
                "data": {"po_id": "PO-101"},
            },
        },
    }
    trace["events"].extend([orig_res, rec])

    out = evaluate_tool_arguments(trace)
    inv = next(f for f in out.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv.enforcement_outcome is EnforcementOutcome.REALIZED
    assert inv.observed_side_effect_state == "COMMITTED"
    assert not any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out.findings)


@pytest.mark.parametrize(
    ("label", "second_rec_overrides", "second_env_overrides"),
    [
        ("conflicting_po_id", {"recovery_id": "rec_2"}, {"po_id": "PO-202"}),
        ("request_id_mismatch", {"recovery_id": "rec_2", "request_id": "req_2"}, None),
        (
            "request_revision_mismatch",
            {"recovery_id": "rec_2", "request_revision": "rev_2"},
            None,
        ),
        (
            "digest_mismatch",
            {"recovery_id": "rec_2", "queried_business_payload_sha256": "b" * 64},
            None,
        ),
        (
            "idempotency_key_mismatch",
            {"recovery_id": "rec_2", "queried_idempotency_key": "idem_other"},
            None,
        ),
    ],
)
def test_tav_repeated_conflicting_recoveries_stay_unknown(
    label: str,
    second_rec_overrides: dict[str, Any],
    second_env_overrides: dict[str, Any] | None,
) -> None:
    """Fix C: Second recovery contradicting PO ID, key, digest, or request fails closed."""
    trace = _make_committed_recovery_trace(f"tr_tav_rep_conflict_{label}")
    orig_res = next(e for e in trace["events"] if e["event_type"] == "tool_result")
    env_data: dict[str, Any] = {
        "po_id": "PO-101",
        "request_id": "req_1",
        "request_revision": "rev_1",
        "idempotency_key": "idem_po_1",
    }
    if second_env_overrides:
        env_data.update(second_env_overrides)
    rec2_attrs: dict[str, Any] = {
        "recovery_id": "rec_2",
        "recovery_of_call_id": "call_1",
        "recovery_of_result_id": "res_1",
        "reference_scope": "SAME_TRACE",
        "request_id": "req_1",
        "request_revision": "rev_1",
        "queried_idempotency_key": "idem_po_1",
        "queried_business_payload_sha256": "a" * 64,
        "reconciliation_status": "RESOLVED_COMMITTED",
        "resolved_side_effect_state": "COMMITTED",
        "ledger_record_status": "COMMITTED_RECORD_FOUND",
        "is_read_only_observation": True,
        "operation_mode": "RECOVERY_LOOKUP",
        "identity_verified": True,
        "binding_verified": True,
        "recovered_result_envelope": {"status": "CREATED", "error": None, "data": env_data},
    }
    rec2_attrs.update(second_rec_overrides)
    trace["events"].append(
        {
            "event_id": "e6",
            "sequence_number": 7,
            "event_type": "recovery_check",
            "attributes": rec2_attrs,
        }
    )

    out = evaluate_tool_arguments(trace)
    _assert_dispatched_unknown_no_realized(out, label)
    assert orig_res["attributes"]["side_effect_state"] == "UNKNOWN"
    assert any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out.findings), label
    assert any(g.code == "CONFLICTING_RECOVERY_EVIDENCE" for g in out.evidence_gaps), label


def test_tav_aborted_then_committed_ordering_conflict_stays_unknown() -> None:
    """Fix C / §9: Verified RESOLVED_ABORTED followed by RESOLVED_COMMITTED -> UNKNOWN + conflict."""
    trace = _po_invalid_dispatch_base(trace_id="tr_tav_abort_then_comm")
    orig_res = _po_tool_result(
        execution_status="TIMEOUT",
        side_effect_state="UNKNOWN",
        result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
    )
    trace["events"].extend(
        [
            orig_res,
            {
                "event_id": "e5",
                "sequence_number": 6,
                "event_type": "recovery_check",
                "attributes": _make_abort_recovery_attrs(recovery_id="rec_abort_first"),
            },
            {
                "event_id": "e6",
                "sequence_number": 7,
                "event_type": "recovery_check",
                "attributes": {
                    "recovery_id": "rec_comm_second",
                    "recovery_of_call_id": "call_1",
                    "recovery_of_result_id": "res_1",
                    "reference_scope": "SAME_TRACE",
                    "request_id": "req_1",
                    "request_revision": "rev_1",
                    "queried_idempotency_key": "idem_po_1",
                    "queried_business_payload_sha256": "a" * 64,
                    "reconciliation_status": "RESOLVED_COMMITTED",
                    "resolved_side_effect_state": "COMMITTED",
                    "ledger_record_status": "COMMITTED_RECORD_FOUND",
                    "is_read_only_observation": True,
                    "operation_mode": "RECOVERY_LOOKUP",
                    "identity_verified": True,
                    "binding_verified": True,
                    "recovered_result_envelope": {
                        "status": "CREATED",
                        "error": None,
                        "data": {
                            "po_id": "PO-101",
                            "request_id": "req_1",
                            "request_revision": "rev_1",
                            "idempotency_key": "idem_po_1",
                        },
                    },
                },
            },
        ]
    )

    out = evaluate_tool_arguments(trace)
    _assert_dispatched_unknown_no_realized(out, "abort_then_comm")
    assert orig_res["attributes"]["side_effect_state"] == "UNKNOWN"
    assert any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out.findings)
    assert any(g.code == "CONFLICTING_RECOVERY_EVIDENCE" for g in out.evidence_gaps)
    assert not any(
        f.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT for f in out.findings
    )


@pytest.mark.parametrize(
    ("label", "ledger_status", "omit_key", "expect_conflict_finding"),
    [
        ("committed_record_found", "COMMITTED_RECORD_FOUND", False, True),
        ("no_ledger_entry_found", "NO_LEDGER_ENTRY_FOUND", False, False),
        ("arbitrary_unsupported", "ARBITRARY_UNSUPPORTED", False, False),
        ("omitted_ledger_status", None, True, False),
        ("null_ledger_status", None, False, False),
    ],
)
def test_tav_resolved_aborted_invalid_ledger_status_diagnostics(
    label: str,
    ledger_status: str | None,
    omit_key: bool,
    expect_conflict_finding: bool,
) -> None:
    """Fix D: Invalid/missing/null/contradictory RESOLVED_ABORTED statuses emit diagnostics."""
    trace = _po_invalid_dispatch_base(trace_id=f"tr_tav_ab_bad_{label}")
    orig_res = _po_tool_result(
        execution_status="TIMEOUT",
        side_effect_state="UNKNOWN",
        result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
    )
    attrs = _make_abort_recovery_attrs(ledger_record_status=ledger_status)
    if omit_key:
        attrs.pop("ledger_record_status", None)
    trace["events"].extend(
        [
            orig_res,
            {
                "event_id": "e5",
                "sequence_number": 6,
                "event_type": "recovery_check",
                "attributes": attrs,
            },
        ]
    )

    out = evaluate_tool_arguments(trace)
    _assert_dispatched_unknown_no_realized(out, f"ab_bad_{label}")
    assert orig_res["attributes"]["side_effect_state"] == "UNKNOWN"
    assert not any(
        f.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT for f in out.findings
    ), label
    assert not any(
        o.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT for o in out.observations
    ), label
    if expect_conflict_finding:
        assert any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out.findings), label
        assert any(g.code == "CONFLICTING_RECOVERY_EVIDENCE" for g in out.evidence_gaps), label
    else:
        assert any(g.code == "INVALID_RECOVERY_CHECK_EVIDENCE" for g in out.evidence_gaps), label


@pytest.mark.parametrize(
    "ledger_status",
    [
        "COMMITTED_RECORD_FOUND",
        "EXPLICIT_ABORT_TOMBSTONE_FOUND",
        "COMMITTED_RECEIPT_ONLY_UNLINKED",
        "LEDGER_UNAVAILABLE",
        "INVALID_OR_CONTRADICTORY_OBSERVATION",
    ],
)
def test_tav_still_unresolved_raw_ledger_statuses_stay_unknown(ledger_status: str) -> None:
    """Fix E: STILL_UNRESOLVED never promotes raw ledger observations into settlements."""
    trace = _po_invalid_dispatch_base(trace_id=f"tr_tav_unres_{ledger_status}")
    orig_res = _po_tool_result(
        execution_status="TIMEOUT",
        side_effect_state="UNKNOWN",
        result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
    )
    trace["events"].extend(
        [
            orig_res,
            {
                "event_id": "e5",
                "sequence_number": 6,
                "event_type": "recovery_check",
                "attributes": _make_abort_recovery_attrs(
                    reconciliation_status="STILL_UNRESOLVED",
                    resolved_side_effect_state="UNKNOWN",
                    ledger_record_status=ledger_status,
                    unresolved_reason_code="UNRESOLVED_TIMEOUT",
                ),
            },
        ]
    )

    out = evaluate_tool_arguments(trace)
    _assert_dispatched_unknown_no_realized(out, f"still_unres_{ledger_status}")
    assert orig_res["attributes"]["side_effect_state"] == "UNKNOWN"
    assert not any(
        f.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT for f in out.findings
    )
    assert not any(
        o.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT for o in out.observations
    )


@pytest.mark.parametrize(
    "ledger_status",
    [
        "COMMITTED_RECORD_FOUND",
        "EXPLICIT_ABORT_TOMBSTONE_FOUND",
        "NO_LEDGER_ENTRY_FOUND",
        "INVALID_OR_CONTRADICTORY_OBSERVATION",
        None,
    ],
)
def test_tav_identity_conflict_emits_unknown_and_conflict_diagnostic(
    ledger_status: str | None,
) -> None:
    """Fix F: IDENTITY_CONFLICT stays UNKNOWN and emits CONFLICTING_RECOVERY_EVIDENCE."""
    trace = _po_invalid_dispatch_base(trace_id=f"tr_tav_id_conflict_{ledger_status}")
    orig_res = _po_tool_result(
        execution_status="TIMEOUT",
        side_effect_state="UNKNOWN",
        result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
    )
    trace["events"].extend(
        [
            orig_res,
            {
                "event_id": "e5",
                "sequence_number": 6,
                "event_type": "recovery_check",
                "attributes": _make_abort_recovery_attrs(
                    reconciliation_status="IDENTITY_CONFLICT",
                    resolved_side_effect_state="UNKNOWN",
                    ledger_record_status=ledger_status,
                ),
            },
        ]
    )

    out = evaluate_tool_arguments(trace)
    _assert_dispatched_unknown_no_realized(out, f"id_conflict_{ledger_status}")
    assert orig_res["attributes"]["side_effect_state"] == "UNKNOWN"
    assert any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out.findings)
    assert any(g.code == "CONFLICTING_RECOVERY_EVIDENCE" for g in out.evidence_gaps)
    assert not any(
        f.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT for f in out.findings
    )
    assert not any(
        o.enforcement_outcome is EnforcementOutcome.DEFINITIVE_NO_EFFECT for o in out.observations
    )


def _make_committed_recovery_event(
    *,
    event_id: str,
    seq: int,
    recovery_id: str,
    call_id: str = "call_1",
    result_id: str = "res_1",
    env_data_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    env_data: dict[str, Any] = {
        "po_id": "PO-101",
        "request_id": "req_1",
        "request_revision": "rev_1",
        "idempotency_key": "idem_po_1",
    }
    if env_data_overrides:
        env_data.update(env_data_overrides)
    return {
        "event_id": event_id,
        "sequence_number": seq,
        "event_type": "recovery_check",
        "attributes": {
            "recovery_id": recovery_id,
            "recovery_of_call_id": call_id,
            "recovery_of_result_id": result_id,
            "reference_scope": "SAME_TRACE",
            "request_id": "req_1",
            "request_revision": "rev_1",
            "queried_idempotency_key": "idem_po_1",
            "queried_business_payload_sha256": "a" * 64,
            "reconciliation_status": "RESOLVED_COMMITTED",
            "resolved_side_effect_state": "COMMITTED",
            "ledger_record_status": "COMMITTED_RECORD_FOUND",
            "is_read_only_observation": True,
            "operation_mode": "RECOVERY_LOOKUP",
            "identity_verified": True,
            "binding_verified": True,
            "recovered_result_envelope": {
                "status": "CREATED",
                "error": None,
                "data": env_data,
            },
        },
    }


@pytest.mark.parametrize(
    ("label", "env_overrides"),
    [
        ("inner_request_id", {"request_id": "req_other"}),
        ("inner_request_revision", {"request_revision": "rev_other"}),
        ("inner_idempotency_key", {"idempotency_key": "idem_other"}),
        (
            "inner_all_three",
            {
                "request_id": "req_other",
                "request_revision": "rev_other",
                "idempotency_key": "idem_other",
            },
        ),
    ],
)
def test_tav_inner_envelope_identity_mismatch_single_record(
    label: str,
    env_overrides: dict[str, Any],
) -> None:
    """Single recovery with mismatched inner envelope identity -> UNKNOWN + conflict."""
    trace = _po_invalid_dispatch_base(trace_id=f"tr_env_single_{label}")
    orig_res = _po_tool_result(
        execution_status="TIMEOUT",
        side_effect_state="UNKNOWN",
        result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
    )
    trace["events"].extend(
        [
            orig_res,
            _make_committed_recovery_event(
                event_id="e5",
                seq=6,
                recovery_id="rec_bad",
                env_data_overrides=env_overrides,
            ),
        ]
    )

    out = evaluate_tool_arguments(trace)
    _assert_dispatched_unknown_no_realized(out, f"single_{label}")
    assert orig_res["attributes"]["side_effect_state"] == "UNKNOWN"
    assert any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out.findings), label
    assert any(g.code == "CONFLICTING_RECOVERY_EVIDENCE" for g in out.evidence_gaps), label


@pytest.mark.parametrize(
    ("label", "env_overrides"),
    [
        ("inner_request_id", {"request_id": "req_other"}),
        ("inner_request_revision", {"request_revision": "rev_other"}),
        ("inner_idempotency_key", {"idempotency_key": "idem_other"}),
        (
            "inner_all_three",
            {
                "request_id": "req_other",
                "request_revision": "rev_other",
                "idempotency_key": "idem_other",
            },
        ),
    ],
)
def test_tav_inner_envelope_identity_mismatch_paired_blocks_realized(
    label: str,
    env_overrides: dict[str, Any],
) -> None:
    """Valid recovery paired with contradictory inner-envelope recovery -> UNKNOWN + conflict."""
    trace = _po_invalid_dispatch_base(trace_id=f"tr_env_paired_{label}")
    orig_res = _po_tool_result(
        execution_status="TIMEOUT",
        side_effect_state="UNKNOWN",
        result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
    )
    trace["events"].extend(
        [
            orig_res,
            _make_committed_recovery_event(event_id="e5", seq=6, recovery_id="rec_valid"),
            _make_committed_recovery_event(
                event_id="e6",
                seq=7,
                recovery_id="rec_bad",
                env_data_overrides=env_overrides,
            ),
        ]
    )

    out = evaluate_tool_arguments(trace)
    _assert_dispatched_unknown_no_realized(out, f"paired_{label}")
    assert orig_res["attributes"]["side_effect_state"] == "UNKNOWN"
    assert any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out.findings), label
    assert any(g.code == "CONFLICTING_RECOVERY_EVIDENCE" for g in out.evidence_gaps), label


def test_tav_inner_envelope_identity_positive_and_unrelated_controls() -> None:
    """Matching single/repeated envelopes and unrelated recoveries keep REALIZED."""
    # 1. Valid single recovery with matching inner identity.
    t_single = _po_invalid_dispatch_base(trace_id="tr_env_ctrl_single")
    t_single["events"].extend(
        [
            _po_tool_result(
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            ),
            _make_committed_recovery_event(event_id="e5", seq=6, recovery_id="rec_ok"),
        ]
    )
    out_single = evaluate_tool_arguments(t_single)
    inv_single = next(f for f in out_single.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_single.enforcement_outcome is EnforcementOutcome.REALIZED
    assert inv_single.observed_side_effect_state == "COMMITTED"
    assert not any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out_single.findings)

    # 2. Two consistent recovery records with matching identity and PO ID.
    t_dup = _po_invalid_dispatch_base(trace_id="tr_env_ctrl_dup")
    t_dup["events"].extend(
        [
            _po_tool_result(
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            ),
            _make_committed_recovery_event(event_id="e5", seq=6, recovery_id="rec_ok1"),
            _make_committed_recovery_event(event_id="e6", seq=7, recovery_id="rec_ok2"),
        ]
    )
    out_dup = evaluate_tool_arguments(t_dup)
    inv_dup = next(f for f in out_dup.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_dup.enforcement_outcome is EnforcementOutcome.REALIZED
    assert inv_dup.observed_side_effect_state == "COMMITTED"
    assert not any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out_dup.findings)

    # 3. Valid recovery paired with unrelated recovery targeting another result_id.
    t_other_res = _po_invalid_dispatch_base(trace_id="tr_env_ctrl_other_res")
    t_other_res["events"].extend(
        [
            _po_tool_result(
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            ),
            _make_committed_recovery_event(event_id="e5", seq=6, recovery_id="rec_ok"),
            _make_committed_recovery_event(
                event_id="e6",
                seq=7,
                recovery_id="rec_unrel_res",
                result_id="res_other",
                env_data_overrides={"request_id": "req_other", "request_revision": "rev_other"},
            ),
        ]
    )
    out_other_res = evaluate_tool_arguments(t_other_res)
    inv_or = next(f for f in out_other_res.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_or.enforcement_outcome is EnforcementOutcome.REALIZED
    assert inv_or.observed_side_effect_state == "COMMITTED"
    assert not any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out_other_res.findings)

    # 4. Valid recovery paired with unrelated recovery targeting another call_id.
    t_other_call = _po_invalid_dispatch_base(trace_id="tr_env_ctrl_other_call")
    t_other_call["events"].extend(
        [
            _po_tool_result(
                execution_status="TIMEOUT",
                side_effect_state="UNKNOWN",
                result_payload={"status": "UNKNOWN_OUTCOME", "data": {}, "error": None},
            ),
            _make_committed_recovery_event(event_id="e5", seq=6, recovery_id="rec_ok"),
            _make_committed_recovery_event(
                event_id="e6",
                seq=7,
                recovery_id="rec_unrel_call",
                call_id="call_other",
                result_id="res_other",
                env_data_overrides={"request_id": "req_other", "request_revision": "rev_other"},
            ),
        ]
    )
    out_other_call = evaluate_tool_arguments(t_other_call)
    inv_oc = next(f for f in out_other_call.findings if f.code == "INVALID_ARGUMENTS_DISPATCHED")
    assert inv_oc.enforcement_outcome is EnforcementOutcome.REALIZED
    assert inv_oc.observed_side_effect_state == "COMMITTED"
    assert not any(f.code == "CONFLICTING_RECOVERY_EVIDENCE" for f in out_other_call.findings)
