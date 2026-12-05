# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param([string]$WorkloadDrive, [string]$ExpectedVolumeId, [string]$PythonVersion, [switch]$ValidateOnly, [switch]$RequireDevDrive)

if (-not $WorkloadDrive) {
    if ($RequireDevDrive) { throw " ERROR - A resolved DUT drive letter is required for a Dev Drive run." }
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
    if ($ExpectedVolumeId -and $volume.Path -ne "\\?\Volume{$ExpectedVolumeId}\") {
        throw "The volume mounted at $WorkloadDrive changed after HOBL checked prep. Restart the scenario."
    }
    if ($RequireDevDrive -and ($volume.DriveType -ne 'Fixed' -or $volume.FileSystem -ne 'ReFS' -or
        -not (& "$PSScriptRoot\fast_api_dev_drive.ps1" -VolumePath $volume.Path))) {
        throw "$WorkloadDrive is not a Windows Dev Drive."
    }

    $parent = "$WorkloadDrive\hobl_workloads"
    $root = "$parent\fast_api"
    $paths = @{ Checkout = "$root\fastapi"; Venv = "$root\.venv"; Runtime = "$root\python-$PythonVersion" }
    $cache = "$root\uv-cache"
    $temp = "$root\tmp"
    # Check existing ancestors as well: a new directory inherits its parent's volume.
    foreach ($dir in "$WorkloadDrive\", $parent, $root, $paths.Checkout, $paths.Venv, $paths.Runtime, $cache, $temp) {
        if (Test-Path -LiteralPath $dir -ErrorAction Stop) {
            $item = Get-Item -LiteralPath $dir -Force -ErrorAction Stop
            if (-not $item.PSIsContainer) { throw "Expected a directory: $dir" }
            $actual = Get-Volume -FilePath $item.FullName -ErrorAction Stop
            if ($actual.UniqueId -ne $volume.UniqueId) {
                throw "$dir resolves to a different volume ($($actual.UniqueId)); expected $($volume.UniqueId)."
            }
        }
    }
    if ($ValidateOnly) { return $paths }

    New-Item -ItemType Directory -Path $cache, $temp -Force -ErrorAction Stop | Out-Null
    # Existing directories alone don't prove that the DUT account can write here.
    $probe = Join-Path $temp ([IO.Path]::GetRandomFileName())
    New-Item -ItemType File -Path $probe -ErrorAction Stop | Remove-Item -ErrorAction Stop
} catch {
    $message = " ERROR - Cannot use FastAPI workload drive '$WorkloadDrive': $($_.Exception.Message)"
    $message | log
    throw $message
}

$env:UV_CACHE_DIR = $cache
$env:TEMP = $env:TMP = $env:TMPDIR = $temp
[Environment]::SetEnvironmentVariable('PYTHONHOME', $null, 'Process')
[Environment]::SetEnvironmentVariable('PYTHONPATH', $null, 'Process')
$fileSystem = if ($RequireDevDrive) { "$($volume.FileSystem) Dev Drive" } else { $volume.FileSystem }
"FastAPI workload drive: $WorkloadDrive ($fileSystem); volume: $($volume.UniqueId); checkout: $($paths.Checkout); venv: $($paths.Venv); base Python: $($paths.Runtime); uv cache: $cache; temp: $temp" | log
return $paths
