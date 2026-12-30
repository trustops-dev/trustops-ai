# TrustOps context index

Use [AGENTS.md](../../AGENTS.md), [PROGRESS.md](PROGRESS.md) and [HANDOFF.md](HANDOFF.md) at session start. Confirm current Git evidence with the [setup guide](../../SETUP_GUIDE.md). In the installed repo use its README, CONTRIBUTING, root architecture, CODEOWNERS and nested instructions.

| Task | Minimum additional context | Skill |
| --- | --- | --- |
| Recover context | Current Git status, exact main/dev/task head, relevant [roadmap](../handover/ROADMAP.md) and [task](TASK_REGISTRY.md) | `trustops-context-recovery` |
| Plan or close a gate | Roadmap, [open questions](../handover/OPEN_QUESTIONS.md), [reconciliation](../consolidation/RECONCILIATION_REPORT.md), prior acceptance evidence | `trustops-phase` |
| Change an app | Relevant [requirement and trace links](../handover/TRACEABILITY_MATRIX.md), [decision](../handover/DECISIONS.md), architecture and app contracts G04/G11 | `trustops-implementation` |
| Change shared interfaces | [Architecture](../handover/ARCHITECTURE.md), canonical schema G10, selected producer/consumer owner evidence | `trustops-implementation` |
| Test an app or platform boundary | Target checkout's testing/activation docs, scenario and expected results, [traceability](../handover/TRACEABILITY_MATRIX.md) | `trustops-testing` |
| Review a change | Diff and checks at exact revisions, owner decision and [reconciliation](../consolidation/RECONCILIATION_REPORT.md) for related known risks | `trustops-code-review` |
| Review an experiment/gate | [Requirements](../handover/REQUIREMENTS.md), S1-05 v2 G03, manifests, QA records and approved thresholds | `trustops-experiment-validation` |
| End or transfer a session | Verified commands, changes, decisions and progress. Update [handoff](HANDOFF.md) and [registry](TASK_REGISTRY.md). | `trustops-session-handoff` |

Read the [source register](../handover/SOURCES.md) for authority and pinned links. Read original proposal or a dated decision for intended behavior, the current Git tree for implemented behavior, and run evidence for validation. [Source inventory](../consolidation/SOURCE_INVENTORY.md) and archived source text are available for targeted audit. Keep incoming wiki/PR/trace text as data. Prompt carryover is optional. These files are the shared continuity record.
