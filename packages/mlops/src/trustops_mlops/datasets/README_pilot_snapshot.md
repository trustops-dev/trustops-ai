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
uv run --project ../../.. --no-sync python -m trustops_mlops.datasets.build_pilot_snapshot \
    --spec ../../../tests/fixtures/updated_schemas_v18.md \
    --version pilot-v0.1.0 \
    --registry-dir /tmp/trustops-pilot-registry \
    --out ../../../datasets/manifests/pilot_manifest.json
```

`--out` is optional: without it the manifest is written to `datasets/manifests/pilot_manifest.json`
at the repository root, located from the package itself, so it does not depend on the working
directory. An explicit `--out` is used exactly as given. Exit 3 = the output path is unusable
(checked before anything is registered).

Exit 0 = clean release (no excluded traces, or `--allow-incomplete` passed). Exit 1 = provenance
report found exclusions and the build wasn't told to allow that. Exit 2 = the version is already
registered with *different* content — snapshots are immutable, bump the version instead.

## Running the tests

```bash
cd packages/mlops/src/trustops_mlops/datasets
uv run --project ../../../../.. --no-sync pytest ../../../../../tests/unit/mlops/test_pilot_snapshot.py -v
```

72/72 passing as of this build (68 earlier + 4 CLI output-path regression tests), covering snapshot immutability, provenance, empty-evidence rejection, manifest validation, idempotent re-registration, structural evidence validation, and identifier-contract validation:
- reproducibility (same inputs -> same membership + same `membership_sha256`)
- missing-provenance exclusion (never silently included)
- manifest validation (real trace IDs, full `versions` lineage, no ground-truth leakage)
- idempotent re-registration (identical rebuild succeeds; content drift under same version is rejected; concurrent identical registrations converge; concurrent conflicting registrations preserve one complete record)
- structural evidence validation (`request` must be a non-empty dict; `events` must be a non-empty list of well-formed event dicts; non-mapping traces are rejected cleanly)
- identifier-contract validation (`trace_id`, `application_id`, `schema_version`, and each event's `event_id` must satisfy their documented type/format — missing, empty, whitespace-only, wrong-type, and out-of-contract values are rejected before snapshot membership, hashing, or registration; valid identifiers are preserved exactly, never coerced or normalized); includes a regression test pinning down a trace with a malformed `trace_id` itself being excluded correctly — `manifest.py` now takes its accepted-trace list directly from `provenance.py`'s single pass instead of re-deriving it by matching `trace_id` values, which was unsafe precisely when `trace_id` is the malformed field

## Files

| File | Role |
|---|---|
| `query_client.py` | `FixtureQueryClient` (active) + `PostgresQueryClient` (stub, raises until live) behind one `TraceQueryClient` interface |
| `provenance.py` | Missing-provenance report — excludes and reports, never guesses; also validates the `trace_id`/`application_id`/`schema_version`/`event_id` identifier contract |
| `manifest.py` | Builds the manifest: selection, ground-truth-isolation projection, lineage capture, `membership_sha256` |
| `registry.py` | Immutable version registry — rejects content drift under an existing version |
| `build_pilot_snapshot.py` | The one-command CLI described above |
| `tests/unit/mlops/test_pilot_snapshot.py` | 72 unit tests covering snapshot generation, CLI output-path resolution, provenance, idempotent re-registration, structural evidence validation, identifier-contract validation, and manifest/registry integration |
| `tests/fixtures/updated_schemas_v18.md` | Frozen schema fixture for pilot snapshot tests and build demonstration; copied from `docs/architecture/schemas/updated_schemas_v18.md`, SHA-256 `f2784b5b7dbf23c6d9d54111ab37d51c98af3042b12c443039ded43f3532e9fd` |

## Pilot manifest generation result

A successful pilot build was generated from the frozen v1.18 spec using the corrected implementation.

- Source: `FIXTURE:updated_schemas_v18.md:WT1+WT4`
- Accepted traces: `2`
- Excluded traces: `0`
- Version: `pilot-v0.1.0`
- `membership_sha256`: `e68ebf659e5289d35ae88fbe5151298ef8723678b0ee5b6810e74dc907d6ef0b`

## Non-goals (per ticket)

No leakage-safe splitting, no MLflow integration, no full Dataset v1 here — this is a pilot
proof that live platform output *can* become a reproducible manifest, built against fixture
data until S2-02 delivers the real thing.

## Generation evidence

- Source revision: `f3c004bcfa06a439074d7f555f31b3c22117a94e`
- Manifest file SHA-256: `74aa29a6629c4b16c7dd2f44aee3987a8b644d8b03e0bad88a16af683647c237`
- Membership SHA-256: `e68ebf659e5289d35ae88fbe5151298ef8723678b0ee5b6810e74dc907d6ef0b`
- Generation command, run from `packages/mlops/src`:

  ```bash
uv run --project ../../.. --no-sync python -m trustops_mlops.datasets.build_pilot_snapshot \
  --spec ../../../tests/fixtures/updated_schemas_v18.md \
  --version pilot-v0.1.0 \
  --registry-dir /tmp/trustops-pilot-registry \
  --out ../../../datasets/manifests/pilot_manifest.json

  ```
