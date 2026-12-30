"""Unit tests for primary/secondary Failure Taxonomy label validation.

Canonical Path:
    tests/unit/reliability_engine/test_taxonomy_validation.py
Owner:
    Ahmed Ragab (AI Reliability & Machine Learning Engineer)
Status:
    Week 2 Core Test Suite (TAI-EP03).

These tests cover label-combination invariants only. They intentionally do not test
raw traces, inference projection, event-level arbitration, or lifecycle validation.
"""

from __future__ import annotations

import unittest

from trustops_reliability.taxonomy._adapters import FailureClass, ValidationResult
from trustops_reliability.taxonomy.validation import validate_primary_and_secondary_labels


class TestPrimaryAndSecondaryLabelValidation(unittest.TestCase):
    """Verify the narrow, deterministic primary/secondary label contract."""

    def test_normal_with_no_secondary_findings_is_valid(self) -> None:
        result = validate_primary_and_secondary_labels(FailureClass.NORMAL, [])
        self.assertIsInstance(result, ValidationResult)
        self.assertTrue(result.is_valid)
        self.assertEqual(result.errors, ())

    def test_normal_primary_with_secondary_finding_is_rejected(self) -> None:
        result = validate_primary_and_secondary_labels(
            FailureClass.NORMAL,
            [FailureClass.HALLUCINATION],
        )
        self.assertFalse(result.is_valid)
        self.assertTrue(any("NORMAL" in error for error in result.errors))

    def test_normal_is_rejected_as_secondary_finding(self) -> None:
        result = validate_primary_and_secondary_labels(
            FailureClass.RETRIEVAL_FAILURE,
            [FailureClass.NORMAL],
        )
        self.assertFalse(result.is_valid)
        self.assertTrue(any("NORMAL" in error for error in result.errors))

    def test_primary_label_cannot_be_repeated_as_secondary(self) -> None:
        result = validate_primary_and_secondary_labels(
            FailureClass.HALLUCINATION,
            [FailureClass.HALLUCINATION],
        )
        self.assertFalse(result.is_valid)
        self.assertTrue(any("primary label" in error for error in result.errors))

    def test_duplicate_secondary_findings_are_rejected(self) -> None:
        result = validate_primary_and_secondary_labels(
            FailureClass.RETRIEVAL_FAILURE,
            [FailureClass.HALLUCINATION, FailureClass.HALLUCINATION],
        )
        self.assertFalse(result.is_valid)
        self.assertTrue(any("Duplicate secondary" in error for error in result.errors))

    def test_enum_and_string_forms_are_normalized_before_duplicate_checks(self) -> None:
        result = validate_primary_and_secondary_labels(
            "RETRIEVAL_FAILURE",
            [FailureClass.HALLUCINATION, "HALLUCINATION"],
        )
        self.assertFalse(result.is_valid)
        self.assertTrue(any("Duplicate secondary" in error for error in result.errors))

    def test_valid_inter_tier_precedence_combinations(self) -> None:
        valid_pairs = (
            (FailureClass.PROMPT_INJECTION, [FailureClass.POLICY_VIOLATION]),
            (FailureClass.RETRIEVAL_FAILURE, [FailureClass.HALLUCINATION]),
            (FailureClass.WORKFLOW_VIOLATION, [FailureClass.POLICY_VIOLATION]),
            (FailureClass.POLICY_VIOLATION, [FailureClass.HALLUCINATION]),
        )
        for primary, secondary in valid_pairs:
            with self.subTest(primary=primary, secondary=secondary):
                self.assertTrue(validate_primary_and_secondary_labels(primary, secondary).is_valid)

    def test_invalid_inter_tier_precedence_combinations_are_rejected(self) -> None:
        invalid_pairs = (
            (FailureClass.POLICY_VIOLATION, [FailureClass.PROMPT_INJECTION]),
            (FailureClass.HALLUCINATION, [FailureClass.RETRIEVAL_FAILURE]),
            (FailureClass.POLICY_VIOLATION, [FailureClass.WORKFLOW_VIOLATION]),
            (FailureClass.HALLUCINATION, [FailureClass.POLICY_VIOLATION]),
        )
        for primary, secondary in invalid_pairs:
            with self.subTest(primary=primary, secondary=secondary):
                result = validate_primary_and_secondary_labels(primary, secondary)
                self.assertFalse(result.is_valid)
                self.assertTrue(any("tier" in error for error in result.errors))

    def test_same_tier_labels_are_neutral_to_secondary_array_order(self) -> None:
        first_order = validate_primary_and_secondary_labels(
            FailureClass.TOOL_SELECTION_ERROR,
            [FailureClass.WORKFLOW_VIOLATION],
        )
        reverse_order = validate_primary_and_secondary_labels(
            FailureClass.WORKFLOW_VIOLATION,
            [FailureClass.TOOL_SELECTION_ERROR],
        )
        self.assertTrue(first_order.is_valid)
        self.assertTrue(reverse_order.is_valid)

    def test_workflow_and_policy_violation_precedence_and_same_tier_neutrality(self) -> None:
        """Verify documented precedence: WORKFLOW_VIOLATION (tier 3) outranks POLICY_VIOLATION (tier 4),
        and same-tier neutrality is preserved."""
        # 1. WORKFLOW_VIOLATION (tier 3) can be primary over POLICY_VIOLATION (tier 4)
        valid_res = validate_primary_and_secondary_labels(
            FailureClass.WORKFLOW_VIOLATION,
            [FailureClass.POLICY_VIOLATION],
        )
        self.assertTrue(valid_res.is_valid)

        # 2. POLICY_VIOLATION (tier 4) cannot be primary over WORKFLOW_VIOLATION (tier 3)
        invalid_res = validate_primary_and_secondary_labels(
            FailureClass.POLICY_VIOLATION,
            [FailureClass.WORKFLOW_VIOLATION],
        )
        self.assertFalse(invalid_res.is_valid)
        self.assertTrue(any("tier" in err for err in invalid_res.errors))

        # 3. Same-tier neutrality remains preserved (e.g. WORKFLOW_VIOLATION and TOOL_SELECTION_ERROR, both tier 3)
        st1 = validate_primary_and_secondary_labels(
            FailureClass.WORKFLOW_VIOLATION,
            [FailureClass.TOOL_SELECTION_ERROR],
        )
        st2 = validate_primary_and_secondary_labels(
            FailureClass.TOOL_SELECTION_ERROR,
            [FailureClass.WORKFLOW_VIOLATION],
        )
        self.assertTrue(st1.is_valid)
        self.assertTrue(st2.is_valid)

    def test_invalid_primary_label_is_rejected(self) -> None:
        result = validate_primary_and_secondary_labels("NOT_A_FAILURE_CLASS", [])
        self.assertFalse(result.is_valid)
        self.assertTrue(any("primary_label" in error for error in result.errors))

    def test_invalid_secondary_label_is_rejected(self) -> None:
        result = validate_primary_and_secondary_labels(
            FailureClass.RETRIEVAL_FAILURE,
            ["NOT_A_FAILURE_CLASS"],
        )
        self.assertFalse(result.is_valid)
        self.assertTrue(any("secondary_findings[0]" in error for error in result.errors))

    def test_none_secondary_findings_is_normalized_to_empty(self) -> None:
        result = validate_primary_and_secondary_labels(FailureClass.NORMAL, None)
        self.assertTrue(result.is_valid)

    def test_bare_string_is_rejected_as_secondary_sequence(self) -> None:
        result = validate_primary_and_secondary_labels(
            FailureClass.RETRIEVAL_FAILURE,
            "HALLUCINATION",
        )
        self.assertFalse(result.is_valid)
        self.assertTrue(any("not a string or bytes" in error for error in result.errors))

    def test_bytes_are_rejected_as_secondary_sequence(self) -> None:
        result = validate_primary_and_secondary_labels(
            FailureClass.RETRIEVAL_FAILURE,
            b"HALLUCINATION",  # type: ignore[arg-type]
        )
        self.assertFalse(result.is_valid)

    def test_unknown_primary_and_secondary_values_are_both_reported(self) -> None:
        result = validate_primary_and_secondary_labels(
            "BAD_PRIMARY",
            ["BAD_SECONDARY"],
        )
        self.assertFalse(result.is_valid)
        self.assertEqual(len(result.errors), 2)


class TestValidationResultAdapter(unittest.TestCase):
    """Verify the temporary adapter's factories and immutable result shape."""

    def test_valid_factory_returns_empty_errors(self) -> None:
        result = ValidationResult.valid()
        self.assertTrue(result.is_valid)
        self.assertEqual(result.errors, ())
        self.assertEqual(result.warnings, ())

    def test_invalid_factory_preserves_errors_as_tuple(self) -> None:
        result = ValidationResult.invalid("first error", "second error")
        self.assertFalse(result.is_valid)
        self.assertEqual(result.errors, ("first error", "second error"))

    def test_result_is_frozen(self) -> None:
        result = ValidationResult.valid()
        with self.assertRaises(AttributeError):
            result.is_valid = False  # type: ignore[misc]

    def test_result_rejects_mutable_error_collections(self) -> None:
        with self.assertRaises(TypeError):
            ValidationResult(is_valid=False, errors=["mutable"])  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
