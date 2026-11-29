"""
manifest.py — Pilot dataset manifest builder (S1-05/S2-02-dependent, Week 2 MLOps ticket).

SCOPE covered here:
  1. Immutable trace-selection/snapshot logic against the query client (query_client.py).
  2. Captures code/config/environment references alongside the snapshot (`versions` block,
     copied verbatim per trace, never summarized or guessed).
  3. Builds the pilot manifest from accepted procurement + RAG traces.
  4. Applies the missing-provenance report (provenance.py) — excluded traces never enter
     the manifest; the report explaining why is embedded in the manifest's own metadata.

Ground-truth isolation: before anything is written to the manifest, every trace is passed
through `_project_for_inference`, which strips the same top-level keys
(`scenario_metadata`, `fixture_provenance`, `replay_provenance`, `post_run_analysis_example`,
`adjudication_record`) that `validate_s1_01_schema_v1_11.project_trace_for_inference` strips —
a pilot dataset manifest must never carry seeded-failure ground truth or scenario metadata,
the same rule enforced everywhere else in this project.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .provenance import build_provenance_report
from .query_client import TraceQueryClient

MANIFEST_SCHEMA_VERSION = "pilot-manifest-v1"

# Kept as a literal copy of validate_s1_01_schema_v1_11.FORBIDDEN_INFERENCE_TOP_KEYS for the
# same reason noted in provenance.py — an intentional, visible duplication rather than a
# hidden import dependency on validator internals.
FORBIDDEN_INFERENCE_TOP_KEYS = {
    "scenario_metadata",
    "fixture_provenance",
    "replay_provenance",
    "post_run_analysis_example",
    "adjudication_record",
}


def _project_for_inference(trace: dict[str, Any]) -> dict[str, Any]:
    """Ground-truth isolation: strip forbidden keys before the trace ever touches a manifest."""
    return {k: v for k, v in trace.items() if k not in FORBIDDEN_INFERENCE_TOP_KEYS}


def _canonical_bytes(obj: Any) -> bytes:
    """Deterministic JSON serialization for hashing — sorted keys, no whitespace drift."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def _trace_lineage_entry(trace: dict[str, Any]) -> dict[str, Any]:
    """The per-trace record stored in the manifest: enough to reproduce *which* code, config,
    model and corpus produced this trace (SCOPE item 2), without carrying the full raw trace."""
    return {
        "trace_id": trace["trace_id"],
        "application_type": trace["application_type"],
        "schema_version": trace["schema_version"],
        "environment": trace["environment"],
        "ingestion_mode": trace["ingestion_mode"],
        "execution_status": trace["execution_status"],
        "versions": trace.get("versions", {}),
        "envelope_sha256": hashlib.sha256(
            _canonical_bytes(_project_for_inference(trace))
        ).hexdigest(),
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

    report = build_provenance_report(raw_traces)
    excluded_ids = {e["trace_id"] for e in report["excluded"]}
    accepted_traces = [t for t in raw_traces if t["trace_id"] not in excluded_ids]

    # Deterministic ordering by trace_id for stable manifest membership regardless of the
    # query client's own internal ordering.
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
