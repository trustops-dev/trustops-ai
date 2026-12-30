---
name: trustops-testing
description: Select and run TrustOps checks for changes to apps, contracts, data, governance or the dashboard.
---

# Trustops Testing

Inputs include exact target revision, changed surface, acceptance criteria and repository testing/operations guide.

## Workflow

1. Confirm the actual command and pinned dependencies. Exercise the changed normal path and a paired negative or control path.
2. Run applicable lint, formatting, types, unit/contract, integration or browser checks using real entry points. Distinguish offline, fixture, stub and live modes.
3. Verify trace/schema pins and versioned output. For experiments, check provenance and leakage with the experiment skill.

## Output and completion

Record exact commands, counts, outcomes, skipped cases and environment. Finish when each applicable check was run or has an explicit blocker.
