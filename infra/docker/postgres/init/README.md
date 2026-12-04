# PostgreSQL Container Bootstrap Placeholder (`infra/docker/postgres/init/`)

> **Non-Authoritative Directory:** Do **NOT** place application table DDL or duplicate `migrations/*.sql` here.

This directory is reserved strictly for **local Docker container bootstrap prerequisites** executed when a fresh PostgreSQL container initializes via `/docker-entrypoint-initdb.d/` (for example, enabling extensions such as `pgvector` or creating local non-superuser development roles).

Application tables, constraints, views, and functions are always managed in the **single authoritative migration directory** at [`migrations/`](../../../../migrations/README.md) and applied using `scripts/apply_migrations.py`.
