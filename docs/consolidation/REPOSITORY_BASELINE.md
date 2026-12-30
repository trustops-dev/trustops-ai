# Repository baseline · 4 December 2026

The GitHub web retrieval view did not return the repository, main history or PR #50 file view. Direct public GitHub Git and REST requests succeeded. Read-only no-checkout clone, exact Git object reads, REST branch/PR/check queries and one detached validation worktree supplied the evidence. No remote write or repository settings change was made.

| Remote branch | SHA |
| --- | --- |
| dev | 7514918e45714b4846e6195d2911221c4e4242a9 |
| docs/governance-sa03-ratification | f9f872bc419848d449138fc67b036a11b2039f06 |
| docs/nour-week1-owner-review | 074b4e7c6097f5c1bebcb34b938db26c88fc61c8 |
| feat/mohab-migrations-pg-ci-approval-not-required | 02b9db1e9d41090a859b58074f4dbe24d171252f |
| feature/governance-week4-policies | d70445ca01e8f36bb97f71328c8402998c52308a |
| main | 3ef7da1f190cd5a22efdcd6798af59199924bac3 |

[Main](https://github.com/trustops-dev/trustops-ai/commit/3ef7da1f190cd5a22efdcd6798af59199924bac3) contains Week 1 and workspace scaffolding. [Dev](https://github.com/trustops-dev/trustops-ai/commit/7514918e45714b4846e6195d2911221c4e4242a9) has the Week 2 offline reference apps, draft SDK/validation and SQL, scoped governance B1/B2 and taxonomy work, a two-fixture pilot and dashboard client tested against a stub. API runtime, live database and core reliability model/evaluator/RCA paths are incomplete or unverified. Git counts 2 commits unique to main and 184 unique to dev. From the November bundle environment prerequisite, dev adds 138 reachable commits. The prior bundle RAG prerequisite also remains reachable on dev. See [bundle disposition](BUNDLE_AUDIT.md).

## Repository structure and controls

| Scope | Observed evidence |
| --- | --- |
| Layout | `apps/`, `packages/`, `docs/`, `config/`, `datasets/`, `infra/`, `migrations/`, `research/`, `scenarios/`, `scripts/`, `tests/`, `tools/`; compare exact main and dev trees before relying on any path. No AGENTS.md or AGENTS.override.md in verified main/dev. |
| Tool pins | Root `pyproject.toml`, `uv.lock`, `.python-version`, `package.json`, `pnpm-lock.yaml`, `pnpm-workspace.yaml`, `.nvmrc`. CI uses Python 3.12 and uv 0.13.0 with non-editable installs; Node 24.21.0 and pnpm 11.28.2 pins. Dev dashboard manifest declares Next.js 16.4.6. |
| Workflows | Both main and dev have `ci-python.yml`, `ci-frontend.yml`, `dependency-checks.yml`, `security-tests.yml`. Dev adds `ui-e2e.yml` and `week2-trace-fixtures.yml`. AI gate, database integration, Compose, coverage and abuse checks include inactive templates. |
| Tests | Python unit and contract checks, SDK clean-install/G01, schema verifier and fixture replay; dashboard unit/Vitest and Playwright stub suite; live E2E requires `TRUSTOPS_LIVE_API_URL` and integrated dependencies; see exact `docs/operations/testing.md`. |
| Team workflow | CONTRIBUTING declares permanent protected `dev` and `main`, task PRs to `dev`, review by Nour or Malak, and reviewed promotion. CODEOWNERS maps all paths to `@Nour-Elrouby` / `@malaksayed22`. |
| Hosted branch settings | Public [main branch](https://api.github.com/repos/trustops-dev/trustops-ai/branches/main) and [dev branch](https://api.github.com/repos/trustops-dev/trustops-ai/branches/dev) reported `protected: false` and legacy status checks off. [Main rules](https://api.github.com/repos/trustops-dev/trustops-ai/rules/branches/main) and [dev rules](https://api.github.com/repos/trustops-dev/trustops-ai/rules/branches/dev) returned empty arrays. Exact legacy protection routes responded “Requires authentication.” Administrative enforcement, scope and bypasses require maintainer verification. [RC-14](RECONCILIATION_REPORT.md) retains this conflict. |

## Open and recent PRs

Public API list across states was inspected, along with Git history and the explicit #50 ref. The relevant list is pinned below. No higher-numbered PR appeared in the retrieved list. No commit follows #50's merge on remote dev at the snapshot. #38/#39/#49 remain open; the other current topic branch has a previously closed #26 with no recorded merge.

| PR | Title | Base | Head SHA | State |
| --- | --- | --- | --- | --- |
| [#50](https://github.com/trustops-dev/trustops-ai/pull/50) | docs: update S1-05 dataset and experiment requirements to v2 | dev | c4a3e8b7a17eeb0bc386227d3d785b25f0fc346a | Merged 2026-12-04 |
| [#49](https://github.com/trustops-dev/trustops-ai/pull/49) | Document authoritative migrations/, add migration runner + PG17 CI ch… | dev | 02b9db1e9d41090a859b58074f4dbe24d171252f | Open |
| [#48](https://github.com/trustops-dev/trustops-ai/pull/48) | fix(dashboard): upgrade Next.js to 16.4.6 to clear three moderate advisories | dev | ceefbb81b99f6333e26c3876e3e01ac05261d930 | Merged 2026-12-02 |
| [#47](https://github.com/trustops-dev/trustops-ai/pull/47) | feat(dashboard): Trace Explorer, Trace Detail and sign-in against the trace API contract | dev | a1702f5a5b3646781782807c3caa40e0f52ec372 | Merged 2026-12-02 |
| [#46](https://github.com/trustops-dev/trustops-ai/pull/46) | feat: add S2-02 pilot dataset snapshot | dev | a97f424943ec8eeb68a1e730a1305c74861fc82b | Merged 2026-11-30 |
| [#45](https://github.com/trustops-dev/trustops-ai/pull/45) | fix(db): add checked migrations and support approval-not-required claims | dev | 72efea716ed8ef9c78d0369cbbe88a32e523f128 | Closed |
| [#44](https://github.com/trustops-dev/trustops-ai/pull/44) | docs: refresh Week 2 closeout and plan routing evidence | dev | fe6ff241b4d8fc56a7e31fc2e04a72822ba37dde | Merged 2026-11-29 |
| [#43](https://github.com/trustops-dev/trustops-ai/pull/43) | feat(reliability-engine): implement Week 2 taxonomy loader and validation | dev | 03d058f91aa737b0cdc8bd8a19c2d893e04f1d9e | Merged 2026-11-28 |
| [#42](https://github.com/trustops-dev/trustops-ai/pull/42) | fix(ci): scope verified synthetic test secret-scan findings | dev | 1392545aba06adc74733daf59b205a0d66c5642e | Merged 2026-11-26 |
| [#41](https://github.com/trustops-dev/trustops-ai/pull/41) | test: cover Procurement mock dispatch and missing approval evidence | feat/week2-reference-app-mocks | 865c9f746fe4fc40f3389c59e12f8dfdb5d83b45 | Merged 2026-11-26 |
| [#40](https://github.com/trustops-dev/trustops-ai/pull/40) | docs: record local pgvector receipt and shared-dev provisioning dependency | feat/week2-reference-app-mocks | c5fcfd6700907ecba8a4e7151b65b959f89b59f4 | Merged 2026-11-26 |
| [#39](https://github.com/trustops-dev/trustops-ai/pull/39) | docs(governance): record the applied OD-04 / SA-03 amendments and ratify governance's side | feature/governance-week4-policies | f9f872bc419848d449138fc67b036a11b2039f06 | Open |
| [#38](https://github.com/trustops-dev/trustops-ai/pull/38) | feat(governance): implement PROC-TOOL-STAGE-01, PROC-SUPPLIER-01 and the full pre-tool check (B3) | dev | d70445ca01e8f36bb97f71328c8402998c52308a | Open |
| [#37](https://github.com/trustops-dev/trustops-ai/pull/37) | docs(governance): review the approval-record design (OD-04 / SA-03) and record the v1.18 agreements | dev | 4a3b503f3c3953a7b59ebdb64ab6ce898e5b7a58 | Merged 2026-11-26 |
| [#36](https://github.com/trustops-dev/trustops-ai/pull/36) | docs(governance): implementation baselines B1 and B2 (GD-34, GD-35) | dev | d160df1153f1dfbb9010bc781d267f86fd9bf76a | Merged 2026-11-26 |
| [#35](https://github.com/trustops-dev/trustops-ai/pull/35) | feat(governance): implement PROC-APPROVAL-01 and the aggregation skeleton | dev | 6fbe8215db908e549465910e7de6677499984571 | Merged 2026-11-26 |
| [#34](https://github.com/trustops-dev/trustops-ai/pull/34) | feat(governance): add fail-closed policy configuration models and loader | dev | f0f0e9347ce652ae4bcbc1075ce24f0edc686e87 | Merged 2026-11-26 |
| [#33](https://github.com/trustops-dev/trustops-ai/pull/33) | S1-03 Week 1: Finalize Failure Taxonomy & Evaluator Contracts (Schema v1.18) | dev | 707d8805369322152ed6fb30854ff06a06d299b6 | Merged 2026-11-28 |
| [#32](https://github.com/trustops-dev/trustops-ai/pull/32) | feat(schema-v1.16): closeout schema v1.16, G01 runner, and CI checks | dev | 4a8fa68a5759447df78461fdf182923e215f8d0d | Merged 2026-11-26 |
| [#31](https://github.com/trustops-dev/trustops-ai/pull/31) | Feat/mohab schema v1.16 closeout | dev | 16ee7cabc940e9d98449b714dc4d3e7fb6a66a4b | Closed |
| [#30](https://github.com/trustops-dev/trustops-ai/pull/30) | test(governance): add executable policy truth-table matrices and samples | dev | cb40713c9fc3a45b8aa368464b2cdc2f14b139f6 | Merged 2026-11-26 |
| [#29](https://github.com/trustops-dev/trustops-ai/pull/29) | feat(reference-apps): add Week 2 synthetic mock scaffolds | dev | c92823cb3ceb6f41c6e2d1d6b0a79cc763ee18b9 | Merged 2026-11-26 |
| [#28](https://github.com/trustops-dev/trustops-ai/pull/28) | docs(governance): Sprint 1 closeout, Trace Schema v1.9 alignment and … | dev | 1b7bdf40ab7ea6399119533720fbc6a9fc7db725 | Merged 2026-11-25 |
| [#27](https://github.com/trustops-dev/trustops-ai/pull/27) | docs: Nour owner packet, OD-03/OD-04 proposals and v1.6 mapping | dev | 0e0e276fcd556c26f28b1494c4f25ace3abe8099 | Merged 2026-11-26 |
| [#26](https://github.com/trustops-dev/trustops-ai/pull/26) | Consolidate Nour's reference application contracts and review evidence | dev | 074b4e7c6097f5c1bebcb34b938db26c88fc61c8 | Closed |

## PR #50 and hosted checks

PR #50 merged into dev on **4 December 2026 at 14:10 Cairo time** (12:10:01 UTC). The merge is `7514918e45714b4846e6195d2911221c4e4242a9`. The final head `c4a3e8b7a17eeb0bc386227d3d785b25f0fc346a` follows `0a7c951bd93255b447a64ba2ebf77a930972d202` by one documentation wording correction, replacing the hardcoded enum count with an exact symbol reference. The PR adds S1-05 v2 and removes two redundant placeholders. The merge preserves RCA **MRR@3**, the canonical and derived vocabularies, Nour's role, and Dataset v1 as proposed/unfrozen. [PR API](https://api.github.com/repos/trustops-dev/trustops-ai/pulls/50) returned merged. [Submitted reviews](https://api.github.com/repos/trustops-dev/trustops-ai/pulls/50/reviews) returned an empty list.

| Scope | SHA prefix | Hosted check | Result | Run |
| --- | --- | --- | --- | --- |
| PR #50 head | c4a3e8b7 | Frontend dependency audit | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47330785715/job/145033571084) |
| PR #50 head | c4a3e8b7 | Dependency review | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47330785715/job/145033571066) |
| PR #50 head | c4a3e8b7 | Python dependency audit | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47330785715/job/145033570645) |
| PR #50 head | c4a3e8b7 | Frontend checks | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47330785566/job/145033570637) |
| PR #50 head | c4a3e8b7 | Python checks | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47330785735/job/145033570599) |
| PR #50 head | c4a3e8b7 | Secret scan | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47330785660/job/145033570472) |
| PR #50 head | c4a3e8b7 | Browser tests | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47330785782/job/145033570373) |
| Dev push | 7514918e | Dependency review | skipped | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47331723478/job/145036781101) |
| Dev push | 7514918e | Frontend checks | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47331723450/job/145036778212) |
| Dev push | 7514918e | Python dependency audit | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47331723478/job/145036778037) |
| Dev push | 7514918e | Python checks | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47331723496/job/145036777740) |
| Dev push | 7514918e | Secret scan | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47331723278/job/145036777529) |
| Dev push | 7514918e | Frontend dependency audit | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47331723478/job/145036777486) |
| Dev push | 7514918e | Browser tests | success | [GitHub](https://github.com/trustops-dev/trustops-ai/actions/runs/47331723305/job/145036777070) |

Main's check endpoint showed failed frontend and Python dependency audits and skipped dependency review in the returned records. These are hosted observations tied to that SHA. The older November advisory counts are archived. Consult [validation](VALIDATION_REPORT.md) for local package and repository checks. The owner [setup guide](../../SETUP_GUIDE.md) supplies repeatable remote checks when access or settings visibility is incomplete.
