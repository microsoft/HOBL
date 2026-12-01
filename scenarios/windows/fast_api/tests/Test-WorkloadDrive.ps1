# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Use a process-local PSDrive backed by a temporary directory, not a real DUT volume.
$ErrorActionPreference = 'Stop'
$helper = Join-Path $PSScriptRoot '..\fast_api_resources\fast_api_workload.ps1'
$pinned = @{ PythonVersion = '3.12.10-arm' }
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

# Exercise the real parameter binder without running machine prep.
$prep = Get-Command (Join-Path $PSScriptRoot '..\fast_api_resources\fast_api_prep.ps1')
$bind = [scriptblock]::Create($prep.ScriptBlock.Ast.ParamBlock.Extent.Text)
& $bind -PrepReceipt 'next-layout.ready'
foreach ($invalid in '..\other.ready', 'E:\other.ready', 'other.ready:stream', 'NUL.ready', 'other.txt') {
    Assert-Rejected { & $bind -PrepReceipt $invalid } 'PrepReceipt'
}

$before = @{}
foreach ($name in 'UV_CACHE_DIR', 'TEMP', 'TMP', 'TMPDIR', 'PYTHONHOME', 'PYTHONPATH') {
    $before[$name] = [Environment]::GetEnvironmentVariable($name)
}
$letter = 90..65 | ForEach-Object { [char]$_ } | Where-Object { -not (Get-PSDrive -Name $_ -ErrorAction SilentlyContinue) } | Select-Object -First 1
if (-not $letter) { throw " ERROR - No unused test drive letter." }
$drive = "${letter}:"
$volumeId = [guid]::NewGuid().ToString()
$volumePath = "\\?\Volume{$volumeId}\"
$differentVolumeAt = $null
function Get-Volume {
    param($DriveLetter, $FilePath, $ErrorAction)
    if ($FilePath -and $FilePath -eq $differentVolumeAt) {
        return [pscustomobject]@{ UniqueId = 'other-volume'; FileSystem = 'ReFS' }
    }
    if (-not $FilePath -and $DriveLetter -ne $letter) { throw "Unexpected volume query: $DriveLetter" }
    [pscustomobject]@{ DriveType = 'Fixed'; FileSystem = 'ReFS'; Path = $volumePath; UniqueId = $volumePath }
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
    Assert-Rejected { & $helper "${drive}\somewhere" @pinned } 'Expected a drive letter'
    Assert-Rejected { & $helper $drive @pinned } 'mounted local filesystem'

    $testDrive = New-PSDrive -Name $letter -PSProvider FileSystem -Root $fixture.FullName -Scope Script
    $root = "$drive\hobl_workloads\fast_api"
    # A ReFS label and drive type alone must not qualify a non-Dev volume.
    if ([IO.DriveInfo]::new($env:SystemDrive).DriveFormat -eq 'NTFS') {
        & {
            function Get-Volume {
                [pscustomobject]@{ DriveLetter = $letter; DriveType = 'Fixed'; FileSystem = 'ReFS'
                    UniqueId = $volumeId; Path = "$env:SystemDrive\" }
            }
            $probe = Join-Path $PSScriptRoot '..\fast_api_resources\fast_api_dev_drive.ps1'
            if (@(& $probe).Count) { throw " ERROR - A filesystem name was mistaken for a Windows Dev Drive." }
            Assert-Rejected { & $helper $drive @pinned -RequireDevDrive -ValidateOnly } 'not a Windows Dev Drive'
        }
    }
    Assert-Rejected { & $helper $drive @pinned -ExpectedVolumeId ([guid]::NewGuid()) } 'changed after HOBL checked prep'
    $null = & $helper $drive @pinned -ExpectedVolumeId $volumeId -ValidateOnly
    foreach ($name in $before.Keys) {
        if ([Environment]::GetEnvironmentVariable($name) -cne $before[$name]) { throw " ERROR - Machine setup would inherit workload $name." }
    }
    if (Test-Path -LiteralPath $root) { throw " ERROR - Preflight wrote to the workload drive." }

    New-Item -ItemType Directory -Path $root -Force | Out-Null
    $differentVolumeAt = (Get-Item -LiteralPath "$drive\hobl_workloads").FullName
    Assert-Rejected { & $helper $drive @pinned } 'different volume'
    if (Test-Path -LiteralPath "$root\tmp") { throw " ERROR - Created temp under a redirected parent." }
    $differentVolumeAt = $null
    New-Item -ItemType File -Path "$root\tmp" | Out-Null
    Assert-Rejected { & $helper $drive @pinned } 'Expected a directory'
    Remove-Item -LiteralPath "$root\tmp"

    foreach ($leaf in 'fastapi', '.venv', "python-$($pinned.PythonVersion)", 'uv-cache', 'tmp') {
        $dir = New-Item -ItemType Directory -Path "$root\$leaf"
        $differentVolumeAt = $dir.FullName
        Assert-Rejected { & $helper $drive @pinned } 'different volume'
    }
    $differentVolumeAt = $null
    $env:PYTHONHOME = $env:PYTHONPATH = 'must-not-override-the-private-runtime'
    $paths = & $helper $drive @pinned -ExpectedVolumeId $volumeId
    if ($paths.Checkout -ne "$root\fastapi" -or $paths.Venv -ne "$root\.venv" -or $paths.Runtime -ne "$root\python-$($pinned.PythonVersion)" -or
        $env:PYTHONHOME -or $env:PYTHONPATH -or
        $env:UV_CACHE_DIR -ne "$root\uv-cache" -or $env:TEMP -ne "$root\tmp" -or
        $env:TMP -ne $env:TEMP -or $env:TMPDIR -ne $env:TEMP) { throw " ERROR - Workload paths were not redirected together." }
    foreach ($dir in $env:TEMP, $env:UV_CACHE_DIR) {
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { throw " ERROR - Missing workload directory: $dir" }
    }
    foreach ($value in 'ReFS', $volumePath, $paths.Checkout, $paths.Venv, $paths.Runtime, $env:UV_CACHE_DIR, $env:TEMP) {
        if (-not $messages[-1].Contains($value)) { throw " ERROR - Missing from workload log: $value" }
    }
    Write-Host "PASS: inherited toolchain temp, volume identity, redirected directories, workload cache/temp and logging."
} finally {
    foreach ($name in $before.Keys) { [Environment]::SetEnvironmentVariable($name, $before[$name], 'Process') }
    if ($testDrive) { Remove-PSDrive -Name $letter -Scope Script }
    Remove-Item -LiteralPath $fixture.FullName -Recurse -Force
}
