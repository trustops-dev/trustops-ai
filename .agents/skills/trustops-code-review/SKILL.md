---
name: trustops-code-review
description: Review a TrustOps diff, PR, or architecture approval boundary before integration.
---

# Trustops Code Review

Inputs include base/head SHAs, task and acceptance criteria, owning paths, tests and relevant decision evidence.

## Workflow

1. Review the merge-base diff and the code paths that actually invoke it. Inspect schema compatibility and existing callers.
2. Check for regressions, unsafe dispatch or source disclosure, data-projection leaks, stale/unknown evidence, and unsupported decisions.
3. Compare CI and local evidence for the same revision. Check claimed approval and dependency status against sources.

## Output and completion

Return findings by severity with file/path evidence and outstanding validation. Finish after affected boundaries and hosted evidence limits are accounted for.
