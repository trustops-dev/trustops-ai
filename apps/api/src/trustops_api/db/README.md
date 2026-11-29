# Database composition boundary

The API composes backend services; reusable PostgreSQL storage adapters belong in `packages/platform-core`. The sole migration history is the repository-root `migrations/` directory, applied with `scripts/db/migrate.py`. There is no API-local Alembic history. Add any future migration framework through a reviewed migration of the existing history, not a second set of versions.
