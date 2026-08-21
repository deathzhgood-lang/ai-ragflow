param([string]$HostAddress = "0.0.0.0", [int]$Port = 8100)

$ErrorActionPreference = "Stop"
$RuntimeRoot = "D:\ragagent-runtime"
$Python = Join-Path $RuntimeRoot ".venv\Scripts\python.exe"
$SecretDirectory = Join-Path $RuntimeRoot "secrets"
$TokenFile = Join-Path $SecretDirectory "knowledge-service-token.txt"
if (-not (Test-Path $Python)) { throw "Project Python runtime not found at $Python" }
New-Item -ItemType Directory -Force -Path $SecretDirectory | Out-Null
if (-not (Test-Path $TokenFile)) {
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
    [IO.File]::WriteAllText($TokenFile, $token, [Text.UTF8Encoding]::new($false))
}
$env:KNOWLEDGE_API_HOST = $HostAddress
$env:KNOWLEDGE_API_PORT = $Port.ToString()
$env:KNOWLEDGE_SERVICE_TOKEN = [IO.File]::ReadAllText($TokenFile).Trim()
if (-not $env:KNOWLEDGE_SERVICE_TENANT_ID) { $env:KNOWLEDGE_SERVICE_TENANT_ID = "local-demo" }
Write-Host "Knowledge Service API: http://127.0.0.1:$Port"
Write-Host "OpenAPI: http://127.0.0.1:$Port/docs"
Write-Host "Token file (outside repository): $TokenFile"
& $Python scripts\run_backend.py --local-host 127.0.0.1 --local-port 8000 --service-host $HostAddress --service-port $Port
