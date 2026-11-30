#!/usr/bin/env python3
"""
build_pilot_snapshot.py — the one-command pilot-build procedure (ticket SCOPE item 5).

Usage:
    python3 build_pilot_snapshot.py \\
        --spec path/to/updated_schemas_v18.md \\
        --version pilot-v0.1.0 \\
        --registry-dir /tmp/trustops-pilot-registry \\
        --out ../../../datasets/manifests/pilot_manifest.json

What it does, in order:
  1. Builds a TraceQueryClient (today: FixtureQueryClient over the frozen v1.18 schema spec;
     swap to PostgresQueryClient in query_client.py the moment S2-02 is actually live).
  2. Pulls accepted procurement + RAG traces, strips ground-truth/scenario fields.
  3. Runs the missing-provenance report; excludes and reports anything incomplete rather than
     guessing. Exits non-zero if the release isn't clean AND --allow-incomplete wasn't passed.
  4. Registers the manifest under the given version (immutable — content drift under an
     existing version is a hard error).
  5. Writes the manifest JSON to --out and prints a one-line summary.

Exit codes: 0 = success. 1 = provenance report not clean (and --allow-incomplete not set).
2 = version already registered with different content (snapshot would not be immutable).
"""

from __future__ import annotations

import argparse

from .manifest import build_pilot_manifest, write_manifest
from .query_client import get_default_query_client
from .registry import SnapshotAlreadyRegisteredError, SnapshotRegistry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True, help="Path to updated_schemas_v18.md")
    parser.add_argument("--version", required=True, help="Snapshot version tag, e.g. pilot-v0.1.0")
    parser.add_argument(
        "--registry-dir",
        default="/tmp/trustops-pilot-registry",
        help="Snapshot registry directory",
    )
    parser.add_argument(
        "--out",
        default="../../../datasets/manifests/pilot_manifest.json",
        help="Manifest output path",
    )
    parser.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="Register the manifest even if the provenance report found excluded traces "
        "(the exclusions are still reported and still excluded — this only controls whether "
        "a non-empty exclusion list fails the build).",
    )
    args = parser.parse_args(argv)

    query_client = get_default_query_client(args.spec)
    manifest = build_pilot_manifest(query_client)
    report = manifest["provenance_report"]

    print(
        f"Source: {manifest['source_label']} | "
        f"accepted: {report['accepted_count']} | excluded: {report['excluded_count']}"
    )
    for excluded in report["excluded"]:
        print(f"  EXCLUDED {excluded['trace_id']}: {excluded['reason']}")

    if not report["release_clean"] and not args.allow_incomplete:
        print("Release NOT clean (missing provenance) and --allow-incomplete not set. Aborting.")
        return 1

    registry = SnapshotRegistry(args.registry_dir)
    try:
        registry.register(args.version, manifest)
    except SnapshotAlreadyRegisteredError as exc:
        print(f"ERROR: {exc}")
        return 2

    write_manifest(manifest, args.out)
    print(
        f"Registered version={args.version!r}, trace_count={manifest['trace_count']}, "
        f"membership_sha256={manifest['membership_sha256']}"
    )
    print(f"Manifest written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
