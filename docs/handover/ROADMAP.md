# TrustOps AI delivery roadmap

The existing 16-week plan runs six parallel ownership tracks across eight two-week sprints. Week numbers are relative. The sprint plan's 58-task master table is the working baseline. The personal roadmap supplies Nour's week-level sequence and illustrative filenames. Exact task dependencies and acceptance evidence live in the sprint plan, not in a new backlog created by this handover. [P01 §W, P08, P09 and G08](SOURCES.md)

## Sprint outcomes and dependencies

| Sprint / weeks | Planned outcome | Dependency and exit evidence |
| --- | --- | --- |
| 1 / 1–2 | Foundation and contract alignment. Define two app contracts, trace interfaces, taxonomy, policy, dataset requirements and UX architecture. Deliver standalone mocks and proof traces. | Manual trace for each app validates against the exact agreed schema. Owner reviews, evidence and explicit freeze status are recorded. |
| 2 / 3–4 | Integrate the Procurement and RAG vertical slices, SDK, FastAPI ingestion, PostgreSQL and live Trace Explorer. | App and schema contracts, a policy interface and UI payload. **Week 4:** request → app → trace → database → dashboard for both apps without manual DB insertion. OD-06 governs stub vs real enforcement scope. |
| 3 / 5–6 | Deliver evaluator library v1, controlled failure cases, real policy evidence, dataset generation, Trace Detail and RAG Diagnostics. | Vertical slice available. At least four seeded cases detected end-to-end and visible. Real policy blocks the unsafe mock action. |
| 4 / 7–8 | Build structured features, three classifier baselines, ranked RCA, reliability decisions, Dataset v1 and Failure/RCA UI. | Aligned evaluator and policy outputs. Rules/Logistic Regression/XGBoost share held-out groups and RCA returns Top-3. Dataset membership and freeze require separate artifacts. |
| 5 / 9–10 | Controlled security benchmark, known-good baseline and candidates, regression harness and GitHub Actions gate. | Classifier and decision interfaces plus versioned benchmark scenarios. Detector precision/recall/F1/FPR are measurable. Seeded regressions reproducibly yield REVIEW/BLOCK and the gate and UI agree. |
| 6 / 11–12 | Complete seven-screen integration, finalize dataset and review subset, implement review/audit/RBAC and freeze the MVP. | **Week 12:** both main demo scenarios run end-to-end with no backend edits or manual DB intervention. Pin app/model/prompt/retriever/corpus/index, tools, dataset, scenarios and evaluation versions. |
| 7 / 13–14 | Run RQ1–RQ4, five ablations, error analysis and integration/performance checks. | Frozen MVP and held-out inputs. **Research gate:** each RQ has methods, metrics and defensible evidence. Record mixed or negative results and any versioned reruns. |
| 8 / 15–16 | Final system, documentation, operations/defense runbook, research report, slides and backup recording/artifacts. | **Defense gate:** one-command deployment and repeatable 8–12 minute walkthrough in two clean-state rehearsals. Complete S8-07 and final S8-08 gap audit. |

Critical path: taxonomy and trace contract → instrumented applications and policy boundary → verified vertical slice → versioned, independently labelled failure cases → evaluators and data split → classification, RCA and reliability decisions → dashboard/release gate → frozen MVP → held-out experiments → defense. Deferred work cannot displace the critical path.

## Task map by workstream

| Sprint | Nour · apps | Mohab · platform | Ahmed · reliability | Mohamed · governance | Alaa · MLOps | Malak · UX/DevOps |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | S1-01 app contracts | S1-02 schema/interfaces | S1-03 taxonomy and evaluator contracts | S1-04 policy evidence | S1-05 dataset/experiment requirements | S1-06 reviewer journeys |
| 2 | S2-01 both vertical slices | S2-02 SDK, ingestion and trace APIs | S2-03 evaluator readiness | S2-04 approval pre-tool service | S2-05 provenance | S2-06 live Trace Explorer |
| 3 | S3-01 failure injection | S3-04 persisted evaluator/policy evidence | S3-02 core evaluators | S3-03 real policy integration | S3-05 dataset generation | S3-06 Trace Detail/RAG diagnostics |
| 4 | S4-06 app evidence integration | S4-03 orchestration and export | S4-01 features/classifiers/RCA | S4-02 reliability decisions | S4-04 Dataset v1/splits and tracking | S4-05 Failure/RCA and graph |
| 5 | S5-02 application benchmark cases and candidates | S5-05 provenance and gate API | S5-01 benchmark/evaluator | S5-04 gate decisions | S5-03 baseline registry, runner and Actions gate | S5-06 Release Quality Gate |
| 6 | S6-06 app hardening/freeze | S6-03 backend and seven-screen APIs | S6-05 evaluator/classifier/RCA freeze | S6-01 human review, audit and RBAC | S6-04 final dataset and reviewed subset | S6-02 Overview, Applications and integrated UI |
| 7 | S7-05 app reruns/error analysis | S7-04 research data integrity | S7-01 RQ1–RQ3/ablations | S7-03 governance hardening | S7-02 RQ4/statistics | S7-06 accessibility and edge states |
| 8 | S8-01 app documentation/demo | S8-02 platform/deployment runbook | S8-03 research narrative | S8-04 governance documentation/demo | S8-05 reproducibility and slides | S8-06 UI documentation/screens |

Malak owns S1-07–S7-07 and S8-08 gap audits. All six share S4-08 cumulative alignment and S8-07 final rehearsal. The 12-epic map in P09 covers reference apps, trace platform, evaluators, classification/RCA, datasets/reproducibility, governance, security benchmark, dashboard, release gate, MVP freeze, research, and deployment/defense. Preserve those IDs where applicable. The Master Task Table's 58 sprint-level tasks and referenced 146 weekly workbook rows use different levels of detail.

## Nour's week-by-week track

| Week | Priority in personal roadmap | Planned app deliverable and evidence |
| --- | --- | --- |
| 1 | Critical | App state/tool and RAG contracts, version identities and failure-coverage matrix. Map every step to a trace evidence requirement. |
| 2 | Critical | Offline mock Procurement, initial curated RAG index, happy paths, and one pinned manually authored proof trace per app. |
| 3 | Critical | Procurement journey through a valid mock completion and an independently blocked bypass. Instrument and integrate the app-side policy hook, subject to OD-06. |
| 4 | Critical | Grounded RAG plus abstention through ingestion/DB/UI. Demonstrate both apps in a single environment. |
| 5 | Critical | Versioned S3-01 core cases: approval bypass, invalid arguments, retrieval failure and unsupported completion, plus paired controls. Preserve independent case labels and causes. |
| 6 | Critical | Connect core evaluators and all three procurement policies with stored evidence. The personal roadmap also lists extra recipes by this point. Keep the team-plan dependencies and OD-08 review explicit. |
| 7 | Critical | Emit leakage-safe, versioned scenario execution with immutable grouping metadata. Proposed extra S4-06 recipes would need dated approval and an S3-03 supplier fixture. |
| 8 | Critical | Validate selected app evidence against classifier features, RCA links, policy and reliability decisions. Fix missing evidence at its producer. |
| 9 | Critical | Prepare controlled security cases and benign counterparts across relevant apps, with independently recorded expectations. |
| 10 | Critical | Supply exact baseline/candidate configuration IDs for the seeded procurement and retrieval changes and repeatable invocations. |
| 11 | Critical | Verify ordering, references, evidence and app behavior in clean-environment integration. Supply representative UI traces. |
| 12 | Critical | Pin and freeze app and scenario versions, support final data generation and run clean Compose for the two main demos. |
| 13 | Important | Support reproducible held-out app runs and ablations with versioned configurations and preserved label blindness. |
| 14 | Important | Support validation, latency/token/trace overhead evidence and error analysis. Log discovered app-side limitations. |
| 15 | Important | Complete app architecture, tool/state, RAG, scenario and demo documentation and rehearse Nour's contribution. |
| 16 | Critical | Tag validated demo configurations, rehearse from clean state, preserve backup data/recording and close critical defects. |

## Evidence to carry into the first development session

1. **S1-01:** Nour's owner documentation is published on dev via PR #27. Confirm current specialist dispositions and exact-revision sign-offs. The joint freeze is still open.
2. **Week 2 app subset:** PR #29 and the closeout support local mocks and manual proof validation, including prior pinned test results. Provider G01, runtime canonical traces and live integration are distinct acceptance items.
3. **S1-05:** PR #50 is merged to dev. Keep MRR@3, exact outcome vocabulary ownership, the 70/15/15 group split design, Dataset v1 proposed membership and the JSON fallback. The two-trace pilot from PR #46 is fixture-backed.
4. **S2-02 / S2-06:** the checked-in migration, prototype SDK and schema draft enable contract work. Live FastAPI and shared PostgreSQL remain unverified. The dashboard client from PR #47 does not establish the Week-4 full slice.
5. **Before scheduling additional recipes or UI work:** read the six pending plan rows, verify affected cards and capacity, and wait for the scoped Nour decision on any plan amendment. [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md)

## Definition of done and current priority

Use the exact P09 card, [task registry](../development/TASK_REGISTRY.md), owner evidence and approved version for each closure. Link the authorized requirement and acceptance evidence, verify normal and controlled failure paths in the required environment, record commands/checks and limitations, confirm dependent owners' exact-revision disposition and attach reproducible output. Keep independent owner closeout, runtime proof, Dataset v1 freeze and protected release acceptance visible in [progress](../development/PROGRESS.md). Prioritize confirming the Week-4 integration preconditions with Nour, Mohab, Mohamed and Malak. The November environment priority list is preserved as historical evidence; current Git/CI findings and open plan decisions qualify its follow-ups. Preserve named phase gates and explicit dependency assumptions.
