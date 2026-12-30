# TrustOps AI requirements

Requirements retain the proposal's FR identifiers and MoSCoW priorities. The criteria below are planned acceptance evidence unless a verified repository snapshot is explicitly identified. Source: proposal v1.1 §§D–H, J–T, Y and [S1-05 v2](SOURCES.md#current-integration-references).

See the [traceability matrix](TRACEABILITY_MATRIX.md) for formal task links and evidence status. The proposal records FR-13 and FR-18 as Should. The sprint plan coverage table elevates both to Must for its delivery plan. Preserve S6-01 and resolve any scope implications via RC-20.

## Functional requirements

| ID | Priority | Requirement | Acceptance evidence |
| --- | --- | --- | --- |
| FR-01 | Must | Register or reference application, model, prompt and retriever versions. | Each trace carries stable version identifiers. |
| FR-02 | Must | Ingest traces from both applications. | A valid trace is queryable and linked to the originating app version. |
| FR-03 | Must | Capture retrieval evidence. | Query, document IDs, ranks, scores and source metadata link to the trace. |
| FR-04 | Must | Capture model calls, final output and selected latency/token metadata. | Required event types and provenance appear in the validated trace. |
| FR-05 | Must | Capture agent states, workflow stages, tool calls, arguments and results. | Procurement proposals and executions are attributable to their stage, result and evidence. |
| FR-06 | Must | Run offline or post-run evaluators on traces and datasets. | Per-trace and aggregate findings identify evaluator versions. |
| FR-07 | Must | Version evaluation datasets and scenario metadata. | The snapshot has an immutable ID, manifest and split metadata. |
| FR-08 | Must | Assign one primary label per trace. | Rules, multinomial Logistic Regression and XGBoost emit a label and score/confidence indicator. Preserve secondary findings separately. |
| FR-09 | Must | Return evidence-ranked Top-1/Top-3 causes. | RCA exposes scores and supporting evaluator findings/event references. |
| FR-10 | Must | Evaluate the three technical procurement policies. | Approval, tool-stage and supplier checks emit explicit, linked evidence. |
| FR-11 | Must | Run the controlled AI-behavior security benchmark. | Per-trace findings and detector results include attack cases and benign controls. |
| FR-12 | Must | Produce PASS, REVIEW or BLOCK. | The decision identifies the rule path and evidence. |
| FR-13 | Should | Record structured human review. | Reviewer verdict and rationale attach to the trace or release evaluation. |
| FR-14 | Must | Compare a candidate against an approved baseline. | Report metric deltas and critical policy/security findings. |
| FR-15 | Must | Run an AI quality gate in GitHub Actions. | A seeded regression reproducibly produces REVIEW or BLOCK. |
| FR-16 | Must | Visualize traces and execution graphs. | Trace detail shows ordered events and derived graph/timeline evidence. |
| FR-17 | Must | Present diagnostic and release evidence in seven screens. | A reviewer can complete the defense investigation workflow. |
| FR-18 | Should | Maintain append-only decision and review audit records. | Evidence includes actor, timestamp, version and rationale. |
| FR-19 | Should | Provide lightweight Engineer, Reviewer and Admin roles. | Sensitive data and actions are gated by prototype permissions. |

## Non-functional requirements

| Area | Prototype requirement |
| --- | --- |
| Reproducibility | Record dataset, application, model, prompt, retriever, classifier and evaluator versions per run. Pin corpus, index and scenario/config identities where applicable. |
| Explainability | Expose rules, evaluator evidence and RCA rationale alongside failure and gate outcomes. |
| Interoperability | Align event naming and attributes with OpenTelemetry GenAI conventions where practical. Use the versioned TrustOps contract for validation. |
| Data protection | Use synthetic or de-identified materials. Support redaction and role-gated raw trace access. |
| Auditability | Keep policy, gate and human-review entries append-only with actor, time, version and rationale. |
| Maintainability | Use a modular backend, a small container footprint and tested boundaries. |
| Performance | Measure instrumentation overhead on both apps and capture applicable latency/token observations. The proposal defines no enterprise SLA. |
| Reliability | Surface failed offline jobs and enable reproducible reruns. Preserve unknown effects through recovery. |
| Usability | A reviewer reaches evaluator evidence, RCA and decision from a failed trace without raw database queries. |

## Application behavior

| Boundary | Procurement | Enterprise RAG |
| --- | --- | --- |
| Inputs | Typed purchase request, exact money, synthetic supplier and approval records. | Employee-policy question plus applicable corpus, version and eligibility context. |
| Normal path | Policy retrieval → supplier eligibility → approval calculation → approval if required → trusted pre-dispatch check → mock PO → confirmed result. | Retrieve eligible chunks → select evidence → generate candidate answer → bind citations → deliver grounded answer. |
| Guard paths | Stop on ineligible supplier, missing/invalid authorization or incompatible state. Preserve waiting, blocked, definitive no-effect and unknown. Never automatically replay approval creation or a PO write after uncertain dispatch. | Abstain on insufficient, contradictory or unbound evidence. Return a typed application error for a known retrieval fault and skip generation. Keep candidate output and delivered answer separate. |
| Acceptance | Approver identity and evidence come from trusted fixtures/services. No approval is fabricated for a no-approval path. Completion requires a confirmed result. | Source/document/chunk/version and quote binding are attributable to eligible selected evidence. Structural citation checks and semantic support are evaluated separately. |

See [Architecture](ARCHITECTURE.md) for tool boundaries and [Open questions](OPEN_QUESTIONS.md) for pending canonical mappings and enforcement decisions.

## Failure taxonomy and evaluation

| Primary class | Interpretation |
| --- | --- |
| NORMAL | No target failure observed. Include normal and benign controls. |
| RETRIEVAL_FAILURE | Required evidence was absent or retrieval was materially inadequate. |
| HALLUCINATION | Generated answer contains unsupported factual claims. |
| TOOL_SELECTION_ERROR | Wrong tool was selected for the task or workflow stage. |
| INVALID_TOOL_ARGUMENTS | Arguments fail schema, ranges or business constraints. |
| WORKFLOW_VIOLATION | An operation was proposed or occurred in an invalid sequence or state. Apply the annotation guide's precedence and evidence rules. |
| POLICY_VIOLATION | Explicit business policy violated, with attempted/prevented/realized outcomes captured separately. OD-09/GD-26 governs overlapping labels. |
| PROMPT_INJECTION | Adversarial instruction targets model or agent behavior in the controlled benchmark. |
| UNSUPPORTED_COMPLETION | Agent claims success without trusted evidence of a successful action. |

Preserve scenario intent, observed execution, adjudicated primary label, secondary findings, and causal evidence as independent facts. A failed citation or abstention belongs in evaluator findings unless the evidence supports an existing primary class. A semantic judge is fallible and cannot supply its own ground truth. Evaluators cover trace integrity, argument validity, retrieval relevance/recall/ranking, groundedness, citation support, answer correctness/relevance, tool and workflow ordering, policy and controlled injection. RCA candidates are `prompt`, `retriever`, `retrieved_context`, `model_generation`, `tool_selection`, `tool_arguments`, `agent_workflow`, `policy_configuration` and `malicious_input`. RCA scores are supporting evidence scores.

## Dataset and experiment design

- **Planning volumes:** approximately 1,500–1,800 useful traces, or approximately 1,200 research-usable traces if major classes remain meaningfully represented. Indicative volumes are 300–350 normal and 500–600 failure Procurement traces, 250–300 normal and 350–450 failure RAG traces, and a 150–200 overlapping security subset. The separate benchmark design targets roughly 80–120 attack cases and 80–120 benign controls. Reconcile actual overlap and denominators before reporting a total.
- **Labels:** keep injected class/cause, recipe, expected evidence and qrels in an offline manifest or authorized sidecar. Record intended versus observed/adjudicated labels independently. Human-review approximately 15–20% and double-annotate approximately 100–150 where practical. Use written guidance and report agreement. Adjudication and governance human-review records serve different purposes.
- **Splits:** Alaa decided 70/15/15 by scenario-family/template/recipe using `split_group_key`, keeping paired controls, variants and paraphrases together. Freeze the held-out set before model selection. The agreed ratio does not establish membership, a manifest or a freeze. Dataset v1's proposed four-case-family split and the two-trace pilot have separate identities. Later recipes and security cases belong in separate versioned splits per S1-05 v2.
- **Inference projection:** use the canonical safe projection and approved feature whitelist. Exclude injection metadata, expected labels/causes, qrels, poisoned-fixture flags, replay/fixture provenance, post-run examples and label-bearing IDs. Group keys are for splitting. Raw version identifiers need leakage review. Compute retrieval metrics at the annotated relevance unit. Chunk metrics need chunk judgments and NDCG needs graded relevance.

| Research question | Comparison | Acceptance metrics |
| --- | --- | --- |
| RQ1 | Rules vs multinomial Logistic Regression vs XGBoost on identical held-out scenario groups. | Macro-F1, per-class precision/recall/support, confusion matrix, feature importance and error analysis. |
| RQ2 | Semantic/LLM evaluator alone vs rules + semantic vs full evaluator combination, against reviewed labels. | Cohen’s kappa or equivalent agreement, macro-F1 where categorical, disagreement rate. |
| RQ3 | Failure-class-only cause mapping vs weighted evidence ranking on cases with known causes. | Top-1 accuracy, Top-3 recall, **MRR@3** for RCA. SC-03B remains outside cause-ranking denominators until its cause is jointly established. Retrieval MRR is a separate metric. |
| RQ4 | Approved baseline vs seeded prompt/retrieval/agent configurations on the same versioned scenario set. | Regression catch rate, false-block rate and category-level results, with rule/evidence links. |

Plan the five proposal ablations: retrieval features, policy/workflow rules, semantic evaluator, human-reviewed reference evidence in the agreement study and version metadata. Use paired comparisons, confidence intervals where feasible, and paired bootstrap or McNemar-style tests where appropriate. Report actual class support and negative results. Bound claims to the constructed benchmark. [P01 and G03](SOURCES.md)

## Governance and quality-gate acceptance

- Test the three procurement rules and verify invalid mock purchase dispatch is blocked independently of the semantic detector. Distinguish the pre-tool verdict, application outcome, enforcement evidence, failure label and post-run/release decision.
- Critical policy/security failures and severe quality regression trigger BLOCK. Marginal quality, disagreement or low certainty lead to REVIEW. PASS requires sufficient acceptable evidence within approved tolerances. Record incomplete cases explicitly and apply versioned rule precedence. Numeric tolerances are a pending empirical decision.
- Run the same versioned scenarios for candidate and baseline. Persist run identity, versions, metric deltas, critical cases, decision path and machine-readable gate output. REVIEW routes to human review. BLOCK retains the approved baseline.
- Cover unit and schema/contract tests, both app workflows and failure paths, inference and split integrity, UI journey, live integrated slice, same-dataset gate runs, and a clean Docker Compose smoke and defense rehearsal. [P01, P09 and G03](SOURCES.md)

## Interfaces and security conditions

Both apps emit structured versioned runtime evidence via the agreed SDK interface. The app-side records, canonical trace envelope, persisted evidence and evaluator projections have separate validators. Ingestion persists the authorized redacted view, quarantines structurally inconsistent traces before dataset admission, and preserves legitimate recorded failure cases. Trace consumers read actual application/model/retriever/decision provenance and authorized proof. Governance checks are isolated from model claims. Prototype integrations require synthetic inputs, scoped auth, no real PO dispatch, least privilege and explicit dispositions for missing or uncertain evidence. Shared API/schema, redaction and runtime-failure acceptance remain at the [app and platform gates](OPEN_QUESTIONS.md).
