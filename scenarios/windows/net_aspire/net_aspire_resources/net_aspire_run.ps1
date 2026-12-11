# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [string]$logFile = "",
    [string]$startTime = (Get-Date).ToString("o"),
    [string]$WorkloadDrive = "",
    [switch]$binlog,
    [switch]$defenderExclusion,
    [switch]$defenderProcessExclusion,
    [switch]$playwrightBrowsers,
    [ValidateSet("default", "x86", "x64", "arm64")]
    [string]$protobufToolsCpu = "default"
)

# Require PowerShell > 7
$required = [version]"7.0"
if (-not $PSVersionTable.PSVersion) {
    Write-Host "Cannot determine PowerShell version; aborting." -ForegroundColor Red
    Exit 1
}
if ([version]$PSVersionTable.PSVersion -le $required) {
    Write-Host "This script requires PowerShell greater than $required. Current: $($PSVersionTable.PSVersion)" -ForegroundColor Yellow
    Write-Host "Please install PowerShell 7 or later from https://aka.ms/powershell" -ForegroundColor Yellow
    Exit 1
}

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# 9F0F6E2E-8D06-4D2F-B8F5-6F1F2D5A1C01 is a custom provider we use to emit phase markers from the scenario script (optional, may not be present)
if (-not ('HoblRunPhaseProvider' -as [type])) {
    Add-Type -TypeDefinition @"
using System.Diagnostics.Tracing;

[EventSource(Name = "HOBL-Scenario-Phases", Guid = "9f0f6e2e-8d06-4d2f-b8f5-6f1f2d5a1c01")]
public sealed class HoblRunPhaseProvider : EventSource
{
    public static readonly HoblRunPhaseProvider Log = new HoblRunPhaseProvider();

    [Event(1, Level = EventLevel.Informational)]
    public void Phase(string marker, string scenario)
    {
        WriteEvent(1, marker, scenario);
    }
}
"@
}

function Write-RunPhaseMarker {
    param([string]$Marker)

    try {
        [HoblRunPhaseProvider]::Log.Phase($Marker, "net_aspire")
    } catch {
    }
}

# Configuration
$scriptDrive = Split-Path -Qualifier $PSScriptRoot

# Refresh PATH from Machine+User environment so dotnet (installed via winget during prep)
# is visible to this session. The HOBL RPC service started before prep ran, so the inherited
# PATH is stale and does not include C:\Program Files\dotnet without this refresh.
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

# Fallback: ensure the default dotnet install directory is on PATH even if the env var
# was not updated (e.g. dotnet installed by a non-winget installer that did not update PATH).
$dotnetDir = "C:\Program Files\dotnet"
if ((Test-Path "$dotnetDir\dotnet.exe") -and (";$env:Path;" -notlike "*;$dotnetDir;*")) {
    $env:Path = "$dotnetDir;$env:Path"
}

if (-not (Test-Path "$scriptDrive\hobl_data")) {
    Write-Host " ERROR - Required directory not found: $scriptDrive\hobl_data" -ForegroundColor Red
    Exit 1
}
if (-not (Test-Path "$scriptDrive\hobl_bin")) {
    Write-Host " ERROR - Required directory not found: $scriptDrive\hobl_bin" -ForegroundColor Red
    Exit 1
}

if (-not $logFile) { $logFile = "$scriptDrive\hobl_data\net_aspire_run.log" }
$metricsFile = "$scriptDrive\hobl_data\net_aspire_results.csv"
$traceFile = "$scriptDrive\hobl_data\net_aspire_results.trace"

# Ensure log directory exists
$logDir = Split-Path $logFile -Parent
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }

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

function check {
    param($code)
    if ($code -ne 0) {
        " ERROR - Last command failed." | log
        removeDefenderExclusions
        Exit 1
    }
}

# Defender exclusions added by -defenderExclusion are recorded here so they can still be
# removed if a run is interrupted (the next run and the teardown script also check it).
# One entry per line: a path exclusion, or "process<TAB><image path>" for a process exclusion.
$defenderExclusionStateFile = "$scriptDrive\hobl_bin\net_aspire_defender_exclusions.txt"

function removeDefenderExclusions {
    if (-not (Test-Path $defenderExclusionStateFile)) { return }
    $entries = @(Get-Content $defenderExclusionStateFile | Where-Object { $_ })
    $paths = @($entries | Where-Object { $_ -notmatch "^process`t" })
    $processes = @($entries | Where-Object { $_ -match "^process`t" } | ForEach-Object { ($_ -split "`t", 2)[1] })
    if ($entries.Count -gt 0) {
        "-- Removing Defender exclusions added by net_aspire: $(($paths + $processes) -join '; ')" | log
        try {
            if ($paths.Count -gt 0) { Remove-MpPreference -ExclusionPath $paths -ErrorAction Stop }
            if ($processes.Count -gt 0) { Remove-MpPreference -ExclusionProcess $processes -ErrorAction Stop }
        } catch {
            " ERROR - Failed to remove Defender exclusions: $($_.Exception.Message)" | log
            return
        }
    }
    Remove-Item $defenderExclusionStateFile -Force
}

function addDefenderExclusions {
    param([string[]]$paths, [string[]]$processes = @())
    $principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        " ERROR - -defenderExclusion requires an elevated (administrator) session." | log
        Exit 1
    }
    try {
        $status = Get-MpComputerStatus -ErrorAction Stop
        $preference = Get-MpPreference -ErrorAction Stop
        $existing = @($preference.ExclusionPath | Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') })
        $existingProcesses = @($preference.ExclusionProcess | Where-Object { $_ })
    } catch {
        " ERROR - Microsoft Defender is not available: $($_.Exception.Message)" | log
        Exit 1
    }
    "-- Defender: AMRunningMode=$($status.AMRunningMode), RealTimeProtectionEnabled=$($status.RealTimeProtectionEnabled), IsTamperProtected=$($status.IsTamperProtected)" | log

    # Only add (and later remove) exclusions that do not exist yet, so existing lab exclusions are preserved.
    $paths | Where-Object { $existing -contains $_ } | ForEach-Object { "   Already excluded, left unchanged: $_" | log }
    $processes | Where-Object { $existingProcesses -contains $_ } | ForEach-Object { "   Process already excluded, left unchanged: $_" | log }
    $toAdd = @($paths | Where-Object { $existing -notcontains $_ })
    $processesToAdd = @($processes | Where-Object { $existingProcesses -notcontains $_ })
    if ($toAdd.Count + $processesToAdd.Count -gt 0) {
        # Record before adding so an interrupted run can still be cleaned up.
        Set-Content -Path $defenderExclusionStateFile -Value (@($toAdd) + @($processesToAdd | ForEach-Object { "process`t$_" })) -Encoding utf8
        try {
            if ($toAdd.Count -gt 0) { Add-MpPreference -ExclusionPath $toAdd -ErrorAction Stop }
            if ($processesToAdd.Count -gt 0) { Add-MpPreference -ExclusionProcess $processesToAdd -ErrorAction Stop }
        } catch {
            " ERROR - Failed to add Defender exclusions: $($_.Exception.Message)" | log
            removeDefenderExclusions
            Exit 1
        }
    }

    $preference = Get-MpPreference
    $effective = @($preference.ExclusionPath | Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') })
    $effectiveProcesses = @($preference.ExclusionProcess | Where-Object { $_ })
    $missing = @($paths | Where-Object { $effective -notcontains $_ }) + @($processes | Where-Object { $effectiveProcesses -notcontains $_ })
    if ($missing.Count -gt 0) {
        " ERROR - Defender exclusions not in effect (blocked by policy?): $($missing -join '; ')" | log
        removeDefenderExclusions
        Exit 1
    }
    "-- Defender exclusions in effect: $($paths -join '; ')" | log
    if ($processes.Count -gt 0) { "-- Defender process exclusions in effect: $($processes -join '; ')" | log }
}

function Test-Arm64Executable {
    param([string]$Path)

    # PE header: "MZ" DOS signature, e_lfanew at 0x3C, then "PE\0\0" and Machine 0xAA64 (ARM64).
    $stream = [System.IO.File]::OpenRead($Path)
    try {
        $reader = [System.IO.BinaryReader]::new($stream)
        if ($stream.Length -lt 64 -or $reader.ReadUInt16() -ne 0x5A4D) {
            return $false
        }
        $stream.Position = 0x3C
        $peOffset = $reader.ReadUInt32()
        if ($peOffset -lt 64 -or $peOffset -gt ($stream.Length - 6)) {
            return $false
        }
        $stream.Position = $peOffset
        return ($reader.ReadUInt32() -eq 0x00004550 -and $reader.ReadUInt16() -eq 0xAA64)
    } finally {
        $stream.Dispose()
    }
}

"-- net_aspire run started" | log
Write-RunPhaseMarker "phase.run_prep.start"

# Remove exclusions left by an interrupted earlier run (no-op when none were recorded).
removeDefenderExclusions

if ($protobufToolsCpu -eq "arm64") {
    $arm64ToolsDir = "$scriptDrive\hobl_bin\grpc-tools-arm64\2.86.0"
    $arm64Protoc = Join-Path $arm64ToolsDir "protoc.exe"
    $arm64GrpcPlugin = Join-Path $arm64ToolsDir "grpc_csharp_plugin.exe"
    foreach ($toolPath in @($arm64Protoc, $arm64GrpcPlugin)) {
        if (-not (Test-Path -LiteralPath $toolPath -PathType Leaf)) {
            " ERROR - Native Grpc.Tools 2.86.0 tool not found: $toolPath. Extract the Windows ARM64 codegen bundle to $arm64ToolsDir." | log
            Exit 1
        }
        try {
            $isArm64Tool = Test-Arm64Executable $toolPath
        } catch {
            " ERROR - Could not read native Grpc.Tools executable: $toolPath. $($_.Exception.Message)" | log
            Exit 1
        }
        if (-not $isArm64Tool) {
            " ERROR - Expected a native Windows ARM64 executable at $toolPath." | log
            Exit 1
        }
    }
}

$aspireDir = & "$PSScriptRoot\net_aspire_workload.ps1" -WorkloadDrive $WorkloadDrive -ErrorAction Stop

# Change to aspire directory
if (-not (Test-Path $aspireDir)) {
    " ERROR - Aspire directory not found: $aspireDir" | log
    " ERROR - Please run net_aspire_prep.ps1 first" | log
    Exit 1
}
Set-Location $aspireDir
"Current directory: $(Get-Location)" | log

# Verify Aspire.slnx exists
if (-not (Test-Path ".\Aspire.slnx")) {
    " ERROR - Aspire.slnx not found in $aspireDir" | log
    Exit 1
}

# ARM64 workaround: Redirect the Arcade SDK's runtime bootstrap to the system SDK.
#
# The Aspire repo uses Microsoft's Arcade SDK, which includes an MSBuild task called
# InstallDotNetCore. This task runs DURING the build (not before it) and downloads
# additional .NET runtimes into a local .dotnet directory (e.g. C:\aspire_pr22815\.dotnet\).
# The problem: those downloaded runtimes are x64-only, which causes hostpolicy.dll
# load failures (HRESULT 0x800700C1 = bad image format) on ARM64 hosts.
#
# Setting DOTNET_INSTALL_DIR tells the Arcade SDK "the .NET install lives here" —
# so instead of creating C:\aspire_pr22815\.dotnet\ with x64 binaries, it points at
# C:\Program Files\dotnet where the correct ARM64 SDK and runtimes were installed
# during prep. The Arcade bootstrap sees the runtimes already exist and skips the
# x64 download entirely.
#
# This must be set in every process because HOBL launches run in a separate shell
# that doesn't inherit env vars set during prep.
$env:DOTNET_INSTALL_DIR = "C:\Program Files\dotnet"
"-- DOTNET_INSTALL_DIR set to '$($env:DOTNET_INSTALL_DIR)' (prevents Arcade SDK from downloading x64 runtimes)" | log
$dotnetCmd = Get-Command dotnet -ErrorAction SilentlyContinue
if (-not $dotnetCmd) {
    " ERROR - dotnet not found on PATH. Prep may not have completed, or PATH was not refreshed." | log
    " ERROR - PATH: $env:Path" | log
    Exit 1
}
"-- dotnet on PATH: $($dotnetCmd.Source)" | log
"-- Active SDK version: $(dotnet --version 2>&1)" | log
"-- All installed SDKs:" | log
dotnet --list-sdks 2>&1 | ForEach-Object { "   $_" | log }

# Increase Playwright browser download timeout (default is too short for slow CDN)
$env:PLAYWRIGHT_DOWNLOAD_CONNECTION_TIMEOUT = "300000"
"-- Set PLAYWRIGHT_DOWNLOAD_CONNECTION_TIMEOUT=300000 (5 minutes)" | log

# ============================================================================
# Optional: Microsoft Defender exclusions (experiment; removed after the build)
# ============================================================================
if ($defenderExclusion) {
    # Run from the repo so a NuGet.config globalPackagesFolder override (or the workload drive's
    # NUGET_PACKAGES) is honored.
    $nugetLocals = (dotnet nuget locals global-packages --list 2>&1) -join "`n"
    if ($nugetLocals -match '(?m)global-packages:\s*(.+?)\s*$') {
        $nugetPackagesDir = $Matches[1]
    } else {
        " ERROR - Could not determine the NuGet global-packages folder: $nugetLocals" | log
        Exit 1
    }
    $exclusionPaths = @($aspireDir, $nugetPackagesDir, (Split-Path $dotnetCmd.Source -Parent)) | ForEach-Object { $_.TrimEnd('\') }
    foreach ($p in $exclusionPaths) {
        if (-not (Test-Path $p)) {
            " ERROR - Defender exclusion path not found: $p" | log
            Exit 1
        }
    }
    $exclusionProcesses = @()
    if ($defenderProcessExclusion) {
        # Build processes of the active SDK: dotnet host, MSBuild nodes, the compiler server and its csc fallback.
        $sdkDir = Join-Path (Split-Path $dotnetCmd.Source -Parent) "sdk\$((dotnet --version 2>&1 | Out-String).Trim())"
        $exclusionProcesses = @($dotnetCmd.Source, "$sdkDir\MSBuild.exe", "$sdkDir\Roslyn\bincore\VBCSCompiler.exe", "$sdkDir\Roslyn\bincore\csc.exe")
        foreach ($p in $exclusionProcesses) {
            if (-not (Test-Path $p)) {
                " ERROR - Defender process exclusion image not found: $p" | log
                Exit 1
            }
        }
    }
    addDefenderExclusions -paths $exclusionPaths -processes $exclusionProcesses
}

# ============================================================================
# Clean phase (not timed)
# ============================================================================
"-- net_aspire clean started" | log
dotnet clean Aspire.slnx > "$logDir\net_aspire_clean.log" 2>&1
check($lastexitcode)
"-- net_aspire clean completed" | log

# ============================================================================
# Restore phase (not timed)
# ============================================================================
"-- net_aspire restore started" | log
dotnet restore Aspire.slnx > "$logDir\net_aspire_restore.log" 2>&1
check($lastexitcode)
"-- net_aspire restore completed" | log

# ============================================================================
# Build phase (timed)
# ============================================================================
$buildArgs = @("build", "Aspire.slnx", "--no-restore")
if ($playwrightBrowsers) {
    # A global -p:InstallBrowsersForPlaywright=true would also reach Aspire.EndToEnd.Tests, so a hook
    # file sets it only in the four projects that installed browsers locally on Windows in v17.0.0.
    # CustomBeforeMicrosoftCommonTargets is not usable: the Arcade SDK sets it.
    $playwrightTargets = Join-Path $PSScriptRoot "net_aspire_playwright_browsers.targets"
    if (-not (Test-Path $playwrightTargets)) {
        " ERROR - Playwright browser hook not found: $playwrightTargets" | log
        removeDefenderExclusions
        Exit 1
    }
    $buildArgs += "-p:CustomAfterMicrosoftCommonTargets=$playwrightTargets"
    "-- Playwright browser install enabled for the four Aspire v17.0.0 local Windows projects: $playwrightTargets" | log
}
if ($protobufToolsCpu -eq "arm64") {
    $buildArgs += "-p:Protobuf_ProtocFullPath=$arm64Protoc"
    $buildArgs += "-p:gRPC_PluginFullPath=$arm64GrpcPlugin"
} elseif ($protobufToolsCpu -ne "default") {
    $buildArgs += "-p:Protobuf_ToolsCpu=$protobufToolsCpu"
}
if ($binlog) {
    $binlogFile = Join-Path "$scriptDrive\hobl_data" "net_aspire_build_$(Get-Date -Format 'yyyyMMdd_HHmmss_fffffff').binlog"
    $buildArgs += "-bl:$binlogFile"
    "-- Binary logging enabled (adds build overhead): $binlogFile" | log
}

"-- Build command: dotnet $($buildArgs -join ' ')" | log
"-- net_aspire build started" | log
Write-RunPhaseMarker "phase.run_prep.end"
Write-RunPhaseMarker "phase.run_build.start"

$buildDuration = Measure-Command {
    dotnet @buildArgs > "$logDir\net_aspire_build.log" 2>&1
}
check($lastexitcode)
removeDefenderExclusions

$buildTime = [math]::Round($buildDuration.TotalSeconds, 2)
"-- net_aspire build completed in ${buildTime}s" | log
Write-RunPhaseMarker "phase.run_build.end"
Write-RunPhaseMarker "phase.run_results.start"

# ============================================================================
# Calculate scenario_runtime and save metrics
# ============================================================================
$scenarioRuntime = $buildTime

"" | log
"========================================" | log
".NET Aspire Metrics Summary" | log
"========================================" | log
"Build Time:  ${buildTime}s" | log
"scenario_runtime (total): ${scenarioRuntime}s" | log
"========================================" | log

# Write metrics CSV file (key,value format)
$metricsContent = @"
scenario_runtime,$scenarioRuntime
build_time,$buildTime
"@

Set-Content -Path $metricsFile -Value $metricsContent -NoNewline
"Metrics saved to: $metricsFile" | log

# Append to .trace file for timeline correlation (key,value format)
if (-not (Test-Path $traceFile)) {
    "Creating trace file with header: $traceFile" | log
    Set-Content -Path $traceFile -Value "Timestamp,net_aspire_build_time" -Encoding UTF8
}

$elapsedTime = ((Get-Date) - [DateTime]$startTime).TotalSeconds
$traceContent = @"
$elapsedTime,$buildTime
"@

"Appending build time to trace file: $traceFile" | log  
Add-Content -Path $traceFile -Value $traceContent -Encoding UTF8

Write-RunPhaseMarker "phase.run_results.end"

Exit 0