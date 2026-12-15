# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [string]$WorkloadDrive,
    [string]$PythonVersion,
    [switch]$ValidateOnly,
    [switch]$DiscoverDevDrive
)

function Test-DevDrive {
    param([string]$Drive)
    $ErrorActionPreference = 'Continue'
    $PSNativeCommandUseErrorActionPreference = $false
    $output = & fsutil.exe devdrv query $Drive 2>&1
    $exitCode = $LASTEXITCODE
    $lines = @($output | ForEach-Object { $_.ToString().Trim() })
    $firstLine = if ($lines.Count -gt 0) { $lines[0] } else { '' }
    if ($exitCode -ne 0) {
        throw "fsutil devdrv query $Drive failed (exit $exitCode): $($lines -join ' ')"
    }
    switch -Exact ($firstLine) {
        'This is a trusted developer volume.' { return $true }
        'This is not a developer volume.' { return $false }
        'The volume is formatted as a developer volume but is not trusted on this machine.' { return $false }
        default { throw "Unexpected fsutil devdrv query $Drive output: '$firstLine'" }
    }
}

if ($DiscoverDevDrive) {
    $ErrorActionPreference = 'Stop'
    Get-Volume | Where-Object {
        $_.DriveLetter -match '\A[A-Z]\z' -and $_.DriveType -eq 'Fixed' -and $_.FileSystem -eq 'ReFS' -and
            $_.Path -and (Test-Path -LiteralPath "$($_.DriveLetter):\" -PathType Container) -and
            (Test-DevDrive "$($_.DriveLetter):")
    } | Sort-Object DriveLetter | ForEach-Object { "$($_.DriveLetter): $($_.Path)" }
    return
}

if (-not $WorkloadDrive) {
    $scriptDrive = Split-Path -Qualifier $PSScriptRoot
    return @{ Checkout = "$scriptDrive\fastapi"; Venv = "$scriptDrive\hobl_bin\fast_api_resources\.venv" }
}

try {
    if ($WorkloadDrive -cnotmatch '\A[A-Za-z]:\z') { throw "Expected a drive letter such as 'E:'." }
    if ($PythonVersion -cnotmatch '\A[0-9]+\.[0-9]+\.[0-9]+(?:-arm)?\z') { throw "Expected a pinned pyenv-win version." }
    $WorkloadDrive = $WorkloadDrive.ToUpperInvariant()
    $volume = Get-Volume -DriveLetter $WorkloadDrive[0] -ErrorAction Stop
    if ($volume.DriveType -notin 'Fixed', 'Removable' -or -not $volume.FileSystem -or -not $volume.UniqueId -or
        -not (Test-Path -LiteralPath "$WorkloadDrive\" -PathType Container)) {
        throw "Expected a mounted local filesystem volume."
    }

    $root = "$WorkloadDrive\hobl_workloads\fast_api"
    $paths = @{ Checkout = "$root\fastapi"; Venv = "$root\.venv"; Runtime = "$root\python-$PythonVersion" }
    if ($ValidateOnly) { return $paths }

    $cache = "$root\uv-cache"
    $temp = "$root\tmp"
    New-Item -ItemType Directory -Path $cache, $temp -Force -ErrorAction Stop | Out-Null
} catch {
    $message = " ERROR - Cannot use FastAPI workload drive '$WorkloadDrive': $($_.Exception.Message)"
    if (Get-Command log -ErrorAction SilentlyContinue) { $message | log }
    throw $message
}

$env:UV_CACHE_DIR = $cache
$env:TEMP = $env:TMP = $env:TMPDIR = $temp
[Environment]::SetEnvironmentVariable('PYTHONHOME', $null, 'Process')
[Environment]::SetEnvironmentVariable('PYTHONPATH', $null, 'Process')
$summary = "FastAPI workload drive: $WorkloadDrive ($($volume.FileSystem)); volume: $($volume.UniqueId); checkout: $($paths.Checkout); venv: $($paths.Venv); base Python: $($paths.Runtime); uv cache: $cache; temp: $temp"
if (Get-Command log -ErrorAction SilentlyContinue) { $summary | log } else { Write-Host $summary }
return $paths
