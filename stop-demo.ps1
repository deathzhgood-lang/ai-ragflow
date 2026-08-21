$PidDir = "D:\ragagent-runtime\pids"
$Taskkill = Join-Path $env:SystemRoot "System32\taskkill.exe"
$Netstat = Join-Path $env:SystemRoot "System32\netstat.exe"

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

function Stop-DemoService {
    param(
        [string]$Name,
        [int]$Port,
        [string[]]$ExpectedProcessNames
    )

    $stopped = $false
    $pidFile = Join-Path $script:PidDir "$Name.pid"
    if (Test-Path -LiteralPath $pidFile) {
        $processId = [int](Get-Content -LiteralPath $pidFile -Raw)
        if (Get-Process -Id $processId -ErrorAction SilentlyContinue) {
            & $script:Taskkill /PID $processId /T /F | Out-Null
            $stopped = $true
        }
        Remove-Item -LiteralPath $pidFile -Force
    }

    # Python venv 启动器可能与真正监听端口的子进程分离；端口和进程名双重校验后补充回收。
    $listenerProcessId = Get-ListeningProcessId -Port $Port
    Write-Verbose "Listener PID for $Name is $listenerProcessId" -Verbose
    if ($listenerProcessId) {
        $listener = Get-Process -Id $listenerProcessId -ErrorAction SilentlyContinue
        if ($listener -and $ExpectedProcessNames -contains $listener.ProcessName) {
            & $script:Taskkill /PID $listenerProcessId /T /F | Out-Null
            $stopped = $true
        } else {
            Write-Warning "Port $Port is occupied by an unexpected process; it was not stopped."
        }
    }

    if ($stopped) {
        Write-Host "Stopped $Name service."
    }
}

Stop-DemoService -Name "frontend" -Port 3000 -ExpectedProcessNames @("node")
Stop-DemoService -Name "backend" -Port 8000 -ExpectedProcessNames @("python")
$serviceListenerProcessId = Get-ListeningProcessId -Port 8100
if ($serviceListenerProcessId) {
    $serviceListener = Get-Process -Id $serviceListenerProcessId -ErrorAction SilentlyContinue
    if ($serviceListener -and $serviceListener.ProcessName -eq "python") {
        & $Taskkill /PID $serviceListenerProcessId /T /F | Out-Null
    }
}
Stop-DemoService -Name "llama" -Port 8081 -ExpectedProcessNames @("llama-server")
