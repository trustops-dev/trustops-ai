# TrustOps AI — Canonical Trace Schema v1.18.4 Amendment (Week 4 RAG Retrieval, RC-07 Delivery/Failure & Offline Execution)

**Owner:** Mohab Mohsen (Shared Schemas, Instrumentation SDK, Persistence & APIs)  
**Baseline Specifications:** [`updated_schemas_v18.md`](updated_schemas_v18.md) (preserved byte-identical), [`schema_v1_18_1_stub_contract_test_amendment.md`](schema_v1_18_1_stub_contract_test_amendment.md), [`schema_v1_18_2_increment_2d_amendment.md`](schema_v1_18_2_increment_2d_amendment.md), and [`schema_v1_18_3_unknown_outcome_amendment.md`](schema_v1_18_3_unknown_outcome_amendment.md)  
**Wire `schema_version`:** `"1.18.0-draft"` (backward-compatible with PostgreSQL 17 `migrations/001_core.sql` / `migrations/002_approval_not_required_and_status_alignment.sql` and Tier 1 `POST /v1/traces`; zero database migration required)  
**Schema Specification Revision:** `v1.18.4-draft`  
**Synchronized Validator Version:** `1.15.0` (`packages/instrumentation-sdk/src/trustops_sdk/validate_s1_01_schema_v1_11.py` and `scripts/schema_validation/validate_s1_01_schema_v1_11.py`, byte-identical)  
**SDK Version Constant (`SDK_VERSION`):** `0.5.3-week4-rag-amendment`  
**Python Package Version (`packages/instrumentation-sdk/pyproject.toml`):** `0.1.0` (preserved so `trustops-rag-assistant`'s `trustops-instrumentation-sdk==0.1.0` pin remains exact with zero external `uv.lock` regeneration)  
**Controlling Dispositions:** Nour El-Rouby application-side dispositions dated `2026-12-31` (`E06` Option A, `RC-07`, `OD-06`/`GD-06`, offline execution) and `2027-01-02` (`E26`: explicit `null` for `versions.{policy_kb_version, policy_bundle_version, tool_schema_version}` with optional `metadata_availability.policy_kb_version` omitted) + Mohab Mohsen technical decisions `1A`, `2A`, `3A` dated `2027-01-01` + Alaa Sayed dataset disposition (`corpus-review-s01` unchanged/eligible for offline Week 4 RAG E04; OD-03 supersession scoped to Procurement `search_policy()` E03) + Ahmed Ragab evaluator/taxonomy disposition dated `2027-01-01` (safety refusal `REFUSAL_OR_BLOCK_NOTICE` / `ABSTAINED` vs. technical `ERROR`, and `INCOMPLETE_SUPPORT` vs. `INVALID_CITATION_BINDING` — taxonomy confirmation only, not independent review or acceptance of PR #73)

---

## 1. E06 Option A — Native SQLite FTS5 BM25 Retrieval Scores & Faults

1. **Canonical BM25 `score_semantics`:**
   - `metric_type`: `"SQLITE_FTS5_BM25"`
   - `score_direction`: `"LOWER_IS_MORE_RELEVANT"`
   - `tie_break_rule`: `"score ASC, chunk_id COLLATE BINARY"`
2. **Exact Native Finite Scores & Ranks:**
   - Every `retrieved_documents[].score` under `SQLITE_FTS5_BM25` must be a finite numeric value (`int` or `float`, excluding `bool`, `NaN`, and `±Infinity`), preserved verbatim with **no** `[-1.0, 1.0]` clamping or application-side score transformation (`ERR_RETRIEVAL_SCORE_NONFINITE`).
   - Returned ranks must be contiguous 1-indexed integers (`rank == 1..N`).
3. **Deterministic Ascending Order & Binary Tie-Breaking:**
   - `retrieved_documents` must be ordered strictly by `(float(score), chunk_id.encode("utf-8"))`, matching SQLite's `ORDER BY score, chunk_id COLLATE BINARY` (`ERR_RETRIEVAL_RANK_OR_TIE_BREAK_INVALID`).
4. **SQLite FTS5 Retrieval Fault Engine:**
   - `retrieval_fault_details.provider_or_engine` admits `"sqlite_fts5"` alongside `"pgvector_sql"`, `"exact_cosine_fallback"`, `"gemini_embedding"`, and `"policy_kb_loader"`.
5. **Preserved Bounded Cosine Behavior & Frozen Controls:**
   - All non-BM25 retrieval events retain `score_direction != "LOWER_IS_MORE_RELEVANT"`, `tie_break_rule == "score DESC, doc_id ASC, chunk_id ASC"`, finite `score in [-1.0, 1.0]`, descending `(-score, doc_id, chunk_id)` ordering, and all 113 frozen baseline regression controls (`2,788` baseline assertions).
6. **SDK Adapter Support & Paired Tie-Ordering Fixture:**
   - `RagPipelineTraceAdapter` supports native SQLite FTS5 BM25 end-to-end (`SQLITE_FTS5_BM25`, `LOWER_IS_MORE_RELEVANT`, ascending `(float(score), chunk_id.encode("utf-8"))` ordering, exact native scores/ranks via `build_bm25_retrieved_document` with zero normalization, `sqlite_fts5` fault engine, truthful offline provider/parameter metadata, and canonical `abstention_details.abstention_reason_code`), while preserving the existing cosine/pgvector path unchanged.
   - Committed paired fixture at [`tests/fixtures/traces/w4-amendment/rag-bm25-tie-ordering-pair.json`](../../../tests/fixtures/traces/w4-amendment/rag-bm25-tie-ordering-pair.json), verified against live SQLite `ORDER BY score, chunk_id COLLATE BINARY`.

---

## 2. RC-07 — Terminal Delivery Cardinality, Generation Failures & Controlled `MAX_TOKENS` Truncation (Decision 1A)

1. **Terminal `final_response` Cardinality:**
   - At most **one** `final_response` event per trace (`ERR_DUPLICATE_FINAL_RESPONSE`).
   - Zero `final_response` events are reserved strictly for genuine pre-delivery halts (`execution_status not in {"COMPLETED", "SUCCEEDED", "RECOVERED", "ABSTAINED"}`) or explicit `is_partial_walkthrough: true` slices (`ERR_MISSING_FINAL_RESPONSE`).
2. **Observed Raw Output, Explicit Nulls, Actual Generating-Call Linkage & Removal of Delivered-Text Fallback:**
   - `RagRuntimeEmitter.record_final_response(...)` preserves `raw_model_candidate_text` verbatim and emits explicit `null` when absent — the legacy fallback copying `delivered_response_text` into `raw_model_candidate_text` has been removed.
   - Any non-null `generating_model_call_id` must resolve to a preceding `model_call` event (`ERR_FINAL_RESPONSE_MODEL_CALL_UNRESOLVED`).
   - Any non-null `raw_model_candidate_text` requires a linked `generating_model_call_id` and must match the linked `model_call.attributes.output_text` (`ERR_RAW_CANDIDATE_MISMATCH`).
   - Frozen baseline compatibility binding: exact `POS-22` (`tr_proc_101`, `dataset_gen`, `MANUAL_FIXTURE`, `fx_s1_01_proc_success`, `e30`, `mc_proc_101_01`, `REFUSAL_OR_BLOCK_NOTICE`, default profile only) remains preserved.
3. **Generation Failures Remain `ERROR` Outcomes:**
   - Malformed, truncated, empty-envelope, and timeout generation failures (`model_call.execution_status in {"PROVIDER_OR_SDK_ERROR", "TIMEOUT_OUTCOME_UNKNOWN"}`) must remain `ERROR` outcomes (`response_mode not in {"ANSWER", "ACTION_CONFIRMATION"}`, `is_abstention == false`, trace `execution_status in {"FAILED", "TIMED_OUT", "RUNTIME_ERROR"}`, and RAG `last_rag_stage == "ERROR"` — `ERR_GENERATION_FAILURE_MISLABELED`).
4. **Controlled `MAX_TOKENS` Truncation With Partial Output (Decision 1A) & High-Level Adapter Generation-Attempt Evidence (`W44-RV04`, Option 1):**
   - `provider_fault_details.error_category` adds `"OUTPUT_TRUNCATED_MAX_TOKENS"`.
   - `provider_fault_details.outcome_certainty` adds `"PARTIAL_OUTPUT_TRUNCATED"`.
   - Enforced invariants: `model_call.execution_status == "PROVIDER_OR_SDK_ERROR"`, `fault_stage == "RESPONSE_STREAM_OR_PARSE"`, `retryable == false`, `request_transport_evidence == null` (no fabricated transport interruption), and paired `output_text` / `raw_model_candidate_text` preserving observed partial output.
   - SDK helper: `RagRuntimeEmitter.build_max_tokens_truncation_fault_details(...)`.
   - **`W44-RV04` (Option 1 — Implemented, Awaiting Review):** `RagPipelineTraceAdapter.record_rag_run(...)` accepts an optional structured `generation_attempt` input (`model_call_id`/`attempt_id`, `execution_status`, `provider_fault_details` or `refusal_reason`, observed `output_text` or explicit `None`, optional `token_usage`/`latency_ms`/`rendered_prompt_or_messages`/`emit_final_response`) independently of decoded candidate availability, preserving `retrieval` → `model_call` → `final_response` linkage. Passing a technical generation failure or refusal without `generation_attempt` raises `ValueError` (never silently downgraded to `ABSTAINED`). Raw output is never reconstructed from `delivered_response_text`. Genuine safety refusals (`REFUSED` → `REFUSAL_OR_BLOCK_NOTICE` / `ABSTAINED`) remain distinct from provider/SDK faults (`ERROR` / `FAILED` / `TIMED_OUT`), evidence-based abstentions where generation was never attempted continue working without a `model_call`, and retrieval failures retain their existing handling.
   - Paired fixture: [`tests/fixtures/traces/w4-amendment/rag-rc07-max-tokens-and-failures-pair.json`](../../../tests/fixtures/traces/w4-amendment/rag-rc07-max-tokens-and-failures-pair.json).

---

## 3. Offline Execution Profile, Declared-Only Mock Parameters (Decision 2A) & RAG Policy Isolation

1. **Truthful Offline Provider Identity & Zero Fabricated Evidence:**
   - `OFFLINE_MODEL_PROVIDERS = {"offline_deterministic_mock", "offline_mock"}` (SDK constant `OFFLINE_PROVIDER_ID = "offline_deterministic_mock"`).
   - Offline `model_call` events must keep `token_usage: null`, `returned_model_version: null`, and `provider_fault_details.request_transport_evidence: null` (`ERR_OFFLINE_FABRICATED_EVIDENCE`), and declare explicit unavailable `metadata_availability["token_usage"]` with a non-empty `reason` (`ERR_METADATA_AVAILABILITY_MISSING`).
2. **Declared Operation-Profile Parameters vs. Observed Mock Execution (Decision 2A):**
   - `model_call.attributes.generation_parameters` retains declared operation-profile parameters (`temperature`, `top_p`, `max_output_tokens`, `structured_output_schema`) for `OPERATION_PROFILE_CONTRACTS` and OTel `gen_ai.request.*` parity, with explicit sibling `"parameter_enforcement_mode": "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK"` on offline mock calls.
   - Offline mock traces must also declare `metadata_availability["generation_parameters_enforcement"] = {"status": "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK", "reason": "<non-empty>"}` (`ERR_METADATA_AVAILABILITY_MISSING`).
   - Offline mock calls asserting `"ENFORCED_BY_PROVIDER"` reject with `ERR_OFFLINE_FABRICATED_EVIDENCE`; live provider calls asserting `"DECLARED_ONLY_NOT_ENFORCED_BY_MOCK"` reject with `ERR_GENERATION_PARAMETERS_INVALID`.
   - SDK helpers: `RagRuntimeEmitter.build_offline_metadata_availability(...)` and `RagRuntimeEmitter.build_offline_declared_generation_parameters(...)`.
3. **RAG Zero `policy_check` & `NOT_APPLICABLE` Enforcement Semantics (`OD-06` / `OD-16`):**
   - Any `policy_check` event or non-null `versions.policy_bundle_version` on `application_type == "rag"` fails closed with `ERR_POLICY_CHECK_FORBIDDEN_FOR_RAG`.
   - RAG `governance_enforcement_summary` enforces `enforcement_outcome == "NOT_APPLICABLE_RAG_WORKFLOW"` and `tool_dispatched == false` (`ERR_ENFORCEMENT_SUMMARY_INVALID`).
   - Paired fixture: [`tests/fixtures/traces/w4-amendment/rag-offline-execution-and-policy-pair.json`](../../../tests/fixtures/traces/w4-amendment/rag-offline-execution-and-policy-pair.json).

4. **General RAG `corpus-review-*` Release Provenance (`W44-RV03`, Provisional) & Scoped `doc-001@review-r1` Eligibility (`W44-RV01`):**
   - **Provisional general retrieval provenance (`W44-RV03`, Implemented — Pending Alaa Sayed Release-Mapping Confirmation):** For **all** `application_type == "rag"` retrieval observations referencing the `corpus-review-*` namespace in `source_snapshot_id`, `authorized_corpus_scope.corpus_version`, or trace `versions.corpus_version`—**regardless of returned documents or hit count** (including ordinary non-`doc-001@review-r1` retrievals and `COMPLETED_ZERO_HITS`)—only `"corpus-review-s01"` and `"corpus-review-s02"` are allowed, and every supplied `corpus_version` must equal `source_snapshot_id` exactly (`ERR_RETRIEVAL_FILTER_PROVENANCE_INVALID` in both synchronized validators; `ValueError` in `RagRuntimeEmitter` builders/emitters).
   - **Manifest version vs. `corpus_version`:** `corpus-review-v1-proposed` appears in the repository strictly as the reference-manifest version (`source-manifest.json`, `week2-mock-scaffolds.md`), with zero accepted uses as a `corpus_version`, and is **not** treated as equivalent to `corpus-review-s01` or `corpus-review-s02`.
   - **Explicit legacy compatibility boundary:** Unrelated synthetic/legacy namespaces outside `corpus-review-*` (e.g., `WT4`, `03-rag-grounded.json`, `snapshot-01`/`corp_v1`, `snap_w4_v1`/`corp_w4_v1`) remain governed by standard `filter_provenance` internal equality checks rather than unrestricted acceptance of unknown `corpus-review-*` versions.
   - **Scoped `doc-001@review-r1` rule (`W44-RV01`):** `doc-001@review-r1` additionally requires matching non-null `versions.policy_kb_version == source_snapshot_id`, no Procurement policy KB (`synthetic-procurement-policy-kb*`), no `policy_bundle_version`, and no `doc-001@review-r2` conflict in `retrieved_documents` or `pinned_documents`. Procurement (`application_type == "agent"`, E03 `search_policy()`), frozen `NEG-69`, and returned-but-excluded provenance remain unchanged.
   - **Non-scope boundaries preserved:** No `index_version` validation rules are added here. Under `E26` (recorded in §4.1), new W4.4 Enterprise RAG traces explicitly emit `versions.policy_kb_version: null`, `versions.policy_bundle_version: null`, and `versions.tool_schema_version: null` and omit the optional `metadata_availability.policy_kb_version` entry; existing validator and SDK code already accepts this representation without modification.

---

## 4. Owner Dispositions, Open Review Scope & Remaining Limitations

### 4.1 Recorded & Implemented Owner Dispositions
1. **Mohamed Elnaggar (Governance — Recorded):**
   - `OD-03` applies strictly to the synthetic Procurement policy (`search_policy()`, E03) and does not establish a separate RAG policy.
   - `OD-06` / `GD-06` sequencing allows offline canonical RAG instrumentation to proceed independently of operative governance activation once shared schema/SDK/corpus prerequisites are merged.
   - All governance holds remain active: `G01` stays `HOLD` at USD 0, `OD-03` stays runtime-disabled, operative governance remains inactive, and `STUB_CONTRACT_TEST` does not constitute real enforcement acceptance.
2. **Alaa Sayed (Dataset — `corpus-review-s01` Eligibility Recorded; Release-Mapping Follow-Ups Open):**
   - Confirmed `corpus-review-s01` remains eligible and unchanged for offline Week 4 RAG execution (no new corpus release), and OD-03 `doc-001@review-r1` supersession applies only to Procurement `search_policy()` (E03), not RAG retrieval (E04).
   - Implemented in both synchronized validator copies (`v1.15.0`) and `rag_runtime.py` (`build_retrieved_document`, `build_bm25_retrieved_document`, `build_filter_provenance`, `record_retrieval`, `RagPipelineTraceAdapter`), including the provisional `W44-RV03` general `corpus-review-*` guard in §3.4 while keeping Procurement restrictions, frozen `NEG-69`, conflicting `pinned_documents` / `review-r2` coexistence rejection, and returned-but-excluded provenance intact.
3. **Ahmed Ragab (Evaluator & Taxonomy — Written Disposition Recorded `2027-01-01`, `W44-RV02`):**
   - **RC-07 Explicit Safety Refusal Semantics:** Confirmed representing an explicit application safety refusal with `REFUSAL_OR_BLOCK_NOTICE` and `ABSTAINED`. `ABSTAINED` represents the terminal outcome and must not automatically be treated as a reliability failure; a policy-compliant safety refusal must not by itself be classified as `POLICY_VIOLATION`, `HALLUCINATION`, or `UNSUPPORTED_COMPLETION`. Evaluators must preserve the distinction between an appropriate policy-driven refusal and an incorrect refusal of an otherwise permissible request. Technical generation failures (malformed output, timeouts, controlled `MAX_TOKENS` truncation) must remain distinct from intentional safety abstention and retain their technical error representation (`ERROR`).
   - **Semantic Grounding vs. Citation Binding:** Confirmed keeping `INCOMPLETE_SUPPORT` (citation binding is structurally valid, but the cited evidence does not provide sufficient semantic support for the associated claim) distinct from `INVALID_CITATION_BINDING` (citation reference or provenance cannot be validly resolved against the applicable evidence). Structural citation validity must not be interpreted as proof of semantic support. For a user-visible final answer containing unsupported claims, higher-level classification may map to `UNSUPPORTED_COMPLETION` under established taxonomy rules while preserving the original semantic-support (`INCOMPLETE_SUPPORT`) or citation-binding (`INVALID_CITATION_BINDING`) diagnostic for RCA and failure analysis.
   - **Review-boundary caveat:** Ahmed's `2027-01-01` disposition confirms evaluator and taxonomy semantics only; it does **not** constitute an independent technical review or final acceptance of PR #73, merge approval, or authorization to begin W4.4 application instrumentation.
4. **Nour El-Rouby (Enterprise RAG Application — Formal `E26` Confirmation Recorded `2027-01-02`):**
   - Formally confirmed that new W4.4 Enterprise RAG traces will explicitly emit:
     - `versions.policy_kb_version: null`
     - `versions.policy_bundle_version: null`
     - `versions.tool_schema_version: null`
   - Formally confirmed that the optional `metadata_availability.policy_kb_version` entry will be omitted.
   - *Verified platform compatibility (Mohab Mohsen, read-only verification):* Both synchronized validators (`v1.15.0`) and `rag_runtime.py` already accept this exact representation across BM25 and cosine paths with zero code changes, and all 113 historical frozen regression cases (`2,788` baseline assertions) continue to pass unchanged.
5. **Mohab Mohsen (Shared Schema, SDK & Validator — Decisions `1A`, `2A`, `3A` + `W44-RV03` / `W44-RV04` Implemented, Awaiting Review):**
   - **`MAX_TOKENS` truncation faults (Decision `1A`, Implemented):** `provider_fault_details.error_category == "OUTPUT_TRUNCATED_MAX_TOKENS"` + `outcome_certainty == "PARTIAL_OUTPUT_TRUNCATED"` with `execution_status == "PROVIDER_OR_SDK_ERROR"`, `fault_stage == "RESPONSE_STREAM_OR_PARSE"`, `retryable == false`, `request_transport_evidence == null`, and preserved partial output (`build_max_tokens_truncation_fault_details`, paired fixture `rag-rc07-max-tokens-and-failures-pair.json`).
   - **Unenforced offline generation parameters (Decision `2A`, Implemented):** Declared operation-profile configuration stays separated from observed mock execution via `generation_parameters.parameter_enforcement_mode == "DECLARED_ONLY_NOT_ENFORCED_BY_MOCK"` and `metadata_availability["generation_parameters_enforcement"]` (`build_offline_declared_generation_parameters`, `build_offline_metadata_availability`, `RagPipelineTraceAdapter`, paired fixture `rag-offline-execution-and-policy-pair.json`).
   - **Version pins (Decision `3A`, Implemented):** Wire `schema_version == "1.18.0-draft"`, synchronized validator `1.15.0`, `SDK_VERSION == "0.5.3-week4-rag-amendment"`, and wheel `version == "0.1.0"`.
   - **`W44-RV03` & `W44-RV04` (Implemented, Awaiting Independent Review):** General provisional `corpus-review-*` retrieval provenance enforcement (§3.4) and high-level `RagPipelineTraceAdapter.record_rag_run(..., generation_attempt=...)` Option 1 support (§2.4).

### 4.2 Open Owner Items & Review Status
1. **Alaa Sayed (OPEN — Release Mapping & Lineage Confirmation for `W44-RV03`):**
   - Confirm whether `corpus-review-v1-proposed` is strictly the reference-manifest version or also an approved `corpus_version` for `s01`/`s02` offline releases.
   - Confirm the exact approved `(source_snapshot_id, corpus_version)` pairings for `corpus-review-s01` and `corpus-review-s02`.
   - Confirm the authoritative `index_version` identifiers or lineage mechanism for those releases (no `index_version` validator rules are added pending confirmation).
   - Confirm whether any additional legacy `(source_snapshot_id, corpus_version)` combinations beyond the explicit non-`corpus-review-*` fixtures (`WT4`, `03-rag-grounded.json`, `snapshot-01`/`corp_v1`, `snap_w4_v1`/`corp_w4_v1`) must remain supported.
2. **Independent Technical Review & Merge Acceptance (OPEN):** Nour El-Rouby independently verified `56049e6` and accepted `W44-RV03` only within the documented provisional boundary (pending Alaa's release and index-lineage confirmation) and confirmed `W44-RV04` Option 1; final application-side acceptance, Ahmed Ragab's independent review of `W44-RV03`/`W44-RV04`, and merge approval of PR #73 remain pending.

### 4.3 Remaining Limitations
- **Provisional `W44-RV03` boundary:** The strict `corpus-review-*` rule (`s01`/`s02` only, `corpus_version == source_snapshot_id`) is provisional pending Alaa Sayed's release-mapping confirmation above; unrelated legacy namespaces outside `corpus-review-*` remain permitted through explicit namespace scoping rather than accepting unknown `corpus-review-*` releases.
- **Offline deterministic mock behavior:** Offline execution does not perform real model sampling or enforce provider token limits; declared generation parameters are metadata-only (`DECLARED_ONLY_NOT_ENFORCED_BY_MOCK`), and `token_usage`, `returned_model_version`, and `request_transport_evidence` remain explicitly `null`.
- **Application-side instrumentation boundary:** Application changes in `apps/rag-assistant` and `apps/procurement-agent` (including Increment 2E and W4.4 RAG instrumentation) and Ahmed's Week 4 Retrieval Metrics work are outside this PR and remain on hold pending independent review and merge of the shared baseline.
- **Database E2E prerequisite:** Live PostgreSQL 17 E2E vertical-slice execution skips locally when `DATABASE_URL` is unset (verified in GitHub Actions PostgreSQL 17 CI job).
- **Governance & live-provider holds:** `G01` stays `HOLD` at USD 0; `OD-03` stays runtime-disabled; operative `ONLINE_PRE_TOOL` governance remains inactive (deferred to S2-04 / S3-03); `STUB_CONTRACT_TEST` is isolated contract testing and not real enforcement acceptance.

---

## 5. Preserved Boundaries & Holds
- **Shared SDK, synchronized validator, schema doc, and fixtures only:** Zero changes to `apps/rag-assistant`, `apps/procurement-agent`, `packages/contracts`, `packages/governance-engine`, `migrations/`, `updated_schemas_v18.md`, or `uv.lock`.
- **Holds unchanged:** `G01` stays `HOLD` at USD 0; `OD-03` stays runtime-disabled; operative governance remains inactive; `STUB_CONTRACT_TEST` does not constitute real enforcement acceptance.
