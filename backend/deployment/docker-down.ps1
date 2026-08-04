$ErrorActionPreference = "Stop"
$DeploymentRoot = $PSScriptRoot
$EnvFile = Join-Path $DeploymentRoot "compose.env"
$ComposeFile = Join-Path $DeploymentRoot "compose.yaml"
$GpuComposeFile = Join-Path $DeploymentRoot "compose.gpu.yaml"

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is not installed."
}
if (-not (Test-Path -LiteralPath $EnvFile)) {
    $EnvFile = Join-Path $DeploymentRoot "compose.env.example"
}

& docker compose `
    --env-file $EnvFile `
    -f $ComposeFile `
    -f $GpuComposeFile `
    down --remove-orphans

if ($LASTEXITCODE -ne 0) {
    throw "Docker Compose failed to stop."
}
Write-Host "Docker services stopped. Knowledge and model data were preserved." -ForegroundColor Green
