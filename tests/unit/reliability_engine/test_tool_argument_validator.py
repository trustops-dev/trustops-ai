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
    """TAV-05: Dispatched invalid arguments report REALIZED; side effect only from tool_result."""
    trace_no_result = {
        "trace_id": "tr_tav_05a",
        "application_type": "agent",
        "events": [
            _make_proposal(proposed_arguments={"request_id": "req_1", "quantity": "bad"}),
            _make_validation(
                validation_status="INVALID_SCHEMA_OR_TYPE",
                normalized_arguments=None,
                validation_errors=[{"field": "quantity", "code": "TYPE_ERROR"}],
            ),
            _make_call(arguments={"request_id": "req_1", "quantity": "bad"}),
        ],
    }
    outcome_a = evaluate_tool_arguments(trace_no_result)

    assert outcome_a.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome_a.passed is False
    assert len(outcome_a.findings) == 1
    f_a = outcome_a.findings[0]
    assert f_a.code == "INVALID_ARGUMENTS_DISPATCHED"
    assert f_a.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
    assert f_a.enforcement_outcome is EnforcementOutcome.REALIZED
    assert f_a.observed_side_effect_state is None
    assert f_a.evidence_ref.call_id == "call_1"

    trace_with_result = {
        "trace_id": "tr_tav_05b",
        "application_type": "agent",
        "events": [*trace_no_result["events"], _make_result(side_effect_state="COMMITTED")],
    }
    outcome_b = evaluate_tool_arguments(trace_with_result)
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

    # Contradictory suppression AND tool_call on VALID proposal -> AMBIGUOUS + REALIZED.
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
    assert any(
        f.code == "AMBIGUOUS_SUPPRESSION_EVIDENCE"
        and f.enforcement_outcome is EnforcementOutcome.REALIZED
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
