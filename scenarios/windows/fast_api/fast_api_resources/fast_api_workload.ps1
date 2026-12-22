# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [string]$WorkloadDrive,
    [switch]$ValidateOnly,
    [switch]$DiscoverDevDrive,
    [switch]$CheckPrepared,
    [switch]$RequireDevDrive,
    [int64]$MinFreeBytes = 2GB
)

function Write-WorkloadLog([string]$Message) {
    if (Get-Command log -ErrorAction SilentlyContinue) { $Message | log } else { Write-Host $Message }
}

function Get-DevDriveInfo([string]$Drive) {
    # Exact string matching below requires an English Windows OS.
    $ErrorActionPreference = 'Continue'
    $PSNativeCommandUseErrorActionPreference = $false
    $lines = @(& fsutil.exe devdrv query $Drive 2>&1 | ForEach-Object { $_.ToString().Trim() } | Where-Object { $_ })
    $raw = if ($lines.Count -gt 0) { $lines -join ' | ' } else { '<no output>' }
    if ($LASTEXITCODE -ne 0) { return @{ State = 'unknown'; Output = "failed (exit $LASTEXITCODE): $raw"; Ok = $false; Failed = $true } }
    if ($lines.Count -eq 0) { return @{ State = 'unknown'; Output = $raw; Ok = $false; Failed = $false } }
    $state = switch -Exact ($lines[0]) {
        'This is a trusted developer volume.' { 'trusted' }
        'The volume is formatted as a developer volume but is not trusted on this machine.' { 'untrusted' }
        'This is not a developer volume.' { 'no' }
        default { 'unknown' }
    }
    return @{ State = $state; Output = $raw; Ok = ($state -ne 'unknown'); Failed = $false }
}

if ($DiscoverDevDrive) {
    $ErrorActionPreference = 'Stop'
    try {
        foreach ($vol in (Get-Volume | Where-Object { $_.DriveLetter -match '\A[A-Z]\z' } | Sort-Object DriveLetter)) {
            $drive = "$($vol.DriveLetter.ToString().ToUpperInvariant()):"
            if ($vol.DriveType -ne 'Fixed') { Write-Output "Candidate $drive skipped (DriveType=$($vol.DriveType); requires Fixed)"; continue }
            if ($vol.FileSystem -ne 'ReFS') { Write-Output "Candidate $drive skipped (FileSystem=$($vol.FileSystem); requires ReFS)"; continue }
            if (-not (Test-Path -LiteralPath "$drive\" -PathType Container)) { Write-Output "Candidate $drive skipped (root not accessible)"; continue }
            $info = Get-DevDriveInfo $drive
            if (-not $info.Ok) {
                if ($info.Failed) { throw "fsutil devdrv query $drive $($info.Output)" }
                throw "Unexpected fsutil devdrv query $drive output (English Windows OS required): $($info.Output)"
            }
            if ($info.State -eq 'trusted') { Write-Output "DEVDRIVE: $drive" } else { Write-Output "Candidate $drive skipped (devdrive=$($info.State): $($info.Output))" }
        }
    } catch {
        $detail = $_.Exception.Message -replace '^\s*ERROR\s*-\s*', ''
        throw " ERROR - Cannot discover FastAPI Dev Drive: $detail"
    }
    return
}

$scriptDrive = Split-Path -Qualifier $PSScriptRoot
$isExplicit = -not [string]::IsNullOrWhiteSpace($WorkloadDrive)

try {
    if ($isExplicit) {
        if ($WorkloadDrive.Trim() -cnotmatch '\A([A-Za-z])(?::[\\/]?)?\z') { throw "Expected a drive letter such as 'E:'." }
        $targetDrive = $Matches[1].ToUpperInvariant() + ':'
        $root = "$targetDrive\hobl_workloads\fast_api"
        $paths = @{ Drive = $targetDrive; Root = $root; Checkout = "$root\fastapi"; Venv = "$root\.venv"; Receipt = "$root\.prep_complete"; Cache = "$root\uv-cache"; Temp = "$root\tmp" }
    } else {
        $targetDrive = $scriptDrive
        $paths = @{ Drive = $targetDrive; Checkout = "$scriptDrive\fastapi"; Venv = "$scriptDrive\hobl_bin\fast_api_resources\.venv"; Receipt = $null; Cache = $null; Temp = $null }
    }

    if ($CheckPrepared) {
        if (-not (Test-Path -LiteralPath "$targetDrive\" -PathType Container)) { Write-Output 'PREPARED: MISSING (drive)'; return }
        $missing = @()
        if ($paths.Receipt) {
            if (-not (Test-Path -LiteralPath $paths.Receipt -PathType Leaf)) {
                $missing += 'receipt'
            } else {
                $receipt = @{}
                foreach ($line in (Get-Content -LiteralPath $paths.Receipt -ErrorAction SilentlyContinue)) {
                    if ($line -match '^\s*([^=]+?)=(.*)$') { $receipt[$Matches[1].Trim()] = $Matches[2].Trim() }
                }
                $volObj = Get-Volume -DriveLetter $targetDrive[0] -ErrorAction SilentlyContinue
                $volId = if ($volObj) { $volObj.UniqueId }
                if ($receipt['checkout'] -ine $paths.Checkout -or $receipt['venv'] -ine $paths.Venv -or
                    -not $receipt['volume'] -or $receipt['volume'] -eq 'unknown' -or -not $volId -or $receipt['volume'] -ne $volId) {
                    $missing += 'receipt-mismatch'
                }
            }
        }
        if (-not (Test-Path -LiteralPath (Join-Path $paths.Checkout '.git')) -or
            -not (Test-Path -LiteralPath (Join-Path $paths.Checkout 'pyproject.toml') -PathType Leaf) -or
            -not (Test-Path -LiteralPath (Join-Path $paths.Checkout 'tests') -PathType Container) -or
            -not (Test-Path -LiteralPath (Join-Path $paths.Checkout 'scripts\tests') -PathType Container)) { $missing += 'checkout' }
        if (-not (Test-Path -LiteralPath (Join-Path $paths.Venv 'Scripts\python.exe') -PathType Leaf)) { $missing += 'venv-python' }
        if (-not (Test-Path -LiteralPath (Join-Path $paths.Venv 'Scripts\uv.exe') -PathType Leaf)) { $missing += 'venv-uv' }
        $cfg = Join-Path $paths.Venv 'pyvenv.cfg'
        $homeLine = if (Test-Path -LiteralPath $cfg -PathType Leaf) {
            Get-Content -LiteralPath $cfg | Where-Object { $_ -match '^\s*home\s*=\s*(.+)$' } | Select-Object -First 1
        }
        $baseHome = if ($homeLine) { ($homeLine -replace '^\s*home\s*=\s*', '').Trim() }
        if (-not $baseHome -or -not (Test-Path -LiteralPath (Join-Path $baseHome 'python.exe') -PathType Leaf)) { $missing += 'base-python' }
        Write-Output $(if ($missing) { "PREPARED: MISSING ($($missing -join ', '))" } else { 'PREPARED: READY' })
        return
    }

    $volume = $null
    $volError = $null
    if ($isExplicit) {
        $volume = Get-Volume -DriveLetter $targetDrive[0] -ErrorAction Stop
        if ($volume.DriveType -ne 'Fixed' -or -not $volume.FileSystem -or -not (Test-Path -LiteralPath "$targetDrive\" -PathType Container)) {
            throw "Expected a mounted fixed local filesystem volume (DriveType=$($volume.DriveType), FileSystem=$($volume.FileSystem))."
        }
        if ($volume.SizeRemaining -lt $MinFreeBytes) {
            throw "Insufficient free space on $targetDrive ($([math]::Round($volume.SizeRemaining / 1GB, 2))GB available, $([math]::Round($MinFreeBytes / 1GB, 2))GB required)."
        }
    } else {
        try { $volume = Get-Volume -DriveLetter $targetDrive[0] -ErrorAction Stop } catch { $volError = $_.Exception.Message }
    }

    $devDrive = Get-DevDriveInfo $targetDrive
    if ($RequireDevDrive -and $devDrive.State -ne 'trusted') {
        throw "Drive $targetDrive is not a trusted Windows Dev Drive (devdrive=$($devDrive.State): $($devDrive.Output))."
    }
    $paths.FileSystem = if ($volume -and $volume.FileSystem) { $volume.FileSystem } else { 'unknown' }
    $paths.DevDrive = $devDrive.State
    $paths.VolumeId = if ($volume -and $volume.UniqueId) { $volume.UniqueId } else { 'unknown' }
    $paths.Size = if ($volume) { $volume.Size } else { $null }
    $paths.SizeRemaining = if ($volume) { $volume.SizeRemaining } else { $null }
    $paths.AllocationUnitSize = if ($volume) { $volume.AllocationUnitSize } else { $null }
    $paths.DevDriveQuery = $devDrive.Output

    if ($isExplicit -and $ValidateOnly) {
        $parent = Split-Path -Parent $paths.Root
        $created = @($paths.Root, $parent) | Where-Object { -not (Test-Path -LiteralPath $_ -PathType Container) }
        New-Item -ItemType Directory -Path $paths.Root -Force -ErrorAction Stop | Out-Null
        $probe = Join-Path $paths.Root (".hobl_write_probe_" + [IO.Path]::GetRandomFileName())
        try {
            New-Item -ItemType File -Path $probe -ErrorAction Stop | Remove-Item -Force -ErrorAction Stop
        } finally {
            if (Test-Path -LiteralPath $probe) { Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue }
            foreach ($dir in $created) {
                if ((Test-Path -LiteralPath $dir) -and -not (Get-ChildItem -LiteralPath $dir -Force -ErrorAction SilentlyContinue)) {
                    Remove-Item -LiteralPath $dir -Force -ErrorAction SilentlyContinue
                }
            }
        }
    } elseif ($isExplicit) {
        New-Item -ItemType Directory -Path $paths.Cache, $paths.Temp -Force -ErrorAction Stop | Out-Null
    }
} catch {
    $detail = $_.Exception.Message -replace '^\s*ERROR\s*-\s*', ''
    $message = " ERROR - Cannot use FastAPI workload drive '$WorkloadDrive': $detail"
    Write-WorkloadLog $message
    throw $message
}

$label = if ($ValidateOnly) { 'Validated FastAPI workload drive' } else { 'FastAPI workload drive' }
$sizeText = if ($null -ne $paths.Size) { "$([math]::Round($paths.Size / 1GB, 2))GB" } else { 'unknown' }
$freeText = if ($null -ne $paths.SizeRemaining) { "$([math]::Round($paths.SizeRemaining / 1GB, 2))GB" } else { 'unknown' }
$clusterText = if ($null -ne $paths.AllocationUnitSize) { "$($paths.AllocationUnitSize)B" } else { 'unknown' }
Write-WorkloadLog "${label}: $($paths.Drive) (fs=$($paths.FileSystem), devdrive=$($paths.DevDrive), volume=$($paths.VolumeId), size=$sizeText, free=$freeText, cluster=$clusterText)"
if ($volError) { Write-WorkloadLog "FastAPI volume query note for $($paths.Drive): $volError" }
Write-WorkloadLog "FastAPI fsutil devdrv query $($paths.Drive) -> $($paths.DevDriveQuery)"
if ($ValidateOnly) { return $paths }

if ($isExplicit) {
    $env:TEMP = $env:TMP = $env:TMPDIR = $paths.Temp
    [Environment]::SetEnvironmentVariable('PYTHONHOME', $null, 'Process')
    [Environment]::SetEnvironmentVariable('PYTHONPATH', $null, 'Process')
}
$uvCache = if ($paths.Cache) { $paths.Cache } elseif ($env:UV_CACHE_DIR) { $env:UV_CACHE_DIR } else { '<default>' }
Write-WorkloadLog "FastAPI workload paths: checkout=$($paths.Checkout); venv=$($paths.Venv); uv_cache=$uvCache; temp=$env:TEMP"
return $paths
