$ErrorActionPreference = "Stop"

$Root = $PSScriptRoot
$Runtime = "D:\ragagent-runtime"
$Python = Join-Path $Runtime ".venv\Scripts\python.exe"
$LlamaServer = Join-Path $Runtime "llama.cpp\llama-server.exe"
$LlamaModel = Join-Path $Runtime "models\llm\Qwen_Qwen3.5-2B-Q4_K_M.gguf"
$LogDir = Join-Path $Runtime "logs"
$PidDir = Join-Path $Runtime "pids"
$Netstat = Join-Path $env:SystemRoot "System32\netstat.exe"

New-Item -ItemType Directory -Force -Path $LogDir, $PidDir | Out-Null

function Get-ListeningProcessId {
    param([int]$Port)

    $pattern = "^\s*TCP\s+\S+:$Port\s+\S+\s+LISTENING\s+(\d+)\s*$"
    foreach ($line in (& $script:Netstat -ano -p TCP)) {
        if ($line -match $pattern) {
            return [int]$Matches[1]
        }
    }
    return $null
}

# 某些桌面宿主会同时注入 Path 与 PATH；Start-Process 的环境字典对此大小写不敏感。
$CurrentPath = $env:Path
[Environment]::SetEnvironmentVariable("PATH", $null, [EnvironmentVariableTarget]::Process)
[Environment]::SetEnvironmentVariable("Path", $CurrentPath, [EnvironmentVariableTarget]::Process)

foreach ($port in @(3000, 8000, 8100, 8081)) {
    $listenerProcessId = Get-ListeningProcessId -Port $port
    if ($listenerProcessId) {
        throw "Port $port is already in use. Run stop-demo.ps1 or close the existing service."
    }
}

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python runtime not found. Install backend\requirements-dev.txt first."
}
if (-not (Test-Path -LiteralPath $LlamaServer)) {
    throw "Local inference server not found: $LlamaServer"
}
if (-not (Test-Path -LiteralPath $LlamaModel)) {
    throw "Local Qwen model not found: $LlamaModel"
}

$nodeCommand = Get-Command node -ErrorAction SilentlyContinue
if ($nodeCommand) {
    $Node = $nodeCommand.Source
} else {
    $Node = "C:\Users\SZH\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe"
}
if (-not (Test-Path -LiteralPath $Node)) {
    throw "Node.js was not found."
}
$NodeDirectory = Split-Path -Parent $Node
if (($env:Path -split ";") -notcontains $NodeDirectory) {
    $env:Path = "$NodeDirectory;$env:Path"
}
$Vinext = Join-Path $Root "node_modules\vinext\dist\cli.js"
if (-not (Test-Path -LiteralPath $Vinext)) {
    throw "Frontend dependencies are missing. Run pnpm install first."
}
$FrontendServer = Join-Path $Root "dist\server"
if (-not (Test-Path -LiteralPath $FrontendServer)) {
    Write-Host "Building frontend for the first start..." -ForegroundColor Yellow
    # The authenticated frontend must always call the same-origin /api proxy.
    # Do not let a machine-level development variable get baked into the bundle.
    $env:NEXT_PUBLIC_API_BASE = ""
    & $Node $Vinext build
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend build failed."
    }
}

if (-not (Test-Path -LiteralPath (Join-Path $Root ".env"))) {
    Copy-Item -LiteralPath (Join-Path $Root ".env.example") -Destination (Join-Path $Root ".env")
}

$WarmupHeaders = @{}
$EnvFile = Join-Path $Root ".env"
$KnowledgeTokenFile = Join-Path $Runtime "secrets\knowledge-service-token.txt"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $KnowledgeTokenFile) | Out-Null
if (-not (Test-Path -LiteralPath $KnowledgeTokenFile)) {
    $tokenBytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($tokenBytes)
    $knowledgeToken = [Convert]::ToBase64String($tokenBytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
    [IO.File]::WriteAllText($KnowledgeTokenFile, $knowledgeToken, [Text.UTF8Encoding]::new($false))
}
$env:KNOWLEDGE_SERVICE_TOKEN = [IO.File]::ReadAllText($KnowledgeTokenFile).Trim()
if (-not $env:KNOWLEDGE_SERVICE_TENANT_ID) { $env:KNOWLEDGE_SERVICE_TENANT_ID = "local-demo" }
function Get-DotEnvValue {
    param(
        [string]$Name,
        [string]$DefaultValue = ""
    )

    $line = Get-Content -LiteralPath $script:EnvFile |
        Where-Object { $_ -match "^$([regex]::Escape($Name))=(.*)$" } |
        Select-Object -Last 1
    if ($line -and $line -match "^$([regex]::Escape($Name))=(.*)$") {
        return $Matches[1].Trim()
    }
    return $DefaultValue
}

$AuthEnabledLine = Get-Content -LiteralPath $EnvFile | Where-Object { $_ -match '^AUTH_ENABLED=(.+)$' } | Select-Object -Last 1
if ($AuthEnabledLine -and $Matches[1].Trim().ToLowerInvariant() -in @("1", "true", "yes", "on")) {
    $ApiKeysLine = Get-Content -LiteralPath $EnvFile | Where-Object { $_ -match '^RAG_API_KEYS=(.+)$' } | Select-Object -Last 1
    if ($ApiKeysLine) {
        $ApiKeys = $Matches[1] | ConvertFrom-Json
        $FirstApiKey = $ApiKeys.PSObject.Properties | Select-Object -First 1
        if ($FirstApiKey) {
            $WarmupHeaders["X-API-Key"] = $FirstApiKey.Name
        }
    }
}

$deviceOutput = (& $LlamaServer --list-devices 2>&1 | Out-String)
$vulkanDevices = [regex]::Matches(
    $deviceOutput,
    "(?m)^\s*(Vulkan\d+):\s*(.+?)\s*\((\d+) MiB,\s*(\d+) MiB free\)"
) | ForEach-Object {
    [PSCustomObject]@{
        Name = $_.Groups[1].Value
        Description = $_.Groups[2].Value.Trim()
        FreeMemoryMiB = [int]$_.Groups[4].Value
        IsDiscrete = $_.Groups[2].Value -match "NVIDIA|Radeon RX|Radeon Pro|Arc A"
    }
}
$configuredDevice = Get-DotEnvValue -Name "LLAMA_DEVICE" -DefaultValue "auto"
$selectedVulkanDevice = $null
if ($configuredDevice -match '^Vulkan\d+$') {
    $selectedVulkanDevice = $vulkanDevices |
        Where-Object { $_.Name -eq $configuredDevice } |
        Select-Object -First 1
    if (-not $selectedVulkanDevice) {
        Write-Warning "Configured LLAMA_DEVICE=$configuredDevice is unavailable; falling back to automatic selection."
    }
}
if (-not $selectedVulkanDevice -and $configuredDevice -ne "cpu") {
    # 独立显卡即使可用显存较少，通常也比共享内存核显具有更高的生成吞吐。
    $selectedVulkanDevice = $vulkanDevices |
        Sort-Object @{ Expression = "IsDiscrete"; Descending = $true }, @{ Expression = "FreeMemoryMiB"; Descending = $true } |
        Select-Object -First 1
}
$llamaContextSize = 4096
$configuredContextSize = Get-DotEnvValue -Name "LLAMA_CTX_SIZE" -DefaultValue "4096"
if ($configuredContextSize -match '^\d+$') {
    $llamaContextSize = [math]::Min(16384, [math]::Max(2048, [int]$configuredContextSize))
}
$LlamaArguments = @(
    "--model", $LlamaModel,
    "--alias", "Qwen3.5-2B-Q4_K_M",
    "--host", "127.0.0.1",
    "--port", "8081",
    "--ctx-size", "$llamaContextSize",
    "--threads", "6",
    "--threads-batch", "8",
    "--parallel", "1",
    "--flash-attn", "on",
    "--cache-type-k", "q8_0",
    "--cache-type-v", "q8_0",
    "--reasoning", "off",
    "--jinja",
    "--api-key", "local-only"
)
if ($selectedVulkanDevice) {
    $LlamaArguments += @(
        "--device", $selectedVulkanDevice.Name,
        "--gpu-layers", "auto",
        "--fit", "on",
        "--fit-target", "256"
    )
    Write-Host "Selected $($selectedVulkanDevice.Name) ($($selectedVulkanDevice.Description)) with $($selectedVulkanDevice.FreeMemoryMiB) MiB free memory; context=$llamaContextSize." -ForegroundColor DarkCyan
} else {
    $LlamaArguments += @("--device", "none", "--gpu-layers", "0")
}

$llama = Start-Process -FilePath $LlamaServer `
    -ArgumentList $LlamaArguments `
    -WorkingDirectory (Split-Path -Parent $LlamaServer) -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $LogDir "llama.out.log") `
    -RedirectStandardError (Join-Path $LogDir "llama.err.log")
$llama.Id | Set-Content -LiteralPath (Join-Path $PidDir "llama.pid")

Write-Host "Loading local Qwen3.5 model..." -ForegroundColor Yellow
$LlamaReady = $false
$LlamaWait = [Diagnostics.Stopwatch]::StartNew()
$nextLlamaNotice = 15
while ($LlamaWait.Elapsed.TotalSeconds -lt 300) {
    try {
        $localHealth = Invoke-RestMethod -Uri "http://127.0.0.1:8081/health" -TimeoutSec 2
        if ($localHealth.status -eq "ok") {
            $LlamaReady = $true
            break
        }
    } catch {}
    if ($LlamaWait.Elapsed.TotalSeconds -ge $nextLlamaNotice) {
        $elapsedSeconds = [math]::Floor($LlamaWait.Elapsed.TotalSeconds)
        Write-Host "Qwen model is still loading... ($elapsedSeconds seconds)" -ForegroundColor DarkYellow
        $nextLlamaNotice += 15
    }
    # 使用线程级等待和真实截止时间，避免桌面宿主快速空转后误判超时。
    [Threading.Thread]::Sleep(1000)
}
$LlamaWait.Stop()
if (-not $LlamaReady) {
    Stop-Process -Id $llama.Id -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $PidDir "llama.pid") -Force -ErrorAction SilentlyContinue
    throw "Local Qwen model did not become ready. Check D:\ragagent-runtime\logs\llama.err.log"
}
Write-Host "Qwen3.5 local model is ready." -ForegroundColor Green

$backend = Start-Process -FilePath $Python `
    -ArgumentList @("scripts\run_backend.py", "--local-host", "127.0.0.1", "--local-port", "8000", "--service-host", "0.0.0.0", "--service-port", "8100") `
    -WorkingDirectory $Root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $LogDir "backend.out.log") `
    -RedirectStandardError (Join-Path $LogDir "backend.err.log")
$backend.Id | Set-Content -LiteralPath (Join-Path $PidDir "backend.pid")

$frontend = Start-Process -FilePath $Node `
    -ArgumentList @($Vinext, "start", "--port", "3000") `
    -WorkingDirectory $Root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $LogDir "frontend.out.log") `
    -RedirectStandardError (Join-Path $LogDir "frontend.err.log")
$frontend.Id | Set-Content -LiteralPath (Join-Path $PidDir "frontend.pid")

Write-Host "Waiting for backend and warming local BGE models..." -ForegroundColor Yellow
$BackendReady = $false
$BackendWait = [Diagnostics.Stopwatch]::StartNew()
while ($BackendWait.Elapsed.TotalSeconds -lt 30) {
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 2 | Out-Null
        $BackendReady = $true
        break
    } catch {
        [Threading.Thread]::Sleep(1000)
    }
}
$BackendWait.Stop()
if ($BackendReady) {
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/models/warmup" -Method Post -Headers $WarmupHeaders -TimeoutSec 180 | Out-Null
        Write-Host "BGE-M3 and reranker are ready." -ForegroundColor Green
    } catch {
        Write-Warning "Model warmup failed. Check D:\ragagent-runtime\logs\backend.err.log"
    }
} else {
    Write-Warning "Backend did not become ready within 30 seconds."
}

Write-Host "Knowledge Flow RAG is starting..." -ForegroundColor Cyan
Write-Host "Web:  http://localhost:3000"
Write-Host "API:  http://127.0.0.1:8000/docs"
Write-Host "DevFlow API: http://127.0.0.1:8100/docs (LAN: http://<this-pc-ip>:8100)"
Write-Host "LLM:  Qwen3.5-2B-Q4_K_M (local Vulkan, port 8081)"
Write-Host "Logs: D:\ragagent-runtime\logs"
