param(
    [ValidateSet("Ensure", "Monitor")]
    [string]$Mode = "Ensure",
    [Parameter(Mandatory = $true)]
    [string]$ProjectRoot
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path $ProjectRoot).Path.TrimEnd("\")
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not $env:LOCALAPPDATA) {
    $env:LOCALAPPDATA = Join-Path $env:USERPROFILE "AppData\Local"
}
$LogDirectory = Join-Path $env:LOCALAPPDATA "DocuFlowAI\logs"
$ApiLog = Join-Path $LogDirectory "api.log"
$SupervisorLog = Join-Path $LogDirectory "supervisor.log"
$EnsureMutexName = "Local\DocuFlowAI.EnsureBackend"
$SupervisorMutexName = "Local\DocuFlowAI.BackendSupervisor"
$ApiBase = "http://127.0.0.1:8000"
$RecoveryCooldownSeconds = 20
$RecoveryWindowMinutes = 15
$MaxRecoveriesPerWindow = 3

function Write-SupervisorLog {
    param([string]$Message)
    try {
        New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
        Add-Content -LiteralPath $SupervisorLog -Value ("[{0:yyyy-MM-dd HH:mm:ss}] {1}" -f (Get-Date), $Message)
    } catch {
        Write-Warning "Could not write the DocuFlow API log."
    }
}

function Invoke-LocalApi {
    param(
        [string]$Path,
        [string]$Method = "GET"
    )
    $request = [System.Net.HttpWebRequest]::Create("$ApiBase$Path")
    $request.Method = $Method
    $request.Timeout = 2000
    $request.ReadWriteTimeout = 2000
    $request.Proxy = $null
    try {
        $response = [System.Net.HttpWebResponse]$request.GetResponse()
    } catch [System.Net.WebException] {
        $response = $_.Exception.Response
        if ($null -eq $response) {
            return [pscustomobject]@{ Status = 0; Body = "" }
        }
    } catch {
        return [pscustomobject]@{ Status = 0; Body = "" }
    }
    try {
        $reader = New-Object System.IO.StreamReader($response.GetResponseStream())
        try {
            $body = $reader.ReadToEnd()
        } finally {
            $reader.Dispose()
        }
        return [pscustomobject]@{
            Status = [int]$response.StatusCode
            Body = $body
        }
    } finally {
        $response.Dispose()
    }
}

function Test-ApiContract {
    $health = Invoke-LocalApi "/api/v1/health"
    if ($health.Status -ne 200) { return $false }
    try {
        $data = ($health.Body | ConvertFrom-Json).data
        if (
            $data.status -ne "ok" -or
            $data.application -ne "DocuFlow AI API" -or
            $data.database -ne "available" -or
            $data.runtime.project_virtualenv -ne $true
        ) { return $false }
    } catch {
        return $false
    }

    $checks = @(
        [pscustomobject]@{ Path = "/api/v1/auth/csrf"; Method = "GET"; Status = 200 },
        [pscustomobject]@{ Path = "/api/v1/auth/me"; Method = "GET"; Status = 401 },
        [pscustomobject]@{ Path = "/api/v1/admin/overview"; Method = "GET"; Status = 401 },
        [pscustomobject]@{ Path = "/api/v1/dashboard/pending-tasks"; Method = "GET"; Status = 401 },
        [pscustomobject]@{ Path = "/api/v1/dashboard/activity-history"; Method = "GET"; Status = 401 },
        [pscustomobject]@{ Path = "/api/v1/documents/00000000-0000-0000-0000-000000000000/approval-analysis"; Method = "GET"; Status = 405 },
        [pscustomobject]@{ Path = "/api/v1/health/prepare-restart"; Method = "GET"; Status = 405 },
        [pscustomobject]@{ Path = "/api/v1/health/cancel-restart"; Method = "GET"; Status = 405 }
    )
    foreach ($check in $checks) {
        $response = Invoke-LocalApi $check.Path $check.Method
        if ($response.Status -ne $check.Status) { return $false }
    }
    return $true
}

function Get-ApiListenerIds {
    try {
        $ids = @(
            Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction Stop |
                Select-Object -ExpandProperty OwningProcess -Unique
        )
        if ($ids.Count -gt 0) { return $ids }
    } catch {}

    $ids = @()
    foreach ($line in (& "$env:SystemRoot\System32\netstat.exe" -ano -p tcp)) {
        if ($line -match "^\s*TCP\s+\S+:8000\s+\S+\s+LISTENING\s+(\d+)\s*$") {
            $ids += [int]$Matches[1]
        }
    }
    return @($ids | Select-Object -Unique)
}

function Test-DocuFlowProcess {
    param([int]$ProcessId)
    try {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId"
        if ($null -eq $process) { return $false }
        $executable = [System.IO.Path]::GetFullPath($process.ExecutablePath)
        $command = [string]$process.CommandLine
        $baseExecutable = $null
        $venvConfig = Join-Path $ProjectRoot ".venv\pyvenv.cfg"
        if (Test-Path -LiteralPath $venvConfig -PathType Leaf) {
            $executableLine = Get-Content -LiteralPath $venvConfig |
                Where-Object { $_ -match "^executable\s*=" } |
                Select-Object -First 1
            if ($executableLine -match "^executable\s*=\s*(.+)$") {
                $baseExecutable = [System.IO.Path]::GetFullPath($Matches[1].Trim())
            }
        }
        $venvExecutable = [System.IO.Path]::GetFullPath(
            (Join-Path $ProjectRoot ".venv\Scripts\python.exe")
        )
        $matchesVenvExecutable = (
            $executable.Equals(
                $venvExecutable,
                [System.StringComparison]::OrdinalIgnoreCase
            ) -or (
                $baseExecutable -and
                $executable.Equals(
                    $baseExecutable,
                    [System.StringComparison]::OrdinalIgnoreCase
                )
            )
        )
        return (
            $matchesVenvExecutable -and
            $command -match "(?i)(^|\s)-m\s+uvicorn(\s|$)" -and
            $command -match "(?i)--app-dir" -and
            $command.Contains($ProjectRoot) -and
            $command -match "(?i)backend\.main:app" -and
            $command -match "(?i)--port\s+8000"
        )
    } catch {
        return $false
    }
}

function Start-DocuFlowApi {
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        throw "The project virtual environment is missing: $Python"
    }
    & $Python -c "import fastapi, uvicorn" *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "FastAPI dependencies are missing from the project virtual environment. Install requirements.txt before starting DocuFlow."
    }
    New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
    if ((Test-Path -LiteralPath $ApiLog) -and (Get-Item -LiteralPath $ApiLog).Length -ge 10485760) {
        $rotatedLog = "$ApiLog.1"
        if (Test-Path -LiteralPath $rotatedLog) {
            Move-Item -LiteralPath $rotatedLog -Destination "$rotatedLog.old" -Force
        }
        Move-Item -LiteralPath $ApiLog -Destination $rotatedLog -Force
    }

    $apiCommand = '"{0}" -m uvicorn --app-dir "{1}" backend.main:app --host 127.0.0.1 --port 8000 --no-access-log >> "{2}" 2>&1' -f $Python, $ProjectRoot, $ApiLog
    $arguments = "/d /c `"$apiCommand`""
    Start-Process -FilePath $env:ComSpec -ArgumentList $arguments -WorkingDirectory $ProjectRoot -WindowStyle Hidden | Out-Null
    Write-SupervisorLog "Starting FastAPI with the project virtual environment."
}

function Wait-ForApi {
    param([int]$TimeoutSeconds = 30)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        if (Test-ApiContract) { return $true }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $deadline)
    return $false
}

function Invoke-SafeRestart {
    param([int]$ProcessId)
    if (-not (Test-DocuFlowProcess $ProcessId)) {
        Write-SupervisorLog "Refusing to stop port 8000 listener PID $ProcessId because its process identity does not match this project's virtual environment."
        return $false
    }

    $prepared = Invoke-LocalApi "/api/v1/health/prepare-restart" "POST"
    $safe = $false
    if ($prepared.Status -eq 200) {
        try {
            $safe = [bool](($prepared.Body | ConvertFrom-Json).data.safe_to_restart)
        } catch {
            $safe = $false
        }
    }
    if (-not $safe) {
        Write-SupervisorLog "Refusing to restart PID $ProcessId because the API could not confirm an idle, write-safe state."
        return $false
    }

    $currentIds = @(Get-ApiListenerIds)
    if (
        $currentIds.Count -ne 1 -or
        [int]$currentIds[0] -ne $ProcessId -or
        -not (Test-DocuFlowProcess $ProcessId)
    ) {
        if (
            $currentIds -contains $ProcessId -and
            (Test-DocuFlowProcess $ProcessId)
        ) {
            $null = Invoke-LocalApi "/api/v1/health/cancel-restart" "POST"
        }
        Write-SupervisorLog "Refusing to stop PID $ProcessId because the port owner changed after the safety check."
        return $false
    }

    try {
        Stop-Process -Id $ProcessId -ErrorAction Stop
    } catch {
        $null = Invoke-LocalApi "/api/v1/health/cancel-restart" "POST"
        Write-SupervisorLog "Could not stop verified idle DocuFlow PID $ProcessId; canceled its restart drain."
        return $false
    }
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline -and (Get-ApiListenerIds).Count -gt 0) {
        Start-Sleep -Milliseconds 250
    }
    if ((Get-ApiListenerIds).Count -gt 0) {
        Write-SupervisorLog "Verified DocuFlow PID $ProcessId did not release port 8000 after the safe-stop request."
        return $false
    }
    return $true
}

function Start-Supervisor {
    $powershell = Join-Path $PSHOME "powershell.exe"
    $arguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -Mode Monitor -ProjectRoot "{1}"' -f $PSCommandPath, $ProjectRoot
    Start-Process -FilePath $powershell -ArgumentList $arguments -WindowStyle Hidden | Out-Null
}

function Ensure-Backend {
    $mutex = New-Object System.Threading.Mutex($false, $EnsureMutexName)
    $ownsMutex = $false
    try {
        try {
            $ownsMutex = $mutex.WaitOne([TimeSpan]::FromSeconds(60))
        } catch [System.Threading.AbandonedMutexException] {
            $ownsMutex = $true
        }
        if (-not $ownsMutex) { throw "Another DocuFlow startup check is still running. Retry shortly." }

        $listenerIds = @(Get-ApiListenerIds)
        if ($listenerIds.Count -eq 0) {
            Start-DocuFlowApi
        } elseif (Test-ApiContract) {
            Write-SupervisorLog "Reusing the healthy, compatible DocuFlow API on port 8000."
            Start-Supervisor
            return
        } elseif ($listenerIds.Count -ne 1) {
            throw "Port 8000 has multiple listeners. No process was stopped."
        } elseif (-not (Test-DocuFlowProcess ([int]$listenerIds[0]))) {
            throw "Port 8000 is occupied by a process that is not this project's FastAPI backend. No process was stopped."
        } else {
            $processId = [int]$listenerIds[0]
            if (-not (Invoke-SafeRestart $processId)) {
                throw "The DocuFlow API is outdated or unresponsive, but it did not confirm that processing and database writes are idle. No process was stopped."
            }
            Start-DocuFlowApi
        }

        if (-not (Wait-ForApi 30)) {
            throw "FastAPI did not become healthy and compatible within 30 seconds. Review $ApiLog."
        }
        Start-Supervisor
        Write-SupervisorLog "DocuFlow API is ready and compatible on port 8000."
    } finally {
        if ($ownsMutex) { $mutex.ReleaseMutex() }
        $mutex.Dispose()
    }
}

function Invoke-Recovery {
    param([System.Threading.Mutex]$EnsureMutex)
    $ownsEnsureMutex = $false
    try {
        try {
            $ownsEnsureMutex = $EnsureMutex.WaitOne(0)
        } catch [System.Threading.AbandonedMutexException] {
            $ownsEnsureMutex = $true
        }
        if (-not $ownsEnsureMutex) { return $false }

        $listenerIds = @(Get-ApiListenerIds)
        if ($listenerIds.Count -eq 0) {
            Start-DocuFlowApi
            return (Wait-ForApi 30)
        }
        if ($listenerIds.Count -eq 1 -and (Test-ApiContract)) { return $true }
        if ($listenerIds.Count -ne 1) { return $false }
        $processId = [int]$listenerIds[0]
        if (-not (Invoke-SafeRestart $processId)) { return $false }
        Start-DocuFlowApi
        return (Wait-ForApi 30)
    } finally {
        if ($ownsEnsureMutex) { $EnsureMutex.ReleaseMutex() }
    }
}

function Monitor-Backend {
    $mutex = New-Object System.Threading.Mutex($false, $SupervisorMutexName)
    $ownsMutex = $false
    try {
        try {
            $ownsMutex = $mutex.WaitOne(0)
        } catch [System.Threading.AbandonedMutexException] {
            $ownsMutex = $true
        }
        if (-not $ownsMutex) { return }

        $ensureMutex = New-Object System.Threading.Mutex($false, $EnsureMutexName)
        $recoveries = New-Object 'System.Collections.Generic.List[datetime]'
        $lastRecovery = [datetime]::MinValue
        try {
            while ($true) {
                Start-Sleep -Seconds 5
                $now = Get-Date
                while ($recoveries.Count -gt 0 -and ($now - $recoveries[0]).TotalMinutes -ge $RecoveryWindowMinutes) {
                    $recoveries.RemoveAt(0)
                }

                $listenerIds = @(Get-ApiListenerIds)
                if ($listenerIds.Count -eq 1 -and (Test-ApiContract)) { continue }
                if ($listenerIds.Count -gt 0 -and $listenerIds.Count -ne 1) { continue }
                if ($listenerIds.Count -eq 1 -and -not (Test-DocuFlowProcess ([int]$listenerIds[0]))) { continue }
                if ($recoveries.Count -ge $MaxRecoveriesPerWindow) {
                    Write-SupervisorLog "Automatic backend recovery stopped after $MaxRecoveriesPerWindow attempts in $RecoveryWindowMinutes minutes."
                    return
                }
                if (($now - $lastRecovery).TotalSeconds -lt $RecoveryCooldownSeconds) { continue }

                $lastRecovery = $now
                if (Invoke-Recovery $ensureMutex) {
                    $recoveries.Add($now)
                    Write-SupervisorLog "Backend recovery completed successfully."
                } else {
                    $recoveries.Add($now)
                    Write-SupervisorLog "Backend recovery attempt failed; the supervisor will observe the cooldown before retrying."
                }
            }
        } finally {
            $ensureMutex.Dispose()
        }
    } finally {
        if ($ownsMutex) { $mutex.ReleaseMutex() }
        $mutex.Dispose()
    }
}

if ($Mode -eq "Ensure") {
    Ensure-Backend
} else {
    Monitor-Backend
}
