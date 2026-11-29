# PostgreSQL bootstrap only

Reserve this directory for reviewed instance/database/role or extension bootstrap configuration. The application schema history lives only in repository-root `migrations/`, applied by `scripts/db/migrate.py`; do not copy its SQL here. Bootstrap files are not a substitute for versioned upgrades. No shared PostgreSQL service, role or extension is provisioned by this placeholder.
