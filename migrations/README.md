# PostgreSQL migration source of truth

`migrations/` is the single ordered PostgreSQL schema history, owned by the platform/database workstream (Mohab). API composition, reusable storage adapters and infrastructure bootstrap scripts consume this history; they must not maintain parallel migrations.

- `001_core.sql` remains byte-for-byte the reviewed historical baseline. Do not rewrite it after application.
- `002_claim_approval_requirement.sql` replaces the claim function without changing its signature. It reads the explicit boolean approval requirement from the stored, bound `ALLOW` policy-check snapshot. Missing/ambiguous checks, wrong bindings, unknown requirements, unexpected approval data and missing required approval fail closed. Supplier locks/currentness and one-claim uniqueness apply to both paths. Required approvals retain their lock, version/sequence, status and supersession checks.
- The trace and its validated policy-check event must be persisted by the trusted backend before calling the claim function (they can be written in the same transaction). This primitive does not authenticate producers, evaluate policy thresholds, validate the entire canonical trace or dispatch tools. Runtime wiring and database grants still require platform/governance review. Never expose direct event writes or this function to an untrusted client.

## Plan and apply

Use Python 3.12 and a PostgreSQL `psql` client. The default command only checks local files and prints versions/checksums; it does not connect:

```sh
uv run --locked python scripts/db/migrate.py
```

Create an empty **local/test** database separately. Explicitly select it through the normal libpq environment or password-file configuration. Keep credentials outside Git. Example target selection in PowerShell:

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGDATABASE = 'trustops_local'
$env:PGUSER = 'your_local_database_owner'
uv run --locked python scripts/db/migrate.py --apply
```

`--apply` requires explicit `PGHOST` and `PGDATABASE`. It uses `psql -X -w` with `ON_ERROR_STOP=1`, a transaction-level advisory lock, and a `public.schema_migrations` checksum ledger. Pending migrations and their ledger entries commit together; any failure rolls back the whole batch. Repeating an unchanged plan is a no-op. Changed/missing applied migrations, gaps and unsupported transaction/metacommands fail. New SQL files use three-digit contiguous versions, LF bytes and a single outer `BEGIN; ... COMMIT;` envelope; the runner owns that outer transaction when applying a batch.

Do not edit `001` to upgrade an existing database: add the next numbered migration. An existing populated database without the checksum ledger is rejected. Its actual schema and original migration bytes require a reviewed adoption/baseline procedure; this tool does not infer that `CREATE TABLE IF NOT EXISTS` upgraded it. Rollback is transactional for failed batches. Reversal of a successfully applied migration requires a reviewed forward migration or database restore, not deleting ledger entries.

## Verification and limits

`PostgreSQL migrations` CI executes real tests against disposable PostgreSQL 16 and 17 services: fresh application, repeat execution, 001-to-002 upgrade preserving rows, checksum/history rejection, failed-batch rollback, untracked-database rejection, required/not-required approval paths, negative evidence/currentness cases and concurrent single-use consumption.

To reproduce, point libpq at a **disposable local PostgreSQL instance** whose test administrator may create/drop test databases, set `TRUSTOPS_DATABASE_TESTS=1`, then run:

```sh
uv run --locked --all-packages pytest -q tests/integration/database
```

The suite creates uniquely named `trustops_migration_test_*` databases and drops only those databases. The supplied PGDATABASE is the maintenance connection, not a database whose application tables will be overwritten. Do not run this suite against shared/staging/production instances. CI does not apply migrations to any shared deployment. PostgreSQL minor versions track the supported 16/17 container lines; each run logs its actual server version.

Passing SQL tests do not activate Procurement, grant purchasing authority, settle pending joint decisions, provision shared pgvector, run G01 or authorize paid provider use. The SQLite SDK gate remains a separate historical prototype, not the PostgreSQL adapter. Canonical schema fixtures and their hash-bound historical reports remain unchanged.
