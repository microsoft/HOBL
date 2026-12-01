# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Read-only DUT-side evidence. Run after prep and again after the successful install.
#Requires -Version 7.2
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$BuildDirectory,
    [Parameter(Mandatory)][ValidateSet('NTFS', 'ReFS')][string]$ExpectedFileSystem,
    [switch]$AfterInstall
)

$ErrorActionPreference = 'Stop'
function Get-BackingVolume([string]$Path) {
    # Resolve each component: a real file below a junction is not itself a link.
    $item = Get-Item -LiteralPath $Path
    $root = [IO.Path]::GetPathRoot($item.FullName)
    if ($root -notmatch '^[A-Za-z]:\\$') { throw " ERROR - Expected a local drive path: $Path" }
    $actual = $root
    foreach ($part in $item.FullName.Substring($root.Length).Split('\', [StringSplitOptions]::RemoveEmptyEntries)) {
        $actual = Join-Path $actual $part
        $entry = Get-Item -LiteralPath $actual -Force
        if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            $target = $entry.ResolveLinkTarget($true)
            if (-not $target) { throw " ERROR - Cannot resolve placement of $actual" }
            $actual = $target.FullName
        }
    }
    $volume = @(Get-Volume -FilePath $actual)
    if ($volume.Count -ne 1 -or $volume[0].DriveType -ne 'Fixed' -or -not $volume[0].UniqueId) {
        throw " ERROR - Cannot identify one local fixed volume for $Path"
    }
    [pscustomobject]@{ path=$item.FullName; resolved_path=$actual; filesystem=$volume[0].FileSystem; volume_id=$volume[0].UniqueId }
}

$cachePath = Join-Path $BuildDirectory 'CMakeCache.txt'
$fields = @{}
foreach ($line in Get-Content -LiteralPath $cachePath) {
    if ($line -match '^(CMAKE_HOME_DIRECTORY|CMAKE_CACHEFILE_DIR|CMAKE_INSTALL_PREFIX|OPENCV_DOWNLOAD_PATH):[^=]+=(.+)$') {
        $fields[$Matches[1]] = $Matches[2]
    }
}
foreach ($name in 'CMAKE_HOME_DIRECTORY','CMAKE_CACHEFILE_DIR','CMAKE_INSTALL_PREFIX','OPENCV_DOWNLOAD_PATH') {
    if (-not $fields.ContainsKey($name)) { throw " ERROR - Missing $name in $cachePath" }
}
$paths = [ordered]@{
    source = Join-Path $fields.CMAKE_HOME_DIRECTORY 'CMakeLists.txt'
    build = $cachePath
    configured_build = Join-Path $fields.CMAKE_CACHEFILE_DIR 'CMakeCache.txt'
    download_cache = $fields.OPENCV_DOWNLOAD_PATH
}
if ($AfterInstall) {
    $program = @(Get-Content -LiteralPath (Join-Path $BuildDirectory 'install_manifest.txt') |
        Where-Object { (Split-Path $_ -Leaf) -eq 'opencv_version.exe' })
    if ($program.Count -ne 1) { throw ' ERROR - Expected one installed opencv_version.exe in the manifest.' }
    $paths.install = $fields.CMAKE_INSTALL_PREFIX
    $paths.version_program = $program[0]
}
$observed = [ordered]@{}
foreach ($name in $paths.Keys) {
    $record = Get-BackingVolume $paths[$name]
    if ($record.filesystem -ne $ExpectedFileSystem -or ($observed.Count -and $record.volume_id -ne $observed.source.volume_id)) {
        throw " ERROR - Expected one $ExpectedFileSystem workspace; $name is $($record.filesystem) at $($record.resolved_path)"
    }
    $observed[$name] = $record
}
if ($observed.build.resolved_path -ne $observed.configured_build.resolved_path) {
    throw ' ERROR - The supplied CMake cache does not point back to this build directory.'
}
[ordered]@{ captured_at=(Get-Date).ToString('o'); expected_filesystem=$ExpectedFileSystem
    after_install=[bool]$AfterInstall; install_prefix=$fields.CMAKE_INSTALL_PREFIX; paths=$observed } | ConvertTo-Json -Depth 4
