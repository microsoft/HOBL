# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)][string]$Source,
    [Parameter(Mandatory)][string]$Build,
    [Parameter(Mandatory)][string]$WorkspaceVolume
)

$ErrorActionPreference = 'Stop'
$volumes = @{}

function Get-DevDriveTrust($volume) {
    $target = if ($volume.DriveLetter) { "$($volume.DriveLetter):" } else { $volume.Path }
    $result = [ordered]@{ state='unknown'; query_target=$target; exit_code=$null; detail=$null }
    if (-not $target) {
        $result.detail = 'No volume path for fsutil.'
        return $result
    }
    try {
        $text = (& "$env:SystemRoot\System32\fsutil.exe" devdrv query $target 2>&1 | Out-String).Trim()
        $result.exit_code = $LASTEXITCODE
        $result.detail = $text
        if ($LASTEXITCODE -eq 0) {
            # Keep unfamiliar or localized output as evidence instead of guessing its meaning.
            if ($text -match '(?im)^\s*This is a trusted developer volume\.?\s*$') {
                $result.state = 'trusted'
            } elseif ($text -match '(?im)^\s*(The volume is formatted as a developer volume but is not trusted on this machine|This is (an untrusted|not a trusted) developer volume)\.?\s*$') {
                $result.state = 'untrusted'
            } elseif ($text -match '(?im)^\s*This is not a developer volume\.?\s*$') {
                $result.state = 'not_dev_drive'
            }
        }
        if ($result.state -eq 'unknown' -and -not $text) { $result.detail = 'No trust evidence returned.' }
    } catch { $result.detail = $_.Exception.Message }
    return $result
}

function Get-PathPlacement([string]$path) {
    $result = [ordered]@{ path=$path; volume_id=$null; unavailable_reason=$null }
    if ([string]::IsNullOrWhiteSpace($path)) {
        $result.unavailable_reason = 'Path not set.'
        return $result
    }
    try {
        $resolved = (Resolve-Path -LiteralPath $path -ErrorAction Stop).ProviderPath
        $found = @(Get-Volume -FilePath $resolved -ErrorAction Stop)
        if ($found.Count -ne 1 -or -not $found[0].UniqueId) { throw 'No unique volume identity.' }
        $v = $found[0]
        $id = [string]$v.UniqueId
        if (-not $volumes.ContainsKey($id)) {
            $volumes[$id] = [ordered]@{ drive=[string]$v.DriveLetter; filesystem=$v.FileSystem
                dev_drive=(Get-DevDriveTrust $v) }
        }
        $result.volume_id = $id
    } catch { $result.unavailable_reason = $_.Exception.Message }
    return $result
}

$paths = [ordered]@{ source=(Get-PathPlacement $Source); build=(Get-PathPlacement $Build)
    TEMP=(Get-PathPlacement $env:TEMP); TMP=(Get-PathPlacement $env:TMP) }
[pscustomobject]@{ requested_workspace=$WorkspaceVolume; paths=$paths; volumes=$volumes }
