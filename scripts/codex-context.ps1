# Read local Git metadata and print a bounded set of context entry points.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Invoke-TrustOpsGit {
    & git --no-optional-locks @args
    if ($LASTEXITCODE -ne 0) {
        throw "Git context query failed with exit code $LASTEXITCODE."
    }
}

$repositoryRoot = & git --no-optional-locks rev-parse --show-toplevel
if ($LASTEXITCODE -ne 0) {
    throw 'Run this script inside the TrustOps Git worktree.'
}

Push-Location -LiteralPath $repositoryRoot
try {
    Write-Output 'Working tree (paths and status only)'
    Invoke-TrustOpsGit -c core.quotePath=true status --short --branch --no-ahead-behind --untracked-files=normal --ignore-submodules=all
    Write-Output '', 'Local commit references. Remote-tracking refs may be stale.'

    $referenceNames = 'HEAD', 'refs/remotes/origin/main', 'refs/remotes/origin/dev'
    $available = @{}
    foreach ($ref in $referenceNames) {
        $sha = & git --no-optional-locks rev-parse --verify --quiet "${ref}^{commit}"
        if ($LASTEXITCODE -eq 0) {
            $available[$ref] = $sha
            Write-Output "$ref $sha"
        } else {
            Write-Output "$ref unavailable"
        }
    }

    $mainRef = 'refs/remotes/origin/main'
    $devRef = 'refs/remotes/origin/dev'
    if ($available.ContainsKey($mainRef) -and $available.ContainsKey($devRef)) {
        Write-Output '', 'Commits unique to local origin/main and origin/dev, respectively'
        Invoke-TrustOpsGit rev-list --left-right --count "$mainRef...${devRef}"
    }

    if ($available.ContainsKey($devRef)) {
        Write-Output '', 'Local origin branches with app-path commits beyond local origin/dev (latest per branch)'
        foreach ($ref in (Invoke-TrustOpsGit for-each-ref '--format=%(refname)' refs/remotes/origin)) {
            if ($ref -in 'refs/remotes/origin/HEAD', $mainRef, $devRef) { continue }
            $shortRef = $ref.Substring('refs/remotes/'.Length)
            Invoke-TrustOpsGit log -1 "--format=$shortRef %H" "$devRef..$ref" -- apps/procurement-agent apps/rag-assistant
        }
    }

    Write-Output '', 'Read AGENTS.md and docs/development/CONTEXT_INDEX.md, then follow the task-specific links.'
    Write-Output 'Use the setup guide for remote verification. This command performed no network operations.'
} finally {
    Pop-Location
}
