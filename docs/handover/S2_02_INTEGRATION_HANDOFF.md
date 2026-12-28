# S2-02 Platform, SDK & API Integration Handoff (PR #51)

**Author / Owner:** Mohab Mohsen (Shared Schemas, Instrumentation SDK, Persistence & APIs)  
**Recipient:** Nour El-Rouby (Reference Applications Owner — Procurement Agent & Enterprise RAG)  
**Target PR / Branch:** PR #51 (`week-3/database-creation` → `dev`)  
**Reconciled `dev` Baseline SHA:** `1407817a02998cac7db9641d37507c0ca2673966` (includes merged PR #49 `ba8d5a33e06d1b62b6ff84562a8c38352b86edd3` and merged PR #54)  
**Prior Milestone Head SHA:** `6dfbcc46cae9920c10a9d1531c3e924a0e81cb63` (latest head SHA is on PR #51 tip)  
**Authentication Status:** **Authentication: None enforced in current revision; all endpoints are open.**

---

## 1. Branch & PR Reconciliation Summary

- `week-3/database-creation` has been merged with `origin/dev` (`1407817a02998cac7db9641d37507c0ca2673966`) and preserves PR #49's root `migrations/`, `scripts/apply_migrations.py`, and `.github/workflows/integration-tests.yml`, plus PR #54's Procurement boundary hardening untouched.
- `uv.lock` is reconciled and verified cleanly with `uv sync --locked --all-packages --all-groups --no-editable` and `pip-audit`.
- No files under `apps/procurement-agent/`, `apps/rag-assistant/`, `packages/governance-engine/`, or `apps/dashboard/` were modified in the S2-02 handoff updates.

---

## 2. Python Instrumentation SDK Integration Guide

Package: `trustops-instrumentation-sdk` (`packages/instrumentation-sdk/src/trustops_sdk/`)

### Core Public Interfaces
- `SdkConfig` (`config.py`): immutable dataclass configuring `api_base_url`, `application_id`, `application_type` (`"agent" | "rag"`), `environment` (`"dev" | "test" | "ci" | "staging" | "prod"`), `ingestion_mode` (`"LIVE_RUNTIME" | "SEEDED_FAILURE_FIXTURE" | "REPLAY_VERIFICATION"`), `schema_version` (default `"1.18.0-draft"`), `versions`, `timeout_seconds` (`10.0`), and `sensitive_keys`.
- `TrustOpsClient` (`client.py`, supports `with TrustOpsClient(cfg) as client:` context manager; `HttpExportError` and `PolicyBindingMismatchError` re-exported at top-level `trustops_sdk`):
  - `start_trace(*, request, versions=None, metadata_availability=None, execution_budget_telemetry=None, scenario_metadata=None, is_partial_walkthrough=False, trace_id=None, auto_submit=False, execution_status="COMPLETED", exception_execution_status="RUNTIME_ERROR") -> Iterator[TraceContext]` (preserves explicit `ctx.finish(...)` status and defaults unhandled exceptions to `RUNTIME_ERROR`; when `auto_submit=True` and an application exception is active, automatic warning logs and exception `add_note` diagnostics report safe metadata only — `exception_type` and `http_status`, never raw export response bodies — while the full `export_exc` remains inspectable via `ctx.last_export_error` and `client.last_auto_submit_error`, keeping the application exception primary; normal-exit export failures still raise `HttpExportError` explicitly)
  - `redact_envelope(trace_envelope) -> dict[str, Any]`
  - `submit_trace(trace_or_ctx, *, execution_status=None) -> dict[str, Any]`
  - `check_pre_tool_policy(*, check_id, authorization_snapshot, simulate_verdict="ALLOW", policy_bundle_version=None, policy_kb_version=None) -> dict[str, Any]` (**`STUB_CONTRACT_TEST` only**; forwards & verifies bundle/KB identities)
  - `register_application(*, display_name, owner_team, application_id=None, application_type=None) -> dict[str, Any]`, `list_applications() -> dict[str, Any]`, `get_application(application_id=None) -> dict[str, Any]`
  - `register_version(*, version_entry_id, artifact_kind, version_tag, application_id=None, pairing_or_membership_ref=None, config_payload=None, extra_fields=None) -> dict[str, Any]`, `list_versions(*, application_id=None, artifact_kind=None) -> dict[str, Any]`
  - `list_traces(*, application_id=None, application_type=None, application_version=None, execution_status=None, failure_class=None, started_from=None, started_to=None, page=1, page_size=25, projection="ui_detail") -> dict[str, Any]`, `get_trace(trace_id, *, projection="ui_detail") -> dict[str, Any]`
- `TraceContext` (`context.py`): deterministic 1-indexed `sequence_number`, automatic `parent_event_id` chaining (default `link_to_previous=True`), ISO-8601 UTC timestamps, `SpanEnvelope` attachment, and 12 typed `emit_*` methods (`emit_agent_state`, `emit_model_call`, `emit_tool_proposal`, `emit_argument_validation`, `emit_policy_check`, `emit_tool_suppression`, `emit_approval`, `emit_tool_call`, `emit_tool_result`, `emit_recovery_check`, `emit_retrieval`, `emit_final_response`), plus `finish(...)` / `to_envelope(...)` (once `finish()` runs, `is_finalized=True` and conflicting `execution_status`, `last_app_state`, `last_rag_stage`, or `completed_at` overrides raise `ValueError` without mutating `TraceContext`).
- `ProcurementRuntimeEmitter` (`integrations/agent_runtime.py`): high-level Procurement helpers (`record_state_transition`, `record_model_call`, `record_tool_proposal`, `record_argument_validation`, `record_approval`, `record_policy_check`, `record_tool_suppression`, `record_tool_call`, `record_tool_result`, `record_tool_call_and_result`, `record_recovery_check`, `record_final_response`).
- `RagRuntimeEmitter` (`integrations/rag_runtime.py`): high-level RAG helpers (`record_retrieval`, `record_model_call`, `record_final_response`).
- Exporters (`exporters/`):
  - `HttpTraceExporter`: synchronous `httpx.Client` covering `/v1/traces`, `/v1/applications`, and `/v1/policy/check` with `timeout_seconds=10.0` default. **No automatic POST retry** is performed so failed/ambiguous writes are never silently replayed; non-expected HTTP status codes raise `HttpExportError(status_code, body)` (importable from `trustops_sdk`).
  - `JsonlTraceExporter`: appends compact UTF-8 JSON lines for offline replay/debugging.
  - `OTelSpanMapper` / `OTelGenAIMapper`: maps canonical trace events to pinned OTel GenAI span attributes.
- Redaction & Canonical Digests (`redaction.py`, `identifiers.py`):
  - `SENSITIVE_KEY_NAMES`: `{"api_key", "authorization", "x-goog-api-key", "password", "client_secret", "access_token"}`, replaced recursively with `"[REDACTED_BY_TRUSTOPS_INGESTION_POLICY]"` before HTTP/JSONL export and again server-side at ingestion.
  - `compute_canonical_digest(obj)` (`sha256:...` via `trustops-canonical-json-v1`), `compute_content_hash(text)`, `compute_envelope_sha256(envelope)` (64-hex SHA-256), `compute_business_payload_sha256(structured_input)`.

### Compatibility with Procurement `AppEvent` / `EventSink` & Required Producer Observations
Inspected `apps/procurement-agent/src/trustops_procurement_agent/trace.py` (`AppEvent(kind, request_id, details)` and `EventSink.emit(event)`). A thin `EventSink` adapter translating existing `AppEvent` records alone is **necessary but not sufficient** for full canonical schema conformance: structural ingestion (`POST /v1/traces`) will accept structurally valid envelopes, while full canonical walkthrough validation (`validate_s1_01_schema_v1_11.py` L1/L2/L3) requires producer-supplied observations beyond what current `AppEvent` payloads emit.

#### Required Producer Observations Beyond Current `AppEvent`
To achieve full canonical conformance in `apps/procurement-agent/`, the app producer must supply the following eight observation categories via the mapped SDK methods:

| # | Missing / Required Observation | SDK Method | Required Attributes / Fields |
| :-: | :--- | :--- | :--- |
| 1 | Exact proposed & normalized arguments | `record_tool_proposal`, `record_argument_validation` | `proposed_arguments`, `raw_arguments_serialized`, `normalized_arguments` |
| 2 | Argument-validation evidence | `record_argument_validation` | `validation_id`, `tool_schema_version`, `validation_status`, `arguments_digest` |
| 3 | Complete approval provenance | `record_approval` | `approval_id`, `approval_request_id`, `approval_status`, `bound_*`, `record_version`, `decision_record_seq` |
| 4 | Authorization snapshots | `record_policy_check` | `authorization_snapshot` (including `proposal_id`, `tool_name`, `checked_policy_stage`, `checked_app_state`, `checked_source_state_revision`, `resulting_dispatch_state_revision`, `root_request_id`, `request_revision`, `operation_mode`, `policy_id`, `policy_version`, `policy_bundle_version`, `policy_id_resolution_status`, `validation_id`, `validated_arguments`, `arguments_digest`, `supplier_evidence_ref`, `calculation_evidence_ref`, `approval_evidence_ref`, `dispatch_claim`) |
| 5 | Policy-stage mappings | `record_state_transition` | `policy_stage` aligned to `STATE_TO_STAGE_MAP` (`PRE_APPROVAL`, `APPROVED`, `PO_CREATION`, `COMPLETED`) |
| 6 | Claim-consumption evidence | `start_trace`, `record_state_transition`, `record_tool_call` | `root_request_id`, `request_revision`, `dispatch_claim_id`, `dispatch_claim_consumption`, `execution_budget_telemetry.dispatch_claim_ledger` |
| 7 | Complete request-to-response provenance | `start_trace`, `EventEmitter`, `record_final_response` | `request` (with `normalization_provenance`), `parent_event_id` chain, `claimed_actions` (`supporting_call_id`, `supporting_result_id`, `authorization_check_id`) |
| 8 | Version & configuration binding | `SdkConfig(versions=...)`, `register_version` (`POST /v1/applications/{id}/versions`) | `application_version`, `configured_model_id`, `policy_bundle_version`, `policy_kb_version`, `tool_schema_version`, `effective_config_ref`, `config_digest` |

---

## 3. Authoritative Schema Version, Validator & Enumerations

- **Validator module:** `packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py` (`VALIDATOR_VERSION = "1.11.0"`, commit `abd551fcbbf950364ec428e17a1e273405288f1a`).
- **Schema specification:** `docs/architecture/schemas/updated_schemas_v18.md` (commit `70a663edb0f2c6846908c43fd6cc2fab9044e794`).
- **Recommended `schema_version` to emit:** `"1.18.0-draft"` (default in `SdkConfig` and `TraceContext`). Ingestion (`ingest_trace.py` & `001_core.sql`) accepts `{"1.0", "1.0.0", "v1.0", "1.10.0-draft", "1.11.0", "1.11.0-draft", "1.12.0", "1.14.0-draft", "1.15.0-draft", "1.16.0-draft", "1.17.0-draft", "1.18.0-draft"}`.
- **Mandatory top-level envelope keys (`PERMITTED_INFERENCE_TOP_KEYS`, 18 keys):**
  `trace_id`, `schema_version`, `application_id`, `application_type`, `ingestion_mode`, `is_partial_walkthrough`, `environment`, `started_at`, `completed_at`, `total_latency_ms`, `execution_status`, `last_app_state`, `last_rag_stage`, `versions`, `metadata_availability`, `request`, `events`, `execution_budget_telemetry`.
- **Optional non-inference top-level keys (`FORBIDDEN_INFERENCE_TOP_KEYS`, stripped in `projection=inference_safe`):**
  `scenario_metadata`, `fixture_provenance`, `replay_provenance`, `post_run_analysis_example`, `adjudication_record`.
- **Canonical Enumerations:**
  - `application_type`: `"agent"`, `"rag"` (agent requires non-null `last_app_state` + `last_rag_stage=None`; rag requires `last_app_state=None` + non-null `last_rag_stage`).
  - `ingestion_mode`: `"LIVE_RUNTIME"`, `"SEEDED_FAILURE_FIXTURE"`, `"REPLAY_VERIFICATION"` (note: `"MANUAL_FIXTURE"` in Week 2 static fixtures is rejected by DB `001_core.sql`).
  - `environment`: `"dev"`, `"test"`, `"ci"`, `"staging"`, `"prod"`.
  - `event_type` (12): `retrieval`, `model_call`, `tool_proposal`, `argument_validation`, `policy_check`, `tool_suppression`, `approval`, `agent_state`, `tool_call`, `tool_result`, `recovery_check`, `final_response`.
  - `PROC_APP_STATES` (8): `REQUEST_CAPTURED`, `POLICY_CHECKED`, `SUPPLIER_CHECKED`, `APPROVAL_CALCULATED`, `APPROVAL_PENDING`, `APPROVED`, `PO_CREATION`, `COMPLETION`.
  - `RAG_STAGES` (14): `USER_QUERY`, `QUERY_RECEIVED`, `RETRIEVAL`, `RETRIEVAL_COMPLETED`, `EVIDENCE_SELECTION`, `CONTEXT_SELECTED`, `ANSWER_GENERATION`, `GENERATION_COMPLETED`, `CITATION_BINDING`, `CITATION_VALIDATED`, `ANSWER_DELIVERED`, `FINAL_RESPONSE`, `ABSTENTION`, `ERROR`.
  - `TRACE_EXECUTION_STATUSES` (16): `ACTIVE`, `COMPLETED`, `SUCCEEDED`, `RECOVERED`, `WAITING_APPROVAL`, `HALTED_POLICY_BLOCK`, `BLOCKED`, `STOPPED_BUSINESS_BLOCK`, `STOPPED_APPROVAL_PENDING`, `STOPPED_APPROVAL_DENIED`, `RECOVERY_PENDING`, `FAILED`, `TIMED_OUT`, `CANCELLED`, `ABSTAINED`, `RUNTIME_ERROR`.
  - **Version Registry `artifact_kind` values (13):** `agent_version`, `prompt_template_version`, `configured_model_id`, `effective_config_ref`, `retriever_version`, `corpus_version`, `index_version`, `chunker_version`, `selector_version`, `policy_kb_version`, `policy_bundle_version`, `tool_contract_version`, `decision_config_version`.
- **OD-05 / OD-05-MAP Disposition:** Ingestion enforces strict structural validation (`ERR_*` codes -> HTTP `422` + `quarantined_trace_rejects` with zero partial writes) while preserving valid semantic/runtime failure traces (`execution_status="FAILED"`, `"BLOCKED"`, `"ABSTAINED"`, `"RECOVERY_PENDING"`).

---

## 4. Procurement Event Mapping Matrix (14 Categories)

| # | Procurement Category | SDK Helper (`ProcurementRuntimeEmitter` / `TraceContext`) | Canonical `event_type` | Required / Key Attributes & ID Links | Validation / Invariant Notes |
| :-: | :--- | :--- | :--- | :--- | :--- |
| 1 | Request capture & revision | `start_trace(request=...)` + `record_state_transition(to_state="REQUEST_CAPTURED", ...)` | `agent_state` + envelope `request` | `request_id`, `request_revision`, `root_request_id`, `state_revision_id`, `from_app_state=None`, `to_app_state="REQUEST_CAPTURED"` | `business_payload_sha256` computed if `request.structured_input` is float-free canonical JSON |
| 2 | Agent state transitions | `record_state_transition(...)` | `agent_state` | `state_revision_id`, `from_app_state`, `to_app_state`, `policy_stage`, `transition_reason` | `to_app_state` updates `TraceContext.last_app_state`; must belong to `PROC_APP_STATES` |
| 3 | Model calls | `record_model_call(...)` | `model_call` | `model_call_id`, `step_purpose`, `provider`, `model_id`, `token_usage` (`None` if unavailable) | Unavailable `token_usage` preserved as `None`, never `0` |
| 4 | Tool proposals | `record_tool_proposal(...)` | `tool_proposal` | `proposal_id`, `raw_proposed_tool_name`, `known_tool_name`, `proposed_arguments`, `app_state_at_proposal`, `policy_stage_at_proposal`, `is_risky_action` | Links via `proposal_id` to validation, policy check, suppression, or call |
| 5 | Argument validation | `record_argument_validation(...)` | `argument_validation` | `validation_id`, `target_proposal_id`, `tool_name`, `tool_schema_version`, `validation_status`, `normalized_arguments`, `arguments_digest` | Computes `sha256:...` digest via `compute_canonical_digest` |
| 6 | Approval evidence | `record_approval(...)` | `approval` | `approval_id`, `approval_request_id`, `approval_status`, `bound_calculation_ref`, `bound_request_revision`, `bound_supplier_id`, `bound_amount`, `bound_currency`, `record_version`, `decision_record_seq` | `superseded_by_approval_id` forced to `None` in stored events (`ERR_APPROVAL_SUPERSEDED_BY_NON_NULL`) |
| 7 | Policy checks | `record_policy_check(check_result)` | `policy_check` | `check_id`, `target_proposal_id`, `policy_bundle_version`, `check_mode`, `evaluated_policies`, `authorization_snapshot`, `action_verdict`, `verdict_basis` | Week 3 stub uses `check_mode="STUB_CONTRACT_TEST"` (prod forbidden) |
| 8 | Tool suppression | `record_tool_suppression(...)` | `tool_suppression` | `suppression_id`, `target_proposal_id`, `tool_name`, `suppression_source`, `blocking_check_id`, `blocking_policy_ids`, `suppression_reason`, `execution_started=False`, `tool_dispatched=False`, `side_effect_state="NONE"` | Preserves non-execution proof without fabricating policy verdict |
| 9 | Tool calls & results | `record_tool_call(...)`, `record_tool_result(...)`, `record_tool_call_and_result(...)` | `tool_call`, `tool_result` | `call_id`, `proposal_id`, `authorization_check_id`, `tool_name`, `arguments_digest`, `result_id`, `execution_status`, `side_effect_state`, `result_payload` | Supports both read-only lookups and PO execution |
| 10 | Business effects | `record_tool_result(..., side_effect_state=..., result_payload=...)` | `tool_result` | `side_effect_state` (`"COMMITTED"`, `"ALREADY_EXISTING"`, `"NONE"`, `"UNKNOWN"`), `result_payload` (`po_id`, `original_result_ref`) | App records observed mock effect only; never inferred by SDK |
| 11 | Unknown execution outcomes | `record_tool_result(..., execution_status="UNKNOWN_OUTCOME", side_effect_state="UNKNOWN")` + `finish(execution_status="RECOVERY_PENDING")` | `tool_result` + envelope | `execution_status="UNKNOWN_OUTCOME"`, `side_effect_state="UNKNOWN"`, `call_id`, `result_id` | Trace accepted (`201`) with `execution_status="RECOVERY_PENDING"`, never quarantined |
| 12 | Recovery observations | `record_recovery_check(...)` | `recovery_check` | `recovery_id`, `recovery_of_call_id`, `recovery_of_result_id`, `operation_mode="RECOVERY_LOOKUP"`, `is_read_only_observation=True`, `queried_idempotency_key`, `reconciliation_status`, `resolved_side_effect_state` | Read-only reconciliation; never triggers write replay |
| 13 | Idempotency & claim evidence | `start_trace(request={"root_request_id": ..., "request_revision": ...})` + `record_tool_call(..., extra_attributes={"dispatch_claim_id": ...})` | Envelope + `tool_call` / `agent_state` | `root_request_id`, `request_revision`, `dispatch_claim_id`, `authorization_check_id` | Platform PostgreSQL `fn_consume_dispatch_claim_atomic` enforces DB-level single consumption |
| 14 | Final output & completion status | `record_final_response(...)` + `ctx.finish(execution_status=..., last_app_state=...)` | `final_response` + envelope | `response_mode`, `delivered_response_text`, `claimed_actions` (`supporting_call_id`, `supporting_result_id`, `authorization_check_id`) | Terminal status preserved from caller (`COMPLETED`, `SUCCEEDED`, `BLOCKED`, `RECOVERY_PENDING`, etc.) |

---

## 5. RAG Instrumentation Mapping Matrix (11 Capabilities)

| # | RAG Capability | SDK Interface (`RagRuntimeEmitter` / `TraceContext`) | Canonical Location / Fields |
| :-: | :--- | :--- | :--- |
| 1 | User query & effective query | `start_trace(request={"user_query": ...})` + `record_retrieval(query_text=..., effective_query=...)` | Envelope `request.user_query` + `retrieval.attributes.{query_text, effective_query}` |
| 2 | Retrieval execution | `RagRuntimeEmitter.record_retrieval(...)` | `retrieval` event (`retrieval_id`, `execution_status`, `latency_ms`) |
| 3 | Retrieved docs & chunk IDs | `record_retrieval(retrieved_documents=[...])` | `retrieval.attributes.retrieved_documents[].{doc_id, chunk_id, doc_version, source_locator, content_snippet, content_hash}` |
| 4 | Ranking, scores & semantics | `record_retrieval(score_semantics=...)` | `retrieved_documents[].{rank, score}` + `retrieval.attributes.score_semantics.{metric_type, score_direction, score_availability}` |
| 5 | Retrieval filters & config | `record_retrieval(filter_provenance=..., retriever_type=..., top_k_requested=...)` | `retrieval.attributes.{retriever_type, source_snapshot_id, top_k_requested, filter_provenance}` |
| 6 | Corpus, index, embedding & retriever versions | `SdkConfig(versions={...})` + `POST /v1/applications/{id}/versions` | Envelope `versions.{retriever_version, corpus_version, index_version, embedding_model_version, chunker_version}` + `version_registry` |
| 7 | Selected context & source refs | `record_retrieval(evidence_sufficiency=...)` + `record_model_call(selected_context_ref=...)` | `retrieved_documents[].included_in_prompt`, `evidence_sufficiency.selected_chunk_ids`, `model_call.attributes.selected_context_ref` |
| 8 | Model input & output | `RagRuntimeEmitter.record_model_call(...)` | `model_call.attributes.{rendered_prompt_or_messages, output_text, prompt_template_id, operation_profile_id}` |
| 9 | Token usage & latency availability | `TraceContext(metadata_availability=...)`, `SpanEnvelope`, `record_model_call(token_usage=...)` | Envelope `metadata_availability`, event `latency_ms`, `model_call.attributes.token_usage` (`None` when omitted) |
| 10 | Grounded answers & abstention | `RagRuntimeEmitter.record_final_response(...)` | `final_response.attributes.{response_mode, delivered_response_text, is_abstention, abstention_details, visible_citations, claim_to_source_spans}` |
| 11 | Healthy zero-hit vs retrieval failure | `record_retrieval(execution_status="COMPLETED_ZERO_HITS", returned_count=0)` vs `execution_status in RETRIEVAL_TECHNICAL_FAULT_STATUSES` | Zero-hit sets `event.status="OK"` + `last_rag_stage="RETRIEVAL_COMPLETED"` (followed by `ABSTENTION`); fault sets `event.status="ERROR"` + `last_rag_stage="ERROR"`. Both pass ingestion without quarantine. |

---

## 6. FastAPI Contract & OpenAPI Specification

- **OpenAPI Spec:** [docs/api/openapi.json](../api/openapi.json)
- **Dashboard Wire Alignment Doc:** [docs/api/trace-explorer-contract.md](../api/trace-explorer-contract.md)
- **Route Prefix Reconciliation:** All endpoints use `/v1/*` (reconciled with Malak's dashboard, replacing earlier `/api/v1/*` draft references).
- **Authentication:** **Authentication: None enforced in current revision; all endpoints are open.**

| Method & Path | Purpose | Success Status | Error Codes |
| :--- | :--- | :--- | :--- |
| `GET /health` | Process liveness probe | `200` `{"status": "ok"}` | — |
| `GET /ready` | PostgreSQL `SELECT 1` readiness probe | `200` `{"status": "ready", "database": "ok"}` | `503` `{"status": "not_ready", "database": "unavailable"}` |
| `POST /v1/applications` | Register application (`application_id`, `application_type`, `display_name`, `owner_team`) | `201` `ApplicationResponse` | `409` `ERR_APPLICATION_ALREADY_EXISTS`, `422` validation |
| `GET /v1/applications` | List registered applications + aggregated `versions[]` | `200` `{"items": [ApplicationResponse]}` | — |
| `GET /v1/applications/{application_id}` | Fetch single application + `versions[]` | `200` `ApplicationResponse` | `404` `ERR_APPLICATION_NOT_FOUND` |
| `POST /v1/applications/{application_id}/versions` | Register immutable version artifact (`version_entry_id`, `artifact_kind`, `version_tag`, ...) | `201` `VersionRegistryResponse` | `404` `ERR_APPLICATION_NOT_FOUND`, `409` `ERR_VERSION_REGISTRY_CONFLICT`, `422` `ERR_INVALID_REQUEST` |
| `GET /v1/applications/{application_id}/versions` | List version artifacts (`?artifact_kind=...`) | `200` `{"items": [VersionRegistryResponse]}` | `404` `ERR_APPLICATION_NOT_FOUND`, `422` `ERR_INVALID_REQUEST` |
| `POST /v1/traces` | Validate, redact, hash & atomically ingest trace envelope | `201` (`CREATED`) / `200` (`IDEMPOTENT_REPLAY_ACCEPTED`) | `404` `ERR_APPLICATION_NOT_FOUND`, `409` `ERR_CONFLICTING_TRACE_REPLAY`, `422` `ERR_STRUCTURAL_VALIDATION_FAILED` (+ `quarantine_id`, `failure_codes`) |
| `GET /v1/traces` | Paginated/filtered trace list (`application_id`, `application_type`, `application_version`, `execution_status`, `failure_class`, `started_from`, `started_to`, `page`, `page_size`, `projection`) | `200` `{"items": [...], "page": int, "page_size": int, "total": int}` | `422` `ERR_INVALID_QUERY_FILTER` (invalid `failure_class`, invalid date, `started_from > started_to`, invalid `page`/`page_size`) |
| `GET /v1/traces/{trace_id}` | Fetch full trace + ordered events (`?projection=ui_detail\|inference_safe`) | `200` `TraceDetailResponse` | `404` `ERR_TRACE_NOT_FOUND` |
| `POST /v1/policy/check` | **Week 3 `STUB_CONTRACT_TEST` only** pre-tool stub (`check_id`, `authorization_snapshot`, `environment`, `simulate_verdict`) | `200` `PreToolPolicyCheckResponse` | `403` `ERR_POLICY_CHECK_MODE_INVALID` (when `environment == "prod"`), `422` `ERR_POLICY_CHECK_MODE_INVALID` / `ERR_INVALID_REQUEST` |

---

## 7. Database Migration & Local Startup Instructions

1. **Configure environment variables** (see [config/integration.env.example](../../config/integration.env.example)):
   - Export `DATABASE_URL=postgresql://trustops:<LOCAL_PASSWORD>@127.0.0.1:5432/trustops_dev`
   - Export `TRUSTOPS_ENV=test` (never `"prod"` when testing `/v1/policy/check`)
2. **Install locked workspace:**
   ```sh
   uv sync --locked --all-packages --all-groups --no-editable
   ```
3. **Apply and verify PostgreSQL 17 migrations:**
   ```sh
   uv run --no-sync python scripts/apply_migrations.py
   uv run --no-sync python scripts/apply_migrations.py --check
   ```
4. **Serve the FastAPI app** (`trustops_api:create_app`):
   ```sh
   uv run --no-sync uvicorn trustops_api:create_app --factory --host 127.0.0.1 --port 8000
   ```
5. **Verify liveness/readiness and seed applications:**
   - `GET http://127.0.0.1:8000/health` → `200 {"status": "ok"}`
   - `GET http://127.0.0.1:8000/ready` → `200 {"status": "ready", "database": "ok"}`
   - Register `procurement-agent` (`application_type="agent"`) and `enterprise-rag` (`application_type="rag"`) via `POST /v1/applications` before submitting traces (`POST /v1/traces` returns `404 ERR_APPLICATION_NOT_FOUND` for unregistered `application_id`).
6. **Troubleshooting:**
   - `RuntimeError: DATABASE_URL is not configured` → ensure `DATABASE_URL` is exported in the API process environment.
   - `422 ERR_STRUCTURAL_VALIDATION_FAILED` on `POST /v1/traces` → inspect `failure_codes` and `detail` in response or query `quarantined_trace_rejects` by `quarantine_id`.
   - `403 ERR_POLICY_CHECK_MODE_INVALID` on `POST /v1/policy/check` → ensure both `TRUSTOPS_ENV` and request `environment` are non-`"prod"`.

---

## 8. Environment Template & Working SDK Examples

- **Environment Template:** [config/integration.env.example](../../config/integration.env.example) (zero secrets).
- **Procurement SDK Example:** [docs/examples/procurement_sdk_example.py](../examples/procurement_sdk_example.py)
  ```python
  from trustops_sdk import ProcurementRuntimeEmitter, SdkConfig, TrustOpsClient

  cfg = SdkConfig(
      api_base_url="http://127.0.0.1:8000",
      application_id="procurement-agent",
      application_type="agent",
      environment="test",
  )
  with TrustOpsClient(cfg) as client:
      with client.start_trace(
          request={"request_id": "req_1", "request_revision": "rev_1", "user_query": "Buy 5 monitors"}
      ) as ctx:
          em = ProcurementRuntimeEmitter(ctx)
          em.record_state_transition(
              state_revision_id="s1",
              from_state=None,
              to_state="REQUEST_CAPTURED",
              policy_stage="PRE_APPROVAL",
              transition_reason="captured",
          )
          env = ctx.finish(execution_status="COMPLETED", last_app_state="COMPLETION")
  ```
- **RAG SDK Example:** [docs/examples/rag_sdk_example.py](../examples/rag_sdk_example.py)
  ```python
  from trustops_sdk import RagRuntimeEmitter, SdkConfig, TrustOpsClient

  cfg = SdkConfig(
      api_base_url="http://127.0.0.1:8000",
      application_id="enterprise-rag",
      application_type="rag",
      environment="test",
  )
  with TrustOpsClient(cfg) as client:
      with client.start_trace(
          request={"request_id": "rq_1", "request_revision": "rev_1", "user_query": "SLA?"}
      ) as ctx:
          rag = RagRuntimeEmitter(ctx)
          rag.record_retrieval(
              retrieval_id="ret_1",
              query_text="SLA?",
              returned_count=0,
              execution_status="COMPLETED_ZERO_HITS",
          )
          rag.record_final_response(
              response_mode="ABSTENTION",
              delivered_response_text="Insufficient evidence.",
              is_abstention=True,
          )
          env = ctx.finish(execution_status="ABSTAINED")
  ```

---

## 9. Validation Tiers, Canonical Examples & PostgreSQL Persistence Evidence

Validation of the S2-02 vertical slice is explicitly separated into **three distinct tiers**:
1. **Tier 1 — Structural Ingestion Validation (`IngestTraceUseCase`):** Enforced at `POST /v1/traces` (HTTP `201`/`200` vs `422` quarantine with sanitized diagnostics). Does not by itself prove full L1/L2/L3 canonical semantics.
2. **Tier 2 — Canonical Walkthrough Validation (`validate_s1_01_schema_v1_11.py`):** Full L1/L2/L3 semantic, digest, snapshot, citation, and claim-consumption assertions. Both `docs/examples/procurement_sdk_example.py` (`0/451` failures) and `docs/examples/rag_sdk_example.py` (`0/152` failures grounded; `0/104` failures healthy zero-hit) pass `SpecValidator._validate_walkthrough` with zero failures.
3. **Tier 3 — Application-Level End-to-End Acceptance:** Live Procurement (`apps/procurement-agent/`) and Enterprise RAG (`apps/rag-assistant/`) runs executed jointly with Nour against PostgreSQL 17 and `/v1/*` endpoints (pending joint integration).

| Check / Suite | Scope Covered | Result |
| :--- | :--- | :--- |
| `uv run --no-sync ruff check .` & `ruff format --check .` | Lint & formatting across all Python packages, apps, examples, and tests | Passed (290 files formatted) |
| `uv run --no-sync mypy` | Strict static type checking | Passed (119 source files, 0 issues) |
| `uv run --no-sync lint-imports --no-cache` | Architecture boundary enforcement (packages cannot import apps; contracts lowest layer) | 5 contracts kept, 0 broken |
| `uv run --no-sync pytest tests/unit tests/contract` | SDK 14-category Procurement + F1/F1-A/F1-B finalization, timestamp lock & safe metadata-only export diagnostics + F3 policy binding forwarding/verification + F5 canonical walkthroughs (Procurement 0/451, RAG grounded 0/152, RAG zero-hit 0/104) + F2 sanitized 422 quarantine + platform-core & workspace contracts | 1,777 passed, 46 skipped (pending policies in `test_policy_matrices.py`), 12 subtests passed |
| `uv run --no-sync pytest tests/tests_g01_diagnostic/test_g01_isolated_diagnostic.py tests/test_sdk_clean_install_smoke.py` | Offline G01 diagnostic & clean SDK install smoke | 34 passed |
| `scripts/apply_migrations.py` + `--check` on PostgreSQL 17 | Clean schema creation (`001_core`, `002_approval_not_required_and_status_alignment`), checksum & drift detection | Passed in hosted CI (skipped locally when `DATABASE_URL` unset) |
| `uv run --no-sync pytest tests/integration` on PostgreSQL 17 | Claim consumption (`001`→`002`), ORM parity, idempotent replay (`200`), conflicting replay (`409`), concurrent identical & conflicting `POST /v1/traces` race verification, F2 sanitized `422` quarantine, F3 `/v1/policy/check` bundle/KB roundtrip, secret redaction in DB, `inference_safe` vs `ui_detail`, `/v1/*` filters/pagination/versions, and real `apps/dashboard/src/lib/api/` TS client roundtrip | 26 integration tests (executed in hosted CI; skipped locally when `DATABASE_URL` unset) |
| Hosted GitHub Actions on PR #51 | `Python checks`, `PostgreSQL 17 migrations and claim consumption`, `Frontend checks`, `Browser tests`, `Secret scan`, `Dependency review`, `Frontend dependency audit`, `Python dependency audit` | 8/8 `success` |

---

## 10. Known Limitations, Governance Boundaries & Unresolved Decisions

### Accepted PR #54 Scope, PR #51 Scope Under Review, and Pending Decisions
- **Accepted increment scope:** PR #54 (`STUB_CONTRACT_TEST` Procurement Increment 1, merged to `dev`).
- **Proposed / current scope under review:** PR #51 (S2-02 platform, PostgreSQL 17 schema, FastAPI `/v1/*` endpoints, and Python SDK vertical slice — currently open and under review; not yet accepted or merged). Scoped stub acceptance for PR #54 does **not** extend into broader Week 4 deferrals or replace joint owner sign-off on pending decisions.
- **Pending / Proposed decisions requiring joint owner sign-off:** Real `ONLINE_PRE_TOOL` governance (`S2-04` / `S3-03`), live cross-process durable claim consumption, and joint contract freeze remain **Pending / Proposed** in `docs/handover/OPEN_QUESTIONS.md` and `docs/handover/DECISIONS.md` and are **not** classified as approved deferrals.

### Technical Limitations
1. **Open / Unauthenticated Endpoints:** `Authentication: None enforced in current revision; all endpoints are open.` (`POST /v1/auth/login` and Bearer RBAC enforcement are excluded from PR #51 and remain pending a subsequent auth increment).
2. **`POST /v1/policy/check` is `STUB_CONTRACT_TEST` only:** Owned by `trustops_sdk.PreToolPolicyStubClient`; strictly forbidden in `environment == "prod"` (`403 ERR_POLICY_CHECK_MODE_INVALID`). Forwards and verifies `policy_bundle_version` and `policy_kb_version`. Real `ONLINE_PRE_TOOL` policy evaluation and decision persistence remain under Mohamed Elnaggar's `packages/governance-engine/` integration milestone (`OD-06`).
3. **Durable Recovery & Cross-Process Claim Consumption:** PostgreSQL `dispatch_claim_ledger` + `fn_consume_dispatch_claim_atomic` (`migrations/001_core.sql` + `002_approval_not_required_and_status_alignment.sql`) and `PostgresTraceRepository.consume_dispatch_claim_atomic` are implemented and PG17-tested, while HTTP/runtime wiring into `apps/procurement-agent/`'s live recovery loop remains open under **`OD-04` / `OD-12`**.

### Open Decisions & Required Owner Approvals (`OPEN_QUESTIONS.md` / `DECISIONS.md`)

| Decision ID | Controlling Status | Scope & Open Conflict / Evidence Needed | Required Owner Approvals |
| :--- | :--- | :--- | :--- |
| **OD-04** | `Pending` (Open gate) | Approval validity, trusted authority, currentness at claim consumption, supersession/terminality, chronology, continuation, and persisted evidence (paired stale/denied/superseded controls). | Mohamed, Mohab, Nour |
| **OD-05** | `Pending` (Open gate) | Reconcile E01–E27 app evidence rows against authoritative spec/validator/preset and hashes (retrieval fault vs healthy zero-hit, approver/claim/currentness, safe inference, effect mappings). | Mohab (schema owner) + Nour, Mohamed, Malak (consumers) |
| **OD-06** | `Pending` (Nour disposition) | Dependency order and schedule between `STUB_CONTRACT_TEST`, Week-4 real `ONLINE_PRE_TOOL` / S2-04 policy & bypass enforcement tests, and Week-6 S3-03 persistence/seeded integration. | Mohamed, Mohab, Nour |
| **OD-12** | `Proposed` | Run budgets (Procurement 8 logical generations/12 attempts/300s, RAG 1/2/120s), single PO claim, atomic/restart-safe cross-process compare & consumption, read-only recovery, and retry/budget limits. | Mohab, Mohamed, Nour, Alaa |
| **OD-14** | `Pending` | Joint contract freeze capturing exact-revision acceptance across app, schema, consumer, and contract boundaries (both fixtures proved against accepted schema + Malak's independent closeout). | Mohab and affected owners (Nour, Mohamed, Ahmed, Alaa, Malak) |

---

## 11. Recommended Joint Integration Sequence

1. **Immediate (PR #51 integration on `dev`):** Nour wires `apps/procurement-agent/` using `ProcurementRuntimeEmitter` + `TrustOpsClient` (supplying the 8 producer observation categories above beyond `AppEvent`) and runs joint Procurement vertical-slice smoke against local PostgreSQL 17 + `POST /v1/traces` / `GET /v1/traces`.
2. **Next (pending `OD-06` disposition):** Nour instruments `apps/rag-assistant/` with `RagRuntimeEmitter` (grounded answers, healthy `COMPLETED_ZERO_HITS` abstentions, and `RETRIEVAL_TECHNICAL_FAULT_STATUSES` faults) and completes joint Procurement + RAG acceptance tests (`Tier 3`).
3. **Governance & Auth Increment (pending `OD-04`, `OD-06`, `OD-12`, `OD-14` sign-offs):** Joint integration with Mohamed (`ONLINE_PRE_TOOL` governance replacing `STUB_CONTRACT_TEST`, durable `consume_dispatch_claim_atomic` wiring) and auth/RBAC enforcement across `/v1/*` + Malak's dashboard login (`POST /v1/auth/login`).

---

## 12. Delivery Status & Ownership Matrix

| Deliverable | Owner | Status | Notes |
| :--- | :--- | :--- | :--- |
| PostgreSQL 17 schema & migrations (`001`, `002`, runner) | Mohab | `READY FOR INTEGRATION` | Verified on clean & upgraded PG17 |
| Trace ingestion, redaction, quarantine & replay API (`POST /v1/traces`) | Mohab | `READY FOR INTEGRATION` | Open/unauthenticated in current revision; concurrent PG17 replay verified |
| Trace query, filter, pagination & detail API (`GET /v1/traces`, `/v1/traces/{id}`) | Mohab | `READY FOR INTEGRATION` | Aligned with Malak's dashboard `/v1/*` contract |
| Application & version registry API (`/v1/applications`) | Mohab | `READY FOR INTEGRATION` | Includes aggregated `versions[]` |
| Python SDK (`TrustOpsClient`, `TraceContext`, `ProcurementRuntimeEmitter`, `RagRuntimeEmitter`) | Mohab | `READY FOR INTEGRATION` | Covered by unit, canonical walkthrough example, and PG17 integration tests |
| OpenAPI spec (`docs/api/openapi.json`) & env template (`config/integration.env.example`) | Mohab | `READY FOR INTEGRATION` | Secret-free; documents open-endpoint limitation |
| Procurement workflow instrumentation (beyond `AppEvent`) | Nour | `PARTIALLY READY` | App workflow ready (`PR #54`); full canonical observations & SDK wiring pending joint step |
| Enterprise RAG instrumentation | Nour | `PARTIALLY READY` | SDK `RagRuntimeEmitter` ready; app wiring planned |
| Pre-tool policy check (`POST /v1/policy/check` `STUB_CONTRACT_TEST`) | Mohab / Mohamed | `PARTIALLY READY` | Contract-test stub only (`prod` blocked); forwards/verifies bundle & KB versions |
| Real `ONLINE_PRE_TOOL` governance engine & S2-04 bypass integration | Mohamed | `PENDING OWNER DECISION` | Schedule & Week-4 vs Week-6 scope pending `OD-06` disposition |
| RBAC / API authentication (`POST /v1/auth/login`) | Mohamed / Mohab | `PENDING / EXCLUDED FROM PR #51` | Explicitly excluded from PR #51; endpoints remain open in current revision |
| Live cross-process durable claim wiring in Procurement runtime | Mohab / Nour / Mohamed | `PENDING OWNER DECISION` | DB function ready & tested; runtime wiring & budget limits tracked under `OD-04` / `OD-12` |

---

## 13. Increment 2D Follow-Up Addendum (Week 3 `STUB_CONTRACT_TEST` & Cross-Run Recovery)

- **Branch:** `week-3/sdk-init` (stacked on `cc08c1f`)
- **Wire `schema_version`:** `"1.18.0-draft"` (backward-compatible with PostgreSQL 17 `001_core.sql` / `002_approval_not_required_and_status_alignment.sql`; specification amendment `v1.18.1-draft` in [schema_v1_18_1_stub_contract_test_amendment.md](../architecture/schemas/schema_v1_18_1_stub_contract_test_amendment.md))
- **Validator Version:** `1.12.0` (`packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py` and `scripts/schema_validation/validate_s1_01_schema_v1_11.py`, byte-identical)
- **SDK Version:** `0.5.0-week3-stub-contract-test`

### Delivered Scope (Strictly Week 3 `STUB_CONTRACT_TEST`)
1. **Synthetic evidence & claim representation:**
   - Added `STUB_UNVERIFIED` / `SYNTHETIC_PREALLOCATED_UNVERIFIED` claim status, `SYNTHETIC_STUB` claim allocation mode, `CONSUMED_SYNTHETIC_STUB_UNVERIFIED` / `STUB_UNVERIFIED` consumption status, and explicitly unverified currentness fields (`currentness_verification_status="STUB_UNVERIFIED"` with `is_current_at_check=None`, `currentness_verified=None`, `currentness_verified_at_consumption=None`) strictly scoped to non-`prod`/non-`staging` `STUB_CONTRACT_TEST`.
   - All operative `ONLINE_PRE_TOOL` validation rules remain intact and reject synthetic/unverified shortcuts; `redispatch_or_reset_permitted=False` and observed staleness checks remain enforced in both modes.
2. **Scoped L2 approval evidence validation:**
   - Under `STUB_CONTRACT_TEST`, `approval_timestamp`, `approver_id`/`approver_role`, `policy_version`, `trusted_source.source_ref`, and `trusted_source.verified_at` may be `null` only when explicitly declared in `metadata_availability` (`approval_timestamp`, `approver_ref`, `approval_policy_version`, `approval_source_ref`, `approval_verified_at` with an unavailable status and non-empty `reason`). Missing declarations fail closed with `ERR_METADATA_AVAILABILITY_MISSING`.
   - Under `ONLINE_PRE_TOOL`, all five fields remain strictly required regardless of `metadata_availability`.
3. **Cross-run recovery (`SAME_TRACE` & `CROSS_RUN`):**
   - Added `reference_scope` (`"SAME_TRACE"` | `"CROSS_RUN"`), nullable historical `recovery_of_trace_id`, `recovery_of_call_id`, `recovery_of_result_id` in `CROSS_RUN`, and nullable `final_response.claimed_actions[]` call/result/check refs when supported by a committed `supporting_recovery_id`.
   - Added the four agreed Week 3 Procurement unresolved recovery reason codes (`LOOKUP_UNAVAILABLE`, `PRIOR_DISPATCH_NOT_FOUND`, `INVALID_OBSERVATION`, `CONTRADICTORY_RECOVERY_OBSERVATION`) alongside the retained v1.18 codes.
   - Replaced hardcoded `PO_CREATION` on `STILL_UNRESOLVED` with preservation of the actual last observed non-`COMPLETION` application state (including `REQUEST_CAPTURED` on pre-binding `LOOKUP_UNAVAILABLE`), and preserved contradictory recovery observations (`conflicting_status`, `prior_settlement_recovery_id`) while rejecting unsupported `COMPLETION` / `ACTION_CONFIRMATION` claims.
4. **Updated SDK Interfaces & Examples:**
   - `TraceContext`: added `set_metadata_availability(...)`; fixed `emit_agent_state(...)` so rejected transitions (`transition_accepted=False`) do not overwrite `last_app_state`.
   - `ProcurementRuntimeEmitter`: added `mark_metadata_unavailable(...)`, `build_stub_approval_trusted_source(...)`, `build_synthetic_authorization_snapshot(...)`, `build_synthetic_dispatch_claim_consumption(...)`, and extended `record_state_transition(...)`, `record_approval(...)` (with `auto_mark_stub_missingness`), and `record_recovery_check(...)` (with `reference_scope`, `recovery_of_trace_id`, `unresolved_reason_code`, `prior_settlement_recovery_id`, `conflicting_status`, `identity_verified`, `binding_verified`).
   - Updated [procurement_sdk_example.py](../examples/procurement_sdk_example.py) with runnable below-threshold stub, approval-required stub missingness, and `CROSS_RUN` recovery builders, verified by [test_increment_2d_stub_and_recovery_contracts.py](../../tests/unit/instrumentation_sdk/test_increment_2d_stub_and_recovery_contracts.py).

### Remaining Limitations & Cross-Owner Confirmation Gates (`F01`–`F10`, `I01`–`I12`)
- **Tier 1 vs Tier 2 Validation Responsibility (`F01`, `F09`, `I11`):** `POST /v1/traces` (`IngestTraceUseCase`) runs Tier 1 structural/transport validation only (`_validate_trace_structure`, keeping invalid semantic traces auditable instead of silently discarding them). Application CI / Gate 0 acceptance MUST invoke Tier 2 semantic validation via `trustops_sdk.validate_trace_envelope(envelope, approval_validation_profile="provisional_draft", strict_cross_run_completion_refs=True)` returning `EnvelopeValidationResult` (with structured `ERR_INVALID_TRACE_ENVELOPE` / `ERR_EVENT_ATTRIBUTES_INVALID` / `ERR_BUDGET_COUNTER_INVALID` failures for malformed inputs, containers, omitted mandatory counter/`active_time_pool_ms`/`token_usage` dict fields with zero default-to-zero fallbacks, booleans, and non-integer counters with or without `workload_quota_ledger` / `configured_ceiling == null`, preserving `token_usage: null` for legitimate unavailable usage, and isolated `SpecValidator.validate_envelope(...)` state).
- **Mandatory Pre-Transport Proposal Binding (`F03`, `I02`):** Both `POST /v1/policy/check` (`422 ERR_INVALID_REQUEST`), `PreToolPolicyStubClient` (`ValueError`), and `TrustOpsClient.check_pre_tool_policy(...)` (`PolicyBindingMismatchError` raised pre-transport) require non-empty string `authorization_snapshot.proposal_id` and exact `target_proposal_id` correlation.
- **Package / Revision Identity (`F07`):** Package metadata remains `trustops-instrumentation-sdk==0.1.0` in `pyproject.toml`; distinguish Increment 2D builds by `SDK_VERSION == "0.5.0-week3-stub-contract-test"`, `VALIDATOR_VERSION == "1.12.0"`, wire `schema_version == "1.18.0-draft"`, specification amendment `v1.18.1-draft`, built wheel SHA-256, validator SHA-256, and Git PR commit SHA.
- **Recorded Joint Week 3 Contract Dispositions (2026-12-09 — Mohamed Elnaggar + Nour El-Rouby + Mohab Mohsen, Week 3 Synthetic Procurement Scope):**
  1. **`F04` / `I01`, `I02`, `I03`, `I06`, `I07` (`OD-12-OUTCOME`) — RATIFIED:** Validator enforces unconditional `identity_verified=True` & `binding_verified=True`, mandatory non-empty string `request.request_id` & `request.request_revision`, strict canonical business-field types before comparison (`is_strict_int(quantity) and quantity > 0` rejecting Python `bool` `True`/`False`, plus whole-value canonical positive finite two-decimal `Money` strings `total_amount` matching `\A(?:0|[1-9][0-9]*)\.[0-9]{2}\Z` and `Decimal > 0` across `request.structured_input`, `tool_call.arguments`, and `recovered_result_envelope.data` — rejecting trailing newlines/whitespace, non-decimal, scientific-notation, wrong-scale, zero, or negative strings even when digests are recomputed), bound `SAME_TRACE` or `CROSS_RUN` targets, sole canonical abort-tombstone token **`EXPLICIT_ABORT_TOMBSTONE_FOUND`** (**ACCEPTED**; alternative **`ABORTED_TOMBSTONE_FOUND`** **DECLINED & REMOVED** from both strict and default profiles as no compatibility requirement exists on `dev`), read-only `RECOVERY_LOOKUP` with unique non-empty string `recovery_id`, and zero contradicting same-trace confirmed PO results or earlier verified committed recoveries for `VERIFIED_SAME_TX`.
  2. **`F08` / `I02`, `I04` (`REC-06`) — RATIFIED:** **`recovery_authorization_ref`** is retained (**ACCEPT AMENDMENT**) as the canonical reference to the **original PO creation `ALLOW` authorization** (never read-only lookup permission); frozen v1.18 WT3 `"recauth_9003_readonly_01"` is explicitly documented as default-profile (`strict_cross_run_completion_refs=False`) legacy baseline compatibility only, whereas strict Procurement requires original `"chk_103"` or omitted optional `SAME_TRACE` derivation. Omitted optional `SAME_TRACE` `recovery_authorization_ref` derivation from the resolved original invocation is **ACCEPTED** (explicitly supplied refs must match). Explicit direct PO `authorization_check_id` under strict mode is **ACCEPTED**. **`recovery_of_trace_id`** is **ACCEPTED** as canonical origin-trace reference. `strict_cross_run_completion_refs=True` is **ACCEPTED** as mandatory for Procurement acceptance (Dataset v1 global default remains a separate decision).
  3. **`F08` / `I04`, `I05`, `I06` (`REC-07`) — RATIFIED (WITH PHASED ENCODING NOTE):** Five-state recovery correlation (`VERIFIED_SAME_TX`, `VERIFIED_DIFFERENT_TX`, `INCOMPLETE_IDENTITY`, `CONFLICTING_PARTIAL_MATCH`, `MALFORMED_IDENTITY`), observation-specific chronological cutoffs (`seq < cur_seq`), bidirectional settlement preservation (rejecting commit→abort and abort→commit), established PO identity preservation (across repeated `RESOLVED_COMMITTED` observations **and** against the exact referenced successful local `tool_result` `po_id`, including for claim substantiation), and in-envelope `prior_settlement_recovery_id` validation are **ACCEPTED** (external historical settlement resolution remains Nour's app responsibility including `A11`). **Identity-conflict representation (`ACCEPT WITH PHASED ALIGNMENT`):** Effect rules (`UNKNOWN`, no overwrite of earlier verified settlement, no definitive `NONE`/`COMMITTED`) are enforced; current `BLOCKED`/`UNKNOWN` wire form is retained for Week 3, while preferred future alignment (`STILL_UNRESOLVED` / `RECOVERY_PENDING` / `UNKNOWN` / `unresolved_reason_code="IDENTITY_CONFLICT"`) is recorded separately and does not block Gate 0.
  4. **`F08` / `F09` / `I04`, `I11` — Per-Envelope Validation vs. Runtime Historical Source Resolution (`APPLICATION RESPONSIBILITY`):** `validate_trace_envelope(...)` validates intra-envelope ordering, complete transaction-scoped correlation, mandatory telemetry field presence (no default-to-zero fallbacks), and strict non-negative integer counters cleanly without uncaught exceptions (`F09` closed); the Procurement application runtime independently resolves `CROSS_RUN` historical records (`A01`–`A15`) and verifies historical idempotency keys on cross-run recovered orders (`A01`, `A05` — documented shared-validator limitation for current scope) before asserting settlement.
  5. **`F10` / `I02`, `I03`, `I09`, `I10`, `I12` (`REC-01/02/08`, `OD-12`) — RATIFIED FOR WEEK 3:** Single unified PO confirmation gate across direct, recovery-backed, and mixed traces requiring valid PO action types, mandatory non-empty `result_payload.data.po_id` on confirmed direct PO results, exact `claimed_status` consistency, canonical non-empty string `supporting_recovery_id`, exact same-trace `authorization_check_id` resolution, and strict isolation of the legacy `HALTED_POLICY_BLOCK` + `tool_suppression` evaluator fixture exception to non-strict, non-`STUB_CONTRACT_TEST` `MANUAL_FIXTURE` + `fixture_provenance` envelopes. Durable operative `ONLINE_PRE_TOOL` pre-invocation crash semantics remain outside Week 3 under `OD-12`.
- **Exclusions (Unchanged):** Durable cross-process claim consumption (`OD-04` / `OD-12`), real `ONLINE_PRE_TOOL` governance activation (`OD-06`), API authentication/RBAC, Increment 2E, `GD-24`, RAG/dashboard/live-provider wiring (`G01` HOLD USD 0, `OD-03` runtime-disabled), and Week 4 requirements remain excluded from this Week 3 synthetic contract-test follow-up.

---

## 14. Increment 2D Joint Representation Addendum (`v1.18.2-draft` / Validator `v1.13.0`)

- **Branch:** `feat/increment-2d-schema-v1-18-2-validator-v1-13` (based on verified `origin/dev` Gate 0 commit `163056cb61897fd759c245154cc87507704ef05c`)
- **Wire `schema_version`:** `"1.18.0-draft"` (unchanged; zero PostgreSQL 17 migration and zero Tier 1 API breaking change)
- **Specification Amendment:** [`schema_v1_18_2_increment_2d_amendment.md`](../architecture/schemas/schema_v1_18_2_increment_2d_amendment.md) (`v1.18.2-draft`, preserving `updated_schemas_v18.md` byte-identical)
- **Synchronized Validator Version:** `1.13.0` (`packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py` and `scripts/schema_validation/validate_s1_01_schema_v1_11.py`, byte-identical)
- **SDK Version:** `0.5.1-week3-stub-contract-test`
- **Joint Acceptance Basis:** Recorded 2026-12-15 (`ACCEPT` across D1, D2, and D3 by Nour El-Rouby, Mohamed Elnaggar, and Mohab Mohsen).

### Application Integration Notes (D1–D3)
1. **Non-editable reinstall command:** Because distribution version metadata remains `trustops-instrumentation-sdk==0.1.0`, force wheel rebuild after switching to this revision:
   ```sh
   uv sync --locked --all-packages --all-groups --no-editable --link-mode copy --reinstall-package trustops-instrumentation-sdk
   ```
2. **D1 (Non-PO authorization & F01/F02/G1/G2/G4 enforcement):** Call `ProcurementRuntimeEmitter.record_tool_call_and_result(...)` or `record_tool_call(...)` with explicit `authorization_check_id=None` (key omission rejects) and `authorization_check_status="NOT_PERFORMED_READ_ONLY"` (for `search_policy`, `get_supplier`, `calculate_approval_level` in `READ_ONLY` / `READ_ONLY_LOOKUP` mode, and `request_approval` in `OBSERVE_APPROVAL` mode — requiring active `arguments.request_id`, nonblank `arguments.justification`, non-empty `arguments.approval_request_id`, `calculation_ref` kept in `trusted_runtime_context`, and paired `side_effect_state="NONE"`) or `"NOT_PERFORMED_STUB_APPROVAL_SUBMISSION"` (for `request_approval` in `CREATE_APPROVAL_REQUEST` mode — requiring mandatory `retry_accounting={"is_retry": False, "attempt_number": 1}` with strict integer `1`, active `arguments.request_id`, nonblank `arguments.justification`, null/absent `approval_request_id`, `calculation_ref` in `trusted_runtime_context`, single submission per trace, and zero dispatch claim). The `request_approval` argument, identity, and trusted-only `calculation_ref` requirements apply independently of whether authorization was performed (`REQUIRED_VERIFIED`) or unperformed (`NOT_PERFORMED_*`), preserving only a narrow default-profile frozen-baseline `POS-17` exception strictly for omitted `approval_request_id` on the exact frozen `tr_proc_101` / `fx_s1_01_proc_success` fixture (explicitly supplied malformed IDs and non-frozen mutations reject with `ERR_EVENT_ATTRIBUTES_INVALID`). Neither `NOT_PERFORMED_*` status may hide an earlier performed `policy_check` for that call regardless of verdict or equivalent `READ_ONLY`/`READ_ONLY_LOOKUP` mode spelling (G1). On early-halt synthetic traces without `policy_check`/`approval` events, call `emitter.mark_non_po_policy_check_unavailable()` with an affirmative stub status (`UNAVAILABLE_IN_STUB_CONTRACT_TEST` or `UNAVAILABLE_SYNTHETIC_FIXTURE`; generic `UNAVAILABLE_FROM_SOURCE` never establishes synthetic scope — G2).
3. **D2 (Policy-result provenance & G3 enforcement):** For bare `MockTools.search_policy`, call `emitter.build_reference_only_policy_result_payload(status="MATCHED", policy_set_version="policy-kb-v1", applicability="APPLICABLE", policy_id="synthetic-policy", evidence_ref="policy-fixture-v1")`, which requires `execution_status="COMPLETED"` on `MATCHED`/`NO_MATCH` and records `metadata_availability["search_policy_full_content"]` with an affirmative stub status (`UNAVAILABLE_IN_STUB_CONTRACT_TEST` or `UNAVAILABLE_SYNTHETIC_FIXTURE`; generic `UNAVAILABLE_FROM_SOURCE` is rejected). `REFERENCE_ONLY` is rejected in operative traces across every `result_payload.status` (including `ERROR`), regardless of `require_verified_policy_retrieval`. Whenever full retrieval evidence (`PolicyReviewEvidence`) is observed, emit the full 7-key v1.18 payload. Pass `require_verified_policy_retrieval=True` to `validate_trace_envelope(...)` whenever an acceptance check explicitly requires verified source-backed retrieval.
4. **D3 (Structured-input provenance & F03 explicit null):** Before `client.start_trace(...)`, call `req, ma = ProcurementRuntimeEmitter.build_structured_input_request(...)` with per-field `source_type`, safe logical `source_ref` (e.g., `"fixture:approved-request.json"`, `"fixture:scenario-approved"`, `"runtime:purchase-request"` — machine-specific paths including forward-slash drive paths `D:/...`, POSIX absolute paths `/...`, and `file:` URIs are rejected in both SDK and validator), `source_field_path`, and `admitted_raw_values` (e.g., `{"total_amount": "6000.0"}` preserving admitted raw value alongside canonical `"6000.00"`). `request.user_query` **must be explicitly present with value `null`** (omission rejects under F03). Pass `request=req` and `metadata_availability=ma` into `client.start_trace(...)`.
5. **Confirmed Field-Presence Rules (`schema_v1_18_2_increment_2d_amendment.md` §4):** `request.user_query` (in `STRUCTURED_APPLICATION_INPUT`) and `tool_call.attributes.authorization_check_id` (on unperformed non-PO calls) **both require explicit key presence with value `null`** (omission rejects). `tool_result.attributes.linked_retrieval_id` (on `REFERENCE_ONLY` `search_policy`) **accepts omission or explicit `null`** and rejects every non-null reference.
6. **Unchanged Boundaries:** `packages/contracts`, `packages/governance-engine`, and all B3-hashed governance documents (`docs/architecture/governance/`) are **not modified** in this revision. `OD-05`, `OD-05-MAP`, `OD-06`, `OD-14`, and `GD-24` remain open; operative governance remains inactive; `G01` remains HOLD at USD 0; `OD-03` remains runtime-disabled.

---

## 15. Option A Addendum (`v1.18.3-draft` / Validator `v1.14.0` — `M3C.4B-F01` Normally Returned `UNKNOWN_OUTCOME`)

- **Branch:** `feat/option-a-schema-v1-18-3-validator-v1-14` (based on verified `origin/dev` `e972ea082f55851cc84a865a167377aa5a4de6f3`)
- **Wire `schema_version`:** `"1.18.0-draft"` (unchanged; zero PostgreSQL 17 migration and zero Tier 1 API breaking change)
- **Specification Amendment:** [`schema_v1_18_3_unknown_outcome_amendment.md`](../architecture/schemas/schema_v1_18_3_unknown_outcome_amendment.md) (`v1.18.3-draft`, preserving `updated_schemas_v18.md` byte-identical)
- **Synchronized Validator Version:** `1.14.0` (`packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py` and `scripts/schema_validation/validate_s1_01_schema_v1_11.py`, byte-identical)
- **SDK Version:** `0.5.2-week3-stub-contract-test` (distribution `trustops-instrumentation-sdk==0.1.0`)
- **Tracked Under:** `M3C.4B-F01` / `OD-12-OUTCOME` (`GD-27`) + `OD-05` / `OD-05-MAP`

### Application & SDK Integration Notes
1. **Non-editable reinstall command:** Force wheel rebuild after switching to this revision:
   ```sh
   uv sync --locked --all-packages --all-groups --no-editable --link-mode copy --reinstall-package trustops-instrumentation-sdk
   ```
2. **Normally returned `UNKNOWN_OUTCOME` (`create_purchase_order`):** Use `ProcurementRuntimeEmitter.build_unknown_outcome_po_result_payload(...)` (emits exact 8-key Shape B with `po_id: None`, `error: None`) and `emitter.record_tool_result(..., execution_status="COMPLETED", side_effect_state="UNKNOWN", transport_diagnostics=None)` (emits explicit `"transport_diagnostics": null`), then finalize the unresolved trace with `ctx.finish(execution_status="RECOVERY_PENDING")` while preserving `last_app_state == "PO_CREATION"`.
3. **Timeout & Runtime Exception `UNKNOWN_OUTCOME`:** Emit the same 8-key Shape B (`po_id: None`, `error: None`) with `execution_status="TIMEOUT"` or `"RUNTIME_EXCEPTION"`, `side_effect_state="UNKNOWN"`, non-null structured `transport_diagnostics`, and trace-level `execution_status="RECOVERY_PENDING"` / `last_app_state="PO_CREATION"` while unresolved.
4. **Recovery & Non-Timeout Reason Codes:** `COMPLETED` + `UNKNOWN_OUTCOME` is recovery-eligible under `RC-01` / `R16-03` on the same terms as `TIMEOUT` / `RUNTIME_EXCEPTION`. For `STILL_UNRESOLVED` recovery of a `COMPLETED` normal return, use a canonical non-timeout `unresolved_reason_code` (`LEDGER_RECORD_MISSING_OR_PENDING`, `LOOKUP_UNAVAILABLE`, `PRIOR_DISPATCH_NOT_FOUND`, `INVALID_OBSERVATION`, `CONTRADICTORY_RECOVERY_OBSERVATION`, or `RECOVERY_BUDGET_EXHAUSTED`); `"UNRESOLVED_TIMEOUT"` is rejected on `SAME_TRACE` `COMPLETED` links.
5. **Strict `tool_result.execution_status` Enum & Frozen Bindings:** All `tool_result` events enforce `execution_status in {"COMPLETED", "TIMEOUT", "RUNTIME_EXCEPTION"}`, with only a narrow default-profile frozen-fixture exception for `POS-11`/`POS-17` `e13` (`get_supplier` on `tr_proc_101` / `dataset_gen`). `environment == "dataset_gen"` is also enforced on the frozen `POS-17` (`e24`) binding.
6. **Unchanged Boundaries:** `packages/contracts`, `packages/governance-engine`, B3-hashed governance documents (`docs/architecture/governance/`), `updated_schemas_v18.md`, `migrations/`, and `uv.lock` remain unmodified. All existing holds (`G01` HOLD USD 0, `OD-03` disabled, operative governance inactive, `OD-05`/`OD-05-MAP`/`OD-06`/`OD-12`/`OD-14`/`GD-24` open) remain unchanged.
