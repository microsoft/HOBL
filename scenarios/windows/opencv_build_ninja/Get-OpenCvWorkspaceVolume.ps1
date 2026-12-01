# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Select a fixed DUT workspace before writes, or audit a configured/installed tree.
#Requires -Version 7.2
[CmdletBinding(DefaultParameterSetName='Audit')]
param(
    [Parameter(Mandatory, ParameterSetName='Select')][ValidateSet('opencv_build','opencv_build_ninja')][string]$Scenario,
    [Parameter(ParameterSetName='Select')][switch]$CheckPrepared,
    [Parameter(Mandatory, ParameterSetName='Audit')][string]$BuildDirectory,
    [Parameter(Mandatory)][ValidateSet('NTFS', 'ReFS')][string]$ExpectedFileSystem,
    [Parameter(ParameterSetName='Audit')][ValidatePattern('^[A-Za-z]$')][string]$ExpectedDriveLetter,
    [Parameter(ParameterSetName='Audit')][switch]$AfterInstall
)

$ErrorActionPreference = 'Stop'
function Get-BackingVolume([string]$Path) {
    # Resolve each component: a real file below a junction is not itself a link.
    $item = Get-Item -LiteralPath $Path -Force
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

if ($PSCmdlet.ParameterSetName -eq 'Select') {
    $letter = if ($ExpectedFileSystem -eq 'ReFS') { 'E' } else { 'C' }
    $volume = @(Get-Volume -DriveLetter $letter -ErrorAction SilentlyContinue)
    if ($volume.Count -ne 1 -or $volume[0].DriveType -ne 'Fixed' -or
        $volume[0].FileSystem -ne $ExpectedFileSystem -or -not $volume[0].UniqueId) {
        throw " ERROR - This OpenCV row requires a mounted, fixed ${letter}: $ExpectedFileSystem volume. No fallback."
    }
    $root = "${letter}:\"
    if ($Scenario -eq 'opencv_build') {
        $source = Join-Path $root 'opencv'
        $build = Join-Path $source 'build_msvc'
    } else {
        $work = Join-Path $root 'hobl_bin\opencv_build_ninja_work'
        $source = Join-Path $work 'src'
        $build = Join-Path $work 'build'
    }
    # Check even partially populated workspaces before prep can write through an old junction.
    foreach ($path in $source, (Join-Path $source '.git'), (Join-Path $source '.cache'), $build, (Join-Path $build 'install')) {
        $existing = $path
        while (-not (Test-Path -LiteralPath $existing)) {
            $existing = Split-Path -Parent $existing
            if (-not $existing) { throw " ERROR - No existing volume root for $path" }
        }
        $observed = Get-BackingVolume $existing
        if ($observed.volume_id -ne $volume[0].UniqueId -or $observed.filesystem -ne $ExpectedFileSystem -or
            [IO.Path]::GetPathRoot($observed.resolved_path) -ne $root -or $observed.resolved_path -ne $observed.path) {
            throw " ERROR - Refusing redirected workspace path: $existing -> $($observed.resolved_path)"
        }
    }
    if ($CheckPrepared) {
        if (Test-Path -LiteralPath (Join-Path $build 'CMakeCache.txt') -PathType Leaf) { return 'ready' }
        return 'missing'
    }
    Write-Host "OpenCV workspace: ${letter}: $ExpectedFileSystem; source=$source; build=$build"
    return [pscustomobject]@{ DriveLetter=$letter; Source=$source; Build=$build }
}

$expectedVolume = if ($ExpectedDriveLetter) { Get-Volume -DriveLetter $ExpectedDriveLetter }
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
if ($ExpectedDriveLetter -and
    [IO.Path]::GetFullPath($fields.CMAKE_INSTALL_PREFIX) -ne [IO.Path]::GetFullPath((Join-Path $BuildDirectory 'install'))) {
    throw " ERROR - Expected the install prefix under $BuildDirectory; got $($fields.CMAKE_INSTALL_PREFIX)"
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
    if ($record.filesystem -ne $ExpectedFileSystem -or ($observed.Count -and $record.volume_id -ne $observed.source.volume_id) -or
        ($ExpectedDriveLetter -and ($record.volume_id -ne $expectedVolume.UniqueId -or
         [IO.Path]::GetPathRoot($record.resolved_path) -ne "${ExpectedDriveLetter}:\"))) {
        throw " ERROR - Expected one $ExpectedFileSystem workspace; $name is $($record.filesystem) at $($record.resolved_path)"
    }
    $observed[$name] = $record
}
if ($observed.build.resolved_path -ne $observed.configured_build.resolved_path) {
    throw ' ERROR - The supplied CMake cache does not point back to this build directory.'
}
[ordered]@{ captured_at=(Get-Date).ToString('o'); expected_filesystem=$ExpectedFileSystem
    expected_drive=$ExpectedDriveLetter; after_install=[bool]$AfterInstall; install_prefix=$fields.CMAKE_INSTALL_PREFIX; paths=$observed } | ConvertTo-Json -Depth 4
