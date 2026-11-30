# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Use a process-local PSDrive backed by a temporary directory, not a real DUT volume.
$ErrorActionPreference = 'Stop'
$helper = Join-Path $PSScriptRoot '..\fast_api_resources\fast_api_workload.ps1'
$messages = [Collections.Generic.List[string]]::new()
function log {
    param([Parameter(ValueFromPipeline)]$msg)
    process { $messages.Add($msg) }
}
function Assert-Rejected([scriptblock]$Action, [string]$Expected) {
    $failure = ''
    try { & $Action | Out-Null } catch { $failure = $_.Exception.Message }
    if (-not $failure.Contains($Expected)) { throw " ERROR - Expected '$Expected', got '$failure'." }
}

$before = @{}
foreach ($name in 'UV_CACHE_DIR', 'TEMP', 'TMP', 'TMPDIR') {
    $before[$name] = [Environment]::GetEnvironmentVariable($name)
}
$letter = 90..65 | ForEach-Object { [char]$_ } | Where-Object { -not (Get-PSDrive -Name $_ -ErrorAction SilentlyContinue) } | Select-Object -First 1
if (-not $letter) { throw " ERROR - No unused test drive letter." }
$drive = "${letter}:"
function Get-Volume {
    param($DriveLetter, $ErrorAction)
    if ($DriveLetter -ne $letter) { throw "Unexpected volume query: $DriveLetter" }
    [pscustomobject]@{ DriveType = 'Fixed'; FileSystem = 'ReFS' }
}

$fixture = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ("hobl-fastapi-" + [guid]::NewGuid()))
$testDrive = $null
try {
    $default = & $helper
    $scriptDrive = Split-Path -Qualifier $PSScriptRoot
    if ($default.Checkout -ne "$scriptDrive\fastapi" -or $default.Venv -ne "$scriptDrive\hobl_bin\fast_api_resources\.venv") {
        throw " ERROR - Unconfigured workload paths changed."
    }
    foreach ($name in $before.Keys) {
        if ([Environment]::GetEnvironmentVariable($name) -cne $before[$name]) { throw " ERROR - Unconfigured workload changed $name." }
    }
    Assert-Rejected { & $helper "${drive}\somewhere" } 'Expected a drive letter'
    Assert-Rejected { & $helper $drive } 'mounted local filesystem'

    $testDrive = New-PSDrive -Name $letter -PSProvider FileSystem -Root $fixture.FullName -Scope Script
    $root = "$drive\hobl_workloads\fast_api"
    New-Item -ItemType Directory -Path $root -Force | Out-Null
    New-Item -ItemType File -Path "$root\tmp" | Out-Null
    Assert-Rejected { & $helper $drive } 'Cannot use FastAPI workload drive'
    Remove-Item -LiteralPath "$root\tmp"

    $paths = & $helper $drive
    if ($paths.Checkout -ne "$root\fastapi" -or $paths.Venv -ne "$root\.venv" -or
        $env:UV_CACHE_DIR -ne "$root\uv-cache" -or $env:TEMP -ne "$root\tmp" -or
        $env:TMP -ne $env:TEMP -or $env:TMPDIR -ne $env:TEMP) { throw " ERROR - Workload paths were not redirected together." }
    foreach ($dir in $env:TEMP, $env:UV_CACHE_DIR) {
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { throw " ERROR - Missing workload directory: $dir" }
    }
    foreach ($value in 'ReFS', $paths.Checkout, $paths.Venv, $env:UV_CACHE_DIR, $env:TEMP) {
        if (-not $messages[-1].Contains($value)) { throw " ERROR - Missing from workload log: $value" }
    }
    Write-Host "PASS: default layout, rejected volumes, workload paths, cache/temp and filesystem logging."
} finally {
    foreach ($name in $before.Keys) { [Environment]::SetEnvironmentVariable($name, $before[$name], 'Process') }
    if ($testDrive) { Remove-PSDrive -Name $letter -Scope Script }
    Remove-Item -LiteralPath $fixture.FullName -Recurse -Force
}
