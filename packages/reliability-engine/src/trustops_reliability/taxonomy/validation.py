"""Pure validation for primary and secondary Failure Taxonomy labels.

Canonical Path:
    packages/reliability-engine/src/trustops_reliability/taxonomy/validation.py
Owner:
    Ahmed Ragab (AI Reliability & Machine Learning Engineer)
Status:
    Week 2 Core Deliverable (TAI-EP03) — scoped to explicit taxonomy labels only.

This module deliberately does not arbitrate event-level findings, inspect raw trace
payloads, implement inference projection, or validate tool lifecycle events.
"""

from __future__ import annotations

from collections.abc import Sequence

from trustops_reliability.taxonomy._adapters import (
    FailureClass,
    FailureTaxonomySpec,
    ValidationResult,
)
from trustops_reliability.taxonomy.loader import get_class_spec, load_failure_taxonomy

__all__ = ["validate_primary_and_secondary_labels"]


def _normalize_failure_class(
    value: FailureClass | str,
    field_name: str,
) -> tuple[FailureClass | None, str | None]:
    """Normalize an enum/string label without accepting unknown values."""
    if isinstance(value, FailureClass):
        return value, None
    if not isinstance(value, str):
        return None, f"{field_name} must be a FailureClass or string; got {type(value).__name__}."
    try:
        return FailureClass(value), None
    except ValueError:
        return None, f"{field_name} contains unknown FailureClass value {value!r}."


def validate_primary_and_secondary_labels(
    primary_label: FailureClass | str,
    secondary_findings: Sequence[FailureClass | str] | None = None,
    taxonomy: FailureTaxonomySpec | None = None,
) -> ValidationResult:
    """Validate invariants for an explicit primary label and secondary findings.

    Enforced invariants:
    - Every supplied label is a valid ``FailureClass``.
    - ``NORMAL`` is exclusive: it must be the primary label with no secondaries,
      and it may never appear among secondary findings.
    - Secondary findings contain no duplicates and never repeat the primary label.
    - The primary label's precedence tier is equal to or higher than each secondary
      label's tier (lower tier numbers represent higher precedence).
    - Same-tier combinations are neutral to array order. This function does not
      apply the taxonomy's event-level tie-breaker or select/arbitrate labels.

    ``secondary_findings=None`` is treated as an empty sequence. A bare string or
    bytes object is rejected rather than being interpreted as a sequence of labels.
    """
    errors: list[str] = []

    normalized_primary, primary_error = _normalize_failure_class(primary_label, "primary_label")
    if primary_error is not None:
        errors.append(primary_error)

    if secondary_findings is None:
        secondary_values: Sequence[FailureClass | str] = ()
    elif isinstance(secondary_findings, (str, bytes, bytearray)):
        return ValidationResult.invalid(
            "secondary_findings must be a sequence of FailureClass values, "
            "not a string or bytes object."
        )
    elif isinstance(secondary_findings, Sequence):
        secondary_values = secondary_findings
    else:
        return ValidationResult.invalid(
            "secondary_findings must be a sequence of FailureClass values or None."
        )

    normalized_secondaries: list[FailureClass] = []
    for index, value in enumerate(secondary_values):
        normalized_value, secondary_error = _normalize_failure_class(
            value,
            f"secondary_findings[{index}]",
        )
        if secondary_error is not None:
            errors.append(secondary_error)
        elif normalized_value is not None:
            normalized_secondaries.append(normalized_value)

    if errors:
        return ValidationResult.invalid(*errors)

    # The following checks operate on normalized enum values so mixed enum/string
    # representations cannot bypass duplicate or exclusivity detection.
    assert normalized_primary is not None

    if normalized_primary is FailureClass.NORMAL and normalized_secondaries:
        errors.append("NORMAL cannot be the primary label when secondary findings are present.")

    if FailureClass.NORMAL in normalized_secondaries:
        errors.append("NORMAL cannot appear in secondary_findings.")

    if normalized_primary in normalized_secondaries:
        errors.append("The primary label cannot also appear in secondary_findings.")

    seen_secondaries: set[FailureClass] = set()
    for secondary in normalized_secondaries:
        if secondary in seen_secondaries:
            errors.append(f"Duplicate secondary finding: {secondary.value}.")
        else:
            seen_secondaries.add(secondary)

    if errors:
        return ValidationResult.invalid(*errors)

    active_taxonomy = taxonomy if taxonomy is not None else load_failure_taxonomy()
    primary_tier = get_class_spec(normalized_primary, active_taxonomy).precedence_tier

    for secondary in normalized_secondaries:
        secondary_tier = get_class_spec(secondary, active_taxonomy).precedence_tier
        if primary_tier > secondary_tier:
            errors.append(
                "Primary label "
                f"{normalized_primary.value} (tier {primary_tier}) cannot outrank secondary "
                f"finding {secondary.value} (tier {secondary_tier}); the primary tier must "
                "be numerically less than or equal to each secondary tier."
            )

    if errors:
        return ValidationResult.invalid(*errors)
    return ValidationResult.valid()
