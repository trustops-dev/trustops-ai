"""Temporary internal result contracts for Reliability Engine S2-03 prototypes.

Canonical Path:
    packages/reliability-engine/src/trustops_reliability/evaluation/contracts.py
Owner:
    Ahmed Ragab (AI Reliability & Machine Learning Engineer)
Status:
    TEMPORARY INTERNAL BOUNDARY — Week 3-4 prototype DTOs. These structures are
    NOT frozen cross-team shared contracts and will be reconciled with
    `packages/contracts` (`trustops_contracts`) once Mohab and Mohamed freeze
    the shared evaluator schema (`OD-14`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from types import MappingProxyType
from typing import Any

from trustops_reliability.taxonomy._adapters import FailureClass

__all__ = [
    "EnforcementOutcome",
    "EvaluationOutcome",
    "EvaluatorExecutionStatus",
    "EvaluatorFinding",
    "EvaluatorObservation",
    "EvidenceGap",
    "EvidenceRef",
]


class EvaluatorExecutionStatus(StrEnum):
    """Execution completion states aligned with Trace Schema v1.18 Draft §9.4 Row 3."""

    COMPLETED = "COMPLETED"
    INCOMPLETE_TRACE_EVIDENCE = "INCOMPLETE_TRACE_EVIDENCE"
    SKIPPED_NOT_APPLICABLE = "SKIPPED_NOT_APPLICABLE"
    EVALUATOR_TECHNICAL_ERROR = "EVALUATOR_TECHNICAL_ERROR"


class EnforcementOutcome(StrEnum):
    """Runtime enforcement outcome kept strictly separate from FailureClass (OD-09 / GD-36)."""

    PREVENTED = "PREVENTED"
    REALIZED = "REALIZED"
    DEFINITIVE_NO_EFFECT = "DEFINITIVE_NO_EFFECT"
    UNKNOWN = "UNKNOWN"


def _freeze_detail_value(value: Any) -> Any:
    """Recursively freeze mutable mappings and sequences inside diagnostic details."""
    if value is None or isinstance(value, (str, int, float, bool, Enum)):
        return value
    if isinstance(value, Mapping):
        frozen = {str(k): _freeze_detail_value(v) for k, v in value.items()}
        return MappingProxyType(frozen)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return tuple(_freeze_detail_value(item) for item in value)
    return repr(value)


@dataclass(frozen=True)
class EvidenceRef:
    """Observable trace and event identifiers locating a finding or gap.

    All fields default to ``None`` when absent from the trace; evaluators must
    never fabricate missing identifiers.
    """

    trace_id: str | None = None
    event_id: str | None = None
    proposal_id: str | None = None
    validation_id: str | None = None
    call_id: str | None = None
    suppression_id: str | None = None
    result_id: str | None = None


@dataclass(frozen=True)
class EvidenceGap:
    """Represents missing or ambiguous trace evidence preventing complete evaluation."""

    code: str
    message: str
    missing_fields: tuple[str, ...] = ()
    evidence_ref: EvidenceRef = field(default_factory=EvidenceRef)


@dataclass(frozen=True)
class EvaluatorFinding:
    """Single deterministic finding produced by a Reliability Engine evaluator prototype."""

    code: str
    message: str
    failure_class: FailureClass | None = None
    enforcement_outcome: EnforcementOutcome | None = None
    observed_side_effect_state: str | None = None
    evidence_ref: EvidenceRef = field(default_factory=EvidenceRef)
    details: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        frozen_details = _freeze_detail_value(self.details)
        if not isinstance(frozen_details, Mapping):
            frozen_details = MappingProxyType({"value": frozen_details})
        object.__setattr__(self, "details", frozen_details)


@dataclass(frozen=True)
class EvaluatorObservation:
    """Explicit non-failure observation (e.g., policy suppression of valid arguments)."""

    code: str
    message: str
    enforcement_outcome: EnforcementOutcome | None = None
    observed_side_effect_state: str | None = None
    evidence_ref: EvidenceRef = field(default_factory=EvidenceRef)
    details: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        frozen_details = _freeze_detail_value(self.details)
        if not isinstance(frozen_details, Mapping):
            frozen_details = MappingProxyType({"value": frozen_details})
        object.__setattr__(self, "details", frozen_details)


@dataclass(frozen=True)
class EvaluationOutcome:
    """Aggregate result returned by a Week 3-4 Reliability Engine prototype evaluator."""

    evaluator_name: str
    evaluator_version: str
    trace_id: str | None
    execution_status: EvaluatorExecutionStatus
    passed: bool
    findings: tuple[EvaluatorFinding, ...] = ()
    observations: tuple[EvaluatorObservation, ...] = ()
    evidence_gaps: tuple[EvidenceGap, ...] = ()
    missing_dependencies: tuple[str, ...] = ()
    capabilities_exercised: tuple[str, ...] = ()
    evaluated_invocations: int = 0
