$ErrorActionPreference = "Stop"

$healthUri = "http://127.0.0.1:8000/api/health"
$webUri = "http://localhost:3000"
$running = $false

try {
    $health = Invoke-RestMethod -Uri $healthUri -TimeoutSec 2
    $running = $health.status -eq "ok"
} catch {
    $running = $false
}

if (-not $running) {
    & (Join-Path $PSScriptRoot "start-demo.ps1")
}

Start-Process $webUri
