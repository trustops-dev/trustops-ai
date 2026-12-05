"""
validation.py — Dataset v1 field whitelist, ground-truth isolation, and quarantine
(Week-5 MLOps ticket: "Build the dataset-generation pipeline around controlled failures").

SCOPE covered here:
  2. Normalize allowed dataset fields; quarantine invalid records with reason codes.
  4. Keep `injected_failure`/`injected_root_cause` structurally separate from
     evaluator-computed fields.

Ground-truth isolation mirrors the pattern already built for the pilot snapshot
(`manifest.py`'s use of `project_trace_for_inference`): a `DatasetRecord` built here carries
two separate, non-overlapping namespaces —

  - `features`: the inference-safe projection (`project_trace_for_inference`), further
    restricted to `ALLOWED_FEATURE_TOP_KEYS` — the whitelist S1-05 §RQ1 ("Final feature
    schema", Ahmed ACCEPT WITH AMENDMENT) actually approved. `scenario_metadata` and the
    other forbidden blocks are already stripped by `project_trace_for_inference` itself and
    never reach this dict by construction.
  - `ground_truth`: `injected_failure_class`/`injected_root_cause`, read ONLY from the RAW
    trace's `scenario_metadata` block — a source `features` never touches.

These two dicts are built independently from disjoint source data and are never merged into
one object. `isolation_holds(record)` asserts that invariant directly, for the ticket's
field-isolation test.

Quarantine here is *structural* validation only (missing/malformed required fields), reported
with a reason code and never silently dropped — the same contract `provenance.py`'s
`partition_traces` already uses for the pilot snapshot. This module does not re-implement the
schema validator's full L2/L3 digest/snapshot/citation reconciliation
(`validate_s1_01_schema_v1_11.SpecValidator`): that validator is coupled to the fixed
13-block spec file, not a general per-trace checker, and digest/citation-level integrity
checks are assumed to already have run upstream, before a trace reaches this pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from trustops_sdk.validate_s1_01_schema_v1_11 import project_trace_for_inference

from .checksums import content_sha256

# Final feature schema (S1-05 §RQ1, Ahmed ACCEPT WITH AMENDMENT): the whitelist of top-level
# fields a dataset record's `features` namespace may carry. `trace_id` is row identity for
# auditability (week_2.md lineage requirement), not itself a model feature; per-feature
# columns (event counts, latency, retrieval/policy statistics) are derived from `events` by
# Ahmed's own feature-building step downstream of this module, not computed here.
ALLOWED_FEATURE_TOP_KEYS = {
    "trace_id",
    "application_type",
    "total_latency_ms",
    "execution_status",
    "versions",
    "events",
}

# Named explicitly (even though project_trace_for_inference already strips these) so the
# field-isolation test has a concrete, documented list to assert against rather than relying
# only on "whatever project_trace_for_inference happens to strip today."
FORBIDDEN_GROUND_TRUTH_LEAK_KEYS = {
    "scenario_metadata",
    "fixture_provenance",
    "replay_provenance",
    "post_run_analysis_example",
    "adjudication_record",
}

REQUIRED_SCENARIO_METADATA_FIELDS = {"injected_failure_class", "scenario_id"}


@dataclass
class QuarantineIssue:
    trace_id: str
    reason_code: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"trace_id": self.trace_id, "reason_code": self.reason_code, "detail": self.detail}


@dataclass
class DatasetRecord:
    trace_id: str
    features: dict[str, Any] = field(default_factory=dict)
    ground_truth: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "features": self.features,
            "ground_truth": self.ground_truth,
            "content_sha256": self.content_sha256(),
        }

    def content_sha256(self) -> str:
        return content_sha256({"features": self.features, "ground_truth": self.ground_truth})


def isolation_holds(record: DatasetRecord) -> bool:
    """True iff `record.features` carries none of the forbidden ground-truth-leak keys and
    none of `record.ground_truth`'s keys collide with a key present in `features`. This is
    the field-isolation guarantee the ticket's TESTS section asks for, expressed as a
    single assertable predicate rather than left implicit."""
    if FORBIDDEN_GROUND_TRUTH_LEAK_KEYS & set(record.features):
        return False
    if set(record.ground_truth) & set(record.features):
        return False
    return True


def build_dataset_record(raw_trace: Any) -> DatasetRecord | QuarantineIssue:
    """Builds one Dataset v1 record from a raw, accepted trace (already past
    `provenance.partition_traces` — this function does not re-check provenance), or returns a
    `QuarantineIssue` with a reason code if the trace's `scenario_metadata` ground truth is
    missing/malformed. Never guesses a missing `injected_failure_class`/`injected_root_cause`
    value and never silently drops a record — a rejection is always reported."""
    if not isinstance(raw_trace, dict):
        return QuarantineIssue(
            trace_id="<unknown>",
            reason_code="ERR_RECORD_NOT_A_MAPPING",
            detail=f"trace is not a mapping (got {type(raw_trace).__name__})",
        )

    raw_trace_id = raw_trace.get("trace_id")
    trace_id = (
        raw_trace_id if isinstance(raw_trace_id, str) and raw_trace_id.strip() else "<unknown>"
    )

    scenario_metadata = raw_trace.get("scenario_metadata")
    if not isinstance(scenario_metadata, dict):
        return QuarantineIssue(
            trace_id=trace_id,
            reason_code="ERR_SCENARIO_METADATA_MISSING",
            detail="trace has no scenario_metadata block; cannot establish ground truth",
        )

    missing_sm_fields = sorted(
        f for f in REQUIRED_SCENARIO_METADATA_FIELDS if not scenario_metadata.get(f)
    )
    if missing_sm_fields:
        return QuarantineIssue(
            trace_id=trace_id,
            reason_code="ERR_SCENARIO_METADATA_INCOMPLETE",
            detail=f"scenario_metadata missing required field(s): {', '.join(missing_sm_fields)}",
        )

    # `features`: inference-safe projection, further restricted to the approved whitelist.
    # project_trace_for_inference already strips every FORBIDDEN_GROUND_TRUTH_LEAK_KEYS entry
    # — the whitelist intersection below is an *additional* restriction on top of that, not a
    # substitute for it.
    projected = project_trace_for_inference(raw_trace)
    features = {k: v for k, v in projected.items() if k in ALLOWED_FEATURE_TOP_KEYS}

    # `ground_truth`: read only from the raw trace's scenario_metadata — a source `features`
    # never touches, since project_trace_for_inference already discarded that whole block
    # before `features` was built above.
    ground_truth = {
        "injected_failure_class": scenario_metadata.get("injected_failure_class"),
        "injected_root_cause": scenario_metadata.get("injected_root_cause"),
    }

    return DatasetRecord(trace_id=trace_id, features=features, ground_truth=ground_truth)


def partition_dataset_records(
    raw_traces: list[dict[str, Any]],
) -> tuple[list[DatasetRecord], dict[str, Any]]:
    """Partitions `raw_traces` into (records, report), one pass, every exclusion reported —
    mirrors `provenance.partition_traces`'s contract exactly. `records` holds the actual
    `DatasetRecord` objects built in this same pass (never re-derived afterward by matching
    `trace_id` against the report), for the same reason `partition_traces` documents: a trace
    excluded for a malformed `trace_id` is reported under `"<unknown>"`, not its real broken
    value."""
    records: list[DatasetRecord] = []
    issues: list[QuarantineIssue] = []
    for t in raw_traces:
        result = build_dataset_record(t)
        if isinstance(result, QuarantineIssue):
            issues.append(result)
        else:
            records.append(result)

    report = {
        "total_input_traces": len(raw_traces),
        "accepted_count": len(records),
        "quarantined_count": len(issues),
        "quarantined": [i.to_dict() for i in issues],
    }
    return records, report
