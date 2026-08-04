param(
    [string]$Branch = "main"
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Python = "D:\ragagent-runtime\.venv\Scripts\python.exe"
$NodeDirectory = "C:\Users\SZH\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin"
$BundledPnpm = "C:\Users\SZH\.cache\codex-runtimes\codex-primary-runtime\dependencies\bin\fallback\pnpm.cmd"

Set-Location $Root

if (-not (git remote get-url origin 2>$null)) {
    throw "GitHub origin is not configured. Complete the first repository connection before using this updater."
}
if (git status --porcelain) {
    throw "Local files contain uncommitted changes. Preserve or commit them before updating."
}
if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python runtime is missing: $Python"
}
$PnpmCommand = Get-Command pnpm.cmd -ErrorAction SilentlyContinue
if ($PnpmCommand) {
    $Pnpm = $PnpmCommand.Source
} elseif (Test-Path -LiteralPath $BundledPnpm) {
    $Pnpm = $BundledPnpm
    $env:Path = "$NodeDirectory;$env:Path"
} else {
    throw "pnpm is missing. Install Node.js tooling before updating."
}

$PreviousCommit = (git rev-parse HEAD).Trim()
git fetch origin $Branch
if ($LASTEXITCODE -ne 0) { throw "Unable to fetch the GitHub branch." }

$Pending = [int](git rev-list --count "HEAD..origin/$Branch")
if ($Pending -eq 0) {
    Write-Host "The project is already up to date." -ForegroundColor Green
    exit 0
}

git merge --ff-only "origin/$Branch"
if ($LASTEXITCODE -ne 0) { throw "Update is not a fast-forward. Manual review is required." }

$ChangedFiles = @(git diff --name-only $PreviousCommit HEAD)
if (($ChangedFiles -contains "package-lock.json") -or ($ChangedFiles -contains "pnpm-lock.yaml")) {
    & $Pnpm install --frozen-lockfile
    if ($LASTEXITCODE -ne 0) { throw "Frontend dependency update failed; the running service was not restarted." }
}
if ($ChangedFiles -match "^backend/requirements.*\.txt$") {
    & $Python -m pip install -r backend\requirements-dev.txt
    if ($LASTEXITCODE -ne 0) { throw "Backend dependency update failed; the running service was not restarted." }
}

& $Python -m pytest backend\tests -q
if ($LASTEXITCODE -ne 0) { throw "Backend tests failed; the running service was not restarted." }
& $Pnpm run lint
if ($LASTEXITCODE -ne 0) { throw "Frontend checks failed; the running service was not restarted." }
& $Pnpm test
if ($LASTEXITCODE -ne 0) { throw "Frontend build failed; the running service was not restarted." }

& (Join-Path $Root "stop-demo.ps1")
& (Join-Path $Root "start-demo.ps1")
Write-Host "Update completed and the RAG service restarted successfully." -ForegroundColor Green
