# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param([string]$WorkloadDrive)

if (-not $WorkloadDrive) {
    $scriptDrive = Split-Path -Qualifier $PSScriptRoot
    return @{ Checkout = "$scriptDrive\fastapi"; Venv = "$scriptDrive\hobl_bin\fast_api_resources\.venv" }
}

try {
    if ($WorkloadDrive -cnotmatch '\A[A-Za-z]:\z') { throw "Expected a drive letter such as 'E:'." }
    $WorkloadDrive = $WorkloadDrive.ToUpperInvariant()
    $volume = Get-Volume -DriveLetter $WorkloadDrive[0] -ErrorAction Stop
    if ($volume.DriveType -notin 'Fixed', 'Removable' -or -not $volume.FileSystem -or
        -not (Test-Path -LiteralPath "$WorkloadDrive\" -PathType Container)) {
        throw "Expected a mounted local filesystem volume."
    }

    $root = "$WorkloadDrive\hobl_workloads\fast_api"
    $paths = @{ Checkout = "$root\fastapi"; Venv = "$root\.venv" }
    $cache = "$root\uv-cache"
    $temp = "$root\tmp"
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
"FastAPI workload drive: $WorkloadDrive ($($volume.FileSystem)); checkout: $($paths.Checkout); venv: $($paths.Venv); uv cache: $cache; temp: $temp" | log
return $paths
