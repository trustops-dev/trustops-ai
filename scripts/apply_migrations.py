"""Authoritative PostgreSQL SQL migration runner and applied-version tracker."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

MIGRATION_FILENAME_RE = re.compile(r"^([0-9]{3}_[a-z0-9_]+)\.sql$")
SCHEMA_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
DEFAULT_MIGRATIONS_DIR = Path("migrations")

CREATE_SCHEMA_MIGRATIONS_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version          VARCHAR(64)  PRIMARY KEY,
    filename         VARCHAR(255) NOT NULL UNIQUE,
    checksum_sha256  CHAR(64)     NOT NULL,
    applied_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    execution_ms     INTEGER      NOT NULL CHECK (execution_ms >= 0)
);
"""


class MigrationError(RuntimeError):
    """Raised when migration discovery, checksum verification, or execution fails."""


@dataclass(frozen=True)
class MigrationFile:
    """Discovered authoritative SQL migration file."""

    version: str
    filename: str
    path: Path
    checksum_sha256: str
    raw_sql: str


def compute_checksum_sha256(sql_text: str) -> str:
    """Return LF-normalized SHA-256 hex digest for a migration SQL string."""
    normalized = sql_text.replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def discover_migrations(migrations_dir: Path) -> list[MigrationFile]:
    """Discover and validate numbered migration files in ascending filename order."""
    if not migrations_dir.is_dir():
        raise MigrationError(f"Migrations directory does not exist: {migrations_dir}")

    discovered: list[MigrationFile] = []
    for path in sorted(migrations_dir.iterdir(), key=lambda p: p.name):
        if not path.is_file() or path.suffix != ".sql":
            continue
        match = MIGRATION_FILENAME_RE.match(path.name)
        if not match:
            raise MigrationError(
                f"Invalid migration filename {path.name!r}; expected NNN_description.sql"
            )
        raw_sql = path.read_text(encoding="utf-8")
        discovered.append(
            MigrationFile(
                version=match.group(1),
                filename=path.name,
                path=path,
                checksum_sha256=compute_checksum_sha256(raw_sql),
                raw_sql=raw_sql,
            )
        )

    if not discovered:
        raise MigrationError(f"No migration files found in {migrations_dir}")

    return discovered


def strip_outer_transaction(sql_text: str) -> str:
    """Strip outer BEGIN;/COMMIT; wrappers so DDL + schema_migrations share one transaction."""
    lines = sql_text.replace("\r\n", "\n").splitlines()

    first_stmt_idx: int | None = None
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        first_stmt_idx = idx
        break

    if first_stmt_idx is not None and re.fullmatch(
        r"BEGIN\s*;", lines[first_stmt_idx].strip(), re.IGNORECASE
    ):
        lines[first_stmt_idx] = ""

    last_stmt_idx: int | None = None
    for idx in range(len(lines) - 1, -1, -1):
        stripped = lines[idx].strip()
        if not stripped or stripped.startswith("--"):
            continue
        last_stmt_idx = idx
        break

    if last_stmt_idx is not None and re.fullmatch(
        r"COMMIT\s*;", lines[last_stmt_idx].strip(), re.IGNORECASE
    ):
        lines[last_stmt_idx] = ""

    return "\n".join(lines).strip() + "\n"


def _connect(
    database_url: str,
    *,
    autocommit: bool,
    schema: str | None,
) -> psycopg.Connection[Any]:
    """Open a PostgreSQL connection with optional session-level search_path isolation."""
    if schema is not None:
        if not SCHEMA_NAME_RE.fullmatch(schema):
            raise MigrationError(f"Invalid PostgreSQL schema name: {schema!r}")
        return psycopg.connect(
            database_url,
            autocommit=autocommit,
            options=f"-c search_path={schema}",
        )
    return psycopg.connect(database_url, autocommit=autocommit)


def _set_search_path(conn: psycopg.Connection[Any], schema: str | None) -> None:
    if schema is not None:
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))


def _fetch_applied_checksums(
    conn: psycopg.Connection[Any],
    schema: str | None,
) -> dict[str, tuple[str, str]]:
    """Return mapping version -> (filename, checksum_sha256) if schema_migrations exists."""
    exists_row = conn.execute(
        """
        SELECT EXISTS (
            SELECT 1
              FROM information_schema.tables
             WHERE table_schema = COALESCE(%s, current_schema())
               AND table_name = 'schema_migrations'
        )
        """,
        (schema,),
    ).fetchone()
    if exists_row is None or not bool(exists_row[0]):
        return {}

    rows = conn.execute(
        "SELECT version, filename, checksum_sha256 FROM schema_migrations ORDER BY version"
    ).fetchall()
    return {str(row[0]): (str(row[1]), str(row[2])) for row in rows}


def _select_target_migrations(
    migrations: list[MigrationFile],
    target_version: str | None,
) -> list[MigrationFile]:
    if target_version is None:
        return migrations

    versions = [m.version for m in migrations]
    if target_version not in versions:
        raise MigrationError(
            f"Target version {target_version!r} not found in migrations: {versions}"
        )
    idx = versions.index(target_version)
    return migrations[: idx + 1]


def get_migration_status(
    database_url: str,
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
    schema: str | None = None,
) -> dict[str, Any]:
    """Inspect applied, pending, drifted, and missing-on-disk migrations without mutating DB."""
    migrations = discover_migrations(migrations_dir)
    with _connect(database_url, autocommit=True, schema=schema) as conn:
        _set_search_path(conn, schema)
        pg_version_row = conn.execute("SELECT version()").fetchone()
        pg_version = str(pg_version_row[0]) if pg_version_row else "unknown"
        applied_map = _fetch_applied_checksums(conn, schema)

    disk_by_version = {mig.version: mig for mig in migrations}
    applied: list[str] = []
    pending: list[str] = []
    drifted: list[dict[str, str]] = []
    missing_from_disk: list[dict[str, str]] = [
        {"version": ver, "filename": applied_filename}
        for ver, (applied_filename, _) in sorted(applied_map.items())
        if ver not in disk_by_version
    ]

    for mig in migrations:
        if mig.version not in applied_map:
            pending.append(mig.version)
            continue
        applied_filename, applied_checksum = applied_map[mig.version]
        applied.append(mig.version)
        if applied_checksum != mig.checksum_sha256 or applied_filename != mig.filename:
            drifted.append(
                {
                    "version": mig.version,
                    "expected_checksum": applied_checksum,
                    "actual_checksum": mig.checksum_sha256,
                }
            )

    return {
        "postgres_version": pg_version,
        "applied": applied,
        "pending": pending,
        "drifted": drifted,
        "missing_from_disk": missing_from_disk,
    }


def _format_missing_from_disk_message(missing_from_disk: list[dict[str, str]]) -> str:
    details = ", ".join(f"{item['version']} ({item['filename']})" for item in missing_from_disk)
    return f"Applied migration(s) recorded in schema_migrations are missing from disk: {details}"


def apply_migrations(
    database_url: str,
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
    *,
    target_version: str | None = None,
    schema: str | None = None,
) -> dict[str, Any]:
    """Apply pending migrations atomically and verify checksums of applied migrations."""
    all_migrations = discover_migrations(migrations_dir)
    selected_migrations = _select_target_migrations(all_migrations, target_version)

    applied_now: list[dict[str, Any]] = []
    skipped: list[str] = []

    with _connect(database_url, autocommit=False, schema=schema) as conn:
        _set_search_path(conn, schema)
        pg_version_row = conn.execute("SELECT version()").fetchone()
        pg_version = str(pg_version_row[0]) if pg_version_row else "unknown"
        conn.execute(CREATE_SCHEMA_MIGRATIONS_SQL)
        conn.commit()

        applied_map = _fetch_applied_checksums(conn, schema)

        # Always verify applied migrations exist on disk and match recorded checksums
        by_version = {m.version: m for m in all_migrations}
        missing_from_disk = [
            {"version": ver, "filename": fname}
            for ver, (fname, _) in sorted(applied_map.items())
            if ver not in by_version
        ]
        if missing_from_disk:
            raise MigrationError(_format_missing_from_disk_message(missing_from_disk))

        for applied_ver, (applied_filename, applied_checksum) in applied_map.items():
            disk_mig = by_version[applied_ver]
            if (
                disk_mig.checksum_sha256 != applied_checksum
                or disk_mig.filename != applied_filename
            ):
                raise MigrationError(
                    f"Migration checksum drift detected for {applied_ver}: "
                    f"db={applied_checksum} disk={disk_mig.checksum_sha256}"
                )

        for mig in selected_migrations:
            if mig.version in applied_map:
                skipped.append(mig.version)
                continue

            executable_sql = strip_outer_transaction(mig.raw_sql)
            start_ns = time.monotonic_ns()
            with conn.transaction():
                _set_search_path(conn, schema)
                conn.execute(executable_sql)
                elapsed_ms = max(0, (time.monotonic_ns() - start_ns) // 1_000_000)
                conn.execute(
                    """
                    INSERT INTO schema_migrations (
                        version, filename, checksum_sha256, execution_ms
                    ) VALUES (%s, %s, %s, %s)
                    """,
                    (mig.version, mig.filename, mig.checksum_sha256, elapsed_ms),
                )
            applied_now.append(
                {
                    "version": mig.version,
                    "filename": mig.filename,
                    "checksum_sha256": mig.checksum_sha256,
                    "execution_ms": elapsed_ms,
                }
            )

    return {
        "postgres_version": pg_version,
        "applied": applied_now,
        "skipped": skipped,
        "missing_from_disk": [],
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Apply and verify authoritative TrustOps AI PostgreSQL migrations."
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL"),
        help="PostgreSQL connection URL (defaults to DATABASE_URL env var).",
    )
    parser.add_argument(
        "--migrations-dir",
        type=Path,
        default=DEFAULT_MIGRATIONS_DIR,
        help="Path to authoritative SQL migrations directory (default: migrations).",
    )
    parser.add_argument(
        "--target-version",
        default=None,
        help="Optional target migration version (inclusive), e.g. 001_core.",
    )
    parser.add_argument(
        "--schema",
        default=None,
        help="Optional PostgreSQL schema for search_path isolation.",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--status",
        action="store_true",
        help=(
            "Report applied, pending, drifted, and missing-on-disk migrations "
            "without executing DDL."
        ),
    )
    mode_group.add_argument(
        "--check",
        action="store_true",
        help=(
            "Exit non-zero if any migrations are pending, have checksum drift, "
            "or are missing from disk."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for applying or verifying SQL migrations."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if not args.database_url:
        print(
            "ERROR: DATABASE_URL is not set and --database-url was not provided.",
            file=sys.stderr,
        )
        return 2

    try:
        if args.status or args.check:
            status = get_migration_status(
                args.database_url,
                migrations_dir=args.migrations_dir,
                schema=args.schema,
            )
            print(json.dumps(status, indent=2))
            if status["missing_from_disk"]:
                print(
                    f"ERROR: {_format_missing_from_disk_message(status['missing_from_disk'])}",
                    file=sys.stderr,
                )
            if args.check and (
                status["pending"] or status["drifted"] or status["missing_from_disk"]
            ):
                return 1
            return 0

        result = apply_migrations(
            args.database_url,
            migrations_dir=args.migrations_dir,
            target_version=args.target_version,
            schema=args.schema,
        )
        print(json.dumps(result, indent=2))
        return 0
    except (MigrationError, psycopg.Error) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
