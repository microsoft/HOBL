# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [string]$logFile = "",
    [string]$WorkloadDrive = "",
    [string]$ExpectedVolumeId = ""
)

$scriptDrive = Split-Path -Qualifier $PSScriptRoot
if (-not $logFile) { $logFile = "$scriptDrive\hobl_data\net_aspire_teardown.log" }

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# Refresh PATH from Machine+User environment so dotnet (installed via winget during prep)
# is visible to this session. The HOBL RPC service started before prep ran, so the inherited
# PATH is stale and does not include the newly installed SDK without this refresh.
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
$dotnetDir = Join-Path $env:ProgramFiles "dotnet"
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

$workload = & "$PSScriptRoot\net_aspire_workload.ps1" -WorkloadDrive $WorkloadDrive -ExpectedVolumeId $ExpectedVolumeId
$aspireDir = $workload.Checkout
$dotnetCmd = Get-Command dotnet -ErrorAction SilentlyContinue
if (-not $dotnetCmd) {
    " ERROR - dotnet not found on PATH. Prep may not have completed." | log
    Exit 1
}
$env:DOTNET_INSTALL_DIR = Split-Path -Parent $dotnetCmd.Source

if (Test-Path $aspireDir) {
    "-- Cleaning Aspire build artifacts" | log
    Set-Location $aspireDir
    if ($workload.SdkVersion) {
        try {
            & "$PSScriptRoot\net_aspire_sdk.ps1" -Checkout $aspireDir -SdkVersion $workload.SdkVersion | Out-Null
        } catch {
            Exit 1
        }
    }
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