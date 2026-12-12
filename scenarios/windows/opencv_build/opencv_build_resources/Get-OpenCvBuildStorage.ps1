# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)]$Workspace,
    [string]$Source,
    [string]$Build,
    [string]$Receipt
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
        $dir = Get-Item -LiteralPath $path -Force -ErrorAction Stop
        if (-not $dir.PSIsContainer) { throw 'Expected a directory.' }
        $found = @(Get-Volume -FilePath $dir.FullName -ErrorAction Stop)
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

# Ask Windows, not just the environment. GetTempPath2W can select SystemTemp
# for SYSTEM even if TEMP/TMP point elsewhere. Older OSes export only GetTempPathW.
function Get-WindowsTempPath {
    if (-not ('HoblWindowsTemp' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
public static class HoblWindowsTemp {
    [DllImport("kernel32", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)]
    static extern uint GetTempPath2W(uint capacity, StringBuilder path);
    [DllImport("kernel32", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)]
    static extern uint GetTempPathW(uint capacity, StringBuilder path);
    public static string Get() {
        var path = new StringBuilder(32768);
        uint n;
        try { n = GetTempPath2W((uint)path.Capacity, path); }
        catch (EntryPointNotFoundException) { n = GetTempPathW((uint)path.Capacity, path); }
        if (n == 0) throw new Win32Exception(Marshal.GetLastWin32Error());
        if (n >= path.Capacity) throw new InvalidOperationException("Windows temp path too long.");
        return path.ToString();
    }
}
'@
    }
    [HoblWindowsTemp]::Get()
}

$paths = [ordered]@{}
if ($Source -and $Build) {
    $paths.source = Get-PathPlacement $Source
    $paths.build = Get-PathPlacement $Build
    foreach ($key in 'download_cache','cmake_files','vcpkg_root','vcpkg_buildtrees','vcpkg_packages','vcpkg_prefix','openexr_dir') {
        if ($Workspace.paths.$key) { $paths[$key] = Get-PathPlacement $Workspace.paths.$key }
    }
}
foreach ($key in 'TEMP','TMP','TMPDIR') {
    $paths[$key] = Get-PathPlacement ([Environment]::GetEnvironmentVariable($key))
}
try { $paths.os_temp = Get-PathPlacement (Get-WindowsTempPath) }
catch { $paths.os_temp = [ordered]@{ path=$null; volume_id=$null; unavailable_reason=$_.Exception.Message } }
if ($Workspace.paths.vcpkg_root) {
    $paths.vcpkg_downloads = Get-PathPlacement $env:VCPKG_DOWNLOADS
    $paths.vcpkg_binary_cache = Get-PathPlacement $env:VCPKG_DEFAULT_BINARY_CACHE
}
$storage = [pscustomobject]@{ requested_workspace=$Workspace.requested_workspace; storage_policy=$Workspace.storage_policy
    requested_volume_id=$Workspace.volume_id; paths=$paths; volumes=$volumes }
if ($Receipt) { $storage | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $Receipt -Encoding utf8 }
if ($Workspace.requested_workspace -ne 'default') {
    foreach ($key in $paths.Keys) {
        $actual = $paths[$key]
        $expected = if ($key -in 'TEMP','TMP','TMPDIR','os_temp') { $Workspace.paths.temp } else { $Workspace.paths.$key }
        if (-not $actual.volume_id -or $actual.volume_id -ne $Workspace.volume_id -or
            [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($actual.path)) -ne $expected) {
            $hint = if ($key -eq 'os_temp') { ' Windows can select SystemTemp for SYSTEM.' }
            throw "OpenCV $key '$($actual.path)' (volume '$($actual.volume_id)') must resolve to '$expected' on '$($Workspace.volume_id)'. $($actual.unavailable_reason) No fallback.$hint"
        }
    }
    # GetTempPath does not check write access. Only probe the verified, owned
    # directory; DeleteOnClose removes just the file this handle created.
    $probe = Join-Path $paths.os_temp.path ([IO.Path]::GetRandomFileName())
    [IO.FileStream]::new($probe, 'CreateNew', 'Write', 'None', 1, 'DeleteOnClose').Dispose()
}
$storage
