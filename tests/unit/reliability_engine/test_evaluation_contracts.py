"""Unit tests for temporary internal Reliability Engine evaluation contracts."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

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


def test_valid_evaluation_outcome_construction() -> None:
    outcome = EvaluationOutcome(
        evaluator_name="tool_argument_validator",
        evaluator_version="0.2.0-prototype",
        trace_id="tr_proc_101",
        execution_status=EvaluatorExecutionStatus.COMPLETED,
        passed=True,
        capabilities_exercised=("GENERIC_CANONICAL_JSON", "RUNTIME_REPORTED_ARGUMENT_VALIDATION"),
        missing_dependencies=("APPROVED_TOOL_SCHEMAS",),
        evaluated_invocations=1,
    )

    assert outcome.execution_status is EvaluatorExecutionStatus.COMPLETED
    assert outcome.passed is True
    assert outcome.findings == ()
    assert outcome.observations == ()
    assert outcome.evidence_gaps == ()
    assert outcome.evaluated_invocations == 1
    assert outcome.missing_dependencies == ("APPROVED_TOOL_SCHEMAS",)


def test_finding_preserves_evidence_ref_and_freezes_details() -> None:
    ref = EvidenceRef(
        trace_id="tr_001",
        event_id="e3",
        proposal_id="prop_1",
        validation_id="val_1",
    )
    finding = EvaluatorFinding(
        code="INVALID_TOOL_ARGUMENTS",
        message="Invalid quantity field",
        failure_class=FailureClass.INVALID_TOOL_ARGUMENTS,
        enforcement_outcome=EnforcementOutcome.PREVENTED,
        observed_side_effect_state="NONE",
        evidence_ref=ref,
        details={"validation_errors": [{"field": "quantity", "code": "MIN_VALUE"}]},
    )

    assert finding.evidence_ref.trace_id == "tr_001"
    assert finding.evidence_ref.call_id is None
    assert finding.evidence_ref.result_id is None
    assert finding.failure_class is FailureClass.INVALID_TOOL_ARGUMENTS
    assert finding.enforcement_outcome is EnforcementOutcome.PREVENTED
    assert finding.observed_side_effect_state == "NONE"

    with pytest.raises((TypeError, FrozenInstanceError)):
        finding.details["extra"] = "mutated"  # type: ignore[index]


def test_observation_remains_distinct_from_failure_findings() -> None:
    obs = EvaluatorObservation(
        code="VALID_ARGUMENTS_SUPPRESSED",
        message="Valid arguments suppressed by PRE_TOOL_POLICY_GATE",
        enforcement_outcome=EnforcementOutcome.PREVENTED,
        observed_side_effect_state="NONE",
        evidence_ref=EvidenceRef(
            trace_id="tr_003",
            event_id="e4",
            proposal_id="prop_3",
            validation_id="val_3",
            suppression_id="sup_3",
        ),
        details={"blocking_policy_ids": ["PROC-SUPPLIER-01"]},
    )
    outcome = EvaluationOutcome(
        evaluator_name="tool_argument_validator",
        evaluator_version="0.2.0-prototype",
        trace_id="tr_003",
        execution_status=EvaluatorExecutionStatus.COMPLETED,
        passed=True,
        observations=(obs,),
    )

    assert outcome.passed is True
    assert outcome.findings == ()
    assert len(outcome.observations) == 1
    assert outcome.observations[0].enforcement_outcome is EnforcementOutcome.PREVENTED
    with pytest.raises((TypeError, FrozenInstanceError)):
        obs.details["extra"] = "mutated"  # type: ignore[index]


def test_execution_status_and_enforcement_outcome_separation() -> None:
    assert set(EvaluatorExecutionStatus) == {
        "COMPLETED",
        "INCOMPLETE_TRACE_EVIDENCE",
        "SKIPPED_NOT_APPLICABLE",
        "EVALUATOR_TECHNICAL_ERROR",
    }
    assert set(EnforcementOutcome) == {
        "PREVENTED",
        "REALIZED",
        "DEFINITIVE_NO_EFFECT",
        "UNKNOWN",
    }
    # Enforcement outcomes remain disjoint from FailureClass enum members.
    assert set(EnforcementOutcome).isdisjoint(set(FailureClass))


def test_missing_evidence_gap_representation() -> None:
    gap = EvidenceGap(
        code="MISSING_ARGUMENT_VALIDATION",
        message="Proposal lacks argument_validation event",
        missing_fields=("argument_validation",),
        evidence_ref=EvidenceRef(trace_id="tr_002", event_id="e2", proposal_id="prop_2"),
    )
    outcome = EvaluationOutcome(
        evaluator_name="tool_argument_validator",
        evaluator_version="0.2.0-prototype",
        trace_id="tr_002",
        execution_status=EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE,
        passed=False,
        evidence_gaps=(gap,),
    )

    assert outcome.execution_status is EvaluatorExecutionStatus.INCOMPLETE_TRACE_EVIDENCE
    assert outcome.passed is False
    assert outcome.evidence_gaps[0].missing_fields == ("argument_validation",)
    assert outcome.evidence_gaps[0].evidence_ref.validation_id is None
