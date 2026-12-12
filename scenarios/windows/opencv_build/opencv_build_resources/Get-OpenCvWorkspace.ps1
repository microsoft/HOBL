# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [ValidatePattern('^(default|[A-Z]-(NTFS|ReFS))$')][string]$WorkspaceVolume = 'default',
    [ValidatePattern('^([45]\.x|[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9]+)?|[0-9a-f]{40})$')][string]$OpenCVVersion,
    [ValidatePattern('^[0-9a-f]{16}$')][string]$Group,
    [ValidateSet('aligned_workload', 'legacy')][string]$BuildConfig,
    [switch]$ApplyProcessStorage,
    [string]$PreparedVolumeId,
    [switch]$CheckCache,
    [string]$InstalledProgram
)

$ErrorActionPreference = 'Stop'
$bin = Split-Path $PSScriptRoot -Parent
if ($WorkspaceVolume -eq 'default') {
    return [pscustomobject]@{ root = Join-Path $bin 'opencv_build_work'; requested_workspace='default'; storage_policy='inherited' }
}
$letter, $fs = $WorkspaceVolume.Split('-')
$volume = @(Get-Volume -DriveLetter $letter -ErrorAction SilentlyContinue)
if ($volume.Count -ne 1 -or $volume[0].DriveType -ne 'Fixed' -or
    $volume[0].FileSystem -ne $fs -or -not $volume[0].UniqueId) {
    throw "OpenCV requires a mounted, fixed $($letter): $fs workspace. No fallback."
}
if ($PSBoundParameters.ContainsKey('PreparedVolumeId') -and $volume[0].UniqueId -ne $PreparedVolumeId) {
    throw "Prepared OpenCV volume '$PreparedVolumeId' does not match '$($volume[0].UniqueId)'. Repeat prep."
}
$binRoot = [IO.Path]::GetPathRoot($bin)
if ($binRoot -notmatch '^[A-Za-z]:\\$') { throw "Expected a local DUT execution directory, got $bin" }
$root = [IO.Path]::Combine("$($letter):\", $bin.Substring($binRoot.Length), 'opencv_build_work')
$paths = [ordered]@{ root = $root }
if ($OpenCVVersion) {
    $paths.source = Join-Path $root "$OpenCVVersion\src"
    $paths.git = Join-Path $paths.source '.git'
    $paths.download_cache = Join-Path $paths.source '.cache'
    $paths.temp = Join-Path $root 'scratch\tmp'
}
if ($BuildConfig -eq 'aligned_workload') {
    $revision = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'openexr-vcpkg-revision.txt') -Raw).Trim()
    if ($revision -cnotmatch '^[0-9a-f]{40}$') { throw 'Invalid OpenEXR vcpkg revision.' }
    $paths.vcpkg_root = Join-Path $root "deps\vcpkg-$revision"
    foreach ($name in 'buildtrees','packages','installed') {
        $paths["vcpkg_$name"] = Join-Path $paths.vcpkg_root $name
    }
    $paths.vcpkg_git = Join-Path $paths.vcpkg_root '.git'
    $paths.vcpkg_lock = Join-Path $root 'deps\openexr.lock'
    $paths.vcpkg_bootstrap = Join-Path $paths.vcpkg_root 'bootstrap-vcpkg.bat'
    $paths.vcpkg_exe = Join-Path $paths.vcpkg_root 'vcpkg.exe'
    $arch = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()
    $paths.vcpkg_prefix = Join-Path $paths.vcpkg_installed "$arch-windows-static-md"
    $paths.openexr_dir = Join-Path $paths.vcpkg_prefix 'share\openexr'
    $paths.vcpkg_downloads = Join-Path $root 'deps\downloads'
    $paths.vcpkg_binary_cache = Join-Path $root 'deps\archives'
}
if ($Group) {
    $paths.build = Join-Path $root "b-$Group"
    $paths.cache = Join-Path $paths.build 'CMakeCache.txt'
    $paths.cmake_files = Join-Path $paths.build 'CMakeFiles'
    $paths.cmake_query = Join-Path $paths.build '.cmake\api\v1\query'
    $paths.install = Join-Path $paths.build 'install'
}
if ($InstalledProgram) {
    $paths.program = [IO.Path]::GetFullPath($InstalledProgram)
    if (-not $paths.program.StartsWith($paths.install + '\', [StringComparison]::OrdinalIgnoreCase) -or
        -not (Test-Path -LiteralPath $paths.program -PathType Leaf)) {
        throw "Installed OpenCV executable is not under $($paths.install): $InstalledProgram"
    }
}
# A drive label alone cannot detect an old junction (including one in an ancestor).
$seen = @{}
foreach ($leaf in $paths.Values) {
    for ($p = $leaf; $p -and -not $seen.ContainsKey($p); $p = Split-Path -Parent $p) {
        $seen[$p] = $true
        try { $item = Get-Item -LiteralPath $p -Force -ErrorAction Stop }
        catch [System.Management.Automation.ItemNotFoundException] { continue } # First prep may create this path.
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Redirected OpenCV workspace path: $p" }
        if ($p -in @($paths.git, $paths.vcpkg_git) -and -not $item.PSIsContainer) { throw "Expected a local Git directory at $p" }
    }
}
if ($CheckCache) {
    if (-not (Test-Path -LiteralPath $paths.download_cache -PathType Container)) {
        throw "Missing prepared OpenCV download cache: $($paths.download_cache)"
    }
    $expected = @{ CMAKE_HOME_DIRECTORY=$paths.source; CMAKE_CACHEFILE_DIR=$paths.build
        OPENCV_DOWNLOAD_PATH=$paths.download_cache; CMAKE_INSTALL_PREFIX=$paths.install }
    if ($paths.vcpkg_root) {
        $expected.OpenEXR_DIR = $paths.openexr_dir
        $expected.CMAKE_PREFIX_PATH = $paths.vcpkg_prefix
    }
    foreach ($line in Get-Content -LiteralPath $paths.cache) {
        if ($line -match '^(\w+):[^=]+=(.*)$' -and $expected.ContainsKey($Matches[1])) {
            $key = $Matches[1]
            if ([IO.Path]::GetFullPath($Matches[2]) -ne $expected[$key]) {
                throw "Unexpected $key in $($paths.cache): $($Matches[2]); expected $($expected[$key])"
            }
            $expected.Remove($key)
        }
    }
    if ($expected.Count) { throw "Missing OpenCV cache paths: $($expected.Keys -join ', ')" }
}
if ($ApplyProcessStorage) {
    if (-not $OpenCVVersion -or -not $BuildConfig) { throw 'Process storage requires a version and recipe.' }
    # These are process variables in a dedicated prep/run RPC, never machine or user settings.
    $null = [IO.Directory]::CreateDirectory($paths.temp)
    $env:TEMP = $env:TMP = $env:TMPDIR = $paths.temp
    if ($paths.vcpkg_root) {
        $null = [IO.Directory]::CreateDirectory($paths.vcpkg_downloads)
        $null = [IO.Directory]::CreateDirectory($paths.vcpkg_binary_cache)
        $env:VCPKG_DOWNLOADS = $paths.vcpkg_downloads
        $env:VCPKG_DEFAULT_BINARY_CACHE = $paths.vcpkg_binary_cache
        $env:VCPKG_BINARY_SOURCES = 'clear;default,readwrite'
        $env:X_VCPKG_ASSET_SOURCES = 'clear'
    }
}
[pscustomobject]@{ root=$root; requested_workspace=$WorkspaceVolume; storage_policy='selected-volume-v1'
    drive=$letter; filesystem=$volume[0].FileSystem; volume_id=$volume[0].UniqueId; paths=$paths }
