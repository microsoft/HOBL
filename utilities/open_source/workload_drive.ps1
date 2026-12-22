# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Shared Windows workload_drive helper for HOBL developer scenarios.
# Dot-source in scenario scripts (`. "$PSScriptRoot\workload_drive.ps1"`), or invoke
# directly from host Python via `-Action Discover` / `-Action CheckPrepared`.

function Get-WorkloadDevDriveInfo {
    param([Parameter(Mandatory)][string]$Drive)
    # Exact string matching below requires an English Windows OS.
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $PSNativeCommandUseErrorActionPreference = $false
    try {
        $lines = @(& fsutil.exe devdrv query $Drive 2>&1 | ForEach-Object { $_.ToString().Trim() } | Where-Object { $_ })
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }
    $raw = if ($lines.Count -gt 0) { $lines -join ' | ' } else { '<no output>' }
    if ($exitCode -ne 0) {
        return @{ State = 'unknown'; Output = "failed (exit $exitCode): $raw"; Ok = $false; Failed = $true }
    }
    if ($lines.Count -eq 0) {
        return @{ State = 'unknown'; Output = $raw; Ok = $false; Failed = $false }
    }
    $state = switch -Exact ($lines[0]) {
        'This is a trusted developer volume.' { 'trusted' }
        'The volume is formatted as a developer volume but is not trusted on this machine.' { 'untrusted' }
        'This is not a developer volume.' { 'no' }
        default { 'unknown' }
    }
    return @{ State = $state; Output = $raw; Ok = ($state -ne 'unknown'); Failed = $false }
}

function Find-WorkloadDevDrive {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Stop'
    try {
        foreach ($vol in (Get-Volume | Where-Object { $_.DriveLetter -match '\A[A-Z]\z' } | Sort-Object DriveLetter)) {
            $drive = "$($vol.DriveLetter.ToString().ToUpperInvariant()):"
            if ($vol.DriveType -ne 'Fixed') {
                Write-Output "Candidate $drive skipped (DriveType=$($vol.DriveType); requires Fixed)"
                continue
            }
            if ($vol.FileSystem -ne 'ReFS') {
                Write-Output "Candidate $drive skipped (FileSystem=$($vol.FileSystem); requires ReFS)"
                continue
            }
            if (-not (Test-Path -LiteralPath "$drive\" -PathType Container)) {
                Write-Output "Candidate $drive skipped (root not accessible)"
                continue
            }
            $info = Get-WorkloadDevDriveInfo -Drive $drive
            if (-not $info.Ok) {
                if ($info.Failed) { throw "fsutil devdrv query $drive $($info.Output)" }
                throw "Unexpected fsutil devdrv query $drive output (English Windows OS required): $($info.Output)"
            }
            if ($info.State -eq 'trusted') {
                Write-Output "DEVDRIVE: $drive"
            } else {
                Write-Output "Candidate $drive skipped (devdrive=$($info.State): $($info.Output))"
            }
        }
    } catch {
        $detail = $_.Exception.Message -replace '^\s*ERROR\s*-\s*', ''
        throw " ERROR - Cannot discover Windows Dev Drive: $detail"
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Resolve-WorkloadDrive {
    param(
        [string]$WorkloadDrive = '',
        [Parameter(Mandatory)][string]$Scenario,
        [int64]$MinFreeBytes = 0,
        [switch]$RequireDevDrive,
        [string]$DefaultDrive = ''
    )

    if ($Scenario -cnotmatch '\A[A-Za-z0-9_-]+\z') {
        throw " ERROR - Invalid scenario name '$Scenario'."
    }

    $isExplicit = -not [string]::IsNullOrWhiteSpace($WorkloadDrive)
    $volume = $null
    $volError = $null

    try {
        if ($isExplicit) {
            if ($WorkloadDrive.Trim() -cnotmatch '\A([A-Za-z])(?::[\\/]?)?\z') {
                throw "Expected a drive letter such as 'E:'."
            }
            $targetDrive = $Matches[1].ToUpperInvariant() + ':'
            $volume = Get-Volume -DriveLetter $targetDrive[0] -ErrorAction Stop
            if ($volume.DriveType -ne 'Fixed' -or -not $volume.FileSystem -or -not (Test-Path -LiteralPath "$targetDrive\" -PathType Container)) {
                throw "Expected a mounted fixed local filesystem volume (DriveType=$($volume.DriveType), FileSystem=$($volume.FileSystem))."
            }
            if ($MinFreeBytes -gt 0 -and $volume.SizeRemaining -lt $MinFreeBytes) {
                throw "Insufficient free space on $targetDrive ($([math]::Round($volume.SizeRemaining / 1GB, 2))GB available, $([math]::Round($MinFreeBytes / 1GB, 2))GB required)."
            }
            $root = "$targetDrive\hobl_workloads\$Scenario"
            $temp = "$root\tmp"
            $receipt = "$root\.prep_complete"
        } else {
            if ($DefaultDrive) {
                if ($DefaultDrive.Trim() -cnotmatch '\A([A-Za-z])(?::[\\/]?)?\z') {
                    throw "Expected a drive letter such as 'C:' for DefaultDrive."
                }
                $targetDrive = $Matches[1].ToUpperInvariant() + ':'
            } else {
                $targetDrive = Split-Path -Qualifier $PSScriptRoot
            }
            try {
                $volume = Get-Volume -DriveLetter $targetDrive[0] -ErrorAction Stop
            } catch {
                $volError = $_.Exception.Message
            }
            $root = $null
            $temp = $null
            $receipt = $null
        }

        $devDrive = Get-WorkloadDevDriveInfo -Drive $targetDrive
        if ($RequireDevDrive -and $devDrive.State -ne 'trusted') {
            throw "Drive $targetDrive is not a trusted Windows Dev Drive (devdrive=$($devDrive.State): $($devDrive.Output))."
        }
    } catch {
        $detail = $_.Exception.Message -replace '^\s*ERROR\s*-\s*', ''
        throw " ERROR - Cannot use $Scenario workload drive '$WorkloadDrive': $detail"
    }

    $fs = if ($volume -and $volume.FileSystem) { $volume.FileSystem } else { 'unknown' }
    $volId = if ($volume -and $volume.UniqueId) { $volume.UniqueId } else { 'unknown' }
    $size = if ($volume) { $volume.Size } else { $null }
    $free = if ($volume) { $volume.SizeRemaining } else { $null }
    $cluster = if ($volume) { $volume.AllocationUnitSize } else { $null }

    $sizeText = if ($null -ne $size) { "$([math]::Round($size / 1GB, 2))GB" } else { 'unknown' }
    $freeText = if ($null -ne $free) { "$([math]::Round($free / 1GB, 2))GB" } else { 'unknown' }
    $clusterText = if ($null -ne $cluster) { "${cluster}B" } else { 'unknown' }

    $logLines = @(
        "$Scenario workload drive: $targetDrive (fs=$fs, devdrive=$($devDrive.State), volume=$volId, size=$sizeText, free=$freeText, cluster=$clusterText)"
    )
    if ($volError) {
        $logLines += "$Scenario volume query note for ${targetDrive}: $volError"
    }
    $logLines += "$Scenario fsutil devdrv query $targetDrive -> $($devDrive.Output)"

    return @{
        IsExplicit         = $isExplicit
        Scenario           = $Scenario
        Drive              = $targetDrive
        FileSystem         = $fs
        DevDrive           = $devDrive.State
        DevDriveQuery      = $devDrive.Output
        VolumeId           = $volId
        Size               = $size
        SizeRemaining      = $free
        AllocationUnitSize = $cluster
        Root               = $root
        Temp               = $temp
        Receipt            = $receipt
        LogLines           = $logLines
    }
}

function Test-WorkloadWritable {
    param([Parameter(Mandatory)][hashtable]$Workload)
    if (-not $Workload.IsExplicit) { return }

    $root = $Workload.Root
    $parent = Split-Path -Parent $root
    $created = @($root, $parent) | Where-Object { -not (Test-Path -LiteralPath $_ -PathType Container) }
    $probe = Join-Path $root (".hobl_write_probe_" + [IO.Path]::GetRandomFileName())
    try {
        New-Item -ItemType Directory -Path $root -Force -ErrorAction Stop | Out-Null
        New-Item -ItemType File -Path $probe -ErrorAction Stop | Remove-Item -Force -ErrorAction Stop
    } catch {
        throw " ERROR - Workload drive '$($Workload.Drive)' is not writable at '$root': $($_.Exception.Message)"
    } finally {
        if (Test-Path -LiteralPath $probe) { Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue }
        foreach ($dir in $created) {
            if ((Test-Path -LiteralPath $dir) -and -not (Get-ChildItem -LiteralPath $dir -Force -ErrorAction SilentlyContinue)) {
                Remove-Item -LiteralPath $dir -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

function Set-WorkloadTemp {
    param([Parameter(Mandatory)][hashtable]$Workload)
    if (-not $Workload.IsExplicit) { return }

    try {
        New-Item -ItemType Directory -Path $Workload.Temp -Force -ErrorAction Stop | Out-Null
    } catch {
        throw " ERROR - Failed to create workload temp directory '$($Workload.Temp)': $($_.Exception.Message)"
    }
    $env:TEMP = $Workload.Temp
    $env:TMP = $Workload.Temp
    $env:TMPDIR = $Workload.Temp
}

function Clear-WorkloadReceipt {
    param([Parameter(Mandatory)][hashtable]$Workload)
    if (-not $Workload.IsExplicit -or -not (Test-Path -LiteralPath $Workload.Receipt)) { return }

    try {
        Remove-Item -LiteralPath $Workload.Receipt -Force -ErrorAction Stop
    } catch {
        throw " ERROR - Failed to remove existing workload prep receipt '$($Workload.Receipt)': $($_.Exception.Message)"
    }
}

function Write-WorkloadReceipt {
    param(
        [Parameter(Mandatory)][hashtable]$Workload,
        [string]$Version = ''
    )
    if (-not $Workload.IsExplicit) { return }

    if ([string]::IsNullOrWhiteSpace($Workload.VolumeId) -or $Workload.VolumeId -eq 'unknown') {
        throw " ERROR - Cannot write workload prep receipt '$($Workload.Receipt)': volume ID is unknown."
    }
    try {
        New-Item -ItemType Directory -Path $Workload.Root -Force -ErrorAction Stop | Out-Null
        $lines = @(
            "root=$($Workload.Root)"
            "volume=$($Workload.VolumeId)"
        )
        if ($Version) { $lines += "version=$Version" }
        Set-Content -LiteralPath $Workload.Receipt -Value $lines -Encoding utf8 -ErrorAction Stop
    } catch {
        throw " ERROR - Failed to write workload prep receipt '$($Workload.Receipt)': $($_.Exception.Message)"
    }
}

function Test-WorkloadPrepared {
    param(
        [Parameter(Mandatory)][string]$WorkloadDrive,
        [Parameter(Mandatory)][string]$Scenario,
        [string]$RequiredFiles = '',
        [string]$RequiredDirs = '',
        [string]$Version = ''
    )

    if ($Scenario -cnotmatch '\A[A-Za-z0-9_-]+\z') {
        throw " ERROR - Invalid scenario name '$Scenario'."
    }
    if ($WorkloadDrive.Trim() -cnotmatch '\A([A-Za-z])(?::[\\/]?)?\z') {
        throw " ERROR - Cannot check $Scenario workload drive '$WorkloadDrive': Expected a drive letter such as 'E:'."
    }
    $targetDrive = $Matches[1].ToUpperInvariant() + ':'
    if (-not (Test-Path -LiteralPath "$targetDrive\" -PathType Container)) {
        Write-Output 'PREPARED: MISSING (drive)'
        return
    }

    $root = "$targetDrive\hobl_workloads\$Scenario"
    $receiptPath = "$root\.prep_complete"
    $missing = @()

    if (-not (Test-Path -LiteralPath $receiptPath -PathType Leaf)) {
        $missing += 'receipt'
    } else {
        $receipt = @{}
        foreach ($line in (Get-Content -LiteralPath $receiptPath -ErrorAction SilentlyContinue)) {
            if ($line -match '^\s*([^=]+?)=(.*)$') { $receipt[$Matches[1].Trim()] = $Matches[2].Trim() }
        }
        $volObj = Get-Volume -DriveLetter $targetDrive[0] -ErrorAction SilentlyContinue
        $volId = if ($volObj) { $volObj.UniqueId } else { $null }
        $savedRoot = if ($receipt.ContainsKey('root')) { $receipt['root'] } else { '' }
        $savedVol = if ($receipt.ContainsKey('volume')) { $receipt['volume'] } else { '' }
        if ($savedRoot -ine $root -or -not $savedVol -or $savedVol -eq 'unknown' -or -not $volId -or $savedVol -ne $volId) {
            $missing += 'receipt-mismatch'
        }
        if ($Version) {
            $savedVer = if ($receipt.ContainsKey('version')) { $receipt['version'] } else { '' }
            if ($savedVer -ne $Version) {
                $missing += 'version-mismatch'
            }
        }
    }

    foreach ($rawRel in ($RequiredDirs -split ';')) {
        $rel = $rawRel.Trim()
        if (-not $rel) { continue }
        if ([IO.Path]::IsPathRooted($rel) -or ($rel -split '[\\/]') -contains '..') {
            throw " ERROR - Required directory '$rel' must be relative to workload root."
        }
        $fullPath = Join-Path $root $rel
        if (-not (Test-Path -LiteralPath $fullPath -PathType Container)) {
            $missing += $rel
        }
    }

    foreach ($rawRel in ($RequiredFiles -split ';')) {
        $rel = $rawRel.Trim()
        if (-not $rel) { continue }
        if ([IO.Path]::IsPathRooted($rel) -or ($rel -split '[\\/]') -contains '..') {
            throw " ERROR - Required file '$rel' must be relative to workload root."
        }
        $fullPath = Join-Path $root $rel
        if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) {
            $missing += $rel
            continue
        }
        if ($rel -imatch '(^|[\\/])Scripts[\\/]python\.exe$') {
            $venvRoot = Split-Path -Parent (Split-Path -Parent $fullPath)
            $cfg = Join-Path $venvRoot 'pyvenv.cfg'
            $homeLine = if (Test-Path -LiteralPath $cfg -PathType Leaf) {
                Get-Content -LiteralPath $cfg | Where-Object { $_ -match '^\s*home\s*=\s*(.+)$' } | Select-Object -First 1
            } else {
                $null
            }
            $baseHome = if ($homeLine) { ($homeLine -replace '^\s*home\s*=\s*', '').Trim() } else { '' }
            if (-not $baseHome -or -not (Test-Path -LiteralPath (Join-Path $baseHome 'python.exe') -PathType Leaf)) {
                $missing += 'base-python'
            }
        }
    }

    Write-Output $(if ($missing.Count -gt 0) { "PREPARED: MISSING ($($missing -join ', '))" } else { 'PREPARED: READY' })
}

function Invoke-WorkloadDriveCli {
    param(
        [Parameter(Mandatory)][ValidateSet('Discover', 'CheckPrepared')][string]$Action,
        [string]$WorkloadDrive = '',
        [string]$Scenario = '',
        [string]$RequiredFiles = '',
        [string]$RequiredDirs = '',
        [string]$Version = ''
    )

    switch ($Action) {
        'Discover' {
            Find-WorkloadDevDrive
        }
        'CheckPrepared' {
            if ([string]::IsNullOrWhiteSpace($WorkloadDrive) -or [string]::IsNullOrWhiteSpace($Scenario)) {
                throw " ERROR - CheckPrepared requires -WorkloadDrive and -Scenario."
            }
            Test-WorkloadPrepared -WorkloadDrive $WorkloadDrive -Scenario $Scenario -RequiredFiles $RequiredFiles -RequiredDirs $RequiredDirs -Version $Version
        }
    }
}

if ($MyInvocation.InvocationName -ne '.' -and $args.Count -gt 0) {
    $cliParams = @{}
    for ($i = 0; $i -lt $args.Count; $i++) {
        if ($args[$i] -match '^-([A-Za-z][A-Za-z0-9]*)$' -and ($i + 1) -lt $args.Count) {
            $cliParams[$Matches[1]] = $args[++$i]
        } else {
            throw " ERROR - Unexpected CLI argument '$($args[$i])' for workload_drive.ps1."
        }
    }
    try {
        Invoke-WorkloadDriveCli @cliParams
    } catch {
        $detail = $_.Exception.Message -replace '^\s*ERROR\s*-\s*', ''
        throw " ERROR - $detail"
    }
}
