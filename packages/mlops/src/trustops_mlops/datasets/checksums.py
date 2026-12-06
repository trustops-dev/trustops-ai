"""
checksums.py — Content hashing for Dataset v1 records (Week-5 MLOps ticket: "Build the
dataset-generation pipeline around controlled failures").

Affected repository area named by the ticket. Scope here is narrow and reused by both
validation.py (exact-duplicate detection among accepted records, per the roadmap's "Duplicate
trace and duplicate content/template checks are reported" checklist item) and the quarantine
log (a stable id for an excluded record, for the weekly reject-by-code audit already decided
for `quarantined_trace_rejects` — see S1-05 §Section 2, Workflow compliance row evidence).

Deliberately NOT a re-implementation of manifest.py's `_canonical_bytes`/`compute_membership_hash`
(those hash *manifest* content — membership + metadata — not individual trace/record content).
This module hashes one record/trace at a time.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_bytes(obj: Any) -> bytes:
    """Deterministic JSON serialization — sorted keys, no whitespace drift, stable across
    runs and machines. Mirrors manifest.py's `_canonical_bytes` exactly (kept as a literal
    copy, not an import, so this module has no hidden dependency on manifest.py's internals
    changing shape out from under it)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def content_sha256(obj: Any) -> str:
    """SHA-256 of `obj`'s canonical JSON bytes, prefixed `sha256:` to make the hash algorithm
    unambiguous at every call site that stores or compares it (matches the `sha256:...` form
    already used elsewhere in this package, e.g. manifest.py's `envelope_sha256`)."""
    return f"sha256:{hashlib.sha256(canonical_bytes(obj)).hexdigest()}"


def source_trace_fingerprint(raw_trace: Any) -> str:
    """Canonical content fingerprint of the SOURCE trace, computed on the full raw trace
    *before* any ground-truth projection or feature-whitelisting strips fields.

    Deliberately distinct from `DatasetRecord.content_sha256()` (in validation.py), which
    hashes only the *projected* `features`+`ground_truth` a record exposes downstream — two
    source traces that differ only in a field the projection discards (e.g. `request`, or
    `scenario_metadata.scenario_id`) hash identically there, which is exactly the gap PR #55
    review round 2 (Nour El-Rouby) flagged: comparing projected-record hashes alone let a
    source-content change under a repeated `trace_id` be misclassified as an identical replay.
    `partition_dataset_records` uses *this* fingerprint, not the projected-record hash, to
    decide identical-replay vs. conflicting-identity.

    Same canonicalization as `content_sha256` (sorted keys, stable across key ordering) — this
    is a thin, separately-named wrapper purely so call sites and diagnostics are explicit about
    which content representation (source vs. projected) is being compared; it carries no
    different hashing behavior of its own.

    This fingerprint is used only for internal, offline identity bookkeeping in the report it
    is attached to (`DuplicateReplayNotice`/`QuarantineIssue` detail) — it is a one-way SHA-256
    digest of the source trace, never the source trace's own field values, and it is never
    written into a `DatasetRecord.features`/`ground_truth` or any other value inference can
    read; it does not change what `project_trace_for_inference`/`ALLOWED_FEATURE_TOP_KEYS`
    already keep out of model-facing output."""
    return content_sha256(raw_trace)


def quarantine_id(trace_id: str, reason_code: str) -> str:
    """Stable identifier for one quarantine-log entry, derived from (trace_id, reason_code)
    rather than a random UUID — re-running the same build against the same rejected trace
    produces the same `quarantine_id`, so re-ingestion is idempotent and the weekly
    reject-by-code audit can de-duplicate repeats of the same failure instead of counting
    every rebuild as a new incident."""
    return content_sha256({"trace_id": trace_id, "reason_code": reason_code})


def find_duplicate_content(records: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Groups `records` (each must carry a `trace_id`) by their full content hash and returns
    only the groups with more than one member: {content_hash: [trace_id, trace_id, ...]}.
    Reports duplicates; does not remove them — removal/exclusion is validation.py's job once
    it decides what a content-duplicate means for release (see the roadmap's dataset
    validation checklist: "Duplicate trace and duplicate content/template checks are
    reported")."""
    by_hash: dict[str, list[str]] = {}
    for record in records:
        trace_id = record.get("trace_id", "<unknown>")
        h = content_sha256(record)
        by_hash.setdefault(h, []).append(trace_id)
    return {h: ids for h, ids in by_hash.items() if len(ids) > 1}
