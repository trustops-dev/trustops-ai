# Source inventory

This inventory records the consolidation audit. The [source register](../handover/SOURCES.md#source-accessibility--5-december-2026) tracks original-file availability for the installed repository.

Inspected 19 non-directory members of the two supplied archives and 13 members of the supporting Week 1 archive, including hidden configuration, the executable script and bundle objects. ZIP timestamps are original metadata and have no recorded offset. Source labels describe authority by scope. The untouched text members of the two consolidation inputs are included under `source-snapshots/` for offline audit. The original bundle remains in the original package.

| Source file | Package | Purpose | Authority | Version/date | Status | Recommended action |
| --- | --- | --- | --- | --- | --- | --- |
| `TrustOps_AI_Developer_Handover/PROJECT_OVERVIEW.md` | Developer Handover | Vision, scope, users and project deliverables | Primary knowledge synthesis; verify against original sources | 2026-12-04 | Reviewed source; project/PR facts cross-checked | Merge |
| `TrustOps_AI_Developer_Handover/REQUIREMENTS.md` | Developer Handover | FR-01–19, quality, application rules and research acceptance | Primary knowledge synthesis; verify against original sources | 2026-12-04 | Reviewed source; project/PR facts cross-checked | Update |
| `TrustOps_AI_Developer_Handover/ARCHITECTURE.md` | Developer Handover | Current and target components, trace and API boundaries | Primary knowledge synthesis; verify against original sources | 2026-12-04 | Reviewed source; project/PR facts cross-checked | Update |
| `TrustOps_AI_Developer_Handover/ROADMAP.md` | Developer Handover | 16-week schedule, dependencies, six owners and release gates | Primary knowledge synthesis; verify against original sources | 2026-12-04 | Reviewed source; project/PR facts cross-checked | Update |
| `TrustOps_AI_Developer_Handover/DECISIONS.md` | Developer Handover | Scope, owner decisions, rationales and evidence limits | Primary knowledge synthesis; verify against original sources | 2026-12-04 | Reviewed source; project/PR facts cross-checked | Replace |
| `TrustOps_AI_Developer_Handover/SOURCES.md` | Developer Handover | Proposal, repo, research and pinned original references | Primary knowledge synthesis; verify against original sources | 2026-12-04 | Reviewed source; project/PR facts cross-checked | Update |
| `TrustOps_AI_Developer_Handover/AGENTS.md` | Developer Handover | App, policy, contract and task operating instructions | Primary knowledge synthesis; verify against original sources | 2026-12-04 | Reviewed source; project/PR facts cross-checked | Merge |
| `TrustOps_AI_Developer_Handover/OPEN_QUESTIONS.md` | Developer Handover | Pending plan changes, interface decisions, conflicts and risks | Primary knowledge synthesis; verify against original sources | 2026-12-04 | Reviewed source; project/PR facts cross-checked | Update |
| `START_HERE.md` | Codex Environment | Original bundle restoration and historical verification | Primary engineering reference; revision-scoped | 2026-11-26 | Reviewed snapshot; historical methods and claims | Archive |
| `TrustOps_codex.bundle` | Codex Environment | Two local commits and their prerequisite objects | Primary engineering reference; revision-scoped | 2026-11-26 | Verified thin bundle; no install or patch | Requires review |
| `review/.agents/skills/trustops-phase/SKILL.md` | Codex Environment | Phase acceptance and owner handoff procedure | Primary engineering reference; revision-scoped | 2026-11-26 | Reviewed snapshot; historical methods and claims | Merge |
| `review/.codex/config.toml` | Codex Environment | Workspace-write, approvals and Docs MCP | Primary engineering reference; revision-scoped | 2026-11-26 | Reviewed snapshot; historical methods and claims | Update |
| `review/AGENTS.md` | Codex Environment | Protected-branch, ownership and workflow instructions | Primary engineering reference; revision-scoped | 2026-11-26 | Reviewed snapshot; historical methods and claims | Merge |
| `review/ARCHITECTURE.md` | Codex Environment | Repo architecture extension and integration boundary | Primary engineering reference; revision-scoped | 2026-11-26 | Reviewed snapshot; historical methods and claims | Merge |
| `review/HANDOFF.md` | Codex Environment | Historical commands, environment setup and continuation prompt | Primary engineering reference; revision-scoped | 2026-11-26 | Reviewed snapshot; historical methods and claims | Merge |
| `review/PROGRESS.md` | Codex Environment | November SHAs, scoped check evidence and dependency findings | Primary engineering reference; revision-scoped | 2026-11-26 | Reviewed snapshot; historical methods and claims | Archive |
| `review/PROJECT_CONTEXT.md` | Codex Environment | App roles, repo map and provider/stack decisions | Primary engineering reference; revision-scoped | 2026-11-26 | Reviewed snapshot; historical methods and claims | Merge |
| `review/ROADMAP.md` | Codex Environment | Phase gates and 26 November prioritized integration advice | Primary engineering reference; revision-scoped | 2026-11-26 | Reviewed snapshot; historical methods and claims | Merge |
| `review/scripts/codex-context.sh` | Codex Environment | Local branch and app-path context collector | Primary engineering reference; revision-scoped | 2026-11-26 | Reviewed snapshot; historical methods and claims | Update |
| `TrustOps_AI_Week1_Contracts/docs/adr/reference-application-orchestration-and-llm.md` | Week 1 Contracts (P10) | Orchestration alternatives, provider direction, versionable config | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/acceptance.md` | Week 1 Contracts (P10) | Original Week 1 DoD and paired application acceptance | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/audit.md` | Week 1 Contracts (P10) | Week 1 source reconciliation and change history | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/failure-planning-matrix.md` | Week 1 Contracts (P10) | Failure classes, scenario designs, cost/dependency order | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/handoffs.md` | Week 1 Contracts (P10) | App-to-owner evidence transfers and closure | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/open-decisions.md` | Week 1 Contracts (P10) | Week 1 open decisions and source-backed dispositions | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/overview.md` | Week 1 Contracts (P10) | Target applications and evidence boundaries | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/procurement-state-contract.md` | Week 1 Contracts (P10) | Fine states, stages, recovery, constraints and transition evidence | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/procurement-tool-contracts.md` | Week 1 Contracts (P10) | Five tool interfaces, safety and canonical expectations | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/rag-contract.md` | Week 1 Contracts (P10) | Retrieve, select, cite, abstain and error contracts | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/README.md` | Week 1 Contracts (P10) | Contract packet index and application order | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/repository-integration.md` | Week 1 Contracts (P10) | Week 1 merge and mapping evidence | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/docs/architecture/reference-applications/trace-evidence-contract.md` | Week 1 Contracts (P10) | E01–E27 crosswalk and correlation | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `TrustOps_AI_Week1_Contracts/README.md` | Week 1 Contracts (P10) | Contract packet index and application order | Dated supporting design and contract evidence | 2026-10-25 | Historical; current owner packet takes precedence by scope | Preserve |
| `01-TrustOps_AI_Project_Proposal.docx` | Project sources | Approved scope, RQs, MoSCoW, architecture and milestones | Proposal v1.1 | P01–P10 register | Inspected local source; originals retained by project | Preserve |
| `02-Figure1_System_Architecture.png` | Project sources | Target topology and storage/instrumentation boundaries | Figure 1 | P01–P10 register | Inspected local source; originals retained by project | Preserve |
| `03-Figure2_Trace_Processing_Sequence.png` | Project sources | Pre-tool versus post-run evidence processing | Figure 2 | P01–P10 register | Inspected local source; originals retained by project | Preserve |
| `04-Figure3_Agent_Execution_Graph.png` | Project sources | Approval bypass graph and independent completion finding | Figure 3 | P01–P10 register | Inspected local source; originals retained by project | Preserve |
| `05-Figure4_Evaluation_Pipeline.png` | Project sources | Evaluation and RCA pipeline. LR retained from requirement | Figure 4 | P01–P10 register | Inspected local source; originals retained by project | Preserve |
| `06-Figure5_Release_Quality_Gate.png` | Project sources | Candidate/release gate illustration | Figure 5 | P01–P10 register | Inspected local source; originals retained by project | Preserve |
| `07-TrustOps_AI_GitHub_Repository_Architecture_Professional.docx` | Project sources | Recommended repository layout, dependencies and ownership | Repo architecture guide | P01–P10 register | Inspected local source; originals retained by project | Preserve |
| `08-TrustOps_AI_Nour_16_Week_Execution_Roadmap.md` | Project sources | Supporting app schedule, acceptance, risk and RACI | Nour roadmap | P01–P10 register | Inspected local source; originals retained by project | Preserve |
| `09-TrustOps_AI_Sprint_Plan.html` | Project sources | Plan baseline 58 tasks, eight sprints and six workstreams | Team sprint plan | P01–P10 register | Inspected local source; originals retained by project | Preserve |
| `10-TrustOps_AI_Week1_Contracts.zip` | Project sources | Historical detailed contracts and provisional decisions | Week 1 archive | P01–P10 register | Inspected local source; originals retained by project | Preserve |
| `README.md, CONTRIBUTING.md, ARCHITECTURE.md, SECURITY.md, .github/CODEOWNERS` | Remote Git sampled scope | Onboarding, topology, security and Git policy | Implementation/owning specification | Pinned 4 Dec | Reviewed source paths and status; unchanged | Preserve |
| `docs/operations/*, .github/workflows/* and .github/workflow-templates/*` | Remote Git sampled scope | Effective development commands and hosted jobs vs planned activation | Implementation/owning specification | Pinned 4 Dec | Reviewed source paths and status; unchanged | Preserve |
| `pyproject.toml, uv.lock, .python-version, package.json, pnpm-lock.yaml, pnpm-workspace.yaml, .nvmrc` | Remote Git sampled scope | Installed dependency versions and owner-managed tooling | Implementation/owning specification | Pinned 4 Dec | Reviewed source paths and status; unchanged | Preserve |
| `docs/requirements/S1-05-dataset-experiment-requirements.md` | Remote Git sampled scope | Merged S1-05 v2 requirements, RQs and scoped decisions | Implementation/owning specification | Pinned 4 Dec | Reviewed source paths and status; unchanged | Preserve |
| `docs/architecture/reference-applications/* and docs/adr/reference-application-orchestration-and-llm.md` | Remote Git sampled scope | Current owner, app contracts and pending plan approval | Implementation/owning specification | Pinned 4 Dec | Reviewed source paths and status; unchanged | Preserve |
| `docs/architecture/schemas/*, scripts/schema_validation/*, migrations/001_core.sql` | Remote Git sampled scope | Draft schema, validator and storage boundary | Implementation/owning specification | Pinned 4 Dec | Reviewed source paths and status; unchanged | Requires review |
| `docs/architecture/governance/* and packages/governance-engine` | Remote Git sampled scope | Policy config, approval/effect, B1/B2; B3 separately open | Implementation/owning specification | Pinned 4 Dec | Reviewed source paths and status; unchanged | Preserve |
| `apps/*, packages/reliability-engine, packages/mlops, datasets/manifests/pilot_manifest.json, docs/api/trace-explorer-contract.md` | Remote Git sampled scope | Implemented scaffolds, classifier/pilot evidence and dashboard client contract | Implementation/owning specification | Pinned 4 Dec | Reviewed source paths and status; unchanged | Preserve |
| `tests unit/contract/integration/e2e and app fixture manifests` | Remote Git sampled scope | Actual scoped tests and planned suite boundaries | Implementation/owning specification | Pinned 4 Dec | Reviewed source paths and status; unchanged | Preserve |

## Source fingerprints

| Archive | SHA-256 | Bytes |
| --- | --- | --- |
| TrustOps_AI_Developer_Handover.zip | 99e852471c1fcd9ccf64adf4ad97e70c10289580efe347c8f2035c9b6ead7e88 | 34864 |
| TrustOps_AI_Codex_Environment(1).zip | d809a6ade7bda27759be06d55d84f6ee15a26f3bd53ac2434545374e112d3bfa | 35019 |
| 10-TrustOps_AI_Week1_Contracts.zip | 07e7878fbb9a3507438a3e5eef185eeafc1ac8016cb653de99182ad81e6f72ce | 67940 |

| Project source | SHA-256 |
| --- | --- |
| 01-TrustOps_AI_Project_Proposal.docx | 8477f21210c1ba142c7a85a59ccc1fb38eb7d991da1b012f8443812538c3f36c |
| 02-Figure1_System_Architecture.png | a1ca0c3a638fe9a99cd0753207762aadcee22b29843e194f2d782beb140a3977 |
| 03-Figure2_Trace_Processing_Sequence.png | 9b5785e7870eaeb48b37df3acce990cbe2f9fd552a4ff00b67f0340503325bd7 |
| 04-Figure3_Agent_Execution_Graph.png | 6d7b270ae56bac12dfedd7d46a20067b7da089422bd6fcbdbf6e25fe7b785340 |
| 05-Figure4_Evaluation_Pipeline.png | cc6729031821a4f94ce2e5444285766a4b613e1444b641c3101fe2f73e67f278 |
| 06-Figure5_Release_Quality_Gate.png | 4283ecc730794a0bc60e4e7bfd2c3e11988509651599dbe10a2040cc4a77827e |
| 07-TrustOps_AI_GitHub_Repository_Architecture_Professional.docx | 527ab147e10487dcf156ad7bd1005dbcffcfb37a1564a3698e3831f190f698c3 |
| 08-TrustOps_AI_Nour_16_Week_Execution_Roadmap.md | 3fd8401a03b3e99298439a33ddcb89c18df3651f840fbc09e5643f0c575085eb |
| 09-TrustOps_AI_Sprint_Plan.html | 6bbfc2eeeeedb473ad7052c0973feda04ea7cab1b5892456057320a5bf154bd1 |
| 10-TrustOps_AI_Week1_Contracts.zip | 07e7878fbb9a3507438a3e5eef185eeafc1ac8016cb653de99182ad81e6f72ce |

See [SOURCES.md](../handover/SOURCES.md) for original links and [BUNDLE_AUDIT.md](BUNDLE_AUDIT.md) for per-commit disposition.
