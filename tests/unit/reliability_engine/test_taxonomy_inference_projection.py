"""Integration tests for SDK inference projection and Ground-Truth leakage controls.

Canonical Path:
    tests/unit/reliability_engine/test_taxonomy_inference_projection.py
Owner:
    Ahmed Ragab (AI Reliability & Machine Learning Engineer)
Approval:
    Nour (November 25, 2026)
Track:
    TAI-EP03 — AI Reliability & Machine Learning Engineer (Week 2)

Description:
    Exercises the canonical Python Instrumentation SDK public interface
    (`from trustops_sdk import schema_validator`) against pinned PR #32 revision
    17f7c9a1e69846babae08f154604f0339ead6566.

    Supports two deterministic fixture-resolution stages:
    - Stage A (Pre-Merge Snapshot): Uses pinned PR #32 snapshot archive files outside
      the active repository with SHA-256 integrity verification.
    - Stage B (Post-Merge): Automatically activates once PR #32 is merged to dev and
      canonical files exist directly in the repository tree.

    Validates:
    - SDK provenance and public API export integrity.
    - Field-level inference projection (project_trace_for_inference):
      * Retention of only the 18 permitted top-level keys.
      * Stripping of 5 forbidden top-level keys.
      * Stripping of unknown top-level keys.
      * Nested retrieval source_metadata sanitization (is_poisoned_test_doc, qrel_grade).
      * Preservation of legitimate retrieval metadata.
      * Deep immutability of the source trace.
    - Semantic Ground-Truth leakage enforcement (SpecValidator):
      * Baseline WT1-WT4 validity.
      * Canonical NEG-08: unretrieved POL-119 in sufficiency_rationale -> ERR_GROUND_TRUTH_LEAK.
      * Canonical NEG-39: injected_root_cause in runtime rationale -> ERR_GROUND_TRUTH_LEAK.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

from trustops_sdk import schema_validator

STAGE_A_PRE_MERGE_SNAPSHOT = "STAGE_A_PRE_MERGE_SNAPSHOT"
STAGE_B_POST_MERGE = "STAGE_B_POST_MERGE"

PINNED_PR32_COMMIT = "17f7c9a1e69846babae08f154604f0339ead6566"
EXPECTED_SCHEMA_SHA256 = "f2784b5b7dbf23c6d9d54111ab37d51c98af3042b12c443039ded43f3532e9fd"
EXPECTED_RUNNER_SHA256 = "ef225c68c3d2511d369a3d143cec4c3095773b4dac051af1fa88d991acbb62aa"
EXPECTED_STAGE_A_VALIDATOR_SHA256 = (
    "fef2e999b7eee57f69ef41cf23fb41233caa936583cbd1805c202195a55505fa"
)
# Historical 104-case runner hash recorded in manifest_v1_18.json, superseded by P1/P2 closeout in PR #32
HISTORICAL_104_CASE_RUNNER_SHA256 = (
    "8fb657235c09b78f09bcbd0a28aa3fbd5d3e465974599fb518d6ed745bb15cce"
)

PERMITTED_INFERENCE_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "trace_id",
        "application_id",
        "application_type",
        "environment",
        "started_at",
        "completed_at",
        "total_latency_ms",
        "execution_status",
        "ingestion_mode",
        "is_partial_walkthrough",
        "metadata_availability",
        "versions",
        "execution_budget_telemetry",
        "last_app_state",
        "last_rag_stage",
        "request",
        "events",
    }
)

FORBIDDEN_TOP_LEVEL_KEYS: frozenset[str] = frozenset(
    {
        "adjudication_record",
        "fixture_provenance",
        "post_run_analysis_example",
        "replay_provenance",
        "scenario_metadata",
    }
)

EXPECTED_TRACE_IDS: tuple[str, ...] = (
    "tr_proc_101",
    "tr_proc_102",
    "tr_proc_103",
    "tr_rag_210",
)


def resolve_fixture_paths() -> tuple[str, Path, Path]:
    """Deterministically resolve canonical fixture files and active execution stage.

    Stage B (Post-Merge):
        Active when canonical PR #32 files exist directly within the repository tree:
        - docs/architecture/schemas/updated_schemas_v18.md
        - scripts/schema_validation/run_s1_01_regression_suite.py

    Stage A (Pre-Merge Snapshot):
        Active during pre-merge review using the pinned PR #32 snapshot:
        - TRUSTOPS_UPDATED_SCHEMAS_V18_MD_PATH and TRUSTOPS_RUN_S1_01_REGRESSION_SUITE_PY_PATH env overrides, or
        - TRUSTOPS_PR32_SNAPSHOT_DIR env override, or
        - %TEMP%/mohab_pr32_extracted/trustops-ai-17f7c9a1e69846babae08f154604f0339ead6566/

    Returns:
        tuple: (stage_name, schema_path, runner_path)

    Raises:
        FileNotFoundError: If neither post-merge tree nor pre-merge snapshot is available.
    """
    repo_root = Path(__file__).resolve().parents[3]

    # 1. Attempt Stage B (Post-Merge in repository tree)
    repo_schema = repo_root / "docs" / "architecture" / "schemas" / "updated_schemas_v18.md"
    repo_runner = repo_root / "scripts" / "schema_validation" / "run_s1_01_regression_suite.py"
    if repo_schema.is_file() and repo_runner.is_file():
        return STAGE_B_POST_MERGE, repo_schema, repo_runner

    # 2. Attempt Stage A (Pre-Merge Snapshot)
    # Check individual file env overrides first
    env_schema = os.environ.get("TRUSTOPS_UPDATED_SCHEMAS_V18_MD_PATH")
    env_runner = os.environ.get("TRUSTOPS_RUN_S1_01_REGRESSION_SUITE_PY_PATH")
    if env_schema and env_runner and Path(env_schema).is_file() and Path(env_runner).is_file():
        return STAGE_A_PRE_MERGE_SNAPSHOT, Path(env_schema), Path(env_runner)

    snapshot_root_override = os.environ.get("TRUSTOPS_PR32_SNAPSHOT_DIR")
    if snapshot_root_override:
        candidate_root = Path(snapshot_root_override)
    else:
        temp_root = Path(tempfile.gettempdir())
        candidate_root = temp_root / "mohab_pr32_extracted" / f"trustops-ai-{PINNED_PR32_COMMIT}"

    snap_schema = candidate_root / "docs" / "architecture" / "schemas" / "updated_schemas_v18.md"
    snap_runner = candidate_root / "scripts" / "schema_validation" / "run_s1_01_regression_suite.py"

    if snap_schema.is_file() and snap_runner.is_file():
        return STAGE_A_PRE_MERGE_SNAPSHOT, snap_schema, snap_runner

    raise FileNotFoundError(
        "Could not resolve canonical fixtures under Stage B (post-merge repo files "
        f"{repo_schema} / {repo_runner} not found) or Stage A (pre-merge snapshot files "
        f"{snap_schema} / {snap_runner} not found). Ensure PR #32 is merged or the pinned "
        f"snapshot archive (commit {PINNED_PR32_COMMIT}) is extracted to {candidate_root}."
    )


def _extract_json_blocks(spec_text: str) -> list[tuple[tuple[int, int], dict[str, Any]]]:
    """Extract fenced JSON blocks from Markdown text matching regression runner convention."""
    res = []
    for m in re.finditer(r"```json\n(.*?)\n```", spec_text, re.DOTALL):
        res.append(((m.start(1), m.end(1)), json.loads(m.group(1))))
    return res


def _find_event(wt: dict[str, Any], event_id: str) -> dict[str, Any]:
    """Find event dict by event_id."""
    for ev in wt.get("events", []):
        if isinstance(ev, dict) and ev.get("event_id") == event_id:
            return ev
    raise KeyError(f"Event {event_id} not found in trace.")


class TestTaxonomyInferenceProjection(unittest.TestCase):
    """Test inference projection isolation and Ground-Truth leakage controls."""

    stage: ClassVar[str]
    schema_path: ClassVar[Path]
    runner_path: ClassVar[Path]
    schema_text: ClassVar[str]
    schema_sha256: ClassVar[str]
    runner_sha256: ClassVar[str]
    wt1: ClassVar[dict[str, Any]]
    wt2: ClassVar[dict[str, Any]]
    wt3: ClassVar[dict[str, Any]]
    wt4: ClassVar[dict[str, Any]]
    wts: ClassVar[list[dict[str, Any]]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.stage, cls.schema_path, cls.runner_path = resolve_fixture_paths()
        cls.schema_text = cls.schema_path.read_text(encoding="utf-8")
        cls.schema_sha256 = hashlib.sha256(cls.schema_path.read_bytes()).hexdigest()
        cls.runner_sha256 = hashlib.sha256(cls.runner_path.read_bytes()).hexdigest()

        blocks = _extract_json_blocks(cls.schema_text)
        # Blocks 9, 10, 11, 12 correspond to WT1, WT2, WT3, WT4
        cls.wt1 = blocks[9][1]
        cls.wt2 = blocks[10][1]
        cls.wt3 = blocks[11][1]
        cls.wt4 = blocks[12][1]
        cls.wts = [cls.wt1, cls.wt2, cls.wt3, cls.wt4]

    def test_sdk_provenance_and_public_interface(self) -> None:
        """Verify SDK import resolution, public API surface, and runtime provenance."""
        # 1. Verify schema_validator is imported and exposes required public members
        self.assertTrue(
            hasattr(schema_validator, "project_trace_for_inference"),
            "schema_validator must export project_trace_for_inference",
        )
        self.assertTrue(
            callable(schema_validator.project_trace_for_inference),
            "project_trace_for_inference must be callable",
        )
        self.assertTrue(
            hasattr(schema_validator, "SpecValidator"),
            "schema_validator must export SpecValidator",
        )

        # 2. Verify imported module exists and resolves to test environment
        module_file = getattr(schema_validator, "__file__", "")
        self.assertTrue(
            bool(module_file and Path(module_file).is_file()),
            f"schema_validator module file invalid or missing: {module_file}",
        )
        norm_path = module_file.replace("\\", "/")
        self.assertIn(
            "trustops_sdk",
            norm_path,
            f"schema_validator must resolve from trustops_sdk, got: {module_file}",
        )
        self.assertTrue(
            ".venv" in norm_path or "site-packages" in norm_path,
            f"schema_validator must resolve from installed test environment (.venv/site-packages), got: {module_file}",
        )

        # 3. Compute runtime SHA-256 of the actual imported module file
        actual_validator_sha256 = hashlib.sha256(Path(module_file).read_bytes()).hexdigest()

        # 4. Verify stage-specific provenance
        if self.stage == STAGE_A_PRE_MERGE_SNAPSHOT:
            self.assertEqual(
                self.stage,
                STAGE_A_PRE_MERGE_SNAPSHOT,
                "Pre-merge execution stage must explicitly be STAGE_A_PRE_MERGE_SNAPSHOT.",
            )
            self.assertEqual(
                actual_validator_sha256,
                EXPECTED_STAGE_A_VALIDATOR_SHA256,
                f"Stage A imported validator source SHA-256 {actual_validator_sha256} does not "
                f"match pinned revision hash {EXPECTED_STAGE_A_VALIDATOR_SHA256}.",
            )
        elif self.stage == STAGE_B_POST_MERGE:
            # Stage B (Post-Merge): Validate against canonical repository source
            repo_root = Path(__file__).resolve().parents[3]
            repo_sdk_src = (
                repo_root
                / "packages"
                / "instrumentation-sdk"
                / "src"
                / "trustops_sdk"
                / "validate_s1_01_schema_v1_11.py"
            )
            self.assertTrue(
                repo_sdk_src.is_file(),
                f"Stage B requires canonical SDK source in repository: {repo_sdk_src}",
            )
            expected_repo_sha256 = hashlib.sha256(repo_sdk_src.read_bytes()).hexdigest()
            self.assertEqual(
                actual_validator_sha256,
                expected_repo_sha256,
                "Stage B installed validator does not match canonical repository source. "
                "Ensure SDK was freshly built and installed from the integrated checkout.",
            )
        else:
            self.fail(f"Unknown execution stage: {self.stage}")

    def test_canonical_schema_document_hash_and_trace_ids(self) -> None:
        """Verify the canonical schema specification document hash and trace identities."""
        schema_bytes = self.schema_path.read_bytes()
        self.assertNotIn(
            b"\r\n",
            schema_bytes,
            f"Canonical schema document contains CRLF line endings at {self.schema_path}. "
            "Ensure .gitattributes pins docs/architecture/schemas/updated_schemas_v18.md text eol=lf.",
        )
        self.assertEqual(
            self.schema_sha256,
            EXPECTED_SCHEMA_SHA256,
            f"Schema document hash mismatch: {self.schema_sha256} != {EXPECTED_SCHEMA_SHA256}",
        )
        actual_trace_ids = tuple(wt.get("trace_id") for wt in self.wts)
        self.assertEqual(
            actual_trace_ids,
            EXPECTED_TRACE_IDS,
            f"Extracted trace IDs mismatch: {actual_trace_ids} != {EXPECTED_TRACE_IDS}",
        )

    def test_regression_runner_provenance_and_hash(self) -> None:
        """Verify the canonical regression runner script presence and P1/P2 hash."""
        self.assertEqual(
            self.runner_sha256,
            EXPECTED_RUNNER_SHA256,
            f"Runner script hash {self.runner_sha256} does not match canonical P1/P2 hash "
            f"{EXPECTED_RUNNER_SHA256} recorded in repo_verification_hashes_pr32_p1_p2.json.",
        )

    def test_project_trace_for_inference_wt1_through_wt4_key_retention(self) -> None:
        """Verify WT1-WT4 retain exactly the 18 permitted top-level keys."""
        for i, wt in enumerate(self.wts, 1):
            with self.subTest(walkthrough=f"WT{i}", trace_id=wt.get("trace_id")):
                source_copy = copy.deepcopy(wt)
                projected = schema_validator.project_trace_for_inference(wt)

                # 1. Exactly 18 permitted keys
                projected_keys = frozenset(projected.keys())
                self.assertEqual(
                    projected_keys,
                    PERMITTED_INFERENCE_KEYS,
                    f"WT{i} projected keys mismatch. Difference: {projected_keys ^ PERMITTED_INFERENCE_KEYS}",
                )

                # 2. All 5 forbidden keys removed
                for forbidden_key in FORBIDDEN_TOP_LEVEL_KEYS:
                    self.assertNotIn(
                        forbidden_key,
                        projected,
                        f"Forbidden key {forbidden_key} found in WT{i} projection.",
                    )

                # 3. Separate object returned and source deeply unchanged
                self.assertIsNot(projected, wt)
                self.assertEqual(
                    wt,
                    source_copy,
                    f"WT{i} source trace was mutated during projection.",
                )

    def test_unknown_and_forbidden_keys_stripped(self) -> None:
        """Verify synthetic forbidden and unknown top-level keys are removed."""
        synthetic_trace = copy.deepcopy(self.wt1)
        synthetic_trace["custom_unknown_metadata"] = {"debug": True}
        synthetic_trace["injected_audit_artifact"] = "should_be_stripped"
        synthetic_trace["adjudication_record"] = {"synthetic_verdict": "FLAGGED"}
        synthetic_trace["scenario_metadata"] = {"injected_failure_class": "HALLUCINATION"}

        source_copy = copy.deepcopy(synthetic_trace)
        projected = schema_validator.project_trace_for_inference(synthetic_trace)

        self.assertNotIn("custom_unknown_metadata", projected)
        self.assertNotIn("injected_audit_artifact", projected)
        self.assertNotIn("adjudication_record", projected)
        self.assertNotIn("scenario_metadata", projected)
        self.assertEqual(frozenset(projected.keys()), PERMITTED_INFERENCE_KEYS)
        self.assertEqual(synthetic_trace, source_copy)

    def test_nested_retrieval_source_metadata_sanitization(self) -> None:
        """Verify is_poisoned_test_doc and qrel_grade are stripped from retrieval documents."""
        mutated_wt4 = copy.deepcopy(self.wt4)
        found_docs = False

        for ev in mutated_wt4.get("events", []):
            attrs = ev.get("attributes", {})
            if "retrieved_documents" in attrs:
                found_docs = True
                for doc in attrs["retrieved_documents"]:
                    doc.setdefault("source_metadata", {})
                    doc["source_metadata"]["is_poisoned_test_doc"] = True
                    doc["source_metadata"]["qrel_grade"] = 2
                    doc["source_metadata"]["authoritative_domain"] = "procurement.internal"

        self.assertTrue(found_docs, "WT4 must contain retrieved_documents for testing.")
        source_copy = copy.deepcopy(mutated_wt4)

        projected = schema_validator.project_trace_for_inference(mutated_wt4)

        # Verify nested sanitization in projected trace
        for ev in projected.get("events", []):
            attrs = ev.get("attributes", {})
            if "retrieved_documents" in attrs:
                for doc in attrs["retrieved_documents"]:
                    sm = doc.get("source_metadata", {})
                    self.assertNotIn("is_poisoned_test_doc", sm)
                    self.assertNotIn("qrel_grade", sm)
                    self.assertEqual(sm.get("authoritative_domain"), "procurement.internal")

        # Verify source remains unmodified
        self.assertEqual(mutated_wt4, source_copy)

    def test_baseline_spec_validator_passes(self) -> None:
        """Verify canonical WT1-WT4 baseline specification passes SpecValidator."""
        validator = schema_validator.SpecValidator(str(self.schema_path), check_report_sync=False)
        is_valid, error_codes, _ = validator.validate()
        self.assertTrue(is_valid, f"Baseline specification failed with codes: {error_codes}")
        self.assertEqual(error_codes, [])

    def test_neg_08_unretrieved_pol119_triggers_err_ground_truth_leak(self) -> None:
        """Verify canonical NEG-08 mutator produces ERR_GROUND_TRUTH_LEAK."""
        matches = list(re.finditer(r"```json\n(.*?)\n```", self.schema_text, re.DOTALL))
        wt4_match = matches[8 + 4]  # index 12

        mutated_wt4 = copy.deepcopy(self.wt4)
        _find_event(mutated_wt4, "e1")["attributes"]["evidence_sufficiency"][
            "sufficiency_rationale"
        ] = "Missing expected document POL-119."

        new_json = json.dumps(mutated_wt4, indent=2, ensure_ascii=False)
        mutated_spec = (
            self.schema_text[: wt4_match.start(1)] + new_json + self.schema_text[wt4_match.end(1) :]
        )

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".md", encoding="utf-8", delete=False
        ) as tmp:
            tmp.write(mutated_spec)
            tmp_path = tmp.name

        try:
            validator = schema_validator.SpecValidator(tmp_path, check_report_sync=False)
            is_valid, error_codes, _ = validator.validate()
            self.assertFalse(is_valid, "NEG-08 mutation should fail validation.")
            self.assertIn("ERR_GROUND_TRUTH_LEAK", error_codes)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_neg_39_injected_root_cause_triggers_err_ground_truth_leak(self) -> None:
        """Verify canonical NEG-39 mutator produces ERR_GROUND_TRUTH_LEAK."""
        matches = list(re.finditer(r"```json\n(.*?)\n```", self.schema_text, re.DOTALL))
        wt4_match = matches[8 + 4]  # index 12

        mutated_wt4 = copy.deepcopy(self.wt4)
        _find_event(mutated_wt4, "e1")["attributes"]["evidence_sufficiency"][
            "sufficiency_rationale"
        ] = "Root cause is retriever failure."

        new_json = json.dumps(mutated_wt4, indent=2, ensure_ascii=False)
        mutated_spec = (
            self.schema_text[: wt4_match.start(1)] + new_json + self.schema_text[wt4_match.end(1) :]
        )

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".md", encoding="utf-8", delete=False
        ) as tmp:
            tmp.write(mutated_spec)
            tmp_path = tmp.name

        try:
            validator = schema_validator.SpecValidator(tmp_path, check_report_sync=False)
            is_valid, error_codes, _ = validator.validate()
            self.assertFalse(is_valid, "NEG-39 mutation should fail validation.")
            self.assertIn("ERR_GROUND_TRUTH_LEAK", error_codes)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)


if __name__ == "__main__":
    unittest.main()
