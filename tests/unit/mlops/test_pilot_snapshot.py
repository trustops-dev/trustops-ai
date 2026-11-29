"""
Tests for the S2-02-dependent pilot dataset snapshot (SCOPE's three required tests):

  1. Reproducibility test: repeated selection with unchanged inputs yields the same snapshot
     membership.
  2. Unit test: a trace with missing required provenance is excluded and reported, never
     silently included.
  3. Manifest-validation test: the pilot snapshot references real trace IDs and applicable
     version metadata.

Run with:
    cd packages/mlops/src/trustops_mlops/datasets
    PYTHONPATH=../../../../.. python3 -m pytest tests/test_pilot_snapshot.py -v
(or however the real repo's test runner is wired — these are plain pytest tests with no
external services required, since FixtureQueryClient needs only the schema spec file.)
"""

import copy
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
MLOPS_SRC = REPO_ROOT / "packages" / "mlops" / "src"

sys.path.insert(0, str(MLOPS_SRC))

from trustops_mlops.datasets.manifest import (  # noqa: E402
    _trace_lineage_entry,
    build_pilot_manifest,
    compute_membership_hash,
)
from trustops_mlops.datasets.provenance import (  # noqa: E402
    build_provenance_report,
    check_provenance,
)
from trustops_mlops.datasets.query_client import FixtureQueryClient, TraceQueryClient  # noqa: E402
from trustops_mlops.datasets.registry import (  # noqa: E402
    SnapshotAlreadyRegisteredError,
    SnapshotRegistry,
)
from trustops_sdk.validate_s1_01_schema_v1_11 import (  # noqa: E402
    project_trace_for_inference,
)

SPEC_PATH = str(
    MLOPS_SRC / "trustops_mlops" / "datasets" / "_schema_ref" / "updated_schemas_v18.md"
)


@pytest.fixture()
def query_client() -> FixtureQueryClient:
    return FixtureQueryClient(SPEC_PATH)


# --- 1. Reproducibility test -------------------------------------------------------------


def test_reproducibility_same_membership_on_rerun(query_client: FixtureQueryClient) -> None:
    manifest_a = build_pilot_manifest(query_client)
    manifest_b = build_pilot_manifest(query_client)

    ids_a = [t["trace_id"] for t in manifest_a["traces"]]
    ids_b = [t["trace_id"] for t in manifest_b["traces"]]
    assert ids_a == ids_b
    assert ids_a == sorted(ids_a)  # deterministic ordering, not just same set

    # membership_sha256 excludes generated_at, so two independent builds hash identically
    assert manifest_a["membership_sha256"] == manifest_b["membership_sha256"]


def test_reproducibility_hash_ignores_generated_at(query_client: FixtureQueryClient) -> None:
    from datetime import datetime, timedelta

    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    t1 = t0 + timedelta(days=30)
    manifest_a = build_pilot_manifest(query_client, generated_at=t0)
    manifest_b = build_pilot_manifest(query_client, generated_at=t1)

    assert manifest_a["generated_at"] != manifest_b["generated_at"]
    assert manifest_a["membership_sha256"] == manifest_b["membership_sha256"]


# --- 2. Missing-provenance unit test ------------------------------------------------------


def test_trace_missing_required_field_is_excluded_and_reported(
    query_client: FixtureQueryClient,
) -> None:
    traces = query_client.list_accepted_traces()
    assert len(traces) >= 1

    broken = copy.deepcopy(traces[0])
    del broken["versions"]["configured_model_id"]  # drop a required lineage field
    good = traces[1] if len(traces) > 1 else copy.deepcopy(traces[0])
    if good is broken:
        good = copy.deepcopy(traces[0])

    report = build_provenance_report([broken, good])

    assert report["excluded_count"] == 1
    assert report["accepted_count"] == 1
    assert report["release_clean"] is False
    excluded_entry = report["excluded"][0]
    assert excluded_entry["trace_id"] == broken["trace_id"]
    assert "configured_model_id" in excluded_entry["reason"]

    # Never silently included: the broken trace's id must not appear among accepted
    accepted_ids = set()
    for t in [broken, good]:
        issue = check_provenance(t)
        if issue is None:
            accepted_ids.add(t["trace_id"])
    assert broken["trace_id"] not in accepted_ids


def test_trace_missing_top_level_field_is_excluded(
    query_client: FixtureQueryClient,
) -> None:
    traces = query_client.list_accepted_traces()
    broken = copy.deepcopy(traces[0])
    broken["environment"] = None  # required top-level field, blanked out

    issue = check_provenance(broken)
    assert issue is not None
    assert "environment" in issue.missing_top_level


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("application_type", 123),
        ("versions", []),
        ("versions", "invalid"),
    ],
)
def test_trace_with_malformed_provenance_is_excluded(
    query_client: FixtureQueryClient,
    field: str,
    invalid_value: Any,
) -> None:
    traces = query_client.list_accepted_traces()
    broken = copy.deepcopy(traces[0])
    broken[field] = invalid_value

    issue = check_provenance(broken)

    assert issue is not None
    assert issue.reason


def test_trace_with_malformed_version_value_is_excluded(
    query_client: FixtureQueryClient,
) -> None:
    traces = query_client.list_accepted_traces()
    broken = copy.deepcopy(traces[0])
    broken["versions"]["provider"] = []

    issue = check_provenance(broken)

    assert issue is not None
    assert issue.reason


def test_empty_trace_evidence_is_rejected() -> None:
    report = build_provenance_report([])

    assert report["total_input_traces"] == 0
    assert report["accepted_count"] == 0
    assert report["excluded_count"] == 1
    assert report["release_clean"] is False
    assert report["excluded"][0]["trace_id"] == "<none>"
    assert "no trace evidence" in report["excluded"][0]["reason"]


def test_manifest_rejects_empty_trace_evidence() -> None:
    class EmptyQueryClient(TraceQueryClient):
        def list_accepted_traces(
            self,
            application_type: str | None = None,
            limit: int = 100,
        ) -> list[dict[str, Any]]:
            return []

        def source_label(self) -> str:
            return "EMPTY_TEST_FIXTURE"

    with pytest.raises(ValueError, match="no trace evidence"):
        build_pilot_manifest(EmptyQueryClient())


def test_complete_fixture_traces_pass_provenance_cleanly(
    query_client: FixtureQueryClient,
) -> None:
    traces = query_client.list_accepted_traces()
    report = build_provenance_report(traces)
    assert report["release_clean"] is True
    assert report["excluded_count"] == 0
    assert report["accepted_count"] == len(traces)


# --- 3. Manifest-validation test ----------------------------------------------------------


def test_manifest_references_real_trace_ids_and_version_metadata(
    query_client: FixtureQueryClient,
) -> None:
    manifest = build_pilot_manifest(query_client)

    assert manifest["trace_count"] >= 2
    assert manifest["trace_count_by_application_type"].get("agent", 0) >= 1
    assert manifest["trace_count_by_application_type"].get("rag", 0) >= 1

    known_ids = {"tr_proc_101", "tr_rag_210"}
    manifest_ids = {t["trace_id"] for t in manifest["traces"]}
    assert known_ids.issubset(manifest_ids), (
        "Manifest must reference the real WT1/WT4 trace IDs, not placeholders"
    )

    for entry in manifest["traces"]:
        assert entry["schema_version"], f"{entry['trace_id']} missing schema_version"
        assert entry["versions"], f"{entry['trace_id']} missing versions/lineage block"
        assert "configured_model_id" in entry["versions"]
        assert entry["envelope_sha256"], f"{entry['trace_id']} missing content hash"

    # Ground-truth isolation: forbidden keys must never leak into the manifest's lineage view
    forbidden = {"scenario_metadata", "fixture_provenance", "post_run_analysis_example"}
    for entry in manifest["traces"]:
        assert forbidden.isdisjoint(entry.keys())


def test_manifest_source_label_identifies_fixture_backend(
    query_client: FixtureQueryClient,
) -> None:
    manifest = build_pilot_manifest(query_client)
    # Anyone reading the manifest must be able to tell this was NOT built from live Postgres.
    assert manifest["source_label"].startswith("FIXTURE:")


# --- registry: immutability -----------------------------------------------------------------
def test_registry_rejects_content_drift_under_same_version(
    query_client: FixtureQueryClient,
) -> None:
    manifest = build_pilot_manifest(query_client)

    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        registry.register("pilot-v0.1.0", manifest)

        drifted = copy.deepcopy(manifest)
        drifted["traces"].pop()
        drifted["membership_sha256"] = compute_membership_hash(drifted)

        with pytest.raises(SnapshotAlreadyRegisteredError):
            registry.register("pilot-v0.1.0", drifted)


def test_registry_allows_identical_reregister(
    query_client: FixtureQueryClient,
) -> None:
    manifest = build_pilot_manifest(query_client)

    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        registry.register("pilot-v0.1.0", manifest)
        registry.register("pilot-v0.1.0", manifest)

        assert registry.list_versions() == ["pilot-v0.1.0"]


def test_registry_rejects_non_membership_content_drift(
    query_client: FixtureQueryClient,
) -> None:
    manifest = build_pilot_manifest(query_client)

    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        registry.register("pilot-v0.1.0", manifest)

        drifted = copy.deepcopy(manifest)
        drifted["source_label"] = "CHANGED_SOURCE"

        assert drifted["membership_sha256"] == manifest["membership_sha256"]

        with pytest.raises(SnapshotAlreadyRegisteredError):
            registry.register("pilot-v0.1.0", drifted)


def test_registry_concurrent_registration_is_immutable(
    query_client: FixtureQueryClient,
) -> None:
    manifest = build_pilot_manifest(query_client)

    first_manifest = copy.deepcopy(manifest)
    second_manifest = copy.deepcopy(manifest)

    second_manifest["traces"].pop()
    second_manifest["membership_sha256"] = compute_membership_hash(second_manifest)

    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        barrier = Barrier(2)

        def register_snapshot(
            candidate: dict[str, Any],
        ) -> str:
            barrier.wait()

            try:
                registry.register("pilot-v0.1.0", candidate)
                return "registered"
            except SnapshotAlreadyRegisteredError:
                return "rejected"

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(register_snapshot, first_manifest)
            second = executor.submit(register_snapshot, second_manifest)

            results = [first.result(), second.result()]

        assert results.count("registered") == 1
        assert results.count("rejected") == 1

        stored = registry.get("pilot-v0.1.0")
        assert stored is not None
        assert stored["membership_sha256"] in {
            first_manifest["membership_sha256"],
            second_manifest["membership_sha256"],
        }


def test_canonical_projection_excludes_eval_metadata_without_mutating_source(
    query_client: FixtureQueryClient,
) -> None:
    source_trace = query_client.list_accepted_traces(application_type="rag")[0]
    original_trace = copy.deepcopy(source_trace)

    source_trace["scenario_metadata"] = {"injected_failure_class": "RAG_FAILURE"}
    source_trace["fixture_provenance"] = {"fixture_id": "test-fixture"}
    source_trace["adjudication_record"] = {"label": "FAILURE"}

    retrieval_event = next(
        event for event in source_trace["events"] if event.get("event_type") == "retrieval"
    )
    document = retrieval_event["attributes"]["retrieved_documents"][0]
    document["source_metadata"]["is_poisoned_test_doc"] = True
    document["source_metadata"]["qrel_grade"] = 3

    original_trace = copy.deepcopy(source_trace)

    projected = project_trace_for_inference(source_trace)
    entry = _trace_lineage_entry(source_trace)

    assert "scenario_metadata" not in projected
    assert "fixture_provenance" not in projected
    assert "adjudication_record" not in projected

    projected_document = next(
        event for event in projected["events"] if event.get("event_type") == "retrieval"
    )["attributes"]["retrieved_documents"][0]

    assert "is_poisoned_test_doc" not in projected_document["source_metadata"]
    assert "qrel_grade" not in projected_document["source_metadata"]

    assert source_trace == original_trace

    expected_hash = (
        __import__("hashlib")
        .sha256(
            json.dumps(
                projected,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        )
        .hexdigest()
    )

    assert entry["envelope_sha256"] == expected_hash
