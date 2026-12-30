# Authoritative SQL Migrations (`migrations/`)

`migrations/` at the repository root is the **single authoritative SQL migration directory** for TrustOps AI.

## Rules & Conventions

1. **Single Source of Truth:** All database schema DDL, constraints, indexes, views, and transactional PostgreSQL functions MUST live here. Existing evidence records (`docs/`, `week_2.md`, `repo_verification_hashes*.json`) reference `migrations/001_core.sql` directly.
2. **Naming Convention:** Zero-padded, monotonically increasing SQL files matching `^[0-9]{3}_[a-z0-9_]+\.sql$`:
   - `001_core.sql` — Core relational/JSONB tables, `dispatch_claim_ledger`, `supplier_records`, `approval_records`, and baseline claim-consumption lock function.
   - `002_approval_not_required_and_status_alignment.sql` — Aligns `approval_records.approval_status` with Schema v1.18 (`PENDING`, `APPROVED`, `DENIED`, `CANCELLED`, `STALE_REVISION`), adds authoritative `policy_authorization_records`, extends `dispatch_claim_ledger`, and updates `fn_consume_dispatch_claim_atomic` for evidenced `NOT_REQUIRED` and `APPROVAL_GRANTED` claim consumption.
   - `003_<slug>.sql`, ... — All future schema changes.
3. **Immutability Rule:** Once a numbered migration has been committed/applied to any shared environment, it MUST NOT be edited in place. All subsequent schema changes MUST be delivered as new numbered migration files. `scripts/apply_migrations.py` enforces SHA-256 checksum immutability against `schema_migrations`.

## Execution & Applied-Version Tracking

Run migrations against PostgreSQL using `scripts/apply_migrations.py`:

```sh
# Apply all pending migrations (reads DATABASE_URL from environment or --database-url)
uv run python scripts/apply_migrations.py

# Inspect applied vs pending migration status without executing DDL
uv run python scripts/apply_migrations.py --status

# Fail non-zero if any migrations are pending or if applied checksums drifted
uv run python scripts/apply_migrations.py --check
```

Applied migrations are recorded in `schema_migrations` with:
- `version` (primary key, e.g. `001_core`)
- `filename` (unique, e.g. `001_core.sql`)
- `checksum_sha256` (LF-normalized SHA-256 digest)
- `applied_at` (`TIMESTAMPTZ`)
- `execution_ms` (`INTEGER`)

## Non-Authoritative Placeholder Directories

- `apps/api/src/trustops_api/db/migrations/` — Reserved placeholder from the monorepo blueprint for potential future Alembic integration; MUST NOT hold parallel schema DDL.
- `infra/docker/postgres/init/` — Reserved strictly for local Docker container bootstrap prerequisites (`/docker-entrypoint-initdb.d/`, e.g., extensions or local dev roles); MUST NOT duplicate `migrations/*.sql`.
