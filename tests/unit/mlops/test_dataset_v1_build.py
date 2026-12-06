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
"""

import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
MLOPS_SRC = REPO_ROOT / "packages" / "mlops" / "src"
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "traces"

sys.path.insert(0, str(MLOPS_SRC))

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
