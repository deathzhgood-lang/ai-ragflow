param(
    [Parameter(Mandatory = $true)]
    [int]$OptimizedProcessId,
    [string]$OptimizedCheckpoint = "D:\ragagent-runtime\data\evaluation\optimized-v2-final.checkpoint.json",
    [string]$BaselineCheckpoint = "D:\ragagent-runtime\data\evaluation\baseline-v2-final.checkpoint.json"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Python = "D:\ragagent-runtime\.venv\Scripts\python.exe"
$Config = Join-Path $PSScriptRoot "config.yaml"

$optimizedProcess = Get-Process -Id $OptimizedProcessId -ErrorAction SilentlyContinue
if ($optimizedProcess) {
    Wait-Process -Id $OptimizedProcessId
}

if (-not (Test-Path -LiteralPath $OptimizedCheckpoint)) {
    throw "Optimized checkpoint was not created: $OptimizedCheckpoint"
}
$optimized = Get-Content -Raw -Encoding utf8 -LiteralPath $OptimizedCheckpoint |
    ConvertFrom-Json
if (-not $optimized.generation_complete) {
    throw "Optimized generation is incomplete; baseline was not started."
}
$sourceResult = [string]$optimized.artifacts.json
if (-not (Test-Path -LiteralPath $sourceResult)) {
    throw "Optimized result artifact was not found: $sourceResult"
}

$arguments = @(
    "-m", "backend.evaluation.run_eval",
    "--config", $Config,
    "--generate-from", $sourceResult,
    "--experiment", "baseline",
    "--checkpoint", $BaselineCheckpoint,
    "--checkpoint-every", "1",
    "--max-retries", "1"
)
if (Test-Path -LiteralPath $BaselineCheckpoint) {
    $arguments += "--resume"
}

& $Python @arguments
if ($LASTEXITCODE -ne 0) {
    throw "Baseline generation exited with code $LASTEXITCODE."
}
