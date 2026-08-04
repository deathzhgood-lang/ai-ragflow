$ErrorActionPreference = "Stop"

$PidFile = "D:\ragagent-runtime\pids\cloudflared.pid"
if (-not (Test-Path -LiteralPath $PidFile)) {
    Write-Host "Cloudflare Tunnel is not running."
    exit 0
}

$TunnelPid = [int](Get-Content -LiteralPath $PidFile -Raw)
Stop-Process -Id $TunnelPid -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
Write-Host "Cloudflare Tunnel stopped." -ForegroundColor Green

