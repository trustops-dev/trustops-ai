#!/bin/sh
# Read local Git metadata and print a bounded set of context entry points.
set -eu

git_read() {
    git --no-optional-locks "$@"
}

repository_root=$(git_read rev-parse --show-toplevel) || {
    printf '%s\n' 'Run this script inside the TrustOps Git worktree.' >&2
    exit 1
}
cd "$repository_root"

printf '%s\n' 'Working tree (paths and status only)'
git_read -c core.quotePath=true status --short --branch --no-ahead-behind --untracked-files=normal --ignore-submodules=all
printf '\n%s\n' 'Local commit references. Remote-tracking refs may be stale.'
for ref in HEAD refs/remotes/origin/main refs/remotes/origin/dev; do
    if sha=$(git_read rev-parse --verify --quiet "${ref}^{commit}"); then
        printf '%s %s\n' "$ref" "$sha"
    else
        printf '%s %s\n' "$ref" 'unavailable'
    fi
done

if git_read show-ref --verify --quiet refs/remotes/origin/main &&
   git_read show-ref --verify --quiet refs/remotes/origin/dev; then
    printf '\n%s\n' 'Commits unique to local origin/main and origin/dev, respectively'
    git_read rev-list --left-right --count refs/remotes/origin/main...refs/remotes/origin/dev
fi

if git_read show-ref --verify --quiet refs/remotes/origin/dev; then
    printf '\n%s\n' 'Local origin branches with app-path commits beyond local origin/dev (latest per branch)'
    git_read for-each-ref --format='%(refname)' refs/remotes/origin |
    while IFS= read -r ref; do
        case "$ref" in
            refs/remotes/origin/HEAD|refs/remotes/origin/main|refs/remotes/origin/dev) continue ;;
        esac
        git_read log -1 --format="${ref#refs/remotes/} %H" "refs/remotes/origin/dev..$ref" -- \
            apps/procurement-agent apps/rag-assistant
    done
fi

printf '\n%s\n' 'Read AGENTS.md and docs/development/CONTEXT_INDEX.md, then follow the task-specific links.'
printf '%s\n' 'Use the setup guide for remote verification. This command performed no network operations.'
