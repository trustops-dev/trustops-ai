"""Unit tests for the deterministic in-memory failure taxonomy loader (Task S1-03 / S2-03).

Canonical Path:
    tests/unit/reliability_engine/test_taxonomy_loader.py
Owner:
    Ahmed Ragab (AI Reliability & Machine Learning Engineer)
Status:
    Week 2 Core Test Suite (TAI-EP03) — Aligned with Trace Schema v1.18.0-draft.

Validates in-memory loading, path resolution, SHA-256 digest computation, cache identity,
cache isolation, strict YAML type validation, duplicate/unknown identifier rejection,
cross-reference validation, strict precedence hierarchy validation, O(1) lookups,
deep recursive immutability, and error handling.
Compatible with both `pytest` and `python -m unittest`.
"""

from __future__ import annotations

import copy
import dataclasses
import tempfile
import unittest
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar

import yaml

import trustops_reliability.taxonomy.loader as loader_module
from trustops_reliability.taxonomy._adapters import (
    FailureClass,
    FailureClassSpec,
    FailureTaxonomySpec,
    RCACandidate,
    RCACandidateSpec,
    _freeze_value,
)
from trustops_reliability.taxonomy.loader import (
    _clear_cache,
    _resolve_default_taxonomy_path,
    compute_taxonomy_hash,
    get_class_spec,
    get_governance_rules,
    get_precedence_hierarchy,
    get_rca_candidate_spec,
    get_taxonomy_hash,
    load_failure_taxonomy,
)

EXPECTED_TAXONOMY_HASH: str = "e9073a20f640b6605c73a7ea56941e0dfc8aaf0ae86198e4c954eaed266c99bf"


class TestTaxonomyLoader(unittest.TestCase):
    """Test suite validating the Failure Taxonomy Loader, Cache, and Type Integrity."""

    _canonical_raw: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        """Load canonical YAML text once for test fixtures."""
        canonical_path = _resolve_default_taxonomy_path()
        cls._canonical_raw = yaml.safe_load(canonical_path.read_text(encoding="utf-8"))

    def setUp(self) -> None:
        """Isolate cache state before each test."""
        _clear_cache()

    def tearDown(self) -> None:
        """Isolate cache state after each test."""
        _clear_cache()

    def _get_canonical_dict(self) -> dict[str, Any]:
        """Return a fresh deep copy of the valid canonical taxonomy dictionary."""
        return copy.deepcopy(self._canonical_raw)

    # --------------------------------------------------------------------------
    # 1. Baseline Loading & Protocol Conformance
    # --------------------------------------------------------------------------

    def test_load_default_path_success(self) -> None:
        """Loading from default path succeeds and satisfies FailureTaxonomySpec protocol."""
        taxonomy = load_failure_taxonomy()
        self.assertIsInstance(taxonomy, FailureTaxonomySpec)
        self.assertEqual(taxonomy.schema_version, "1.0.0")
        self.assertEqual(taxonomy.taxonomy_version, "taxonomy_v1.0.0_v1.18_draft_aligned")
        self.assertEqual(taxonomy.status, "DRAFT_AWAITING_TEAM_REVIEW")
        self.assertEqual(taxonomy.owner, "Ahmed Ragab (packages/reliability-engine)")
        self.assertEqual(len(taxonomy.primary_classes), 9)
        self.assertEqual(len(taxonomy.rca_candidates), 9)

    def test_load_explicit_path_success(self) -> None:
        """Loading by passing an explicit valid Path succeeds."""
        default_taxonomy = load_failure_taxonomy()
        canonical = _resolve_default_taxonomy_path()
        explicit_taxonomy = load_failure_taxonomy(canonical)
        self.assertIs(explicit_taxonomy, default_taxonomy)

    def test_load_missing_file_raises_filenotfound(self) -> None:
        """Loading a nonexistent path raises FileNotFoundError."""
        with self.assertRaises(FileNotFoundError):
            load_failure_taxonomy(Path("/nonexistent/path/to/failure_taxonomy.yaml"))

    def test_sha256_digest_computation(self) -> None:
        """Computed taxonomy_hash matches known verified file SHA-256."""
        taxonomy = load_failure_taxonomy()
        computed_hash = get_taxonomy_hash(taxonomy)
        self.assertEqual(computed_hash, EXPECTED_TAXONOMY_HASH)
        self.assertEqual(taxonomy.taxonomy_hash, EXPECTED_TAXONOMY_HASH)

        # Verify compute_taxonomy_hash with string and bytes
        sample_str = "hello trustops"
        sample_bytes = sample_str.encode("utf-8")
        self.assertEqual(compute_taxonomy_hash(sample_str), compute_taxonomy_hash(sample_bytes))

        with self.assertRaises(TypeError):
            compute_taxonomy_hash(12345)  # type: ignore[arg-type]

    def test_in_memory_cache_preserves_object_identity(self) -> None:
        """Repeated calls return the identical in-memory instance without re-reading."""
        first_instance = load_failure_taxonomy()
        second_instance = load_failure_taxonomy()
        self.assertIs(first_instance, second_instance)

    def test_invalid_yaml_syntax_raises_error(self) -> None:
        """Syntactically malformed YAML raises yaml.YAMLError."""
        malformed_yaml = "schema_version: '1.0'\n  broken: indentation:\n- [unbalanced"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_file = Path(tmp_dir) / "malformed.yaml"
            tmp_file.write_text(malformed_yaml, encoding="utf-8")
            with self.assertRaises(yaml.YAMLError):
                load_failure_taxonomy(tmp_file)

    def test_missing_required_root_keys_raises_value_error(self) -> None:
        """YAML missing mandatory root keys raises ValueError."""
        incomplete_yaml = """
schema_version: "1.0.0"
taxonomy_version: "taxonomy_v1.0.0"
status: "DRAFT"
owner: "Ahmed"
last_updated: "2026-11-23"
governance_rules: {}
rca_candidates: []
"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_file = Path(tmp_dir) / "incomplete.yaml"
            tmp_file.write_text(incomplete_yaml, encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_file)
            self.assertIn("Missing required top-level key", str(ctx.exception))

    # --------------------------------------------------------------------------
    # 2. Cache Isolation & Private Helper Verification
    # --------------------------------------------------------------------------

    def test_default_taxonomy_cache_isolation_from_explicit_load(self) -> None:
        """Explicitly loading a custom taxonomy does NOT initialize or replace _DEFAULT_TAXONOMY."""
        custom_dict = self._get_canonical_dict()
        custom_dict["status"] = "CUSTOM_ISOLATION_TEST_STATUS"
        custom_dict["taxonomy_version"] = "custom_test_v9.9.9"

        with tempfile.TemporaryDirectory() as tmp_dir:
            custom_path = Path(tmp_dir) / "custom_taxonomy.yaml"
            custom_path.write_text(yaml.dump(custom_dict), encoding="utf-8")

            # 1. Load custom taxonomy using an explicit path first
            custom_spec = load_failure_taxonomy(custom_path)
            self.assertEqual(custom_spec.status, "CUSTOM_ISOLATION_TEST_STATUS")

            # 2. Call accessors without passing a taxonomy argument
            default_hash = get_taxonomy_hash()
            default_norm_spec = get_class_spec(FailureClass.NORMAL)

            # 3. Verify accessors used the canonical default taxonomy, not the custom taxonomy
            self.assertEqual(default_hash, EXPECTED_TAXONOMY_HASH)
            self.assertEqual(default_norm_spec.class_id, "NORMAL")

            # 4. Verify loaded canonical default instance is isolated and distinct
            canonical_spec = load_failure_taxonomy()
            self.assertIsNot(canonical_spec, custom_spec)
            self.assertEqual(canonical_spec.status, "DRAFT_AWAITING_TEAM_REVIEW")
            self.assertNotEqual(canonical_spec.status, custom_spec.status)

    def test_clear_cache_helper_is_private_and_not_in_all(self) -> None:
        """_clear_cache is private for test isolation and excluded from loader.__all__."""
        self.assertNotIn("_clear_cache", loader_module.__all__)
        self.assertTrue(callable(_clear_cache))

    # --------------------------------------------------------------------------
    # 3. Strict YAML Type Validation
    # --------------------------------------------------------------------------

    def test_strict_type_is_failure_must_be_bool(self) -> None:
        """is_failure must be a real boolean; string and integer representations are rejected."""
        # String 'true' rejected
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["is_failure"] = "true"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_bool_str.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a boolean", str(ctx.exception))

        # Integer 1 rejected
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["is_failure"] = 1
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_bool_int.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a boolean", str(ctx.exception))

    def test_strict_type_numeric_code_excludes_bool_and_non_int(self) -> None:
        """numeric_code must be an integer, strictly excluding booleans, strings, and floats."""
        # Boolean True rejected
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["numeric_code"] = True
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_num_bool.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be an integer", str(ctx.exception))

        # String "0" rejected
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["numeric_code"] = "0"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_num_str.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be an integer", str(ctx.exception))

        # Float 0.0 rejected
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["numeric_code"] = 0.0
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_num_float.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be an integer", str(ctx.exception))

    def test_strict_type_precedence_tier_excludes_bool(self) -> None:
        """precedence_tier must be an integer, strictly excluding booleans."""
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["precedence_tier"] = False
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_tier_bool.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be an integer", str(ctx.exception))

    def test_strict_type_string_fields_must_be_strings(self) -> None:
        """String fields such as formal_definition and schema_version must strictly be strings."""
        # Class formal_definition as int rejected
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["formal_definition"] = 12345
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_str_int.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a string", str(ctx.exception))

        # Root schema_version as int rejected
        valid_dict = self._get_canonical_dict()
        valid_dict["schema_version"] = 100
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_root_str.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a string", str(ctx.exception))

    def test_strict_type_sequence_fields_must_be_sequences_of_strings(self) -> None:
        """Sequence fields must be actual sequences containing only strings."""
        # Non-sequence string provided
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["applicable_applications"] = "procurement-agent"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_seq_str.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a sequence of strings", str(ctx.exception))

        # Sequence containing non-string items
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["applicable_applications"] = ["procurement-agent", 999]
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_seq_elem.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a string", str(ctx.exception))

    def test_strict_type_mappings_must_be_mappings(self) -> None:
        """representative_scenario, expected_evaluator_signals, and governance_rules must be mappings."""
        # representative_scenario as string
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["representative_scenario"] = "invalid_scenario_string"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_scen_str.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a mapping", str(ctx.exception))

        # expected_evaluator_signals as list
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["expected_evaluator_signals"] = ["not", "a", "mapping"]
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_signals_list.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a mapping", str(ctx.exception))

        # governance_rules as string
        valid_dict = self._get_canonical_dict()
        valid_dict["governance_rules"] = "flat_rules_string"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_gov_str.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a mapping", str(ctx.exception))

    # --------------------------------------------------------------------------
    # 4. Reject Duplicate & Unknown Identifiers and Cross-References
    # --------------------------------------------------------------------------

    def test_duplicate_class_id_raises_value_error(self) -> None:
        """Duplicate class_id in primary_classes raises ValueError."""
        valid_dict = self._get_canonical_dict()
        # Duplicate NORMAL class entry
        valid_dict["primary_classes"].append(dict(valid_dict["primary_classes"][0]))
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_dup_class.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Duplicate class_id 'NORMAL'", str(ctx.exception))

    def test_unknown_class_id_raises_value_error(self) -> None:
        """Unknown failure class identifier in primary_classes raises ValueError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"][0]["class_id"] = "UNOFFICIAL_FAILURE_MODE"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_unknown_class.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Unknown failure class identifier", str(ctx.exception))

    def test_missing_required_enum_in_classes_raises_value_error(self) -> None:
        """YAML missing one of the 9 required FailureClass values raises ValueError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["primary_classes"] = [
            item for item in valid_dict["primary_classes"] if item["class_id"] != "NORMAL"
        ]
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_file = Path(tmp_dir) / "missing_normal.yaml"
            tmp_file.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_file)
            self.assertIn("Missing required FailureClass", str(ctx.exception))

    def test_duplicate_cause_id_raises_value_error(self) -> None:
        """Duplicate cause_id in rca_candidates raises ValueError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["rca_candidates"].append(dict(valid_dict["rca_candidates"][0]))
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_dup_rca.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Duplicate cause_id 'prompt'", str(ctx.exception))

    def test_unknown_cause_id_raises_value_error(self) -> None:
        """Unknown cause_id in rca_candidates raises ValueError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["rca_candidates"][0]["cause_id"] = "unknown_quantum_defect"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_unknown_rca.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Unknown RCA candidate identifier", str(ctx.exception))

    def test_missing_required_enum_in_rca_raises_value_error(self) -> None:
        """Missing required RCACandidate value in rca_candidates raises ValueError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["rca_candidates"] = [
            item for item in valid_dict["rca_candidates"] if item["cause_id"] != "prompt"
        ]
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_missing_rca.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Missing required RCACandidate", str(ctx.exception))

    def test_unknown_rca_candidate_in_likely_rca_candidates_raises_value_error(self) -> None:
        """Unknown RCA candidate in likely_rca_candidates raises ValueError."""
        valid_dict = self._get_canonical_dict()
        # Find RETRIEVAL_FAILURE and inject invalid RCA candidate
        for cls_item in valid_dict["primary_classes"]:
            if cls_item["class_id"] == "RETRIEVAL_FAILURE":
                cls_item["likely_rca_candidates"].append("nonexistent_rca_cause")
                break
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_invalid_likely_rca.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn(
                "Unknown RCA candidate identifier 'nonexistent_rca_cause'", str(ctx.exception)
            )

    def test_unknown_failure_class_in_associated_failure_classes_raises_value_error(self) -> None:
        """Unknown FailureClass in associated_failure_classes raises ValueError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["rca_candidates"][0]["associated_failure_classes"].append("INVALID_CLASS_REF")
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_invalid_associated_class.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn(
                "Unknown failure class identifier 'INVALID_CLASS_REF'", str(ctx.exception)
            )

    # --------------------------------------------------------------------------
    # 5. Strict precedence_hierarchy Validation
    # --------------------------------------------------------------------------

    def test_missing_precedence_hierarchy_in_governance_rules_raises_value_error(self) -> None:
        """governance_rules missing 'precedence_hierarchy' raises ValueError."""
        valid_dict = self._get_canonical_dict()
        del valid_dict["governance_rules"]["precedence_hierarchy"]
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_missing_hierarchy.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Missing required field 'precedence_hierarchy'", str(ctx.exception))

    def test_precedence_hierarchy_string_raises_type_error(self) -> None:
        """precedence_hierarchy provided as a string raises TypeError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["governance_rules"]["precedence_hierarchy"] = "tier_1_to_tier_5"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_hierarchy_str.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a sequence of mappings", str(ctx.exception))

    def test_precedence_hierarchy_mapping_raises_type_error(self) -> None:
        """precedence_hierarchy provided as a mapping instead of a sequence raises TypeError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["governance_rules"]["precedence_hierarchy"] = {"tier_1": ["PROMPT_INJECTION"]}
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_hierarchy_dict.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a sequence of mappings", str(ctx.exception))

    def test_precedence_hierarchy_element_not_mapping_raises_type_error(self) -> None:
        """precedence_hierarchy containing a non-mapping element raises TypeError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["governance_rules"]["precedence_hierarchy"][0] = "not_a_mapping"
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_hierarchy_elem_str.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a mapping", str(ctx.exception))

    def test_precedence_hierarchy_tier_missing_required_field_raises_value_error(self) -> None:
        """precedence_hierarchy tier missing 'tier' or 'classes' raises ValueError."""
        # Missing 'tier'
        valid_dict = self._get_canonical_dict()
        del valid_dict["governance_rules"]["precedence_hierarchy"][0]["tier"]
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_tier_missing_tier.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Missing required field 'tier'", str(ctx.exception))

        # Missing 'classes'
        valid_dict = self._get_canonical_dict()
        del valid_dict["governance_rules"]["precedence_hierarchy"][0]["classes"]
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_tier_missing_classes.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Missing required field 'classes'", str(ctx.exception))

    def test_precedence_hierarchy_tier_unknown_class_raises_value_error(self) -> None:
        """precedence_hierarchy tier containing an unknown class identifier raises ValueError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["governance_rules"]["precedence_hierarchy"][0]["classes"].append("UNKNOWN_CLASS")
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_tier_unknown_class.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Unknown failure class identifier 'UNKNOWN_CLASS'", str(ctx.exception))

    def test_precedence_hierarchy_tier_missing_description_raises_value_error(self) -> None:
        """precedence_hierarchy tier missing mandatory 'description' raises ValueError."""
        valid_dict = self._get_canonical_dict()
        del valid_dict["governance_rules"]["precedence_hierarchy"][0]["description"]
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_tier_missing_desc.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Missing required field 'description'", str(ctx.exception))

    def test_precedence_hierarchy_tier_non_string_description_raises_type_error(self) -> None:
        """precedence_hierarchy tier with non-string 'description' raises TypeError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["governance_rules"]["precedence_hierarchy"][0]["description"] = 12345
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_tier_num_desc.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be a string", str(ctx.exception))

    def test_precedence_hierarchy_tier_boolean_rejected_with_type_error(self) -> None:
        """governance_rules.precedence_hierarchy[*].tier = True is rejected with TypeError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["governance_rules"]["precedence_hierarchy"][0]["tier"] = True
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "test_tier_bool_true.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(TypeError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("must be an integer", str(ctx.exception))

    # --------------------------------------------------------------------------
    # 6. Recursive Freezing & Non-String Key Rejection
    # --------------------------------------------------------------------------

    def test_freeze_value_rejects_non_string_keys(self) -> None:
        """_freeze_value rejects non-string mapping keys rather than silently converting."""
        # Integer key
        with self.assertRaises(TypeError) as ctx:
            _freeze_value({123: "value"})
        self.assertIn("Unsupported mapping key type: int (123)", str(ctx.exception))

        # Boolean key
        with self.assertRaises(TypeError) as ctx:
            _freeze_value({True: "value"})
        self.assertIn("Unsupported mapping key type: bool (True)", str(ctx.exception))

        # Tuple key
        with self.assertRaises(TypeError) as ctx:
            _freeze_value({("a", "b"): "value"})
        self.assertIn("Unsupported mapping key type: tuple", str(ctx.exception))

        # Nested mapping with integer key
        with self.assertRaises(TypeError) as ctx:
            _freeze_value({"valid_top": {"nested_key": {456: "invalid"}}})
        self.assertIn("Unsupported mapping key type: int (456)", str(ctx.exception))

    def test_unsupported_yaml_value_rejection(self) -> None:
        """_freeze_value rejects unsupported or non-standard YAML value types."""
        # Supported primitives and collections work cleanly
        self.assertEqual(_freeze_value(100), 100)
        self.assertEqual(_freeze_value("text"), "text")
        self.assertEqual(_freeze_value([1, 2]), (1, 2))
        self.assertIsInstance(_freeze_value({"a": 1}), MappingProxyType)

        # Unsupported type: set
        with self.assertRaises(TypeError) as ctx:
            _freeze_value({1, 2, 3})
        self.assertIn("Unsupported YAML value type", str(ctx.exception))

        # Unsupported type: custom object
        class CustomObj:
            pass

        with self.assertRaises(TypeError) as ctx:
            _freeze_value(CustomObj())
        self.assertIn("Unsupported YAML value type", str(ctx.exception))

    def test_deep_recursive_immutability(self) -> None:
        """Specification and all nested structures are completely immutable."""
        taxonomy = load_failure_taxonomy()

        # 1. Direct attribute mutation raises FrozenInstanceError
        with self.assertRaises((dataclasses.FrozenInstanceError, AttributeError)):
            taxonomy.schema_version = "2.0.0"  # type: ignore[misc]

        # 2. Top-level mapping mutation raises TypeError
        with self.assertRaises(TypeError):
            taxonomy.governance_rules["new_key"] = True  # type: ignore[index]

        # 3. Nested mapping mutation raises TypeError
        with self.assertRaises(TypeError):
            taxonomy.governance_rules["dataset_v1_scope"]["description"] = "mutated"

        # 4. Nested tuple mutation raises AttributeError
        frozen_classes = taxonomy.governance_rules["dataset_v1_scope"]["frozen_classes"]
        self.assertIsInstance(frozen_classes, tuple)
        with self.assertRaises(AttributeError):
            frozen_classes.append("MUTATED_CLASS")

        # 5. Class spec nested mapping mutation raises TypeError
        norm_spec = get_class_spec(FailureClass.NORMAL, taxonomy)
        with self.assertRaises(TypeError):
            norm_spec.representative_scenario["scenario_id"] = "scen_mutated"  # type: ignore[index]

        # 6. Class spec tuple mutation raises AttributeError
        with self.assertRaises(AttributeError):
            norm_spec.applicable_applications.append("malicious-app")  # type: ignore[attr-defined]

        # 7. RCA candidate spec tuple mutation raises AttributeError
        rca_spec = get_rca_candidate_spec(RCACandidate.PROMPT, taxonomy)
        with self.assertRaises(AttributeError):
            rca_spec.associated_failure_classes.append("EXTRA_CLASS")  # type: ignore[attr-defined]

    # --------------------------------------------------------------------------
    # 7. O(1) Lookups & Accessor Verification
    # --------------------------------------------------------------------------

    def test_get_class_spec_all_nine_classes(self) -> None:
        """O(1) class spec lookups succeed for all 9 FailureClass enum and string values."""
        taxonomy = load_failure_taxonomy()

        for fc in FailureClass:
            # Query by Enum
            spec_enum = get_class_spec(fc, taxonomy)
            # Query by string
            spec_str = get_class_spec(fc.value, taxonomy)

            self.assertIs(spec_enum, spec_str)
            self.assertIsInstance(spec_enum, FailureClassSpec)
            self.assertEqual(spec_enum.class_id, fc.value)
            self.assertIsInstance(spec_enum.numeric_code, int)
            self.assertIsInstance(spec_enum.applicable_applications, tuple)
            self.assertIsInstance(spec_enum.inclusion_criteria, tuple)
            self.assertIsInstance(spec_enum.exclusion_criteria, tuple)
            self.assertIsInstance(spec_enum.boundary_rules, tuple)
            self.assertIsInstance(spec_enum.representative_scenario, MappingProxyType)
            self.assertIsInstance(spec_enum.expected_evaluator_signals, MappingProxyType)

    def test_get_class_spec_invalid_class_raises_key_error(self) -> None:
        """Querying an unknown failure class raises KeyError."""
        taxonomy = load_failure_taxonomy()
        with self.assertRaises(KeyError):
            get_class_spec("NONEXISTENT_FAILURE_CLASS", taxonomy)

    def test_get_rca_candidate_spec_all_nine_candidates(self) -> None:
        """O(1) RCA candidate spec lookups succeed for all 9 RCACandidate enum and string values."""
        taxonomy = load_failure_taxonomy()

        for rc in RCACandidate:
            # Query by Enum
            spec_enum = get_rca_candidate_spec(rc, taxonomy)
            # Query by string
            spec_str = get_rca_candidate_spec(rc.value, taxonomy)

            self.assertIs(spec_enum, spec_str)
            self.assertIsInstance(spec_enum, RCACandidateSpec)
            self.assertEqual(spec_enum.cause_id, rc.value)
            self.assertIsInstance(spec_enum.description, str)
            self.assertIsInstance(spec_enum.associated_failure_classes, tuple)

    def test_get_rca_candidate_spec_invalid_candidate_raises_key_error(self) -> None:
        """Querying an unknown RCA candidate raises KeyError."""
        taxonomy = load_failure_taxonomy()
        with self.assertRaises(KeyError):
            get_rca_candidate_spec("unknown_cause", taxonomy)

    def test_default_taxonomy_argument_accessors(self) -> None:
        """Accessors default to the cached default taxonomy when taxonomy=None."""
        # get_taxonomy_hash() with no arguments
        hash_val = get_taxonomy_hash()
        self.assertEqual(hash_val, EXPECTED_TAXONOMY_HASH)

        # get_governance_rules() with no arguments
        gov_rules = get_governance_rules()
        self.assertIsInstance(gov_rules, MappingProxyType)
        self.assertTrue(gov_rules.get("single_primary_label_per_trace"))

        # get_precedence_hierarchy() with no arguments
        hierarchy = get_precedence_hierarchy()
        self.assertIsInstance(hierarchy, tuple)
        self.assertEqual(len(hierarchy), 5)

        # get_class_spec() with no taxonomy argument
        norm = get_class_spec(FailureClass.NORMAL)
        self.assertEqual(norm.class_id, "NORMAL")

        # get_rca_candidate_spec() with no taxonomy argument
        prompt_rca = get_rca_candidate_spec(RCACandidate.PROMPT)
        self.assertEqual(prompt_rca.cause_id, "prompt")

    def test_get_precedence_hierarchy_rejects_non_mapping_tuple_elements(self) -> None:
        """get_precedence_hierarchy rejects any hierarchy tuple containing non-mapping elements."""

        class MockMalformedTaxonomy:
            governance_rules = MappingProxyType(
                {"precedence_hierarchy": ("not_a_mapping_element",)}
            )

        with self.assertRaises(TypeError) as ctx:
            get_precedence_hierarchy(MockMalformedTaxonomy())  # type: ignore[arg-type]
        self.assertIn("must be a mapping", str(ctx.exception))

    # --------------------------------------------------------------------------
    # 9. Precedence Hierarchy Cross-Validation & Consistency
    # --------------------------------------------------------------------------

    def test_precedence_hierarchy_contradictory_tier_raises_value_error(self) -> None:
        """Contradictory precedence_tier in primary_classes vs hierarchy raises ValueError."""
        valid_dict = self._get_canonical_dict()
        for c in valid_dict["primary_classes"]:
            if c["class_id"] == "POLICY_VIOLATION":
                c["precedence_tier"] = 1
                break
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "contradictory_tier.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn(
                "Contradictory precedence tier for class 'POLICY_VIOLATION'", str(ctx.exception)
            )

    def test_precedence_hierarchy_incomplete_missing_failure_class_raises_value_error(self) -> None:
        """Failure class missing from precedence_hierarchy raises ValueError."""
        valid_dict = self._get_canonical_dict()
        for h in valid_dict["governance_rules"]["precedence_hierarchy"]:
            if "POLICY_VIOLATION" in h.get("classes", []):
                h["classes"].remove("POLICY_VIOLATION")
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "incomplete_hierarchy.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Missing failure classes in precedence_hierarchy", str(ctx.exception))

    def test_precedence_hierarchy_duplicate_class_within_tier_raises_value_error(self) -> None:
        """Class appearing twice within the same tier raises ValueError."""
        valid_dict = self._get_canonical_dict()
        for h in valid_dict["governance_rules"]["precedence_hierarchy"]:
            if "POLICY_VIOLATION" in h.get("classes", []):
                h["classes"].append("POLICY_VIOLATION")
                break
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "duplicate_within_tier.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn(
                "Duplicate class 'POLICY_VIOLATION' found within tier", str(ctx.exception)
            )

    def test_precedence_hierarchy_duplicate_class_across_tiers_raises_value_error(self) -> None:
        """Class assigned to multiple tiers raises ValueError."""
        valid_dict = self._get_canonical_dict()
        # PROMPT_INJECTION is canonically in tier 1. Add it to tier 2 as well.
        valid_dict["governance_rules"]["precedence_hierarchy"][1]["classes"].append(
            "PROMPT_INJECTION"
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "duplicate_across_tiers.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("assigned to multiple tiers in precedence_hierarchy", str(ctx.exception))

    def test_precedence_hierarchy_duplicate_tier_identifier_raises_value_error(self) -> None:
        """Duplicate tier identifier in precedence_hierarchy raises ValueError."""
        valid_dict = self._get_canonical_dict()
        duplicate_tier = copy.deepcopy(valid_dict["governance_rules"]["precedence_hierarchy"][3])
        valid_dict["governance_rules"]["precedence_hierarchy"].append(duplicate_tier)
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "duplicate_tier_id.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn("Duplicate tier identifier", str(ctx.exception))

    def test_precedence_hierarchy_normal_included_raises_value_error(self) -> None:
        """NORMAL included in precedence_hierarchy raises ValueError."""
        valid_dict = self._get_canonical_dict()
        valid_dict["governance_rules"]["precedence_hierarchy"][0]["classes"].append("NORMAL")
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "normal_in_hierarchy.yaml"
            tmp_path.write_text(yaml.dump(valid_dict), encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_failure_taxonomy(tmp_path)
            self.assertIn(
                "Failure precedence hierarchy must not contain 'NORMAL'", str(ctx.exception)
            )

    def test_precedence_hierarchy_canonical_all_failure_classes_consistent(self) -> None:
        """Canonical taxonomy precedence hierarchy is 100% consistent with FailureClassSpec tiers."""
        taxonomy = load_failure_taxonomy()
        hierarchy_tiers: dict[str, int] = {}
        for h in taxonomy.governance_rules["precedence_hierarchy"]:
            tier_num = h["tier"]
            for fc in h["classes"]:
                hierarchy_tiers[fc] = tier_num

        for fc_enum in FailureClass:
            spec = get_class_spec(fc_enum, taxonomy)
            if spec.is_failure:
                self.assertIn(spec.class_id, hierarchy_tiers)
                self.assertEqual(
                    spec.precedence_tier,
                    hierarchy_tiers[spec.class_id],
                    f"Tier mismatch for {spec.class_id}: spec={spec.precedence_tier}, hierarchy={hierarchy_tiers[spec.class_id]}",
                )
            else:
                self.assertNotIn(spec.class_id, hierarchy_tiers)


if __name__ == "__main__":
    unittest.main()
