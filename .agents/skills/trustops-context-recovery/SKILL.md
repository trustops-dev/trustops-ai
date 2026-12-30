---
name: trustops-context-recovery
description: Rebuild TrustOps context when opening the repository, switching branches, or resuming after a gap.
---

# Trustops Context Recovery

Inputs include current checkout, requested task ID or scope, CONTEXT_INDEX.md and previous HANDOFF.md.

## Workflow

1. Inspect Git status, HEAD and applicable instructions. Use the context helper from SETUP_GUIDE.md if permitted, or use its read-only Git checks.
2. Verify the controlling revision when freshness matters. Check live dev for integration and main for release or promotion questions via read-only sources.
3. Read progress, the relevant roadmap row and the owning contract, then compare the handoff to the current SHA.

## Output and completion

Report base/head, owner, next authorized scope, unresolved dependencies and exact evidence. Finish when each fact has a local or remote observation or is explicitly unverified.
