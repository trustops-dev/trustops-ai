"""Temporary typed adapters and protocol definitions for the Reliability Engine taxonomy foundation.

Canonical Path:
    packages/reliability-engine/src/trustops_reliability/taxonomy/_adapters.py
Owner:
    Ahmed Ragab (AI Reliability & Machine Learning Engineer)
Status:
    TEMPORARY ADAPTER LAYER — Authorized for Week 2 integration under Trace Schema v1.18.0-draft.

Note:
    These adapters isolate temporary internal interfaces so they can later be replaced
    cleanly by canonical shared contracts from `packages/contracts` (`trustops_contracts.enums`,
    `trustops_contracts.failures`, and `trustops_contracts.rca`) once ratified and released.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, StrEnum
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable


class FailureClass(StrEnum):
    """Canonical 9 primary failure classes defined by the TrustOps failure taxonomy."""

    NORMAL = "NORMAL"
    RETRIEVAL_FAILURE = "RETRIEVAL_FAILURE"
    HALLUCINATION = "HALLUCINATION"
    TOOL_SELECTION_ERROR = "TOOL_SELECTION_ERROR"
    INVALID_TOOL_ARGUMENTS = "INVALID_TOOL_ARGUMENTS"
    WORKFLOW_VIOLATION = "WORKFLOW_VIOLATION"
    POLICY_VIOLATION = "POLICY_VIOLATION"
    PROMPT_INJECTION = "PROMPT_INJECTION"
    UNSUPPORTED_COMPLETION = "UNSUPPORTED_COMPLETION"


class RCACandidate(StrEnum):
    """Canonical 9 root-cause analysis candidates defined by the TrustOps failure taxonomy."""

    PROMPT = "prompt"
    RETRIEVER = "retriever"
    RETRIEVED_CONTEXT = "retrieved_context"
    MODEL_GENERATION = "model_generation"
    TOOL_SELECTION = "tool_selection"
    TOOL_ARGUMENTS = "tool_arguments"
    AGENT_WORKFLOW = "agent_workflow"
    POLICY_CONFIGURATION = "policy_configuration"
    MALICIOUS_INPUT = "malicious_input"


def _freeze_value(val: Any) -> Any:
    """Recursively freeze mappings into MappingProxyType and sequences into tuples.

    Rejects unsupported mutable or non-standard YAML value types and non-string mapping keys.
    """
    if val is None or isinstance(val, (str, int, float, bool, Enum)):
        return val
    if isinstance(val, (dict, Mapping)):
        frozen_dict: dict[str, Any] = {}
        for k, v in val.items():
            if not isinstance(k, str):
                raise TypeError(
                    f"Unsupported mapping key type: {type(k).__name__} ({k!r}). Mapping keys must be strings."
                )
            frozen_dict[k] = _freeze_value(v)
        return MappingProxyType(frozen_dict)
    if isinstance(val, (list, tuple)):
        return tuple(_freeze_value(item) for item in val)
    raise TypeError(f"Unsupported YAML value type for taxonomy specification: {type(val).__name__}")


@runtime_checkable
class FailureClassSpec(Protocol):
    """Structural protocol declaring read-only properties of a primary failure class specification."""

    @property
    def class_id(self) -> str: ...

    @property
    def numeric_code(self) -> int: ...

    @property
    def is_failure(self) -> bool: ...

    @property
    def precedence_tier(self) -> int: ...

    @property
    def applicable_applications(self) -> tuple[str, ...]: ...

    @property
    def formal_definition(self) -> str: ...

    @property
    def inclusion_criteria(self) -> tuple[str, ...]: ...

    @property
    def exclusion_criteria(self) -> tuple[str, ...]: ...

    @property
    def boundary_rules(self) -> tuple[str, ...]: ...

    @property
    def representative_scenario(self) -> Mapping[str, Any]: ...

    @property
    def observable_failure_mechanism(self) -> str: ...

    @property
    def required_trace_evidence(self) -> tuple[str, ...]: ...

    @property
    def expected_evaluator_signals(self) -> Mapping[str, Any]: ...

    @property
    def ground_truth_sources(self) -> tuple[str, ...]: ...

    @property
    def primary_evaluation_metrics(self) -> tuple[str, ...]: ...

    @property
    def likely_rca_candidates(self) -> tuple[str, ...]: ...


@runtime_checkable
class RCACandidateSpec(Protocol):
    """Structural protocol declaring read-only properties of an RCA candidate specification."""

    @property
    def cause_id(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def associated_failure_classes(self) -> tuple[str, ...]: ...


@runtime_checkable
class FailureTaxonomySpec(Protocol):
    """Structural protocol declaring read-only properties of the complete failure taxonomy specification."""

    @property
    def schema_version(self) -> str: ...

    @property
    def taxonomy_version(self) -> str: ...

    @property
    def status(self) -> str: ...

    @property
    def owner(self) -> str: ...

    @property
    def last_updated(self) -> str: ...

    @property
    def taxonomy_hash(self) -> str: ...

    @property
    def governance_rules(self) -> Mapping[str, Any]: ...

    @property
    def primary_classes(self) -> Mapping[str, FailureClassSpec]: ...

    @property
    def rca_candidates(self) -> Mapping[str, RCACandidateSpec]: ...

    @property
    def raw_data(self) -> Mapping[str, Any]: ...


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Immutable result returned by deterministic taxonomy validation APIs.

    This temporary adapter is intentionally local to Reliability Engine and will be
    replaced by the canonical ``trustops_contracts.evaluations.ValidationResult``
    when Mohab publishes the shared Contracts package.
    """

    is_valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Reject mutable/non-string collections at the adapter boundary."""
        if not isinstance(self.is_valid, bool):
            raise TypeError("ValidationResult.is_valid must be a boolean.")
        for field_name, values in (("errors", self.errors), ("warnings", self.warnings)):
            if not isinstance(values, tuple) or any(not isinstance(item, str) for item in values):
                raise TypeError(f"ValidationResult.{field_name} must be a tuple of strings.")

    @classmethod
    def valid(cls, warnings: tuple[str, ...] = ()) -> ValidationResult:
        """Create a successful validation result."""
        return cls(is_valid=True, errors=(), warnings=warnings)

    @classmethod
    def invalid(
        cls,
        *errors: str,
        warnings: tuple[str, ...] = (),
    ) -> ValidationResult:
        """Create a failed validation result with one or more error messages."""
        return cls(is_valid=False, errors=tuple(errors), warnings=warnings)


@dataclass(frozen=True, slots=True)
class _ImmutableFailureClassSpec:
    """Internal concrete frozen implementation of FailureClassSpec."""

    class_id: str
    numeric_code: int
    is_failure: bool
    precedence_tier: int
    applicable_applications: tuple[str, ...]
    formal_definition: str
    inclusion_criteria: tuple[str, ...]
    exclusion_criteria: tuple[str, ...]
    boundary_rules: tuple[str, ...]
    representative_scenario: Mapping[str, Any]
    observable_failure_mechanism: str
    required_trace_evidence: tuple[str, ...]
    expected_evaluator_signals: Mapping[str, Any]
    ground_truth_sources: tuple[str, ...]
    primary_evaluation_metrics: tuple[str, ...]
    likely_rca_candidates: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _ImmutableRCACandidateSpec:
    """Internal concrete frozen implementation of RCACandidateSpec."""

    cause_id: str
    description: str
    associated_failure_classes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _ImmutableFailureTaxonomySpec:
    """Internal concrete frozen implementation of FailureTaxonomySpec."""

    schema_version: str
    taxonomy_version: str
    status: str
    owner: str
    last_updated: str
    taxonomy_hash: str
    governance_rules: Mapping[str, Any]
    primary_classes: Mapping[str, FailureClassSpec]
    rca_candidates: Mapping[str, RCACandidateSpec]
    raw_data: Mapping[str, Any]
