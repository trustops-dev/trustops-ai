"""Offline CLI checks before a database connection is attempted."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
RUNNER = ROOT / "scripts/db/migrate.py"


def plan(directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(RUNNER), "--directory", str(directory)],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )


def test_real_migration_plan_preserves_baseline() -> None:
    result = plan(ROOT / "migrations")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 2
    assert lines[0].split() == [
        "001",
        "001_core.sql",
        hashlib.sha256((ROOT / "migrations/001_core.sql").read_bytes()).hexdigest(),
    ]
    assert lines[1].startswith("002 002_claim_approval_requirement.sql ")


@pytest.mark.parametrize("name", ["001_first.sql", "003_gap.sql", "001_duplicate.sql"])
def test_duplicate_or_missing_migration_versions_rejected(tmp_path: Path, name: str) -> None:
    (tmp_path / "001_base.sql").write_text("BEGIN;SELECT 1;COMMIT;", encoding="utf8")
    (tmp_path / name).write_text("BEGIN;SELECT 2;COMMIT;", encoding="utf8")
    result = plan(tmp_path)
    assert result.returncode != 0
    assert "unique and contiguous" in result.stderr


@pytest.mark.parametrize(
    "sql",
    ["SELECT 1;", "BEGIN;\nCOMMIT;\nSELECT 1;\nCOMMIT;", "BEGIN;\n\\! echo unexpected\nCOMMIT;"],
)
def test_unsupported_transaction_or_psql_commands_rejected(tmp_path: Path, sql: str) -> None:
    (tmp_path / "001_base.sql").write_text(sql, encoding="utf8", newline="\n")
    assert plan(tmp_path).returncode != 0
