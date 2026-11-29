# Pilot Dataset Snapshot (S1-05/S2-02-dependent)

## Status (read this first)

There is **no live Postgres/query API yet** (confirmed directly by Mohab and by `trustops_sdk.py`'s
own self-test, even against the frozen v1.18/PR #32 package: `"interface_status":
"DRAFT_WEEK2_PROTOTYPE_NOT_LIVE_POSTGRES_DEPLOYMENT"`). This build uses `FixtureQueryClient`,
sourcing the WT1 (procurement) and WT4 (RAG) canonical walkthrough traces straight from the
frozen `updated_schemas_v18.md` spec as the stand-in for "real accepted traces." Every manifest
records `source_label: "FIXTURE:..."` so this is never mistaken for a live-data snapshot.
Swap `get_default_query_client()` in `query_client.py` to return a configured
`PostgresQueryClient` the moment S2-02 is actually live — nothing else changes.

## One-command pilot build

```bash
cd packages/mlops/src
python3 -m trustops_mlops.datasets.build_pilot_snapshot \
  --spec trustops_mlops/datasets/_schema_ref/updated_schemas_v18.md \
  --version pilot-v0.1.0 \
  --registry-dir ./_registry \
  --out ./pilot_manifest.json
```

Exit 0 = clean release (no excluded traces, or `--allow-incomplete` passed). Exit 1 = provenance
report found exclusions and the build wasn't told to allow that. Exit 2 = the version is already
registered with *different* content — snapshots are immutable, bump the version instead.

## Running the tests

```bash
cd packages/mlops/src/trustops_mlops/datasets
python3 -m pytest tests/test_pilot_snapshot.py -v
```

9/9 passing as of this build, covering all three required test types:
- reproducibility (same inputs -> same membership + same `membership_sha256`)
- missing-provenance exclusion (never silently included)
- manifest validation (real trace IDs, full `versions` lineage, no ground-truth leakage)

## Files

| File | Role |
|---|---|
| `query_client.py` | `FixtureQueryClient` (active) + `PostgresQueryClient` (stub, raises until live) behind one `TraceQueryClient` interface |
| `provenance.py` | Missing-provenance report — excludes and reports, never guesses |
| `manifest.py` | Builds the manifest: selection, ground-truth-isolation projection, lineage capture, `membership_sha256` |
| `registry.py` | Immutable version registry — rejects content drift under an existing version |
| `build_pilot_snapshot.py` | The one-command CLI described above |
| `tests/test_pilot_snapshot.py` | The 9 tests |
| `_schema_ref/` | Local copies of `updated_schemas_v18.md` and `validate_s1_01_schema_v1_11.py`, same ones already independently verified (113/113, 2,788 assertions) — kept here only as the fixture data source, not re-imported/re-run by this package |

## Reproducibility-rerun result (requested by the ticket)

Two independent builds against the same spec file produced **identical manifests** (ignoring
only the `generated_at` timestamp) and the same `membership_sha256`:
`f3681e456d0df9a9412cca332c7187508864f3c0fe3183e02156a14e75c2a94f`

## Non-goals (per ticket)

No leakage-safe splitting, no MLflow integration, no full Dataset v1 here — this is a pilot
proof that live platform output *can* become a reproducible manifest, built against fixture
data until S2-02 delivers the real thing.
