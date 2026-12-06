# TrustOps Codex Desktop setup

Use the [installation manifest](INSTALL_MANIFEST.txt) to review the overlay. [AGENTS.md](AGENTS.md) contains instructions for Codex and the [context index](docs/development/CONTEXT_INDEX.md) links to project evidence. The [source register](docs/handover/SOURCES.md) tracks access and recovery.

## Required commissioning

1. In the ChatGPT desktop app, select Codex. Open the root of the installation worktree through the project picker. During review, use the worktree linked to the installation chat. Select **Local** execution for that project directory so the chat sees the exact checkout with the pending changes.
2. In that project's integrated terminal, verify the worktree, branch and revision. During review, expect `codex/trustops-master-environment` at `7514918e45714b4846e6195d2911221c4e4242a9` with only the approved overlay changes. Verify the live GitHub dev ref when choosing a new baseline.

```text
git rev-parse --show-toplevel
git branch --show-current
git rev-parse HEAD
git --no-optional-locks status --short --branch
```

3. Keep the managed permission profile. Review the project instructions and config before using trusted-project settings. The [project config](.codex/config.toml) inherits the host's sandbox, approvals and shell network settings. Where supported, use app-server `config/read` with layers to verify the effective settings. Report only the relevant permission, network, approval and project-layer fields. Keep credentials, headers and environment values out of reports.
4. Start a fresh chat for the same project directory. Ask Codex to report its root, branch, SHA and loaded instruction sources, and identify the first two actions in root `AGENTS.md`. Verify that it can navigate to the [context index](docs/development/CONTEXT_INDEX.md).
5. Open the skill picker or use `/skills` where available. Confirm all seven names are repo-scoped and come from this checkout. In an app-server client, refresh `skills/list` for the installation worktree directory and verify the source paths. If a name is missing or appears twice, check the project root and skill configuration, then start a fresh chat or restart the client.

   - `trustops-context-recovery`
   - `trustops-implementation`
   - `trustops-code-review`
   - `trustops-testing`
   - `trustops-phase`
   - `trustops-experiment-validation`
   - `trustops-session-handoff`

6. Paste [FIRST_SESSION_PROMPT.md](FIRST_SESSION_PROMPT.md). Confirm the read-only report locates the requirements, decisions, sources, task ownership, progress, handoff and open questions. Invoke `$trustops-context-recovery` explicitly for the same read-only check and compare its results against step 2.
7. Use [RESUME_SESSION_PROMPT.md](RESUME_SESSION_PROMPT.md) and the authorized task ID for subsequent chats. Once the overlay is shared through the approved review process, select **Worktree** below the new-chat composer and choose the verified current `dev` baseline. Confirm the SHA and use a unique task branch under [CONTRIBUTING.md](CONTRIBUTING.md). Record the exact revision, task owner, acceptance evidence and next action when authorized work changes shared context.

## Optional local environment and MCP

- In the desktop project's **Local environments** settings, leave automatic setup empty for onboarding. Setup runs automatically when Codex creates a worktree. For tasks that need dependencies, use reviewed platform-specific commands from the pinned [local development guide](docs/operations/local-development.md) and the applicable [testing guide](docs/operations/testing.md).
- Context recovery can be an on-demand terminal action. Run one of the following from the worktree root. If PowerShell requires a signature or approved distribution, use the team's approved process or the read-only Git commands in step 2.

```powershell
& .\scripts\codex-context.ps1
```

```bash
sh scripts/codex-context.sh
```

- If workspace policy allows it, add the optional public streamable HTTP MCP server `openaiDeveloperDocs` at `https://developers.openai.com/mcp` in user-level MCP settings. A supported CLI can use `codex mcp add openaiDeveloperDocs --url https://developers.openai.com/mcp` and confirm it with `codex mcp list`. Use it for public documentation queries. Private project sources and credentials follow their own approved access paths.

[Codex worktrees](https://learn.chatgpt.com/docs/environments/git-worktrees) · [Local environments](https://learn.chatgpt.com/docs/environments/local-environment) · [Configuration](https://learn.chatgpt.com/docs/config-file/config-basic) · [Instructions](https://learn.chatgpt.com/docs/agent-configuration/agents-md) · [Skills](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills) · [App Server](https://learn.chatgpt.com/docs/app-server) · [Docs MCP](https://developers.openai.com/learn/docs-mcp)

## Installation review and rollback

When applying a reviewed overlay from scratch, use a clean task worktree at verified live dev. Check the branch and preflight every manifest path. Reject existing destinations, traversal, case collisions and reparse points. Record each added path. Preserve the existing repository instructions, architecture, workflow, dependency and ownership files. Keep the archive cover, historical snapshots and excluded summary reports with the source archive.

Review the manifest and Git diff together. Validate local links and pinned refs, TOML, skill metadata and scope, script behavior and redacted secret scanning. Verify LF and Git mode `100755` for `scripts/codex-context.sh`. Keep the historical [validation report](docs/consolidation/VALIDATION_REPORT.md) separate from the results on the workstation. For applicable project checks, use the current branch's [workflow activation guide](docs/operations/workflow-activation.md).

Before committing, rollback consists of unstaging and removing only the recorded installation additions. Preserve later user work and check that a disposable worktree is clean before removing it. Rollback after sharing follows the team review process on a separate task branch.
