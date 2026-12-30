#!/usr/bin/env python3
"""
build_pilot_snapshot.py — the one-command pilot-build procedure (ticket SCOPE item 5).

Usage:
    python3 build_pilot_snapshot.py \\
        --spec path/to/updated_schemas_v18.md \\
        --version pilot-v0.1.0 \\
        --registry-dir /tmp/trustops-pilot-registry
        [--out path/to/manifest.json]

Without --out the manifest is written to <repo root>/datasets/manifests/pilot_manifest.json,
located from this file (not from the current working directory). An explicit --out is used
exactly as given (relative paths resolve against the current working directory).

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
3 = output path unusable (default repo location not found, or the output directory is missing);
    checked before anything is registered, so a failed run leaves the registry untouched.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .manifest import build_pilot_manifest, write_manifest
from .query_client import get_default_query_client
from .registry import SnapshotAlreadyRegisteredError, SnapshotRegistry

DEFAULT_MANIFEST_RELPATH = Path("datasets") / "manifests" / "pilot_manifest.json"


def _find_repo_root() -> Path | None:
    """Walk up from this file to the monorepo root; None when not running from a checkout
    (e.g. an installed package), in which case callers must pass --out explicitly."""
    for candidate in Path(__file__).resolve().parents:
        if (candidate / "packages" / "mlops").is_dir() and (
            candidate / "datasets" / "manifests"
        ).is_dir():
            return candidate
    return None


def default_manifest_path() -> Path | None:
    root = _find_repo_root()
    return None if root is None else root / DEFAULT_MANIFEST_RELPATH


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
        default=None,
        help="Manifest output path (default: <repo root>/datasets/manifests/pilot_manifest.json)",
    )
    parser.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="Register the manifest even if the provenance report found excluded traces "
        "(the exclusions are still reported and still excluded — this only controls whether "
        "a non-empty exclusion list fails the build).",
    )
    args = parser.parse_args(argv)

    # Resolve and validate the destination up front so a bad path cannot fail after the
    # snapshot has already been registered.
    out_path = Path(args.out) if args.out is not None else default_manifest_path()
    if out_path is None:
        print(
            "ERROR: could not locate the repository root for the default output path; pass --out."
        )
        return 3
    if not out_path.parent.is_dir():
        print(f"ERROR: output directory does not exist: {out_path.parent}")
        return 3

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

    write_manifest(manifest, str(out_path))
    print(
        f"Registered version={args.version!r}, trace_count={manifest['trace_count']}, "
        f"membership_sha256={manifest['membership_sha256']}"
    )
    print(f"Manifest written to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
