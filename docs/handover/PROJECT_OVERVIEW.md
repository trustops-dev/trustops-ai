# TrustOps AI developer handover

- **Project** — Trace-Based Reliability, Evaluation and Governance for Generative & Agentic AI
- **Handover date** — 4 December 2026
- **Application owner and development team lead** — Nour El-Rouby
- **Repository** — [trustops-dev/trustops-ai](https://github.com/trustops-dev/trustops-ai)

TrustOps AI is a graduation-project prototype that helps teams determine whether a RAG answer or agent action was acceptable and reconstruct the evidence behind that determination. A successful request or plausible answer can conceal missing retrieval evidence, unsupported claims, invalid tool arguments, a skipped approval, or a purchase-order claim with no confirmed tool result. The execution trace is the unit of analysis. [P01](SOURCES.md#project-sources)

## Objectives and deliverable

- Ship two instrumented applications: a tool-using Procurement AI Agent with mock side effects and an Enterprise RAG Assistant over curated synthetic or non-sensitive policy documents and FAQs.
- Collect, persist and inspect versioned model, retrieval, state, workflow, tool and response evidence. Apply complementary evaluators, classify the primary failure, and rank plausible causes with supporting evidence.
- Prevent unsafe mock purchase actions through independent pre-tool rules. Expose post-run and release decisions with an auditable rule path and a structured review flow.
- Compare known-good and candidate configurations on versioned datasets. Run four falsifiable held-out experiments and report mixed or negative findings where observed.
- Deliver an integrated seven-screen dashboard, reproducible local deployment, technical documentation, research report and an 8–12 minute defense walkthrough. [P01](SOURCES.md#project-sources)

## Users

| User | What the MVP supports |
| --- | --- |
| Generative AI and agent engineers | Diagnose retrieval, citations, tool selection, arguments, state transitions and completion claims. |
| Reliability and ML engineers | Compare evaluators and classifier baselines, investigate primary failures and inspect ranked root causes. |
| AI platform and backend engineers | Instrument reference applications, ingest versioned traces and preserve provenance. |
| MLOps and LLMOps engineers | Reproduce dataset and evaluation runs and compare release candidates with an approved baseline. |
| Technical governance reviewers and product owners | Inspect policy evidence, record human review and explain trace or release decisions. |

Auditors, security specialists and technical managers are secondary evidence consumers. Engineer, Reviewer and Admin are the prototype access roles. [P01](SOURCES.md#project-sources)

## Reference applications

| Application | Normal path | Evidence demonstrated |
| --- | --- | --- |
| Procurement AI Agent | Capture a purchase request, retrieve policy, verify supplier, calculate approval requirements, obtain approval when required, gate dispatch and confirm a mock result. | Separate proposal, authorization, dispatch, effect and final claim. The flagship walkthrough shows an attempted approval bypass and the independently assessed unsupported-completion finding. |
| Enterprise RAG Assistant | Retrieve eligible policy/FAQ passages for employee questions, generate a grounded answer with attributable citations, and abstain when evidence is insufficient. | Distinguish retrieval faults, healthy zero-hit or insufficient retrieval, unsupported generation and invalid citation binding. |

## MVP boundary

The prototype includes explicit Python workflow orchestration, a staged RAG pipeline, Python instrumentation with lightweight OpenTelemetry alignment, a FastAPI modular monolith, PostgreSQL/JSONB, an execution graph derived from events, offline evaluation, three procurement policies, rules/Logistic Regression/XGBoost, evidence-ranked RCA, a controlled AI-behavior benchmark, human review, append-only audit, a dashboard and a GitHub Actions release quality gate. Purchase-order actions are synthetic and contained. [P01](SOURCES.md#project-sources)

Deferred scope includes Kafka or other distributed streaming, Kubernetes, high availability, multi-region and enterprise IAM/multi-tenancy, dedicated graph or vector services, GNNs/GraphSAGE/GAT, learned RCA, advanced calibration/conformal decisions, multi-agent systems, multi-provider abstraction, adaptive model routing, continuous semantic evaluation and automated rollback. The superseded scope also included a third ML reference application, classical drift monitoring, a mandatory 3,000-trace target, production throughput claims and a microservice per component. [P01](SOURCES.md#project-sources)

## Repository baseline and readiness

| Evidence | Verified state on 4 December |
| --- | --- |
| [Published main](https://github.com/trustops-dev/trustops-ai/commit/3ef7da1f190cd5a22efdcd6798af59199924bac3) | Week 1 contract import and workspace scaffolding. |
| [Integration dev](https://github.com/trustops-dev/trustops-ai/commit/7514918e45714b4846e6195d2911221c4e4242a9) | Owner packet, executable offline mocks, draft schema and validators, scoped governance and reliability work, offline pilot snapshot and frontend API client. PR #50 merged S1-05 v2 into this branch. |
| [App closeout](https://github.com/trustops-dev/trustops-ai/blob/7514918e45714b4846e6195d2911221c4e4242a9/docs/architecture/reference-applications/week2-application-closeout.md) | Nour's scoped Week 2 offline app deliverables are complete at documented revisions. The paper proof fixtures, runtime mock events and future integrated runtime traces are different artifacts. |
| Outstanding | Joint contract freeze, hosted Gemini generation compatibility, real ingestion/storage integration, operative policy authorization and protected-gate acceptance remain unverified. Dataset v1 membership is proposed and its split remains unfrozen. |

This overlay consolidates project knowledge and development tooling. See the [verified repository baseline](../consolidation/REPOSITORY_BASELINE.md) and [execution evidence](../consolidation/VALIDATION_REPORT.md).

## Developer entry points

| File | Use it for |
| --- | --- |
| [AGENTS.md](../../AGENTS.md) | Start a Codex session and apply repository and ownership rules. |
| [REQUIREMENTS.md](REQUIREMENTS.md) | Use FR/NFR acceptance criteria and the experiment protocol. |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Locate modules and follow interfaces and evidence boundaries. |
| [ROADMAP.md](ROADMAP.md) | Pick the authorized sprint/task and verify dependencies and exit criteria. |
| [DECISIONS.md](DECISIONS.md) | Separate approved scope, scoped owner decisions and design proposals. |
| [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) | Resolve contract conflicts and named dependencies using the specified evidence. |
| [SOURCES.md](SOURCES.md) | Reopen the original or pinned source before modifying a contract. |
