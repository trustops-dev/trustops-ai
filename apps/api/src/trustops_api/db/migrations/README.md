# Reserved Placeholder (`apps/api/src/trustops_api/db/migrations/`)

> **Non-Authoritative Directory:** Do **NOT** place schema DDL or parallel migrations here.

This directory is a reserved placeholder from the initial monorepo scaffold for a potential future Alembic setup.

The **single authoritative SQL migration directory** for TrustOps AI is [`migrations/`](../../../../../../migrations/README.md) at the repository root. All active database schema changes MUST be delivered as numbered `.sql` files under root `migrations/` and applied via `scripts/apply_migrations.py` so there is only one migration history.
