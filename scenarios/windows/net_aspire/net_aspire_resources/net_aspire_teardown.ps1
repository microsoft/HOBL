# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [string]$logFile = "",
    [string]$WorkloadDrive = ""
)

$scriptDrive = Split-Path -Qualifier $PSScriptRoot
if (-not $logFile) { $logFile = "$scriptDrive\hobl_data\net_aspire_teardown.log" }

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# Refresh PATH from Machine+User environment so dotnet (installed via winget during prep)
# is visible to this session. The HOBL RPC service started before prep ran, so the inherited
# PATH is stale and does not include C:\Program Files\dotnet without this refresh.
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
$dotnetDir = "C:\Program Files\dotnet"
if ((Test-Path "$dotnetDir\dotnet.exe") -and (";$env:Path;" -notlike "*;$dotnetDir;*")) {
    $env:Path = "$dotnetDir;$env:Path"
}

# Determine processor architecture for log file naming
$osInfo = Get-CimInstance Win32_OperatingSystem
$arch = $osInfo.OSArchitecture
$processorArch = $env:PROCESSOR_ARCHITECTURE

if ($arch -eq "64-bit" -and $processorArch -eq "AMD64") {
    $logSuffix = "x64"
} elseif ($arch -match "ARM" -or $processorArch -match "ARM") {
    $logSuffix = "ARM64"
} else {
    Write-Host " ERROR - Unsupported architecture: $arch (Processor: $processorArch)" -ForegroundColor Red
    Exit 1
}

# Update log file name to include architecture
$logFile = $logFile -replace "\.log$", "_$($logSuffix.ToLower()).log"

function log {
    [CmdletBinding()] Param([Parameter(ValueFromPipeline)] $msg)
    process {
        if ($msg -Match " ERROR - ") {
            Write-Host $msg -ForegroundColor Red
        } else {
            Write-Host $msg
        }
        Add-Content -Path $logFile -encoding utf8 "$msg"
    }
}

Set-Content -Path $logFile -encoding utf8 "-- net_aspire teardown started ($logSuffix version)"

# Safety net: remove Defender exclusions left by an interrupted net_aspire_run.ps1 -defenderExclusion run.
$defenderExclusionStateFile = "$scriptDrive\hobl_bin\net_aspire_defender_exclusions.txt"
if (Test-Path $defenderExclusionStateFile) {
    # One entry per line: a path exclusion, or "process<TAB><image path>" for a process exclusion.
    $entries = @(Get-Content $defenderExclusionStateFile | Where-Object { $_ })
    $paths = @($entries | Where-Object { $_ -notmatch "^process`t" })
    $processes = @($entries | Where-Object { $_ -match "^process`t" } | ForEach-Object { ($_ -split "`t", 2)[1] })
    "-- Removing leftover Defender exclusions: $(($paths + $processes) -join '; ')" | log
    try {
        if ($paths.Count -gt 0) { Remove-MpPreference -ExclusionPath $paths -ErrorAction Stop }
        if ($processes.Count -gt 0) { Remove-MpPreference -ExclusionProcess $processes -ErrorAction Stop }
        Remove-Item $defenderExclusionStateFile -Force
    } catch {
        " ERROR - Failed to remove Defender exclusions: $($_.Exception.Message)" | log
    }
}

$aspireDir = & "$PSScriptRoot\net_aspire_workload.ps1" -WorkloadDrive $WorkloadDrive -ErrorAction Stop
if (Test-Path $aspireDir) {
    "-- Cleaning Aspire build artifacts" | log
    Set-Location $aspireDir
    dotnet clean Aspire.slnx 2>&1 | Out-Null
    "   Clean completed" | log
} else {
    "-- Aspire directory not found, nothing to clean" | log
}

# Kill any lingering dotnet.exe processes
$dotnetProcs = Get-Process -Name "dotnet" -ErrorAction SilentlyContinue
if ($dotnetProcs) {
    "-- Stopping $($dotnetProcs.Count) dotnet.exe process(es)" | log
    $dotnetProcs | Stop-Process -Force -ErrorAction SilentlyContinue
    "   dotnet.exe processes stopped" | log
} else {
    "-- No dotnet.exe processes found" | log
}

"-- net_aspire teardown completed ($logSuffix version)" | log
Exit 0