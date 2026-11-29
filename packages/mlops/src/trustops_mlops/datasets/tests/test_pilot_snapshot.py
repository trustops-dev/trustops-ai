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
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[3])
)  # .../mlops/src -> importable as trustops_mlops.datasets.*

from datetime import UTC

from trustops_mlops.datasets.manifest import build_pilot_manifest, compute_membership_hash
from trustops_mlops.datasets.provenance import build_provenance_report, check_provenance
from trustops_mlops.datasets.query_client import FixtureQueryClient
from trustops_mlops.datasets.registry import SnapshotAlreadyRegisteredError, SnapshotRegistry

SPEC_PATH = str(Path(__file__).resolve().parents[1] / "_schema_ref" / "updated_schemas_v18.md")


@pytest.fixture()
def query_client() -> FixtureQueryClient:
    return FixtureQueryClient(SPEC_PATH)


# --- 1. Reproducibility test -------------------------------------------------------------


def test_reproducibility_same_membership_on_rerun(query_client):
    manifest_a = build_pilot_manifest(query_client)
    manifest_b = build_pilot_manifest(query_client)

    ids_a = [t["trace_id"] for t in manifest_a["traces"]]
    ids_b = [t["trace_id"] for t in manifest_b["traces"]]
    assert ids_a == ids_b
    assert ids_a == sorted(ids_a)  # deterministic ordering, not just same set

    # membership_sha256 excludes generated_at, so two independent builds hash identically
    assert manifest_a["membership_sha256"] == manifest_b["membership_sha256"]


def test_reproducibility_hash_ignores_generated_at(query_client):
    from datetime import datetime, timedelta

    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    t1 = t0 + timedelta(days=30)
    manifest_a = build_pilot_manifest(query_client, generated_at=t0)
    manifest_b = build_pilot_manifest(query_client, generated_at=t1)

    assert manifest_a["generated_at"] != manifest_b["generated_at"]
    assert manifest_a["membership_sha256"] == manifest_b["membership_sha256"]


# --- 2. Missing-provenance unit test ------------------------------------------------------


def test_trace_missing_required_field_is_excluded_and_reported(query_client):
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


def test_trace_missing_top_level_field_is_excluded(query_client):
    traces = query_client.list_accepted_traces()
    broken = copy.deepcopy(traces[0])
    broken["environment"] = None  # required top-level field, blanked out

    issue = check_provenance(broken)
    assert issue is not None
    assert "environment" in issue.missing_top_level


def test_complete_fixture_traces_pass_provenance_cleanly(query_client):
    traces = query_client.list_accepted_traces()
    report = build_provenance_report(traces)
    assert report["release_clean"] is True
    assert report["excluded_count"] == 0
    assert report["accepted_count"] == len(traces)


# --- 3. Manifest-validation test ----------------------------------------------------------


def test_manifest_references_real_trace_ids_and_version_metadata(query_client):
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


def test_manifest_source_label_identifies_fixture_backend(query_client):
    manifest = build_pilot_manifest(query_client)
    # Anyone reading the manifest must be able to tell this was NOT built from live Postgres.
    assert manifest["source_label"].startswith("FIXTURE:")


# --- registry: immutability -----------------------------------------------------------------


def test_registry_rejects_content_drift_under_same_version(query_client):
    manifest = build_pilot_manifest(query_client)
    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        registry.register("pilot-v0.1.0", manifest)

        drifted = copy.deepcopy(manifest)
        drifted["traces"].pop()
        drifted["membership_sha256"] = compute_membership_hash(drifted)

        with pytest.raises(SnapshotAlreadyRegisteredError):
            registry.register("pilot-v0.1.0", drifted)


def test_registry_allows_identical_reregister(query_client):
    manifest = build_pilot_manifest(query_client)
    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        registry.register("pilot-v0.1.0", manifest)
        # Re-registering byte-identical content is a no-op, not an error
        registry.register("pilot-v0.1.0", manifest)
        assert registry.list_versions() == ["pilot-v0.1.0"]
