$ErrorActionPreference = "Stop"

$InstallDir = "D:\ragagent-runtime\cloudflared"
$Executable = Join-Path $InstallDir "cloudflared.exe"
$DownloadFile = Join-Path $InstallDir "cloudflared.download.exe"
$DownloadUrl = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

Write-Host "Downloading Cloudflare Tunnel client to D: runtime..." -ForegroundColor Cyan
Invoke-WebRequest -Uri $DownloadUrl -OutFile $DownloadFile

& $DownloadFile --version
if ($LASTEXITCODE -ne 0) {
    throw "cloudflared validation failed."
}

Move-Item -LiteralPath $DownloadFile -Destination $Executable -Force

Write-Host "cloudflared is ready: $Executable" -ForegroundColor Green
