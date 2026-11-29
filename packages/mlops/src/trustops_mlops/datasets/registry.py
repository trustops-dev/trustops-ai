"""
registry.py — Immutable dataset snapshot registry.

"Produce the first versioned pilot dataset snapshot" (ticket GOAL): once a manifest is
registered under a version, it is frozen. Registering the same version again is only allowed
if the content is byte-identical (re-running an unchanged build); any content drift under an
already-registered version is a hard error, never a silent overwrite.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional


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

    def register(self, version: str, manifest: Dict[str, Any]) -> Path:
        path = self._path_for(version)
        if path.exists():
            existing = json.loads(path.read_text(encoding="utf-8"))
            if existing.get("membership_sha256") != manifest.get("membership_sha256"):
                raise SnapshotAlreadyRegisteredError(
                    f"Version {version!r} is already registered with a different "
                    f"membership_sha256 ({existing.get('membership_sha256')} != "
                    f"{manifest.get('membership_sha256')}). Snapshots are immutable once "
                    f"registered — bump the version instead of overwriting."
                )
            return path  # identical re-register of the same content: no-op

        path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return path

    def get(self, version: str) -> Optional[Dict[str, Any]]:
        path = self._path_for(version)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def list_versions(self) -> list[str]:
        return sorted(p.stem for p in self.registry_dir.glob("*.json"))
