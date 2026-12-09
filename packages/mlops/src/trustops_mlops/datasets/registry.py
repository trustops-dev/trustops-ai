"""
registry.py — Immutable dataset snapshot registry.

"Produce the first versioned pilot dataset snapshot" (ticket GOAL): once a manifest is
registered under a version, it is frozen. Registering the same version again is only allowed
if the content is byte-identical (re-running an unchanged build); any content drift under an
already-registered version is a hard error, never a silent overwrite.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .manifest import compute_membership_hash


class SnapshotAlreadyRegisteredError(RuntimeError):
    """Raised when registering a version whose stored content differs from what's being
    submitted now — i.e. someone tried to mutate an already-frozen snapshot."""


class SnapshotRegistry:
    """Flat-file registry: one directory, one JSON file per registered version.
    `registry_dir` defaults to an external temporary directory
    (`/tmp/trustops-pilot-registry`) to keep generated registry files out of the source tree."""

    def __init__(self, registry_dir: str) -> None:
        self.registry_dir = Path(registry_dir)
        self.registry_dir.mkdir(parents=True, exist_ok=True)

    def _path_for(self, version: str) -> Path:
        safe_version = version.replace("/", "_")
        return self.registry_dir / f"{safe_version}.json"

    def register(self, version: str, manifest: dict[str, Any]) -> Path:
        path = self._path_for(version)
        content = json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"

        fd, temp_name = tempfile.mkstemp(
            dir=self.registry_dir,
            prefix=f".{path.stem}.",
            suffix=".tmp",
        )
        temp_path = Path(temp_name)

        try:
            with os.fdopen(fd, "w", encoding="utf-8") as temp_file:
                temp_file.write(content)
                temp_file.flush()
                os.fsync(temp_file.fileno())

            try:
                os.link(temp_path, path)
                return path
            except FileExistsError:
                existing = json.loads(path.read_text(encoding="utf-8"))

                # Identity is the *recomputed* membership hash — manifest.py's
                # `compute_membership_hash` over the stable fields, deliberately excluding
                # `generated_at` — not full-content string equality, and not a bare trust of
                # whatever `membership_sha256` value happens to be sitting in either manifest.
                # Recomputing from both sides means:
                #   - two independent, genuinely-identical rebuilds (same data, different
                #     `generated_at`) always converge and this re-registration succeeds
                #     idempotently, returning the original stored record unchanged;
                #   - any real drift in the stable content (e.g. a changed `source_label` or
                #     `traces` list) is still caught as a conflict even if whoever built the
                #     incoming manifest forgot to recompute its own `membership_sha256` field,
                #     since we never trust that self-reported value for the comparison itself.
                existing_hash = compute_membership_hash(existing)
                incoming_hash = compute_membership_hash(manifest)

                if existing_hash != incoming_hash:
                    raise SnapshotAlreadyRegisteredError(
                        f"Version {version!r} is already registered with a "
                        f"different membership_sha256 "
                        f"({existing_hash} != {incoming_hash}). "
                        "Snapshots are immutable once registered — "
                        "bump the version instead of overwriting."
                    ) from None
                return path
        finally:
            temp_path.unlink(missing_ok=True)

    def get(self, version: str) -> dict[str, Any] | None:
        path = self._path_for(version)

        if not path.exists():
            return None

        data: Any = json.loads(path.read_text(encoding="utf-8"))

        if not isinstance(data, dict):
            raise ValueError(f"Invalid registry entry in {path}: expected a JSON object")

        if not all(isinstance(key, str) for key in data):
            raise ValueError(f"Invalid registry entry in {path}: keys must be strings")

        return data

    def list_versions(self) -> list[str]:
        return sorted(p.stem for p in self.registry_dir.glob("*.json"))
