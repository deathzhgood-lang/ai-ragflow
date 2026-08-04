param(
    [switch]$Gpu,
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$DeploymentRoot = $PSScriptRoot
$ProjectRoot = Split-Path -Parent (Split-Path -Parent $DeploymentRoot)
$EnvFile = Join-Path $DeploymentRoot "compose.env"
$ExampleEnv = Join-Path $DeploymentRoot "compose.env.example"
$ComposeFile = Join-Path $DeploymentRoot "compose.yaml"
$GpuComposeFile = Join-Path $DeploymentRoot "compose.gpu.yaml"

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is not installed. Install and start Docker Desktop first."
}
docker info | Out-Null

if (-not (Test-Path -LiteralPath $EnvFile)) {
    Copy-Item -LiteralPath $ExampleEnv -Destination $EnvFile
    Write-Host "Created backend\deployment\compose.env." -ForegroundColor DarkCyan
}

$envValues = @{}
foreach ($line in Get-Content -LiteralPath $EnvFile) {
    if ($line -match "^\s*([^#=\s]+)\s*=(.*)$") {
        $envValues[$Matches[1]] = $Matches[2].Trim()
    }
}
$runtimeRoot = $envValues["RAG_RUNTIME_ROOT"]
if (-not $runtimeRoot) {
    throw "RAG_RUNTIME_ROOT is missing from compose.env."
}
$modelFile = $envValues["LLAMA_MODEL_FILE"]
if (-not $modelFile) {
    throw "LLAMA_MODEL_FILE is missing from compose.env."
}
$modelPath = Join-Path ($runtimeRoot -replace "/", "\") "models\llm\$modelFile"
if (-not (Test-Path -LiteralPath $modelPath)) {
    throw "Local model was not found: $modelPath"
}

New-Item -ItemType Directory -Force -Path (
    Join-Path ($runtimeRoot -replace "/", "\") "data"
) | Out-Null

$composeArgs = @(
    "compose",
    "--env-file", $EnvFile,
    "-f", $ComposeFile
)
if ($Gpu) {
    $composeArgs += @("-f", $GpuComposeFile)
}

$upArgs = @("up", "-d", "--remove-orphans")
if (-not $SkipBuild) {
    $upArgs += "--build"
}

Push-Location $ProjectRoot
try {
    & docker @composeArgs @upArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose failed to start."
    }

    Write-Host "Waiting for the backend and local model..." -ForegroundColor Yellow
    $deadline = [DateTime]::UtcNow.AddMinutes(10)
    $ready = $false
    do {
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 3
            if ($health.status -eq "ok") {
                $ready = $true
                break
            }
        } catch {}
        [Threading.Thread]::Sleep(3000)
    } while ([DateTime]::UtcNow -lt $deadline)

    if (-not $ready) {
        & docker @composeArgs ps
        throw "Services were not ready within 10 minutes. Inspect docker compose logs."
    }

    Write-Host "Warming BGE-M3 and the reranker..." -ForegroundColor Yellow
    Invoke-RestMethod `
        -Uri "http://127.0.0.1:8000/api/models/warmup" `
        -Method Post `
        -TimeoutSec 600 | Out-Null

    Write-Host "Docker single-host deployment is ready." -ForegroundColor Green
    Write-Host "Web: http://localhost:3000"
    Write-Host "API: http://127.0.0.1:8000/docs"
} finally {
    Pop-Location
}
