# TrustOps AI open questions and reconciliation

Status as of 4 December 2026. Owners are from the applicable proposal, contracts and plan. Scope changes remain in the active team process. [P01, P08–P10, G03–G08](SOURCES.md)

## Six plan decisions pending Nour's disposition

| ID | Current conflict or proposal | Evidence needed for closure |
| --- | --- | --- |
| OD-02 / GD-01 | The proposal's PRE_APPROVAL tool list omits `calculate_approval_level`. Mohamed supports the narrow read-only exception from `SUPPLIER_CHECKED` with both policy and supplier prerequisites. | Mohab and Nour confirm state/stage, tool fields and no-prerequisite-skipping test. Nour records exact allowlist wording and affected plan card. |
| OD-06 / GD-06 | Nour's personal roadmap uses a Week-4 stub proof and real engine by Week 6. The team plan also gives S2-04 real policy/enforcement tests and different wording in S2-01. | Mohamed, Mohab and Nour agree dependency order, `STUB_CONTRACT_TEST` scope, minimum real `ONLINE_PRE_TOOL` checks at Week 4 and Sprint 3 persistence/seeded integration for S3-03. Nour records the dated task wording and capacity with protected dates intact. |
| OD-08 | Personal roadmap lists more failure recipes by Week 6. Team plan retains S3-01's four cases. Proposed S4-06 amendment adds Week-7 SC-01 hallucination, SC-02 tool-selection error and reuse of SC-03 supplier-policy control, then Week-8 integration. S5 retains the security benchmark. | Pin the Week-6 S3-03 supplier fixture, paired controls, Ahmed's label/metric review, Mohab's provenance mapping, Alaa's separate-split ordering and Nour's capacity and exact-revision decision. |
| OD-16 / GD-17 | Procurement policies apply to Procurement. Mohamed accepts post-run RAG `policy_conformance = NOT_APPLICABLE` with null score and reason `POLICY_NOT_APPLICABLE_TO_APPLICATION`. RAG would emit no procurement `policy_check`. | Ahmed/Mohab/Alaa align evaluator, canonical and consumer meanings and distinguish ERROR/NOT_REQUESTED. Nour records clarification and any actual plan impact. |
| GD-26 / OD-09 | Proposed DEC-1 critical BLOCK for a dispatched PO under unverifiable authorization vs non-approving REVIEW when the authorization outcome is incomplete. Related conflict: taxonomy precedence between workflow and policy, and EC-11 re-derivation. | Ahmed/Mohamed align paired evidence, precedence and RCA. Mohab confirms canonical evidence and Alaa the gate/feature mapping. Nour records the accepted scope and timing. Do not treat unknown effect or policy ERROR as observed violation. |
| UI schedule | Malak's 12-task addition and 12 amendments would change 58 to 70 tasks. Its reported test and fixture counts come from different revisions/units. | Exact proposed HTML hash, committed UI evidence, normalized test and fixture counts, dependencies, estimates and capacity from all affected tracks. Nour records a decision. PR #47 shows implementation substrate without approving the schedule. |

Keep a dated `ACCEPT`, `AMEND` or `DECLINE` for each plan row, tied to the exact plan revision, affected task IDs, dependencies, reviewed owner evidence and gate/capacity impact. [G08](SOURCES.md#current-integration-references)

## Shared application and platform gates

| Item | Status and closure evidence |
| --- | --- |
| OD-03 policy runtime release | The synthetic fixture values are accepted for the named scope. The committed config is runtime-disabled. Nour and Mohamed reconcile exact KB/config versions, including the nominated `doc-001@review-r2` and `doc-002@review-r1` pair. Mohab confirms digest, transport and request binding. Require an approved versioned release and real bypass proof. |
| OD-04 approval validity | Scoped V01–V08 governance dispositions and SA-03 draft work exist. Mohab/Mohamed/Nour need trusted authority, currentness at claim consumption, supersession and terminality, chronology, continuation and exact persisted evidence. Verify stale, denied and superseded cases with a paired control. |
| OD-05 / OD-05-MAP | Reconcile the original E01–E27 app evidence rows against the current spec, validator/preset and hashes. Verify retrieval fault vs healthy zero-hit, approver/claim/currentness, safe inference and effect mappings. Treat prior v1.8/v1.13/v1.16 review counts as revision-specific. Mohab owns canonical schema and integration. Each consumer confirms its scope. |
| OD-12 claim, retry, outcome, budget | Preserve a root-scoped single PO claim, fresh separate checks for allowed read attempts, trusted read-only recovery and no automatic write replay. Confirm atomic/restart-safe compare and consumption, cross-process deduplication, ledger truth, retained budgets and fail-closed exhaustion with Mohab, Mohamed, Nour and Alaa. The mock proves process-local behavior. |
| OD-13 versioning and projection | Ratify runtime canonicalization and exact-byte identity for separate purposes. Record retention, redaction, safe projection, requested/observed identities and missingness. Alaa accepts scoped design directions. Mohab and consumers need proof for the current runtime contract. |
| OD-14 shared freeze | Scoped reviews from Mohamed, Ahmed and Alaa and UI evidence are available. Mohab's schema/runtime dispositions and exact-revision cross-owner acceptance remain open. Record dispositions with dates and limits, prove both fixtures against the accepted schema and complete Malak's independent closeout. |
| SDK, ingestion and API | `dev` has a draft SDK/validator and migration, and the dashboard client proposes trace/auth routes. Prove authenticated live ingestion and query, PostgreSQL migration application, trace completeness and dashboard evidence in a common environment. Mohab owns the API and shared database confirmation, Malak the client and UI and Nour the app side. |
| OD-LLM-01/02 and G01 | Nour selected Gemini 3.8 Flash. Recorded bounded sessions counted prompts, then G01 halted with timeout/unknown and provider-or-SDK errors. Later response/function/embedding probes remain unverified. Resolve effective SDK/API profile, structured outputs, tool mappings, timeout worker shutdown/lock lifetime, authentic project access, admission headroom and remaining quota. Nour executes only authorized diagnostics, Mohab owns interface evidence and Alaa validates workload accounting. Recorded authorized paid spend is USD 0. |
| OD-10 / OD-RAG-01 | Verify PostgreSQL/pgvector under the app role, index/corpus versions, chunker and token limits, and normalized vector dimension/quality. Review FAISS only if the conditional store choice requires it. Offline BM25 is separately versioned. Nour owns retrieval, Mohab the store, Ahmed quality and Alaa lineage. |
| OD-11 downstream mapping | App-level qualitative sufficiency accepted for Sprint 2. Align abstention/citation wording and annotation granularity. The current corpus has document-level judgments. Chunk-level Recall@k/MRR needs chunk judgments. Confirm scoring direction and dated relevance rubric before reporting. |
| OD-15 thresholds and decisions | S5-03/S5-04 owners Alaa/Mohamed/Ahmed need measured baseline distributions, approved tolerances and versioned precedence. Freeze decision and evaluation versions before final gate runs. |
| Dataset v1 and RQ readiness | Assign immutable membership, validate no cross-group leakage, review class support and publish split manifest/hash before claiming freeze. Separate later versions, preserve the pilot's fixture provenance and settle SC-03B cause/denominator eligibility. Use frozen versions for held-out experiments. |

## Source differences to preserve

| Difference | Handover treatment |
| --- | --- |
| Proposal/architecture plans vs code | GitHub file inventories at the pinned refs govern implemented paths. The repo already has a root `ARCHITECTURE.md`. The recommended monorepo tree and Nour's underscored path examples are design references. |
| Trace schema revision labels and storage | Current spec manifest says `1.18.0-draft` while the validator identifies as `1.11.0`. The S1-05 historical SQL note reports a ceiling of `1.14.0-draft` in an earlier revision. Pinned dev SQL already admits through `1.18.0-draft`. Migration application remains unverified. |
| Figure 4 vs research protocol | Figure 4 depicts the rules and XGBoost paths. The proposal and S1-05 also require multinomial Logistic Regression for RQ1. |
| Proposal MLflow preference vs Alaa's updated decision | PostgreSQL/JSON tracking fallback is current for this work. The pilot uses flat JSON. |
| Release language and figures | Figure 5 uses an illustrative runner name. Check workflow activation and entry point on the working branch. The checked-in template is not live gate evidence. |
| Plan counts and terminology | P09's task-level baseline is 58 and references a separate 146-row weekly backlog. Its overview and Jira-hierarchy rollups use different task/subtask descriptions. Reconcile any import count against actual task rows before importing. The 70-task UI variant is proposed. |
| Academic attribution | The academic document uses Beni-Suef University wording while the sprint HTML labels Beni-Suef National University. The handover omits institutional branding pending confirmation for official submissions. |
| PR #50 prior conversation vs current repo | Prior review at `0a7c951` preceded the enum-count wording follow-up `c4a3e8b`. Remote Git records merge `7514918` on dev. Merge does not freeze Dataset v1 or settle GD-26. |

## Risks and evidence gaps

| Risk | Source-backed treatment |
| --- | --- |
| Scope creep / integration slips | Preserve the Week-4 slice and Week-12 freeze, focus owners on vertical slices, defer optional work. |
| Trace churn / contract drift | Version non-breaking changes, pin validation files and scopes, review app/consumer mappings. |
| Dataset size / weak labels / leakage | Monitor class support, group related data, adjudicate ambiguous cases and rerun on a versioned corrected split. Report any reduced research scope explicitly. |
| Judge inconsistency / classifier underperformance | Benchmark the judge against human reviewed evidence. Retain deterministic baselines and conduct error analysis. |
| Security false positives and missed detections | Maintain benign controls and independent policy enforcement. Report precision/recall/F1/FPR with clear denominators. |
| Provider availability, budget or late dashboard integration | Preserve offline fixed artifacts, scoped diagnostic evidence and compatible mocks. Use approved provider configurations and confirm live integration explicitly. |
| Missing standalone records | User Stories v2.1, the granular Jira workbook, independent team roadmaps and evidence outside the available project material are cited by the sprint plan but were unavailable as standalone records here. Reopen the controlling artifact before importing issues or assuming final approval. |

## Owner routing for the current review

Priority is consolidation triage. It changes no existing card priority or deadline.

| Item | Impact | Review priority | Responsible owner / contributor | Next evidence |
| --- | --- | --- | --- | --- |
| RC-14 host rules | Unclear enforcement of checks and review on integration and promotion. | High | Nour or Malak with GitHub admin access | Compare effective rulesets, legacy protections and bypass roles with CONTRIBUTING/CODEOWNERS. |
| OD-14, S2-01/02/06 shared vertical slice | Blocks Week-4 closeout and downstream live evidence. | High | Mohab, Nour, Malak and Mohamed | Pin both emitted traces, validated SDK, DB role/migration and live UI receipt. |
| RC-07 RAG delivery trace | Consumers may miss delivered abstention. | High for trace acceptance | Nour with Mohab | Confirm local terminal event and canonical mapping, expected cardinality and independent paired tests. |
| OD-02/06/08/16, GD-26, UI | Scope and handoff disputes can affect plan, data and gate correctness. | High for affected cards | Nour with the named specialist owners above | Separate dated dispositions for the six rows. |
| OD-04/05/12/13, #49 | Risk to exact approval state, portable schemas and restart-safe recovery. | High for affected interfaces | Mohab, Mohamed, Nour and consumers | Versioned owner mapping and proof for claim, effect, SDK and persisted record behavior. |
| Dataset v1/scenario IDs and thresholds | Held-out research and gate cannot be validated. | High before freeze/research | Alaa with Ahmed, Mohamed and Nour | Immutable group manifest, adjudication and measured tolerances. |
| OD-LLM-01/02, OD-10 and OD-11 | Live generation and retrieval metrics need effective settings and sound relevance units. | High for live app integration | Nour with Mohab, Ahmed and Alaa | Approved diagnostics, effective provider and app-role receipt, chunk rubric when applicable. |
| External planning records, verification desktop and affiliation | Jira import, final academic attribution and workstation commissioning remain incomplete. | Before corresponding delivery | Nour with tracker/academic owner and team workstation maintainers | Obtain artifacts, dated affiliation confirmation and workstation run. |
