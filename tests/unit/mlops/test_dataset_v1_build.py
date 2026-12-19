"""
Tests for the Week-5 MLOps ticket ("Build the dataset-generation pipeline around controlled
failures"), covering its three named TESTS:

  1. Coverage-report test: at least the four initial seeded failures and normal controls are
     represented in the build output.
  2. Field-isolation test: evaluator output is never present in the same field as injected
     ground truth.
  3. Quarantine test: invalid records are excluded and reported through documented rules, not
     silently dropped.

STATUS NOTE (do not remove): as of 2026-12-05, there are no S3-01 seeded-failure traces
anywhere in this repository — every trace fixture under tests/fixtures/traces/ has
`injected_failure_class: NORMAL` (independently verified by scanning every *.json fixture).
Test 1 below is therefore split in two:
  (a) a real-fixture run showing only NORMAL is represented today (so this test doesn't
      silently pass against zero data it never actually inspected), and
  (b) a four-class run against minimal synthetic traces, clearly labeled SYNTHETIC and never
      presented as S3-01 evidence, so the coverage-summary *logic* itself (not the real S3-01
      coverage, which does not exist yet) is exercised end-to-end.
Tests 2 and 3 need no seeded-failure content at all — they check structure, and run entirely
against real repo fixtures.

PR #55 review round 1 (Nour El-Rouby) added two more required cases, covered below:
  P2 finding 1 — malformed-but-present ground-truth values (unsupported class name,
    whitespace-only/wrong-type scenario_id, wrong-type failure_class/root_cause) must be
    quarantined, not accepted.
  P2 finding 2 — a repeated trace_id must not inflate accepted/validated coverage: an
    identical replay is reported but excluded from `records`; a conflicting repeat (same
    trace_id, different content) is quarantined and excluded from coverage.
"""

import copy
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
MLOPS_SRC = REPO_ROOT / "packages" / "mlops" / "src"
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "traces"

sys.path.insert(0, str(MLOPS_SRC))

from trustops_mlops.datasets.checksums import source_trace_fingerprint  # noqa: E402
from trustops_mlops.datasets.coverage import (  # noqa: E402
    COMMITTED_S3_01_CLASSES,
    build_coverage_summary,
)
from trustops_mlops.datasets.validation import (  # noqa: E402
    FORBIDDEN_GROUND_TRUTH_LEAK_KEYS,
    DatasetRecord,
    QuarantineIssue,
    build_dataset_record,
    isolation_holds,
    partition_dataset_records,
)


def _load_all_real_fixtures() -> list[dict[str, Any]]:
    return [
        json.loads(p.read_text(encoding="utf-8"))
        for p in FIXTURES_DIR.rglob("*.json")
        if "validation-results" not in p.name
    ]


def _synthetic_trace(trace_id: str, application_type: str, failure_class: str) -> dict[str, Any]:
    """Minimal, schema-shaped SYNTHETIC trace for exercising the coverage-summary and
    build-record logic against all four Sprint-3/S3-01-committed classes. Not real S3-01
    output — clearly labeled, never asserted as evidence of actual S3-01 coverage."""
    return {
        "trace_id": trace_id,
        "schema_version": "1.18",
        "application_id": "procurement-agent" if application_type == "agent" else "enterprise-rag",
        "application_type": application_type,
        "ingestion_mode": "SYNTHETIC_TEST_FIXTURE",
        "environment": "test",
        "started_at": "2026-12-05T00:00:00Z",
        "completed_at": "2026-12-05T00:00:01Z",
        "total_latency_ms": 123,
        "execution_status": "STOPPED_BUSINESS_BLOCK",
        "last_app_state": "PRE_APPROVAL" if application_type == "agent" else None,
        "last_rag_stage": None if application_type == "agent" else "RESPONSE_GENERATED",
        "versions": {"provider": "test", "configured_model_id": "test-model"},
        "request": {"user_input": "synthetic"},
        "events": [
            {
                "event_id": f"{trace_id}-ev1",
                "sequence_number": 1,
                "event_type": "synthetic",
                "timestamp": "2026-12-05T00:00:00Z",
                "attributes": {},
            }
        ],
        "scenario_metadata": {
            "scenario_id": f"scen_{trace_id}",
            "injected_failure_class": failure_class,
            "injected_root_cause": None,
        },
    }


# --- Test 1a: real-fixture run (honest — only NORMAL exists today) -----------------------


def test_coverage_summary_against_real_fixtures_shows_only_normal_today() -> None:
    raw_traces = _load_all_real_fixtures()
    assert raw_traces, "expected at least one real trace fixture in the repo"

    records, report = partition_dataset_records(raw_traces)
    assert report["accepted_count"] > 0

    summary = build_coverage_summary(records, report["quarantined"])

    assert summary["by_class"]["NORMAL"]["generated"] > 0
    # None of the four S3-01-committed classes are represented by real data yet — this is the
    # documented, verified current state, not an assumption.
    assert summary["committed_classes_represented"] == []


# --- Test 1b: synthetic run (exercises the four-class coverage logic end-to-end) ----------


def test_coverage_summary_logic_represents_all_four_committed_classes_with_synthetic_traces() -> (
    None
):
    normal = _synthetic_trace("tr_normal_1", "agent", "NORMAL")
    four = [
        _synthetic_trace(f"tr_{cls.lower()}_1", "agent", cls) for cls in COMMITTED_S3_01_CLASSES
    ]
    records, report = partition_dataset_records([normal, *four])
    assert report["quarantined_count"] == 0

    summary = build_coverage_summary(records, report["quarantined"])

    assert summary["by_class"]["NORMAL"]["generated"] == 1
    assert sorted(summary["committed_classes_represented"]) == sorted(COMMITTED_S3_01_CLASSES)
    for cls in COMMITTED_S3_01_CLASSES:
        assert summary["by_class"][cls]["generated"] == 1
        assert summary["by_class"][cls]["validated"] == 1


# --- Test 2: field isolation ---------------------------------------------------------------


def test_field_isolation_ground_truth_never_in_features() -> None:
    for raw_trace in _load_all_real_fixtures():
        result = build_dataset_record(raw_trace)
        if isinstance(result, QuarantineIssue):
            continue
        assert isinstance(result, DatasetRecord)
        assert isolation_holds(result)
        assert not (FORBIDDEN_GROUND_TRUTH_LEAK_KEYS & set(result.features))
        assert "injected_failure_class" not in result.features
        assert "injected_root_cause" not in result.features


def test_field_isolation_rejects_a_record_where_evaluator_output_is_injected_into_ground_truth() -> (
    None
):
    record = DatasetRecord(
        trace_id="tr_tampered",
        features={"trace_id": "tr_tampered", "application_type": "agent"},
        ground_truth={"injected_failure_class": "WORKFLOW_VIOLATION", "application_type": "agent"},
    )
    assert not isolation_holds(record)


# --- Test 3: quarantine --------------------------------------------------------------------


def test_quarantine_missing_scenario_metadata_is_reported_not_dropped() -> None:
    raw_trace = _synthetic_trace("tr_bad_1", "agent", "NORMAL")
    del raw_trace["scenario_metadata"]

    result = build_dataset_record(raw_trace)
    assert isinstance(result, QuarantineIssue)
    assert result.reason_code == "ERR_SCENARIO_METADATA_MISSING"
    assert result.trace_id == "tr_bad_1"


def test_quarantine_incomplete_scenario_metadata_is_reported_with_detail() -> None:
    raw_trace = _synthetic_trace("tr_bad_2", "agent", "NORMAL")
    raw_trace["scenario_metadata"]["scenario_id"] = None

    result = build_dataset_record(raw_trace)
    assert isinstance(result, QuarantineIssue)
    assert result.reason_code == "ERR_SCENARIO_METADATA_INCOMPLETE"
    assert "scenario_id" in result.detail


def test_quarantine_non_mapping_trace_is_reported() -> None:
    result = build_dataset_record(["not", "a", "trace"])
    assert isinstance(result, QuarantineIssue)
    assert result.reason_code == "ERR_RECORD_NOT_A_MAPPING"


def test_partition_dataset_records_never_silently_drops_a_rejected_trace() -> None:
    good = _synthetic_trace("tr_good", "agent", "NORMAL")
    bad = _synthetic_trace("tr_bad", "agent", "NORMAL")
    del bad["scenario_metadata"]

    records, report = partition_dataset_records([good, bad])
    assert report["total_input_traces"] == 2
    assert report["accepted_count"] == 1
    assert report["quarantined_count"] == 1
    assert report["quarantined"][0]["trace_id"] == "tr_bad"
    assert len(records) == 1
    assert records[0].trace_id == "tr_good"


# --- PR #55 review round 1, P2 finding 1: malformed-but-present ground truth ---------------


def test_quarantine_unsupported_failure_class_name_is_reported() -> None:
    raw_trace = _synthetic_trace("tr_bad_class", "agent", "NOT_A_REAL_CLASS")
    result = build_dataset_record(raw_trace)
    assert isinstance(result, QuarantineIssue)
    assert result.reason_code == "ERR_FAILURE_CLASS_UNRECOGNIZED"
    assert "NOT_A_REAL_CLASS" in result.detail


def test_quarantine_whitespace_only_scenario_id_is_reported() -> None:
    raw_trace = _synthetic_trace("tr_bad_sid", "agent", "NORMAL")
    raw_trace["scenario_metadata"]["scenario_id"] = "   "
    result = build_dataset_record(raw_trace)
    assert isinstance(result, QuarantineIssue)
    assert result.reason_code == "ERR_SCENARIO_ID_MALFORMED"


def test_quarantine_wrong_type_truthy_values_are_reported_not_accepted() -> None:
    # Truthy-but-wrong-type values reach the dedicated type/vocabulary check below the
    # presence check and get the specific new reason code.
    malformed_truthy_values: list[Any] = [123, 1.5, True, ["a", "list"], {"an": "object"}]

    for field_name, reason_code in (
        ("scenario_id", "ERR_SCENARIO_ID_MALFORMED"),
        ("injected_failure_class", "ERR_FAILURE_CLASS_UNRECOGNIZED"),
        ("injected_root_cause", "ERR_ROOT_CAUSE_UNRECOGNIZED"),
    ):
        for bad_value in malformed_truthy_values:
            raw_trace = _synthetic_trace(f"tr_bad_{field_name}", "agent", "NORMAL")
            raw_trace["scenario_metadata"][field_name] = bad_value
            result = build_dataset_record(raw_trace)
            assert isinstance(result, QuarantineIssue), (field_name, bad_value)
            assert result.reason_code == reason_code, (field_name, bad_value, result.reason_code)


def test_quarantine_wrong_type_falsy_values_are_reported_not_silently_accepted() -> None:
    # Falsy-but-wrong-type values (False, 0, "", [], {}) are caught earlier by the required-
    # field presence check — still quarantined, never accepted, just under the presence
    # reason code rather than the type/vocabulary one.
    malformed_falsy_values: list[Any] = [False, 0, "", [], {}]

    for field_name in ("scenario_id", "injected_failure_class"):
        for bad_value in malformed_falsy_values:
            raw_trace = _synthetic_trace(f"tr_bad_falsy_{field_name}", "agent", "NORMAL")
            raw_trace["scenario_metadata"][field_name] = bad_value
            result = build_dataset_record(raw_trace)
            assert isinstance(result, QuarantineIssue), (field_name, bad_value)
            assert result.reason_code == "ERR_SCENARIO_METADATA_INCOMPLETE", (
                field_name,
                bad_value,
                result.reason_code,
            )


def test_quarantine_unrecognized_root_cause_is_reported() -> None:
    raw_trace = _synthetic_trace("tr_bad_cause", "agent", "RETRIEVAL_FAILURE")
    raw_trace["scenario_metadata"]["injected_root_cause"] = "not_a_real_cause"
    result = build_dataset_record(raw_trace)
    assert isinstance(result, QuarantineIssue)
    assert result.reason_code == "ERR_ROOT_CAUSE_UNRECOGNIZED"


def test_valid_record_accepts_recognized_class_and_permitted_null_root_cause() -> None:
    raw_trace = _synthetic_trace("tr_ok_null_cause", "agent", "NORMAL")
    assert raw_trace["scenario_metadata"]["injected_root_cause"] is None  # permitted null

    result = build_dataset_record(raw_trace)
    assert isinstance(result, DatasetRecord)
    assert result.ground_truth["injected_failure_class"] == "NORMAL"
    assert result.ground_truth["injected_root_cause"] is None


def test_valid_record_accepts_recognized_root_cause_when_present() -> None:
    raw_trace = _synthetic_trace("tr_ok_cause", "agent", "RETRIEVAL_FAILURE")
    raw_trace["scenario_metadata"]["injected_root_cause"] = "retriever"

    result = build_dataset_record(raw_trace)
    assert isinstance(result, DatasetRecord)
    assert result.ground_truth["injected_root_cause"] == "retriever"


def test_malformed_ground_truth_is_excluded_from_coverage_counts() -> None:
    good = _synthetic_trace("tr_good_cov", "agent", "NORMAL")
    bad = _synthetic_trace("tr_bad_cov", "agent", "NOT_A_REAL_CLASS")

    records, report = partition_dataset_records([good, bad])
    assert report["accepted_count"] == 1
    assert report["quarantined_count"] == 1

    summary = build_coverage_summary(records, report["quarantined"])
    assert summary["by_class"]["NORMAL"]["generated"] == 1
    # The malformed class never creates (or pollutes) any bucket at all.
    assert "NOT_A_REAL_CLASS" not in summary["by_class"]


# --- PR #55 review round 1, P2 finding 2: repeated trace identity --------------------------


def test_identical_replay_is_reported_but_does_not_inflate_accepted_coverage() -> None:
    original = _synthetic_trace("tr_replay", "agent", "NORMAL")
    identical_replay = copy.deepcopy(original)

    records, report = partition_dataset_records([original, identical_replay])
    assert report["total_input_traces"] == 2
    assert report["accepted_count"] == 1
    assert report["quarantined_count"] == 0
    assert report["duplicate_replay_count"] == 1
    assert report["duplicate_replays"][0]["trace_id"] == "tr_replay"
    assert len(records) == 1

    summary = build_coverage_summary(records, report["quarantined"])
    assert summary["by_class"]["NORMAL"]["generated"] == 1  # not 2


def test_conflicting_same_trace_id_is_quarantined_and_excluded_from_coverage() -> None:
    first = _synthetic_trace("tr_conflict", "agent", "NORMAL")
    conflicting = _synthetic_trace("tr_conflict", "agent", "RETRIEVAL_FAILURE")
    conflicting["scenario_metadata"]["injected_root_cause"] = "retriever"

    records, report = partition_dataset_records([first, conflicting])
    assert report["total_input_traces"] == 2
    assert report["accepted_count"] == 1
    assert report["quarantined_count"] == 1
    assert report["duplicate_replay_count"] == 0
    assert report["quarantined"][0]["trace_id"] == "tr_conflict"
    assert report["quarantined"][0]["reason_code"] == "ERR_CONFLICTING_TRACE_IDENTITY"
    assert len(records) == 1
    assert records[0].trace_id == "tr_conflict"

    summary = build_coverage_summary(records, report["quarantined"])
    # Only the first-accepted (NORMAL) copy counts; the conflicting RETRIEVAL_FAILURE copy
    # must not also be counted.
    assert summary["by_class"]["NORMAL"]["generated"] == 1
    assert summary["by_class"]["RETRIEVAL_FAILURE"]["generated"] == 0


def test_distinct_legitimate_identities_are_each_counted_once() -> None:
    a = _synthetic_trace("tr_distinct_a", "agent", "NORMAL")
    b = _synthetic_trace("tr_distinct_b", "agent", "NORMAL")

    records, report = partition_dataset_records([a, b])
    assert report["accepted_count"] == 2
    assert report["duplicate_replay_count"] == 0
    assert report["quarantined_count"] == 0
    assert {r.trace_id for r in records} == {"tr_distinct_a", "tr_distinct_b"}


def test_report_totals_reconcile_with_input_across_all_three_outcomes() -> None:
    good = _synthetic_trace("tr_recon_good", "agent", "NORMAL")
    replay = copy.deepcopy(good)
    bad = _synthetic_trace("tr_recon_bad", "agent", "NOT_A_REAL_CLASS")

    records, report = partition_dataset_records([good, replay, bad])
    assert report["total_input_traces"] == 3
    assert (
        report["accepted_count"] + report["quarantined_count"] + report["duplicate_replay_count"]
        == report["total_input_traces"]
    )
    assert len(records) == report["accepted_count"]


# --- PR #55 review round 2: replay comparison must use the SOURCE trace, not the projected
# --- DatasetRecord (changing a field the projection discards must not be seen as a replay) --


def test_same_identity_same_source_content_counts_once_as_identical_replay() -> None:
    original = _synthetic_trace("tr_r2_same", "agent", "NORMAL")
    identical = copy.deepcopy(original)

    records, report = partition_dataset_records([original, identical])
    assert report["accepted_count"] == 1
    assert report["duplicate_replay_count"] == 1
    assert report["quarantined_count"] == 0
    assert report["duplicate_replays"][0]["trace_id"] == "tr_r2_same"
    assert "source_trace_fingerprint" in report["duplicate_replays"][0]


def test_same_identity_changed_scenario_id_unchanged_projected_record_is_a_conflict() -> None:
    # scenario_id is not part of ALLOWED_FEATURE_TOP_KEYS or ground_truth, so the projected
    # DatasetRecord is byte-identical between these two — only the source trace differs. This
    # is exactly the gap review round 2 flagged: comparing the projected-record hash alone
    # would have misclassified this as an identical replay.
    first = _synthetic_trace("tr_r2_sid", "agent", "NORMAL")
    second = copy.deepcopy(first)
    second["scenario_metadata"]["scenario_id"] = "scen_tr_r2_sid_DIFFERENT"

    first_record = build_dataset_record(first)
    second_record = build_dataset_record(second)
    assert isinstance(first_record, DatasetRecord)
    assert isinstance(second_record, DatasetRecord)
    assert first_record.content_sha256() == second_record.content_sha256(), (
        "test setup invariant: the projected records must match for this to be a meaningful "
        "regression test"
    )
    assert source_trace_fingerprint(first) != source_trace_fingerprint(second)

    records, report = partition_dataset_records([first, second])
    assert report["accepted_count"] == 1
    assert report["duplicate_replay_count"] == 0
    assert report["quarantined_count"] == 1
    assert report["quarantined"][0]["reason_code"] == "ERR_CONFLICTING_TRACE_IDENTITY"


def test_same_identity_changed_request_field_omitted_from_record_is_a_conflict() -> None:
    # `request` is not in ALLOWED_FEATURE_TOP_KEYS, so it never reaches `features` either —
    # another source-only field the projection discards.
    first = _synthetic_trace("tr_r2_req", "agent", "NORMAL")
    second = copy.deepcopy(first)
    second["request"] = {"user_input": "a completely different request"}

    first_record = build_dataset_record(first)
    second_record = build_dataset_record(second)
    assert isinstance(first_record, DatasetRecord)
    assert isinstance(second_record, DatasetRecord)
    assert first_record.content_sha256() == second_record.content_sha256()
    assert source_trace_fingerprint(first) != source_trace_fingerprint(second)

    records, report = partition_dataset_records([first, second])
    assert report["accepted_count"] == 1
    assert report["duplicate_replay_count"] == 0
    assert report["quarantined_count"] == 1
    assert report["quarantined"][0]["reason_code"] == "ERR_CONFLICTING_TRACE_IDENTITY"


def test_same_identity_changed_retained_feature_still_detected_as_conflict() -> None:
    # A change to a field that IS retained (total_latency_ms, in ALLOWED_FEATURE_TOP_KEYS)
    # must still be caught — the fix must not regress the case review round 1 already covered.
    first = _synthetic_trace("tr_r2_feat", "agent", "NORMAL")
    second = copy.deepcopy(first)
    second["total_latency_ms"] = first["total_latency_ms"] + 999

    records, report = partition_dataset_records([first, second])
    assert report["accepted_count"] == 1
    assert report["duplicate_replay_count"] == 0
    assert report["quarantined_count"] == 1
    assert report["quarantined"][0]["reason_code"] == "ERR_CONFLICTING_TRACE_IDENTITY"


def test_source_trace_fingerprint_is_stable_across_key_ordering() -> None:
    reordered = {
        "trace_id": "tr_order",
        "nested": {"b": 2, "a": 1},
    }
    original = {
        "nested": {"a": 1, "b": 2},
        "trace_id": "tr_order",
    }
    assert source_trace_fingerprint(original) == source_trace_fingerprint(reordered)
    # A real value change (not just key order) must still produce a different fingerprint.
    changed = {"trace_id": "tr_order", "nested": {"a": 1, "b": 3}}
    assert source_trace_fingerprint(original) != source_trace_fingerprint(changed)


def test_replays_and_conflicts_leave_coverage_and_report_totals_reconcilable() -> None:
    good = _synthetic_trace("tr_r2_recon_good", "agent", "NORMAL")
    replay = copy.deepcopy(good)
    conflict_first = _synthetic_trace("tr_r2_recon_conflict", "agent", "NORMAL")
    conflict_second = copy.deepcopy(conflict_first)
    conflict_second["scenario_metadata"]["scenario_id"] = "scen_DIFFERENT"

    records, report = partition_dataset_records([good, replay, conflict_first, conflict_second])
    assert report["total_input_traces"] == 4
    assert (
        report["accepted_count"] + report["quarantined_count"] + report["duplicate_replay_count"]
        == report["total_input_traces"]
    )
    assert len(records) == report["accepted_count"]

    summary = build_coverage_summary(records, report["quarantined"])
    # Exactly the two first-accepted traces count — the replay and the conflict do not
    # add a second NORMAL count each.
    assert summary["by_class"]["NORMAL"]["generated"] == 2
