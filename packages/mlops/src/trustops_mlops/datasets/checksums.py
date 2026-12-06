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
