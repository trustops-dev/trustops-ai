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

Required-field presence (above) and required-field *validity* are checked separately (per
Nour El-Rouby's PR #55 review, round 1, P2 finding 1): a present-but-malformed
`injected_failure_class`/`injected_root_cause`/`scenario_id` — an unsupported class name, a
whitespace-only or non-string `scenario_id`, an array/object/number/boolean where a string
was expected — must not pass validation and enter an accepted `DatasetRecord`. Values are
checked against the same approved taxonomy enums the schema validator itself defines
(`FAILURE_CLASSES_ENUM`, `ROOT_CAUSES_ENUM` in `validate_s1_01_schema_v1_11.py`), not
redefined here, and never inferred/broadened — a class or root cause not already in that
taxonomy is quarantined, not guessed into the nearest known value. `injected_root_cause`
staying legitimately `None` (e.g. `NORMAL` traces, or a seeded scenario whose root-cause
mapping is still unresolved per S1-05 §RQ3) is preserved as a valid, non-quarantined value —
only a *present* root cause must match the taxonomy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from trustops_sdk.validate_s1_01_schema_v1_11 import (
    FAILURE_CLASSES_ENUM,
    ROOT_CAUSES_ENUM,
    project_trace_for_inference,
)

from .checksums import content_sha256, source_trace_fingerprint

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


def _is_malformed_identifier_string(value: Any) -> bool:
    """A required identifier-shaped value must be a `str` and non-empty once surrounding
    whitespace is stripped — rejects a missing value, the wrong type entirely (an int, a
    list, a dict, a bool), an empty string, and a whitespace-only string. Mirrors
    `provenance._is_malformed_identifier_string` (kept as a literal copy, not an import, so
    this module's identifier contract doesn't silently drift if provenance.py's changes)."""
    return not isinstance(value, str) or len(value.strip()) == 0


@dataclass
class QuarantineIssue:
    trace_id: str
    reason_code: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"trace_id": self.trace_id, "reason_code": self.reason_code, "detail": self.detail}


@dataclass
class DuplicateReplayNotice:
    """Reports an *identical* repeat of an already-accepted trace_id (same trace_id, same
    SOURCE trace content — see `source_trace_fingerprint`, not the projected `DatasetRecord`
    content hash) — not an error, and not quarantined, but explicitly reported rather than
    silently re-counted: idempotent re-ingestion must not inflate accepted/validated coverage.
    A repeat under the same trace_id with *different* source content is a different case (a
    genuine identity conflict) and is reported as a `QuarantineIssue` instead — see
    `partition_dataset_records`. `source_trace_fingerprint` is the field name here (not
    `content_sha256`) specifically to keep diagnostics explicit about which content
    representation (source vs. projected) was compared (PR #55 review round 2)."""

    trace_id: str
    source_trace_fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "source_trace_fingerprint": self.source_trace_fingerprint,
        }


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

    # Required-field *validity*, not just presence (PR #55 review round 1, P2 finding 1): a
    # present-but-malformed value must be quarantined, never coerced or guessed into an
    # accepted record.
    scenario_id = scenario_metadata.get("scenario_id")
    if _is_malformed_identifier_string(scenario_id):
        return QuarantineIssue(
            trace_id=trace_id,
            reason_code="ERR_SCENARIO_ID_MALFORMED",
            detail=(
                "scenario_metadata.scenario_id must be a non-empty, non-whitespace string, "
                f"got {scenario_id!r} ({type(scenario_id).__name__})"
            ),
        )

    failure_class = scenario_metadata.get("injected_failure_class")
    if not isinstance(failure_class, str) or failure_class not in FAILURE_CLASSES_ENUM:
        return QuarantineIssue(
            trace_id=trace_id,
            reason_code="ERR_FAILURE_CLASS_UNRECOGNIZED",
            detail=(
                f"scenario_metadata.injected_failure_class {failure_class!r} is not one of "
                f"the approved taxonomy values ({sorted(FAILURE_CLASSES_ENUM)})"
            ),
        )

    # injected_root_cause is legitimately nullable (NORMAL traces, or a seeded scenario whose
    # root-cause mapping is still unresolved, e.g. S1-05 §RQ3's SC-03B) — only a *present*
    # value is checked against the approved vocabulary.
    root_cause = scenario_metadata.get("injected_root_cause")
    if root_cause is not None and (
        not isinstance(root_cause, str) or root_cause not in ROOT_CAUSES_ENUM
    ):
        return QuarantineIssue(
            trace_id=trace_id,
            reason_code="ERR_ROOT_CAUSE_UNRECOGNIZED",
            detail=(
                f"scenario_metadata.injected_root_cause {root_cause!r} is neither null nor "
                f"one of the approved root-cause values ({sorted(ROOT_CAUSES_ENUM)})"
            ),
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
    value.

    Repeated `trace_id` values (PR #55 review round 1, P2 finding 2; corrected in review
    round 2 — see below) are handled separately from `checksums.find_duplicate_content`'s
    batch-level duplicate-content report — that helper is not wired into this pass, because
    repeated *identity* and duplicate *content* are different questions here: a trace_id seen
    again with an identical SOURCE trace (by `source_trace_fingerprint`, computed on the raw
    trace before projection) is an idempotent replay (reported, but must not inflate
    accepted/validated coverage — see `DuplicateReplayNotice`); a trace_id seen again with a
    *different* source trace is a genuine identity conflict (quarantined under
    `ERR_CONFLICTING_TRACE_IDENTITY`, excluded from coverage pending manual resolution, never
    silently accepted alongside the first) — even when the two source traces happen to project
    to the same `DatasetRecord` (e.g. differing only in `request` or `scenario_metadata.
    scenario_id`, fields the projection/whitelist discards). The comparison below is
    deliberately on the SOURCE trace fingerprint, not `DatasetRecord.content_sha256()`: review
    round 1 compared the latter, which missed exactly that case (PR #55 review round 2). The
    placeholder trace_id `"<unknown>"` (malformed/missing on the raw trace) is explicitly
    exempted from both checks — unrelated traces that each failed to carry a real identifier
    must not be treated as duplicates or conflicts of one another."""
    records: list[DatasetRecord] = []
    issues: list[QuarantineIssue] = []
    duplicate_replays: list[DuplicateReplayNotice] = []
    seen_fingerprint_by_trace_id: dict[str, str] = {}

    for t in raw_traces:
        result = build_dataset_record(t)
        if isinstance(result, QuarantineIssue):
            issues.append(result)
            continue

        if result.trace_id == "<unknown>":
            records.append(result)
            continue

        # Compared on `t` (the raw SOURCE trace), not on `result` (the projected
        # DatasetRecord) — see the docstring above and PR #55 review round 2.
        fingerprint = source_trace_fingerprint(t)
        prior_fingerprint = seen_fingerprint_by_trace_id.get(result.trace_id)
        if prior_fingerprint is None:
            seen_fingerprint_by_trace_id[result.trace_id] = fingerprint
            records.append(result)
        elif fingerprint == prior_fingerprint:
            duplicate_replays.append(
                DuplicateReplayNotice(
                    trace_id=result.trace_id, source_trace_fingerprint=fingerprint
                )
            )
        else:
            issues.append(
                QuarantineIssue(
                    trace_id=result.trace_id,
                    reason_code="ERR_CONFLICTING_TRACE_IDENTITY",
                    detail=(
                        f"trace_id {result.trace_id!r} was already accepted with a different "
                        "source trace (source_trace_fingerprint differs, independent of "
                        "whether the projected dataset records happen to match); conflicting "
                        "records are excluded from validated coverage pending manual "
                        "resolution, not merged or silently preferred"
                    ),
                )
            )

    report = {
        "total_input_traces": len(raw_traces),
        "accepted_count": len(records),
        "quarantined_count": len(issues),
        "quarantined": [i.to_dict() for i in issues],
        "duplicate_replay_count": len(duplicate_replays),
        "duplicate_replays": [d.to_dict() for d in duplicate_replays],
    }
    return records, report
