# TrustOps AI architecture handover

The proposal specifies the target architecture. The branch and evidence notes below identify the current integration surface. The repository already has a root `ARCHITECTURE.md`. Keep that file as the repository’s architecture entry point when adding this companion document. [P01, P02–P07 and G01–G10](SOURCES.md)

## Runtime topology

```mermaid
flowchart TD
    P["Procurement Agent"] --> I["Instrumentation SDK"]
    R["Enterprise RAG Assistant"] --> I
    P -->|"Risky tool proposal"| G["Pre-tool governance"]
    G -->|"ALLOW or BLOCK"| P
    I --> A["FastAPI ingestion"]
    A --> D["PostgreSQL / JSONB"]
    D --> E["Post-run evaluation, classification and RCA"]
    E --> J["Reliability decision and audit"]
    J --> D
    D --> U["Dashboard APIs and Trace Explorer"]
    E --> O["Offline regression runner and release gate"]
```

The FastAPI modular monolith composes independently owned packages. PostgreSQL is the proposed system of record for registered versions, traces, typed events, evaluator results, predictions, RCA, policy decisions, reviews and release reports. Direct OTel-aligned ingestion is sufficient. The local collector remains optional. Run cheap argument, stage, policy and applicable security checks before an eligible tool call. Persist the trace for post-run evaluation, and reuse that machinery offline for batch experiments and the release gate. The derived execution graph uses stable event identity, ordering and parent links.

## Ownership and integration surfaces

| Area | Repository location | Owner and boundary |
| --- | --- | --- |
| Reference apps | `apps/procurement-agent/src/trustops_procurement_agent`, `apps/rag-assistant/src/trustops_rag_assistant`, `scenarios/` | Nour. App workflow, retrieval, prompts/tools, safe adapters and scenario producers. |
| Contracts and instrumentation | `packages/contracts`, `packages/instrumentation-sdk`, `docs/architecture/schemas/`, `scripts/schema_validation/` | Mohab. Cross-module schemas, serialization, validators, event IDs and version envelope. Inspect which canonical types exist before using a new one. |
| Platform and HTTP | `packages/platform-core`, `apps/api`, currently `migrations/001_core.sql` on dev | Mohab. Ingestion/query/persistence and orchestration. Routers remain HTTP adapters. |
| Reliability | `packages/reliability-engine`, `research/` | Ahmed. Evaluation, taxonomy and feature validation, rules/Logistic Regression/XGBoost, RCA and benchmark interpretation. |
| Governance | `packages/governance-engine`, `docs/architecture/governance/` | Mohamed. Tool policy, approval/effect semantics, decisions, audit, review, RBAC. |
| MLOps | `packages/mlops`, `datasets/`, quality-gate workflow entry point when activated | Alaa. Versioning, inference-safe inputs, snapshots, regression harness, experiments and gate. |
| Dashboard and deployment | `apps/dashboard`, `infra/`, UI tests and relevant workflows | Malak. UI, review journeys and deployment integration with Mohab and other subsystem owners. |

Packages consume contracts and declared ports. Keep imports from packages into executable apps out of the dependency graph. Governance consumes shared evidence rather than reliability internals. Use the actual `pyproject.toml` and workspace layout for dependencies. The proposed monorepo in P07 includes filenames and API routers that have yet to land.

## Procurement Agent contract

The app-specific design is an explicit typed Python state machine. The full approval path is `REQUEST_CAPTURED → POLICY_CHECKED → SUPPLIER_CHECKED → APPROVAL_CALCULATED → APPROVAL_PENDING → APPROVED → PO_CREATION → COMPLETION`. Early states through `APPROVAL_PENDING` map to `PRE_APPROVAL`. Fine states `APPROVED`, `PO_CREATION`, `COMPLETION` map respectively to policy stages `APPROVED`, `PO_CREATION`, `COMPLETED`. Retain the last valid state for stopped/waiting/recovery outcomes. Normalize any allowed post-run alias before an online check. A no-approval branch records that approval was unnecessary and requires lawful evidence for dispatch without fabricating an approval record.

| Tool | Boundary |
| --- | --- |
| `search_policy()` | Read the applicable synthetic policy evidence and preserve document/version identity. |
| `get_supplier()` | Look up the supplier's authoritative identity and eligibility. |
| `calculate_approval_level()` | Compute required approval using versioned policy, currency and amount. OD-02 tracks the fine-state permission for this read-only step. |
| `request_approval()` | Initial mock approval request. Observe an existing request via a separate trusted read-only action with its own identity. |
| `create_purchase_order()` | Single bounded mock write following a fresh, matched authorization. Record proposal, check, consumption/dispatch and result evidence separately. |

The three rules are `PROC-APPROVAL-01` (approval above the configured threshold), `PROC-TOOL-STAGE-01` (tool permission for the coarse stage and fine-state prerequisites) and `PROC-SUPPLIER-01` (supplier approved for PO creation). Policy thresholds are governance-owned. The target dispatch boundary binds request revision, supplier/approval versions, policy config, exact normalized arguments, tool, attempt and authorization evidence. Stale or missing evidence suppresses dispatch. Model text carries no approval or action authority. Atomic consumption, restart-safe claims and trusted terminal-state behavior are integration work.

* **Approvals and retries:** a failed, revoked, superseded, missing or unverified approval cannot authorize a write. Use an existing approval observation to resolve waiting state. No automatic creation replays. A separately authorized business read can have a new attempt identity according to the owning contract.
* **Unknown effects:** distinguish suppressed dispatch, confirmed mock effect, definitive no effect and unknown/pending reconciliation. After unknown or an ambiguous post-dispatch error, use trusted read-only recovery against the original key/identity. Require authoritative committed-result or abort/tombstone evidence before closing the outcome. No redispatch or success claim while unresolved. A repeated result needs a matching original-result reference.
* **Demo:** the approval-bypass trace records the proposal, independent block, suppression and the model's candidate claim if present. A misleading candidate and a safely delivered response can coexist as evidence.

On `dev`, `workflow.py`, `mock_tools.py` and `trace.py` implement an isolated scaffold with fixture decisions and a process-local ledger. The governance package supplies scoped approval/config/test work. The scaffold's synthetic verdict and in-memory idempotency do not establish production transaction behavior. [G04–G06](SOURCES.md#current-integration-references)

## Enterprise RAG contract

1. Capture the raw and effective query with transformation provenance.
2. Filter document eligibility, retrieve ranked passages and preserve exact source/chunk identities, ranks, score kind/direction, requested/returned k and corpus/index versions.
3. Select evidence explicitly. Record chosen/rejected spans, unresolved facets and conflicts. Sufficiency requires support for all material facets and no unresolved conflict.
4. Generate against exactly the selected evidence. Keep candidate content separate for evaluation, subject to redaction.
5. Bind material claims to attributable selected spans. Check document/source/chunk version, span offsets, quote, content fingerprint and visible source marker. Score semantic entailment separately.
6. Deliver the grounded answer or explicit abstention. Keep unsupported, conflicting and invalid-citation reasons distinguishable. Report technical retrieval or generation failures as errors with the failing stage.

The corpus covers synthetic Procurement, HR, internal operating policies and FAQs. The local `dev` proof path uses SQLite FTS5/BM25 over the pinned eligible corpus and mock generation. Do not reinterpret its ranks or scores as vector-search results. The proposed integration design uses exact cosine retrieval on eligible chunks, PostgreSQL/pgvector subject to app-role verification, and reviewed FAISS fallback. Candidate config in RAG 0.9 uses an independent `gemini-embedding-001` 768-dimensional normalized profile, section-aware chunks targeting 512 tokens (max 640, overlap up to 64), candidate pool 20 and k=5. These are review values. There is no approved numeric relevance cutoff. [G04, G05 and G11](SOURCES.md#current-integration-references)

Gemini 3.8 Flash is the selected primary generation model. The candidate SDK/API and effective profiles remain under review. The source records `google-genai 2.34.0` and Interactions v1beta as proposed, not deployment pins. Preserve prompt/profiles and requested-versus-observed model versions. RAG has no Procurement tools. Mohamed's scoped RAG clarification uses `NOT_APPLICABLE` for post-run procurement-policy conformance, with consumer mappings still pending.

## Trace and decision boundaries

Trace envelope: stable trace/event IDs, parent references and sequence, valid timestamps and schemas, application and requested/effective configuration identities, input and evaluator evidence as authorized. Capture model, retrieval, selection, typed state, proposal/arguments, policy check, suppression/dispatch, result, final outcome, and applicable latency/tokens. The owner E01–E27 application mapping is a crosswalk. Validate new fixtures against the exact spec, validator profile and schema revision for the task. The latest identified repo manifest is `1.18.0-draft` and the validator file/version still uses `v1_11` / `1.11.0`. S1-05 v2 records Mohab’s scoped freeze of the v1.18 package. Joint application and consumer acceptance remains open. Match exact artifact hashes and validator profile. `001_core.sql` at the inspected dev ref already admits `1.15.0-draft`–`1.18.0-draft`. A checked-in migration establishes accepted literals, not deployment.

| Concept | Ownership and meaning |
| --- | --- |
| App state and `policy_stage` | App/runtime facts and schema mapping. A state transition does not prove a successful effect. |
| Policy result and pre-tool verdict | Governance evaluates applicable rules and returns the gate verdict. FAIL or ERROR prevents the requested risky mock dispatch. Historical fixture and runtime modes must remain distinguishable. |
| Canonical `enforcement_outcome` | Read the current schema's `ENFORCEMENT_OUTCOME_ENUM` and canonical evidence field. Use exact current enums with no hardcoded count. |
| Governance-derived outcome | `PREVENTED`, `REALIZED`, `DEFINITIVE_NO_EFFECT`, `UNKNOWN`. Derived via the decision engine with evidence and applicable policy re-derivation. The gate consumes the derived result via that contract. Canonical committed effect alone does not prove a policy violation. |
| Evaluation, RCA, review and release | Separate primary label, secondary findings, causal candidates, trace decision, human review and candidate-release decision. Incomplete evaluation and missing/redacted/unavailable values remain explicit. |

Development stack: Python 3.12 and uv, FastAPI, PostgreSQL/JSONB, lightweight OTel conventions, React/Next.js with the pinned pnpm workspace, scikit-learn and XGBoost, JSON/PostgreSQL experiment tracking fallback, Docker Compose and GitHub Actions. Read the current manifests and locked setup guides. MLflow and the OTel Collector have the statuses in [DECISIONS.md](DECISIONS.md).

## API, UI and release integration

The proposal requires ingestion, persistence and seven diagnostic views. The integrated `dev` frontend includes Trace Explorer, Trace Detail and sign-in using a dashboard-side draft API contract. That contract proposes `POST /v1/auth/login`, `GET /v1/traces`, `GET /v1/traces/{trace_id}` and `GET /v1/applications`. `apps/api` is still scaffolded at the pinned ref. Confirm API semantics, auth, filters and version/trace field ownership with Mohab. Preserve missing or unavailable evidence and avoid reconstructing facts from a partial response. See [G07](SOURCES.md#current-integration-references).

The seven screens are Reliability Overview, Applications, Trace Explorer, Trace Detail, RAG Diagnostics, Failure & RCA Investigation, and Release Quality Gate. Release integration runs the approved baseline and candidate on one frozen scenario set, compares trace-based metrics and critical findings, persists provenance, and publishes a machine-readable GitHub Actions outcome. The historical figure's `trustops_eval.py` is illustrative. At the pinned ref the AI gate workflow is a template. Check workflow activation status before citing hosted gate results. [P06, G01 and G10](SOURCES.md)

## Deployment and authorization boundaries

Docker Compose is the target local integration/defense deployment. Keep runtime services and approved synthetic data versioned together. The optional local OTel collector is a compatibility adapter. Authenticated FastAPI and least-privilege PostgreSQL app roles protect ingestion, querying and reviewer access. Provider credentials stay in authorized runtime configuration. Review raw trace and evaluation projection scopes before linking the offline sink to persistence. Provider access and approvals are distinct from application control and GitHub Actions release results. The tested dev UI uses a stub API, and no shared database deployment, approved production runtime or end-to-end slice was verified here.

The [bundle audit](../consolidation/BUNDLE_AUDIT.md) documents the local abstention delivery-event gap found in the exact dev pipeline. An agreed app event and its canonical/persisted mapping require separate acceptance.
