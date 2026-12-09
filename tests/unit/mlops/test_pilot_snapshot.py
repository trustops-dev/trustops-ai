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
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
MLOPS_SRC = REPO_ROOT / "packages" / "mlops" / "src"

sys.path.insert(0, str(MLOPS_SRC))

from trustops_mlops.datasets import build_pilot_snapshot as cli  # noqa: E402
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

SPEC_PATH = str(REPO_ROOT / "tests" / "fixtures" / "updated_schemas_v18.md")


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


# --- registry: idempotent re-registration (Nour's review finding #1) -----------------------


def test_registry_first_registration_succeeds(
    query_client: FixtureQueryClient,
) -> None:
    manifest = build_pilot_manifest(query_client)

    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        path = registry.register("pilot-v0.1.0", manifest)

        assert path.exists()
        stored = registry.get("pilot-v0.1.0")
        assert stored is not None
        assert stored["membership_sha256"] == manifest["membership_sha256"]


def test_registry_identical_rebuild_reregisters_idempotently_without_replacing_record(
    query_client: FixtureQueryClient,
) -> None:
    """A genuine re-run of the same build (same underlying data, different `generated_at`,
    per SCOPE's reproducibility requirement) must succeed, not raise, and must not replace the
    originally-stored record — `generated_at` must stay whatever it was on first registration."""
    from datetime import datetime, timedelta

    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    t1 = t0 + timedelta(days=30)

    first_build = build_pilot_manifest(query_client, generated_at=t0)
    second_build = build_pilot_manifest(query_client, generated_at=t1)

    assert first_build["generated_at"] != second_build["generated_at"]
    assert first_build["membership_sha256"] == second_build["membership_sha256"]

    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        registry.register("pilot-v0.1.0", first_build)

        # Must not raise — this is the exact idempotent-rebuild case Nour flagged.
        path = registry.register("pilot-v0.1.0", second_build)

        assert registry.list_versions() == ["pilot-v0.1.0"]
        stored = registry.get("pilot-v0.1.0")
        assert stored is not None
        assert stored["generated_at"] == first_build["generated_at"]
        assert path == registry._path_for("pilot-v0.1.0")


def test_registry_changed_membership_under_same_version_is_rejected(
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

        # The original record is preserved untouched, not overwritten by the rejected attempt.
        stored = registry.get("pilot-v0.1.0")
        assert stored is not None
        assert stored["membership_sha256"] == manifest["membership_sha256"]


def test_registry_concurrent_identical_registrations_converge_on_one_record(
    query_client: FixtureQueryClient,
) -> None:
    """Several threads racing to register byte-for-byte-equivalent (same membership) rebuilds
    of the same version must all succeed and converge on a single stored record."""
    from datetime import datetime, timedelta

    base = datetime(2026, 1, 1, tzinfo=UTC)
    builds = [
        build_pilot_manifest(query_client, generated_at=base + timedelta(seconds=i))
        for i in range(4)
    ]
    hashes = {b["membership_sha256"] for b in builds}
    assert len(hashes) == 1, "fixture setup assumption: all builds share identical membership"

    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        barrier = Barrier(len(builds))

        def register_snapshot(candidate: dict[str, Any]) -> str:
            barrier.wait()
            registry.register("pilot-v0.1.0", candidate)
            return "registered"

        with ThreadPoolExecutor(max_workers=len(builds)) as executor:
            results = [r.result() for r in [executor.submit(register_snapshot, b) for b in builds]]

        # None of the concurrent identical registrations raised — they all converge.
        assert results == ["registered"] * len(builds)
        assert registry.list_versions() == ["pilot-v0.1.0"]
        stored = registry.get("pilot-v0.1.0")
        assert stored is not None
        assert stored["membership_sha256"] in hashes


def test_registry_concurrent_conflicting_registrations_preserve_one_complete_record(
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

        def register_snapshot(candidate: dict[str, Any]) -> str:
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
        # One complete, valid record survives — never a partial/corrupted write.
        assert stored["membership_sha256"] in {
            first_manifest["membership_sha256"],
            second_manifest["membership_sha256"],
        }
        assert "traces" in stored and isinstance(stored["traces"], list)


# --- provenance: empty/malformed trace evidence structural validation (Nour's finding #2) --


def test_trace_missing_request_is_excluded(query_client: FixtureQueryClient) -> None:
    traces = query_client.list_accepted_traces()
    broken = copy.deepcopy(traces[0])
    del broken["request"]

    issue = check_provenance(broken)
    assert issue is not None
    assert "request" in issue.missing_top_level


@pytest.mark.parametrize(
    "bad_request",
    [{}, [], "not-a-dict", None, 42],
    ids=["empty-dict", "wrong-type-list", "wrong-type-str", "null", "wrong-type-int"],
)
def test_trace_with_empty_or_malformed_request_is_excluded(
    query_client: FixtureQueryClient, bad_request: Any
) -> None:
    traces = query_client.list_accepted_traces()
    broken = copy.deepcopy(traces[0])
    broken["request"] = bad_request

    issue = check_provenance(broken)
    assert issue is not None
    assert "request" in issue.missing_top_level


@pytest.mark.parametrize(
    "bad_events",
    [[], {}, "not-a-list", None, [{"only": "wrong-shape"}], ["not-a-dict-entry"]],
    ids=[
        "empty-list",
        "wrong-type-dict",
        "wrong-type-str",
        "null",
        "entry-missing-required-fields",
        "entry-not-a-dict",
    ],
)
def test_trace_with_empty_or_malformed_events_is_excluded(
    query_client: FixtureQueryClient, bad_events: Any
) -> None:
    traces = query_client.list_accepted_traces()
    broken = copy.deepcopy(traces[0])
    broken["events"] = bad_events

    issue = check_provenance(broken)
    assert issue is not None
    assert "events" in issue.missing_top_level


def test_event_entry_with_blank_required_field_is_excluded(
    query_client: FixtureQueryClient,
) -> None:
    traces = query_client.list_accepted_traces()
    broken = copy.deepcopy(traces[0])
    broken["events"][0]["event_id"] = ""

    issue = check_provenance(broken)
    assert issue is not None
    assert "events" in issue.missing_top_level


# --- Identifier contract (trace_id / application_id / schema_version / event_id) ----------


def test_valid_identifiers_pass_unchanged(query_client: FixtureQueryClient) -> None:
    """Valid identifiers are accepted, and the manifest carries them through exactly as
    submitted — no normalization, truncation, or rewriting of a value that was already
    well-formed."""
    traces = query_client.list_accepted_traces()
    trace = copy.deepcopy(traces[0])
    original_trace_id = trace["trace_id"]
    original_application_id = trace["application_id"]
    original_schema_version = trace["schema_version"]
    original_event_id = trace["events"][0]["event_id"]

    issue = check_provenance(trace)
    assert issue is None

    manifest = build_pilot_manifest(query_client)
    entry = next(t for t in manifest["traces"] if t["trace_id"] == original_trace_id)
    assert entry["trace_id"] == original_trace_id
    assert entry["schema_version"] == original_schema_version
    # application_id isn't itself copied into the lineage entry, but confirm the source
    # trace was never mutated by validation (identity preserved, not coerced).
    assert trace["application_id"] == original_application_id
    assert trace["events"][0]["event_id"] == original_event_id


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("trace_id", None),
        ("trace_id", ""),
        ("trace_id", "   "),
        ("trace_id", 101),
        ("trace_id", ["tr_proc_101"]),
        ("application_id", None),
        ("application_id", ""),
        ("application_id", "   "),
        ("application_id", 7),
        ("application_id", "procurement_agent"),  # wrong separator, not an allowed value
        ("application_id", "retired-app"),
        ("schema_version", None),
        ("schema_version", ""),
        ("schema_version", "   "),
        ("schema_version", 1.1),
        ("schema_version", "not-a-version"),
        ("schema_version", "v1.x"),
    ],
    ids=[
        "trace_id-missing",
        "trace_id-empty",
        "trace_id-whitespace",
        "trace_id-wrong-type-int",
        "trace_id-wrong-type-list",
        "application_id-missing",
        "application_id-empty",
        "application_id-whitespace",
        "application_id-wrong-type-int",
        "application_id-unlisted-format",
        "application_id-unlisted-value",
        "schema_version-missing",
        "schema_version-empty",
        "schema_version-whitespace",
        "schema_version-wrong-type-float",
        "schema_version-malformed-format",
        "schema_version-malformed-suffix",
    ],
)
def test_malformed_identifier_fails_with_clear_validation_error(
    query_client: FixtureQueryClient,
    field: str,
    bad_value: Any,
) -> None:
    traces = query_client.list_accepted_traces()
    broken = copy.deepcopy(traces[0])
    if bad_value is None:
        del broken[field]
    else:
        broken[field] = bad_value

    issue = check_provenance(broken)

    assert issue is not None
    assert field in issue.missing_top_level
    assert issue.reason  # clear, non-empty validation error


@pytest.mark.parametrize(
    "bad_event_id",
    [None, "", "   ", 5, ["e1"]],
    ids=["missing", "empty", "whitespace", "wrong-type-int", "wrong-type-list"],
)
def test_malformed_event_id_fails_with_clear_validation_error(
    query_client: FixtureQueryClient,
    bad_event_id: Any,
) -> None:
    traces = query_client.list_accepted_traces()
    broken = copy.deepcopy(traces[0])
    if bad_event_id is None:
        del broken["events"][0]["event_id"]
    else:
        broken["events"][0]["event_id"] = bad_event_id

    issue = check_provenance(broken)

    assert issue is not None
    assert "events" in issue.missing_top_level
    assert issue.reason


def test_malformed_identifier_rejected_before_accepted_manifest_or_registry_record(
    query_client: FixtureQueryClient,
) -> None:
    """A trace with a malformed identifier must never reach an accepted manifest entry,
    the membership hash, or a registered snapshot — rejected before any of those are
    computed, not filtered out afterward."""
    traces = query_client.list_accepted_traces()
    assert len(traces) >= 2

    # A genuinely mixed batch: the real valid traces, unmodified, plus two additional
    # poisoned clones (distinct trace_ids) with malformed identifiers — not an all-rejected
    # batch, so this also demonstrates a rejected trace doesn't exclude unrelated valid ones.
    good = copy.deepcopy(traces)
    bad_app_id = copy.deepcopy(traces[0])
    bad_app_id["trace_id"] = traces[0]["trace_id"] + "-bad-app-id"
    bad_app_id["application_id"] = "retired-app"  # malformed identifier, not just blank

    bad_schema_version = copy.deepcopy(traces[1])
    bad_schema_version["trace_id"] = traces[1]["trace_id"] + "-bad-schema-version"
    bad_schema_version["schema_version"] = "   "  # whitespace-only identifier

    poisoned = [*good, bad_app_id, bad_schema_version]

    class PoisonedIdentifierQueryClient(TraceQueryClient):
        def list_accepted_traces(
            self,
            application_type: str | None = None,
            limit: int = 100,
        ) -> list[dict[str, Any]]:
            if application_type is None:
                return poisoned
            return [t for t in poisoned if t["application_type"] == application_type]

        def source_label(self) -> str:
            return "POISONED_IDENTIFIER_TEST_FIXTURE"

    manifest = build_pilot_manifest(PoisonedIdentifierQueryClient())

    manifest_ids = {t["trace_id"] for t in manifest["traces"]}
    assert manifest_ids == {t["trace_id"] for t in good}
    assert bad_app_id["trace_id"] not in manifest_ids
    assert bad_schema_version["trace_id"] not in manifest_ids
    assert manifest["provenance_report"]["release_clean"] is False
    excluded_reasons = " ".join(e["reason"] for e in manifest["provenance_report"]["excluded"])
    assert "application_id" in excluded_reasons
    assert "schema_version" in excluded_reasons

    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        registry.register("pilot-v0.1.0", manifest)
        stored = registry.get("pilot-v0.1.0")
        assert stored is not None
        stored_ids = {t["trace_id"] for t in stored["traces"]}
        assert stored_ids == {t["trace_id"] for t in good}
        assert bad_app_id["trace_id"] not in stored_ids
        assert bad_schema_version["trace_id"] not in stored_ids


@pytest.mark.parametrize(
    "poison",
    [
        pytest.param(lambda t: t.__setitem__("trace_id", 999), id="wrong-type-int"),
        pytest.param(lambda t: t.__setitem__("trace_id", "   "), id="whitespace-only"),
        pytest.param(lambda t: t.pop("trace_id"), id="missing"),
    ],
)
def test_malformed_trace_id_itself_is_rejected_before_accepted_manifest_or_registry_record(
    query_client: FixtureQueryClient,
    poison: Callable[[dict[str, Any]], None],
) -> None:
    """Regression for the specific way the old re-derivation broke: `build_pilot_manifest`
    used to recompute "accepted" by checking whether each raw trace's own `trace_id` value
    was absent from the excluded report's `trace_id` values. Since an excluded trace with a
    malformed `trace_id` is reported under a safe placeholder (never the malformed value
    itself), that value never matched — and the malformed-identifier trace silently stayed in
    `accepted_traces`, reaching the manifest, its membership hash, and the registry. This
    must no longer happen for any shape of malformed `trace_id`."""
    traces = query_client.list_accepted_traces()
    assert len(traces) >= 2

    poisoned = copy.deepcopy(traces)
    good_trace_id = poisoned[1]["trace_id"]
    poison(poisoned[0])

    class PoisonedTraceIdQueryClient(TraceQueryClient):
        def list_accepted_traces(
            self,
            application_type: str | None = None,
            limit: int = 100,
        ) -> list[dict[str, Any]]:
            if application_type is None:
                return poisoned
            return [t for t in poisoned if t["application_type"] == application_type]

        def source_label(self) -> str:
            return "POISONED_TRACE_ID_TEST_FIXTURE"

    manifest = build_pilot_manifest(PoisonedTraceIdQueryClient())

    assert manifest["trace_count"] == 1
    assert manifest["traces"][0]["trace_id"] == good_trace_id
    assert manifest["provenance_report"]["release_clean"] is False
    assert manifest["provenance_report"]["accepted_count"] == 1
    assert manifest["provenance_report"]["excluded_count"] == 1
    excluded_reasons = " ".join(e["reason"] for e in manifest["provenance_report"]["excluded"])
    assert "trace_id" in excluded_reasons

    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        registry.register("pilot-v0.1.0", manifest)
        stored = registry.get("pilot-v0.1.0")
        assert stored is not None
        assert stored["trace_count"] == 1
        assert stored["traces"][0]["trace_id"] == good_trace_id


def test_pilot_manifest_remains_reproducible_for_valid_identifiers(
    query_client: FixtureQueryClient,
) -> None:
    """The identifier-contract checks must not change acceptance/membership for the real
    pilot fixture traces, which already carry valid identifiers — same membership hash
    before and after, confirming the existing committed pilot manifest stays valid."""
    manifest_a = build_pilot_manifest(query_client)
    manifest_b = build_pilot_manifest(query_client)

    assert manifest_a["provenance_report"]["release_clean"] is True
    assert manifest_a["membership_sha256"] == manifest_b["membership_sha256"]
    assert manifest_a["membership_sha256"] == (
        "e68ebf659e5289d35ae88fbe5151298ef8723678b0ee5b6810e74dc907d6ef0b"
    )


def test_non_mapping_trace_is_rejected_not_crashed_on() -> None:
    bad_traces: list[Any] = [None, [], "not-a-trace", 42]
    for bad_trace in bad_traces:
        issue = check_provenance(bad_trace)
        assert issue is not None
        assert issue.reason


def _mixed_valid_and_rejected_query_client(
    query_client: FixtureQueryClient,
) -> tuple[TraceQueryClient, list[str], list[str]]:
    """Builds a query client returning the real fixture traces (valid, unmodified) plus two
    additional rejected clones with distinct trace_ids (empty events / empty request) — a
    genuinely mixed batch, not an all-rejected one. Returns (client, good_ids, bad_ids)."""
    traces = query_client.list_accepted_traces()
    assert len(traces) >= 2
    good = copy.deepcopy(traces)

    bad_events = copy.deepcopy(traces[0])
    bad_events["trace_id"] = traces[0]["trace_id"] + "-bad-events"
    bad_events["events"] = []  # empty evidence

    bad_request = copy.deepcopy(traces[1])
    bad_request["trace_id"] = traces[1]["trace_id"] + "-bad-request"
    bad_request["request"] = {}  # empty evidence

    mixed = [*good, bad_events, bad_request]

    class MixedQueryClient(TraceQueryClient):
        def list_accepted_traces(
            self,
            application_type: str | None = None,
            limit: int = 100,
        ) -> list[dict[str, Any]]:
            if application_type is None:
                return mixed
            return [t for t in mixed if t["application_type"] == application_type]

        def source_label(self) -> str:
            return "MIXED_VALID_AND_REJECTED_TEST_FIXTURE"

    return (
        MixedQueryClient(),
        [t["trace_id"] for t in good],
        [
            bad_events["trace_id"],
            bad_request["trace_id"],
        ],
    )


def test_rejected_evidence_cannot_produce_an_accepted_manifest_or_registry_record(
    query_client: FixtureQueryClient,
) -> None:
    """End-to-end, mixed batch: a trace with malformed/empty evidence must never make it into
    `build_pilot_manifest`'s accepted traces, and therefore can never reach the registry —
    while the unrelated valid traces in the same batch are still accepted (SCOPE: a rejected
    trace must not cause an unrelated valid trace to be excluded)."""
    mixed_client, good_ids, bad_ids = _mixed_valid_and_rejected_query_client(query_client)

    manifest = build_pilot_manifest(mixed_client)

    manifest_ids = {t["trace_id"] for t in manifest["traces"]}
    assert manifest_ids == set(good_ids)
    for bad_id in bad_ids:
        assert bad_id not in manifest_ids
    assert manifest["provenance_report"]["release_clean"] is False
    assert manifest["provenance_report"]["accepted_count"] == len(good_ids)
    assert manifest["provenance_report"]["excluded_count"] == len(bad_ids)

    with tempfile.TemporaryDirectory() as tmp:
        registry = SnapshotRegistry(tmp)
        registry.register("pilot-v0.1.0", manifest)
        stored = registry.get("pilot-v0.1.0")
        assert stored is not None
        stored_ids = {t["trace_id"] for t in stored["traces"]}
        assert stored_ids == set(good_ids)
        for bad_id in bad_ids:
            assert bad_id not in stored_ids


def test_rejected_traces_contribute_nothing_to_membership_or_hash(
    query_client: FixtureQueryClient,
) -> None:
    """A rejected trace's own content must never leak into `membership_sha256` or the
    accepted membership — only its identity and *why* it was rejected are recorded. Two
    batches whose rejected trace has the same trace_id and the same defect (so the same
    exclusion reason) but otherwise completely different garbage payloads must build
    byte-identical manifests: the garbage itself never reaches anything that gets hashed."""
    from datetime import datetime

    traces = query_client.list_accepted_traces()

    bad_variant_a = copy.deepcopy(traces[0])
    bad_variant_a["trace_id"] = traces[0]["trace_id"] + "-rejected-shared-identity"
    bad_variant_a["events"] = []
    bad_variant_a["request"] = {"payload": "whatever garbage variant A carries"}

    bad_variant_b = copy.deepcopy(traces[0])
    bad_variant_b["trace_id"] = traces[0]["trace_id"] + "-rejected-shared-identity"
    bad_variant_b["events"] = []
    bad_variant_b["request"] = {"totally_different_shape": [1, 2, 3], "nested": {"x": "y"}}

    class WithRejectedClient(TraceQueryClient):
        def __init__(self, extra: dict[str, Any]) -> None:
            self._extra = extra

        def list_accepted_traces(
            self,
            application_type: str | None = None,
            limit: int = 100,
        ) -> list[dict[str, Any]]:
            base = [t for t in traces if application_type in (None, t["application_type"])]
            if application_type in (None, self._extra["application_type"]):
                return [*base, self._extra]
            return base

        def source_label(self) -> str:
            return "MIXED_VALID_AND_REJECTED_TEST_FIXTURE"

    with_a = build_pilot_manifest(
        WithRejectedClient(bad_variant_a), generated_at=datetime(2026, 1, 1, tzinfo=UTC)
    )
    with_b = build_pilot_manifest(
        WithRejectedClient(bad_variant_b), generated_at=datetime(2026, 1, 1, tzinfo=UTC)
    )

    assert with_a["membership_sha256"] == with_b["membership_sha256"]
    assert with_a["trace_count"] == with_b["trace_count"] == len(traces)
    assert with_a["traces"] == with_b["traces"]


def test_all_rejected_batch_refuses_to_build_an_empty_snapshot(
    query_client: FixtureQueryClient,
) -> None:
    """SCOPE's documented empty-snapshot refusal must also apply when the *input* is
    non-empty but every trace is rejected by provenance/identifier validation — not only
    when no traces were supplied at all. A silently-produced zero-trace manifest would be
    exactly the kind of guessed/defaulted output this module exists to prevent."""
    traces = query_client.list_accepted_traces()
    all_poisoned = copy.deepcopy(traces)
    for t in all_poisoned:
        t["events"] = []

    class AllRejectedQueryClient(TraceQueryClient):
        def list_accepted_traces(
            self,
            application_type: str | None = None,
            limit: int = 100,
        ) -> list[dict[str, Any]]:
            if application_type is None:
                return all_poisoned
            return [t for t in all_poisoned if t["application_type"] == application_type]

        def source_label(self) -> str:
            return "ALL_REJECTED_TEST_FIXTURE"

    with pytest.raises(ValueError, match="all trace evidence was rejected"):
        build_pilot_manifest(AllRejectedQueryClient())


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


# --- CLI output-path regression tests ------------------------------------------------------


def _cli_args(registry_dir: Path, *extra: str) -> list[str]:
    return [
        "--spec",
        SPEC_PATH,
        "--version",
        "pilot-v0.1.0",
        "--registry-dir",
        str(registry_dir),
        *extra,
    ]


def test_default_manifest_path_is_repo_datasets_manifests() -> None:
    """The real default points at <repo>/datasets/manifests/pilot_manifest.json, derived from
    the package location and not from the current working directory."""
    assert (
        cli.default_manifest_path() == REPO_ROOT / "datasets" / "manifests" / "pilot_manifest.json"
    )


def test_cli_without_out_writes_to_default_destination_regardless_of_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_root = tmp_path / "repo"
    (fake_root / "datasets" / "manifests").mkdir(parents=True)
    monkeypatch.setattr(cli, "_find_repo_root", lambda: fake_root)
    elsewhere = tmp_path / "some" / "other" / "cwd"
    elsewhere.mkdir(parents=True)
    monkeypatch.chdir(elsewhere)

    assert cli.main(_cli_args(tmp_path / "registry")) == 0

    destination = fake_root / "datasets" / "manifests" / "pilot_manifest.json"
    assert destination.is_file()
    assert json.loads(destination.read_text(encoding="utf-8"))["trace_count"] == 2
    assert list(elsewhere.iterdir()) == []  # nothing written relative to the cwd


def test_cli_explicit_out_is_honored_and_default_is_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_root = tmp_path / "repo"
    (fake_root / "datasets" / "manifests").mkdir(parents=True)
    monkeypatch.setattr(cli, "_find_repo_root", lambda: fake_root)
    monkeypatch.chdir(tmp_path)
    explicit = tmp_path / "custom.json"

    assert cli.main(_cli_args(tmp_path / "registry", "--out", "custom.json")) == 0

    assert explicit.is_file()
    assert not (fake_root / "datasets" / "manifests" / "pilot_manifest.json").exists()


def test_cli_unusable_output_path_fails_before_registering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry_dir = tmp_path / "registry"
    missing_dir_out = tmp_path / "does-not-exist" / "m.json"
    assert cli.main(_cli_args(registry_dir, "--out", str(missing_dir_out))) == 3

    monkeypatch.setattr(cli, "_find_repo_root", lambda: None)
    assert cli.main(_cli_args(registry_dir)) == 3

    assert not list(registry_dir.glob("*.json"))  # nothing was registered
