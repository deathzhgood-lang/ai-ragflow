$ErrorActionPreference = "Stop"

$Runtime = "D:\ragagent-runtime"
$Executable = Join-Path $Runtime "cloudflared\cloudflared.exe"
$TokenFile = Join-Path $Runtime "secrets\cloudflare-tunnel-token.txt"
$LogDir = Join-Path $Runtime "logs"
$PidFile = Join-Path $Runtime "pids\cloudflared.pid"

if (-not (Test-Path -LiteralPath $Executable)) {
    throw "cloudflared is not installed. Run install-cloudflared.ps1 first."
}
if (-not (Test-Path -LiteralPath $TokenFile)) {
    throw "Tunnel token file is missing: $TokenFile"
}

if (Test-Path -LiteralPath $PidFile) {
    $ExistingPid = [int](Get-Content -LiteralPath $PidFile -Raw)
    if (Get-Process -Id $ExistingPid -ErrorAction SilentlyContinue) {
        Write-Host "Cloudflare Tunnel is already running." -ForegroundColor Green
        exit 0
    }
    Remove-Item -LiteralPath $PidFile -Force
}

try {
    $Health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 3
    if ($Health.status -ne "ok") {
        throw "FastAPI health check returned an unhealthy state."
    }
} catch {
    throw "FastAPI is not ready. Start the RAG project before opening the tunnel."
}

$Token = (Get-Content -LiteralPath $TokenFile -Raw).Trim()
if (-not $Token) {
    throw "Tunnel token file is empty."
}

New-Item -ItemType Directory -Force -Path $LogDir, (Split-Path -Parent $PidFile) | Out-Null
$Process = Start-Process -FilePath $Executable `
    -ArgumentList @("tunnel", "--no-autoupdate", "run", "--token", $Token) `
    -WorkingDirectory (Split-Path -Parent $Executable) `
    -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $LogDir "cloudflared.out.log") `
    -RedirectStandardError (Join-Path $LogDir "cloudflared.err.log")

$Process.Id | Set-Content -LiteralPath $PidFile
Write-Host "Cloudflare Tunnel started." -ForegroundColor Green

