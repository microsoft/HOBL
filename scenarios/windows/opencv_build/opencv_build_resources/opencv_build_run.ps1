# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)][ValidatePattern('^([45]\.x|[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9]+)?|[0-9a-f]{40})$')][string]$OpenCVVersion,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$Commit,
    [Parameter(Mandatory)][int]$Loop,
    [ValidatePattern('^_[A-Za-z0-9.-]+_loop[0-9]+$')][string]$Suffix,
    [string]$logFile = "",
    [string]$startTime = (Get-Date).ToString("o")
)

$binDir = Split-Path $PSScriptRoot -Parent
$dataDir = Join-Path (Split-Path $binDir -Parent) 'hobl_data'
if (-not (Test-Path -LiteralPath $dataDir -PathType Container)) {
    Write-Host " ERROR - Required directory not found: $dataDir" -ForegroundColor Red
    Exit 1
}

$prefix = "opencv_build$Suffix"
if (-not $logFile) { $logFile = Join-Path $dataDir "${prefix}_run.log" }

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
        [HoblRunPhaseProvider]::Log.Phase($Marker, "opencv_build")
    } catch {
    }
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

function check {
    param($code)
    if ($code -ne 0) {
        $code = 1
        " ERROR - Last command failed." | log
        Exit $code
    }
}

function checkCmd {
    param($code)
    if ($code -ne "True") {
        " ERROR - Last command failed." | log
        Exit 1
    }
}

Set-Content -Path $logFile -encoding utf8 "-- opencv_build_run started ($logSuffix version)"
Write-RunPhaseMarker "phase.run_prep.start"

$Env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

# Verify required commands are findable on PATH after refresh.
# Fail fast with a clear diagnostic instead of a chain of "term not recognized" errors.
foreach ($cmd in @('cmake', 'git')) {
    $resolved = Get-Command $cmd -ErrorAction SilentlyContinue
    if (-not $resolved) {
        " ERROR - Required command '$cmd' not found on PATH after refresh." | log
        " ERROR - Prep may not have completed, or the RPC service has a stale PATH." | log
        " ERROR - PATH: $env:Path" | log
        Exit 1
    }
    "Found ${cmd}: $($resolved.Source)" | log
}

$time = Get-Date -Format "HH:mm:ss"
"$time - Clean build files" | log

$work = Join-Path $binDir "opencv_build_work\$OpenCVVersion"
$actual = git -C "$work\src" rev-parse --verify HEAD
if ($LASTEXITCODE -ne 0 -or $actual -cne $Commit -or
    (Get-Content -LiteralPath "$work\build\.hobl-opencv-commit" -Raw -ErrorAction Stop) -cne $Commit) {
    " ERROR - OpenCV $OpenCVVersion is not prepared at $Commit." | log
    Exit 1
}

Set-Location -LiteralPath "$work\build" -ErrorAction Stop
"Building OpenCV $OpenCVVersion at $Commit (loop $Loop)" | log
# Redirect cmake output to per-phase logs preserved in hobl_data. Without
# redirection, stdout goes only to the RPC buffer (lost on timeout); inside
# Measure-Command, stdout is silently discarded entirely.
$logDir = Split-Path $logFile -Parent
$cleanLog = "$logDir\${prefix}_clean.log"
$buildLog = "$logDir\${prefix}_build.log"
$installLog = "$logDir\${prefix}_install.log"
"Clean output: $cleanLog" | log
cmake --build . --target clean --config Release *> $cleanLog
check($lastexitcode)

$time = Get-Date -Format "HH:mm:ss"
"$time - Build OpenCV Project" | log
"Build output: $buildLog" | log
Write-RunPhaseMarker "phase.run_prep.end"
Write-RunPhaseMarker "phase.run_build.start"

$buildDuration = Measure-Command {
    cmake --build . --config Release *> $buildLog
}
if ($lastexitcode -ne 0) {
    " ERROR - cmake build failed. See $buildLog for details." | log
    Exit 1
}

$buildTime = [math]::Round($buildDuration.TotalSeconds, 2)
$scenarioRuntime = $buildTime
Write-RunPhaseMarker "phase.run_build.end"
Write-RunPhaseMarker "phase.run_results.start"

$time = Get-Date -Format "HH:mm:ss"
"$time - OpenCV build completed in ${buildTime}s" | log

$time = Get-Date -Format "HH:mm:ss"
"$time - Build OpenCV Install Project" | log
"Install output: $installLog" | log
cmake --build . --target INSTALL --config Release *> $installLog
if ($lastexitcode -ne 0) {
    " ERROR - cmake INSTALL failed. See $installLog for details." | log
    Exit 1
}

$time = Get-Date -Format "HH:mm:ss"
"$time - OpenCV completed building" | log


$time = Get-Date -Format "HH:mm:ss"
"$time - Confirm build by running opencv_version.exe" | log
$versionExe = @(Get-Content -LiteralPath 'install_manifest.txt' -ErrorAction Stop |
    Where-Object { (Split-Path $_ -Leaf) -eq 'opencv_version.exe' })
if ($versionExe.Count -ne 1 -or -not (Test-Path -LiteralPath $versionExe[0] -PathType Leaf)) {
    " ERROR - INSTALL did not produce one opencv_version.exe." | log
    exit 1
}
& $versionExe[0]
check($lastexitcode)

# Print metrics summary
"" | log
"========================================" | log
"OpenCV Build Metrics Summary" | log
"========================================" | log
"Build Time:       ${buildTime}s" | log
"Architecture:     $logSuffix" | log
"Scenario Runtime: ${scenarioRuntime}s" | log
"========================================" | log

# Write metrics CSV file (key,value format - HOBL convention)
$outputDir = Split-Path $logFile -Parent
$resultsFile = Join-Path $outputDir "${prefix}_results.csv"
$traceFile = Join-Path $outputDir "${prefix}_results.trace"

$metricsContent = @(
    "scenario_runtime,$scenarioRuntime"
    "build_time,$buildTime"
    "architecture,$logSuffix"
    "opencv_ref,$OpenCVVersion"
    "opencv_commit,$Commit"
    "loop,$Loop"
)
$metricsContent | Set-Content $resultsFile -Encoding UTF8
"Metrics saved to: $resultsFile" | log

 # create .trace header if not exists
if (-not (Test-Path $traceFile)) {
    "Creating trace file with header: $traceFile" | log
    Set-Content -Path $traceFile -Value "Timestamp,opencv_build_time" -Encoding UTF8
}

$elapsedTime = ((Get-Date) - [DateTime]$startTime).TotalSeconds
$traceContent = @"
$elapsedTime,$buildTime
"@

"Appending build time to trace file: $traceFile" | log  
Add-Content -Path $traceFile -Value $traceContent -Encoding UTF8


"-- opencv_build_run completed ($logSuffix version)" | log
Write-RunPhaseMarker "phase.run_results.end"

Exit 0
