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


class SnapshotAlreadyRegisteredError(RuntimeError):
    """Raised when registering a version whose stored content differs from what's being
    submitted now — i.e. someone tried to mutate an already-frozen snapshot."""


class SnapshotRegistry:
    """Flat-file registry: one directory, one JSON file per registered version.
    `registry_dir` mirrors where this would live under
    `packages/mlops/src/trustops_mlops/datasets/_registry/` in the real repo."""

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
                existing_content = (
                    json.dumps(existing, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
                )

                if existing_content != content:
                    raise SnapshotAlreadyRegisteredError(
                        f"Version {version!r} is already registered with a "
                        f"different membership_sha256 "
                        f"({existing.get('membership_sha256')} != "
                        f"{manifest.get('membership_sha256')}). "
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
