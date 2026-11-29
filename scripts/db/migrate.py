"""Forward-only PostgreSQL migrations via psql; default mode only prints a plan."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAME = re.compile(r"(\d{3})_([a-z][a-z0-9_]*)\.sql")


@dataclass(frozen=True)
class Migration:
    version: str
    filename: str
    sha256: str
    body: str


def discover(directory: Path) -> list[Migration]:
    """Validate ordered files and remove only their outer transaction envelope."""
    migrations = []
    for path in sorted(directory.glob("*.sql")):
        match = NAME.fullmatch(path.name)
        if match is None:
            raise ValueError(f"Invalid migration filename: {path.name}")
        data = path.read_bytes()
        if b"\r\n" in data:
            raise ValueError(f"Migration must use Git LF bytes: {path.name}")
        text = data.decode("utf-8")
        # Comments before the outer BEGIN are allowed; nested PL/pgSQL BEGIN
        # statements do not contain a semicolon and are left intact.
        envelope = re.fullmatch(
            r"\s*(?:--[^\n]*\n\s*)*BEGIN;(?P<body>.*)COMMIT;\s*", text, re.DOTALL
        )
        if envelope is None:
            raise ValueError(f"Expected outer BEGIN/COMMIT envelope: {path.name}")
        body = envelope["body"]
        if re.search(r"(?im)^\s*(?:BEGIN|COMMIT|ROLLBACK|END)\s*;", body):
            # END; is legitimate inside a dollar-quoted function, handled below.
            outside_functions = re.sub(r"\$([A-Za-z_0-9]*)\$.*?\$\1\$", "", body, flags=re.DOTALL)
            if re.search(r"(?im)^\s*(?:BEGIN|COMMIT|ROLLBACK|END)\s*;", outside_functions):
                raise ValueError(f"Nested transaction command: {path.name}")
        if re.search(r"(?m)^\s*\\", body):
            raise ValueError(f"psql metacommands are not permitted: {path.name}")
        migrations.append(Migration(match[1], path.name, hashlib.sha256(data).hexdigest(), body))
    if not migrations:
        raise ValueError("No SQL migrations found")
    if [m.version for m in migrations] != [f"{n:03}" for n in range(1, len(migrations) + 1)]:
        raise ValueError("Migration versions must be unique and contiguous from 001")
    return migrations


def build_script(migrations: list[Migration]) -> str:
    """Serialize pending migrations and checksum ledger updates in one transaction."""
    expected = ",\n".join(f"('{m.version}', '{m.filename}', '{m.sha256}')" for m in migrations)
    parts = [
        f"""BEGIN;
SET LOCAL search_path = public, pg_catalog;
SELECT pg_advisory_xact_lock(1414681935, 1);
DO $guard$
DECLARE
    tracked BOOLEAN := FALSE;
BEGIN
    IF to_regclass('public.schema_migrations') IS NOT NULL THEN
        SELECT EXISTS (SELECT 1 FROM public.schema_migrations) INTO tracked;
    END IF;
    IF NOT tracked AND EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
          AND c.relname <> 'schema_migrations'
    ) THEN
        RAISE EXCEPTION 'Untracked nonempty database: explicit baseline review required';
    END IF;
END;
$guard$;
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    version TEXT PRIMARY KEY,
    filename TEXT NOT NULL UNIQUE,
    sha256 CHAR(64) NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
DO $verify$
BEGIN
    IF EXISTS (
        SELECT 1 FROM public.schema_migrations a
        LEFT JOIN (VALUES {expected}) AS e(version, filename, sha256)
          ON a.version = e.version
        WHERE e.version IS NULL OR a.filename <> e.filename OR a.sha256 <> e.sha256
    ) THEN
        RAISE EXCEPTION 'Applied migration missing or checksum changed';
    END IF;
    IF EXISTS (
        SELECT 1 FROM (VALUES {expected}) AS e(version, filename, sha256)
        WHERE NOT EXISTS (SELECT 1 FROM public.schema_migrations a WHERE a.version = e.version)
          AND EXISTS (SELECT 1 FROM public.schema_migrations a WHERE a.version > e.version)
    ) THEN
        RAISE EXCEPTION 'Applied migrations are not a contiguous prefix';
    END IF;
END;
$verify$;
"""
    ]
    for migration in migrations:
        parts.append(rf"""
SELECT EXISTS (SELECT 1 FROM public.schema_migrations WHERE version = '{migration.version}') AS applied \gset
\if :applied
\echo Already applied {migration.filename}
\else
{migration.body}
INSERT INTO public.schema_migrations(version, filename, sha256)
VALUES ('{migration.version}', '{migration.filename}', '{migration.sha256}');
\echo Applied {migration.filename}
\endif
""")
    parts.append("COMMIT;\n")
    return "".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="Apply to the explicit PGHOST/PGDATABASE target"
    )
    parser.add_argument("--directory", type=Path, default=ROOT / "migrations")
    args = parser.parse_args()
    try:
        migrations = discover(args.directory)
        if not args.apply:
            for migration in migrations:
                print(migration.version, migration.filename, migration.sha256)
            return 0
        if not os.environ.get("PGHOST") or not os.environ.get("PGDATABASE"):
            parser.error(
                "--apply requires explicit PGHOST and PGDATABASE; no default database is selected"
            )
        with tempfile.TemporaryDirectory(prefix="trustops-migrate-") as directory:
            script = Path(directory) / "apply.sql"
            script.write_text(build_script(migrations), encoding="utf-8", newline="\n")
            result = subprocess.run(
                ["psql", "-X", "-w", "-v", "ON_ERROR_STOP=1", "-f", str(script)], check=False
            )
        return result.returncode
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Migration failed: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
