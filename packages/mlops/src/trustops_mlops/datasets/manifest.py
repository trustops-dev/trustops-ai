"""
manifest.py — Pilot dataset manifest builder (S1-05/S2-02-dependent, Week 2 MLOps ticket).

SCOPE covered here:
  1. Immutable trace-selection/snapshot logic against the query client (query_client.py).
  2. Captures code/config/environment references alongside the snapshot (`versions` block,
     copied verbatim per trace, never summarized or guessed).
  3. Builds the pilot manifest from accepted procurement + RAG traces.
  4. Applies the missing-provenance report (provenance.py) — excluded traces never enter
     the manifest; the report explaining why is embedded in the manifest's own metadata.

Ground-truth isolation: every trace is passed through the shared
`project_trace_for_inference` function before its inference-safe projection is hashed.
This keeps the manifest consistent with the canonical schema validator and prevents
evaluation-only metadata from entering the inference projection.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trustops_sdk.validate_s1_01_schema_v1_11 import (
    project_trace_for_inference,
)

from .provenance import partition_traces
from .query_client import TraceQueryClient

MANIFEST_SCHEMA_VERSION = "pilot-manifest-v1"


def _canonical_bytes(obj: Any) -> bytes:
    """Deterministic JSON serialization for hashing — sorted keys, no whitespace drift."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def _trace_lineage_entry(trace: dict[str, Any]) -> dict[str, Any]:
    """Build a lineage entry from the canonical inference-safe projection."""
    projected = project_trace_for_inference(trace)

    return {
        "trace_id": projected["trace_id"],
        "application_type": projected["application_type"],
        "schema_version": projected["schema_version"],
        "environment": projected["environment"],
        "ingestion_mode": projected["ingestion_mode"],
        "execution_status": projected["execution_status"],
        "versions": projected.get("versions", {}),
        "envelope_sha256": hashlib.sha256(_canonical_bytes(projected)).hexdigest(),
    }


def build_pilot_manifest(
    query_client: TraceQueryClient,
    *,
    limit_per_type: int = 100,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """
    Immutable trace-selection/snapshot logic (SCOPE item 1): pulls accepted traces for both
    application types from `query_client`, applies ground-truth-isolation projection, runs the
    missing-provenance report, and excludes anything flagged — never guesses a missing value.

    Deterministic by construction: given the same query_client and the same underlying data,
    this returns byte-identical manifest content (modulo `generated_at`, which is excluded from
    the reproducibility hash below for exactly that reason).
    """
    raw_traces: list[dict[str, Any]] = []
    for app_type in ("agent", "rag"):
        raw_traces.extend(
            query_client.list_accepted_traces(application_type=app_type, limit=limit_per_type)
        )
    if not raw_traces:
        raise ValueError("no trace evidence was provided; refusing to build an empty snapshot")

    # `accepted_traces` comes directly from `partition_traces`'s own single pass — selected by
    # identity, not by re-matching `trace_id` values against the report's `excluded` list.
    # That re-derivation used to be done here and was unsafe: a trace excluded for having a
    # missing/malformed `trace_id` is reported under a safe placeholder, not its real (broken)
    # value, so matching on that value would silently let the malformed-identifier trace back
    # into the manifest. See `partition_traces`'s docstring in provenance.py.
    accepted_traces, report = partition_traces(raw_traces)

    if not accepted_traces:
        # Same documented refusal as the "no input at all" case above: a batch where every
        # trace was rejected by provenance/identifier validation must refuse to build an
        # empty snapshot too, not silently produce a zero-trace manifest. The exclusion
        # report (with each trace's own rejection reason, already paired by `partition_traces`
        # rather than re-derived) is surfaced in the error for diagnosis.
        raise ValueError(
            "all trace evidence was rejected by provenance/identifier validation; refusing "
            f"to build an empty snapshot. Exclusion report: {report['excluded']!r}"
        )

    # Deterministic ordering by trace_id for stable manifest membership regardless of the
    # query client's own internal ordering. Safe now: every trace reaching this point already
    # passed the trace_id identifier-contract check, so sorting on it never sees a malformed
    # or mixed-type value.
    accepted_traces = sorted(accepted_traces, key=lambda t: t["trace_id"])
    lineage_entries = [_trace_lineage_entry(t) for t in accepted_traces]

    by_type: dict[str, int] = {}
    for t in accepted_traces:
        by_type[t["application_type"]] = by_type.get(t["application_type"], 0) + 1

    manifest = {
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "source_label": query_client.source_label(),
        "generated_at": (generated_at or datetime.now(UTC)).isoformat(),
        "trace_count": len(accepted_traces),
        "trace_count_by_application_type": by_type,
        "traces": lineage_entries,
        "provenance_report": report,
    }
    manifest["membership_sha256"] = compute_membership_hash(manifest)
    return manifest


def compute_membership_hash(manifest: dict[str, Any]) -> str:
    """Hash of exactly the fields that determine snapshot *membership and content* — excludes
    `generated_at` (a timestamp) and this hash field itself, so two builds from the same
    underlying data always produce the same hash. This is what the reproducibility test checks."""
    stable_view = {
        "manifest_schema_version": manifest["manifest_schema_version"],
        "source_label": manifest["source_label"],
        "trace_count": manifest["trace_count"],
        "trace_count_by_application_type": manifest["trace_count_by_application_type"],
        "traces": manifest["traces"],
        "provenance_report": manifest["provenance_report"],
    }
    return hashlib.sha256(_canonical_bytes(stable_view)).hexdigest()


def write_manifest(manifest: dict[str, Any], out_path: str) -> None:
    Path(out_path).write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
