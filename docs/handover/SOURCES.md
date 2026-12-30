# TrustOps AI source register

Source keys P, G and R are used across the handover. The consolidation sources are dated 4 December 2026. Accessibility was reviewed on 5 December 2026. Use the proposal for approved scope, dated decision records for amendments, the exact Git revision for implementation facts, and the original sprint plan for task IDs. Preserve disagreements until their owners reconcile them.

## Project sources

| Key | Original file or record | Use |
| --- | --- | --- |
| P01 | `TrustOps_AI_Project_Proposal.docx`, v1.1 | Approved scope and terminology, FR-01–FR-19, NFRs, architecture, evaluation, policies, research, roles/RACI, milestones, deliverables, tests, risks and Appendix A scope dispositions. SHA-256 `8477f21210c1ba142c7a85a59ccc1fb38eb7d991da1b012f8443812538c3f36c`. |
| P02 | `Figure1_System_Architecture.png` | Target modular monolith, stores, runner, dashboard and optional OTel collector. |
| P03 | `Figure2_Trace_Processing_Sequence.png` | Synchronous pre-tool authorization and post-run analysis sequence. |
| P04 | `Figure3_Agent_Execution_Graph.png` | Flagship approval-bypass attempt, pre-tool suppression and independent unsupported-completion evidence. |
| P05 | `Figure4_Evaluation_Pipeline.png` | Evaluator families, structured features, diagnosis and review. Read the classifier comparison from P01 §L and G03. |
| P06 | `Figure5_Release_Quality_Gate.png` | Same-dataset baseline/candidate gate and possible outcomes. |
| P07 | `TrustOps_AI_GitHub_Repository_Architecture_Professional.docx` (GPT Work original) | Recommended repo tree, owned packages, inward dependencies, tests and local infrastructure. Recommended paths are prospective. |
| P08 | `TrustOps_AI_Nour_16_Week_Execution_Roadmap.md` (GPT Work original) | Nour’s RACI, application sequencing, deliverables, owner handoffs, risk and demo criteria. |
| P09 | `TrustOps_AI_Sprint_Plan.html`, prepared 23 September 2026 | Milestone and task-level plan, all sprint cards, owners, Jira hierarchy, prerequisites, coverage and closeout checks. SHA-256 `6bbfc2eeeeedb473ad7052c0973feda04ea7cab1b5892456057320a5bf154bd1`. |
| P10 | `TrustOps_AI_Week1_Contracts.zip` | Week 1 archived ADR, app/trace/approval contracts, acceptance, owner handoffs, open decisions, audit, repository integration and versioned scenario proposal. For newer drafts use G04. |
| P11 | `TrustOps_AI_Graduation_Project_Documentation_Updated.docx` (GPT Work original), Chapters 1–3 | Academic problem framing, methodology, feasibility, related work, research gap and references. |
| P12 | Project instructions and prior discussions available in this project | Nour's scope, provider selection, authority confirmation and earlier Week 1/2 and PR #50 context. Use the pinned decision records below as the durable evidence for statuses. |

P09 references User Stories & Acceptance Criteria v2.1 (44 stories), an earlier 48-task backbone, the 146-row Jira workbook with dependency graph, and other team roadmaps. This package uses the available sprint plan's reconciliation and task rows. These referenced documents were unavailable as standalone sources in this pass. Prior discussion evidence is bounded to the project material and retrievable records. Approval or completion requires affirmative evidence in its owning artifact.

## Current integration references

The installation review revalidated main and dev through the GitHub connector and checked the pinned refs and paths against local Git objects. The links below use exact commits. Branch-relative links in AGENTS guidance are intended for future fresh checks.

| Key | Reference | What it establishes |
| --- | --- | --- |
| G01 | [Main commit](https://github.com/trustops-dev/trustops-ai/commit/3ef7da1f190cd5a22efdcd6798af59199924bac3), [CONTRIBUTING](https://github.com/trustops-dev/trustops-ai/blob/3ef7da1f190cd5a22efdcd6798af59199924bac3/CONTRIBUTING.md), [PR #12](https://github.com/trustops-dev/trustops-ai/pull/12) | Main baseline. Task branch / dev / main workflow, branch protection and owner review. |
| G02 | [Dev commit](https://github.com/trustops-dev/trustops-ai/commit/7514918e45714b4846e6195d2911221c4e4242a9), [PR #50](https://github.com/trustops-dev/trustops-ai/pull/50), [final PR head](https://github.com/trustops-dev/trustops-ai/commit/c4a3e8b7a17eeb0bc386227d3d785b25f0fc346a) | PR #50 merged into dev on 4 December. Final head removes stale enum-count wording after `0a7c951`. |
| G03 | [S1-05 requirements v2](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/docs/requirements/S1-05-dataset-experiment-requirements.md) | RQ metrics including RCA MRR@3, canonical vs derived outcome, feature projection, grouped ratio, proposed Dataset v1 membership, tracking fallback and GD-26. Separate dated subsections contain historical evidence. |
| G04 | [Application owner packet and contracts](https://github.com/trustops-dev/trustops-ai/tree/7514918e45714b4846e6195d2911221c4e4242a9/docs/architecture/reference-applications), [Provider ADR](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/docs/adr/reference-application-orchestration-and-llm.md), [PR #27](https://github.com/trustops-dev/trustops-ai/pull/27) | Current available owner-side app contracts, E01–E27, scenario plan, manual proof, prompt/corpus, quota/effective config and review history. |
| G05 | [Week 2 app closeout and reproductions](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/docs/architecture/reference-applications/week2-application-closeout.md), [PR #29](https://github.com/trustops-dev/trustops-ai/pull/29) | Pinned local proof paths and historical hosted checks. The two manually authored fixtures are in `tests/fixtures/traces/week2-v1/`. |
| G06 | [Governance contract and reviews](https://github.com/trustops-dev/trustops-ai/tree/7514918e45714b4846e6195d2911221c4e4242a9/docs/architecture/governance), [PR #28](https://github.com/trustops-dev/trustops-ai/pull/28) | Policy candidate/config, scoped OD-03/04/12/16 evidence, SA-03, EC-11 and GD dispositions. |
| G07 | [Trace Explorer dashboard-side API contract](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/docs/api/trace-explorer-contract.md), [PR #47](https://github.com/trustops-dev/trustops-ai/pull/47), [API tree](https://github.com/trustops-dev/trustops-ai/tree/7514918e45714b4846e6195d2911221c4e4242a9/apps/api) | Dashboard contract proposal and current limits of the backend implementation. |
| G08 | [Six internal plan decisions](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/docs/architecture/reference-applications/plan-approval-routing.md), [draft dispositions](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/docs/architecture/reference-applications/team-lead-plan-decision-draft.md) | Nour's confirmed authority and the six pending plan changes. |
| G09 | [Pilot manifest](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/datasets/manifests/pilot_manifest.json), [pilot builder guide](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/packages/mlops/src/trustops_mlops/datasets/README_pilot_snapshot.md), [PR #46](https://github.com/trustops-dev/trustops-ai/pull/46) | Fixture-backed WT1/WT4 pilot and its versioned local registry. |
| G10 | [Schema v1.18 manifest](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/docs/architecture/schemas/manifest_v1_18.json), [core migration](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/migrations/001_core.sql), [workflow templates](https://github.com/trustops-dev/trustops-ai/tree/7514918e45714b4846e6195d2911221c4e4242a9/.github/workflow-templates) | Canonical draft identity, checked-in SQL and proposed GitHub Actions integration. |
| G11 | [RAG contract](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/docs/architecture/reference-applications/rag-contract.md), [vector probe](https://github.com/trustops-dev/trustops-ai/tree/7514918e45714b4846e6195d2911221c4e4242a9/tools/rag_vector_probe) | Retrieval, citation and abstention design, candidate configuration and store verification boundary. |

## Original research and technical references

The proposal and academic report use these references for design and comparison. They do not establish TrustOps-specific results, production compatibility or regulatory certification.

| Key | Relevance | Reference |
| --- | --- | --- |
| R01 | Trace correlation and lightweight GenAI attributes. | [OpenTelemetry GenAI semantic conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/), [Sigelman et al., Dapper](https://research.google/pubs/dapper-a-large-scale-distributed-systems-tracing-infrastructure/) |
| R02 | RAG design and evaluation of retrieval and grounding. | [Lewis et al., RAG](https://arxiv.org/abs/2005.11401), [Es et al., RAGAS](https://aclanthology.org/2024.eacl-demo.16/) |
| R03 | Stateful tool use, trajectory evaluation and judge limitations. | [Yao et al., ReAct](https://arxiv.org/abs/2210.03629), [Liu et al., AgentBench](https://arxiv.org/abs/2308.03688), [Zheng et al., LLM-as-a-Judge](https://arxiv.org/abs/2306.05685) |
| R04 | Provider documentation for the user-selected model identity, checked 4 December. | [Google Gemini 3.8 Flash](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash) |
| R05 | Structured classification and related RCA literature. | [Chen and Guestrin, XGBoost](https://doi.org/10.1145/2939672.2939785), [Wu et al., MicroRCA](https://doi.org/10.1109/NOMS47738.2020.9110353) |
| R06 | Controlled AI-behavior benchmark framing and governance background. | [Greshake et al.](https://arxiv.org/abs/2302.12173), [Debenedetti et al., AgentDojo](https://arxiv.org/abs/2406.13352), [OWASP LLM01](https://genai.owasp.org/llmrisk/llm01-prompt-injection/), [NIST AI RMF](https://doi.org/10.6028/NIST.AI.100-1), [NIST GenAI Profile](https://doi.org/10.6028/NIST.AI.600-1) |
| R07 | Experiment tracking and CI/CD syntax background. | [MLflow GenAI](https://mlflow.org/docs/latest/genai/), [GitHub Actions workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax) |
| R08 | Tool comparison in the related-works chapter. | [LangSmith](https://docs.langchain.com/langsmith/evaluation-types), [Langfuse](https://langfuse.com/docs), [Phoenix](https://arize.com/docs/phoenix/), [DeepEval](https://deepeval.com/docs/metrics-introduction), [TruLens](https://www.trulens.org/docs/), [Weave](https://wandb.ai/site/weave) |
| R09 | Deferred graph, uncertainty and multi-agent literature. | [GraphSAGE](https://arxiv.org/abs/1706.02216), [GAT](https://arxiv.org/abs/1710.10903), [Angelopoulos and Bates](https://arxiv.org/abs/2107.07511), [MAST](https://arxiv.org/abs/2503.13657) |
| R10 | SDLC and Agile method background. | [IBM SDLC](https://www.ibm.com/think/topics/sdlc), [IBM RAD](https://www.ibm.com/think/topics/rapid-application-development), [Agile Manifesto principles](https://agilemanifesto.org/principles.html) |

## Consolidation inputs and official Codex references

| Key | Reference | Use |
| --- | --- | --- |
| H01 | `TrustOps_AI_Developer_Handover.zip` (GPT Work original) | Primary knowledge synthesis dated 4 December. |
| E01 | `TrustOps_AI_Codex_Environment(1).zip` (GPT Work original) | Primary engineering setup and historical evidence dated 26 November. |
| G12 | [Repository baseline and hosted checks](../consolidation/REPOSITORY_BASELINE.md), [bundle audit](../consolidation/BUNDLE_AUDIT.md) | Current remote and per-commit reconciliation performed during this consolidation. |
| C01 | [Configuration reference](https://developers.openai.com/codex/config-reference/), [schema](https://developers.openai.com/codex/config-schema.json) | TOML keys, option types and official schema. Use these references to verify the project config and the effective managed settings. |
| C02 | [AGENTS.md discovery](https://developers.openai.com/codex/guides/agents-md/), [skills](https://developers.openai.com/codex/skills/), [Docs MCP](https://developers.openai.com/learn/docs-mcp) | Root/nested instructions, repository skill discovery and public docs endpoint. |

Fingerprints and per-member dispositions are in [SOURCE_INVENTORY.md](../consolidation/SOURCE_INVENTORY.md). P11 and earlier references remain attributed as cited in H01.

## Source accessibility · 5 December 2026

Availability below is scoped to the installed checkout and commissioning review. Consult the owner and exact revision when requesting an original.

| Source keys | Access category | Evidence and recovery |
| --- | --- | --- |
| P01 | Missing or inaccessible | The approved proposal v1.1 was absent from the supplied overlay. [Requirements](REQUIREMENTS.md) and [traceability](TRACEABILITY_MATRIX.md) carry the synthesis. Recover the original and verify the fingerprint. |
| P02–P06 | Missing or inaccessible | The five figures were absent. [Handover architecture](ARCHITECTURE.md) summarizes their attributed intent. Recover originals at the proposal revision. |
| P07, P08, P11 | External integration · access unverified | GPT Work originals are identified by name. Team access was unverified. Recover the exact architecture and roadmap revisions and the academic source through approved sharing. |
| P09 | Missing or inaccessible | The original sprint-plan HTML was absent. The [task registry](../development/TASK_REGISTRY.md) carries the consolidated 58 IDs. Recover the HTML and verify its fingerprint. |
| P10 | Missing or inaccessible · successor in repository | The original ZIP was absent. G04 and G05 provide checked-in later contracts and scoped evidence. Recover the original for questions requiring the archived revision. |
| P12 | Missing or inaccessible · scoped evidence in repository | Original GPT Work instructions and discussions were outside the supplied overlay. G04, G06 and G08 provide durable evidence for recorded decisions. Recover approved excerpts for decisions grounded only in Work. |
| G01, G02 | GitHub | Live main and dev were checked through the repo connector. Pinned commits resolve in local Git. |
| G03–G11 | Repository and GitHub | Owning docs, code, manifests and fixtures are in the checkout. GitHub also has PR records and pinned blob or tree links. |
| G12 | Repository | The baseline and bundle audit are installed as dated evidence. |
| H01, E01 | Local machine only for extracted snapshots · external originals unverified | The 18 historical text snapshots are kept in the extracted bundle outside the repository. The two original ZIPs and the E01 Git bundle were absent. Recover through GPT Work or an approved archive when exact provenance is needed. |
| R01–R10 | External public sources | Published research and technical references are retained above. Provider and tooling links are time-sensitive. Verify the owning project decision before drawing compatibility conclusions. |
| C01, C02 | External public sources | Official OpenAI reference material for configuration, discovery and optional Docs MCP. |
| Stories v2.1, 48-task backbone, Jira workbook and dependencies, other team roadmaps | Missing or inaccessible | Referenced by the sprint plan and absent as standalone sources. Obtain the current originals from their owners. Preserve the 58 registered IDs and unresolved differences during reconciliation. |

## Recovery and storage

First recover P01, P09, current stories and acceptance criteria, and the Jira workbook or an owner-approved dependency export. Then recover the architecture and roadmap sources P07–P08 and decision excerpts from P12 that lack an equivalent in an owning record. Recover figures, academic material and historical archives as needed for provenance or academic review. Record title, version, date, source owner, approved link and fingerprint where available.

Keep reviewed instructions, requirements summaries, decision records and task traceability in the repository. Store confidential originals and private discussion excerpts in a team-managed document library with access for the relevant owners and reviewers. Verify versioned links under an ordinary teammate account. Keep credentials in approved secret storage. An unavailable entry stays documented until an authorized owner verifies its replacement.
