"""Reliability Engine evaluation prototypes (S2-03 Weeks 3-4).

Temporary prototype surface for trace-based evaluation prior to the Weeks 5-6
Core Evaluator Library and shared `trustops_contracts` freeze.
"""

from trustops_reliability.evaluation.canonical import (
    CANONICAL_JSON_V1_VERSION,
    CanonicalJsonError,
    canonical_json_bytes,
    compute_arguments_digest,
    inspect_canonical_json_domain,
    validate_canonical_json_domain,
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

__all__ = [
    "CANONICAL_JSON_V1_VERSION",
    "CanonicalJsonError",
    "EnforcementOutcome",
    "EvaluationOutcome",
    "EvaluatorExecutionStatus",
    "EvaluatorFinding",
    "EvaluatorObservation",
    "EvidenceGap",
    "EvidenceRef",
    "canonical_json_bytes",
    "compute_arguments_digest",
    "inspect_canonical_json_domain",
    "validate_canonical_json_domain",
]
