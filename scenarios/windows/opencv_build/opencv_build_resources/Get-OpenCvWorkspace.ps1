# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [ValidatePattern('^(default|[A-Z]-(NTFS|ReFS))$')][string]$WorkspaceVolume = 'default',
    [ValidatePattern('^([45]\.x|[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9]+)?|[0-9a-f]{40})$')][string]$OpenCVVersion,
    [ValidatePattern('^[0-9a-f]{16}$')][string]$Group,
    [switch]$CheckCache,
    [string]$InstalledProgram
)

$ErrorActionPreference = 'Stop'
$bin = Split-Path $PSScriptRoot -Parent
if ($WorkspaceVolume -eq 'default') {
    return [pscustomobject]@{ root = Join-Path $bin 'opencv_build_work' }
}
$letter, $fs = $WorkspaceVolume.Split('-')
$volume = @(Get-Volume -DriveLetter $letter -ErrorAction SilentlyContinue)
if ($volume.Count -ne 1 -or $volume[0].DriveType -ne 'Fixed' -or
    $volume[0].FileSystem -ne $fs -or -not $volume[0].UniqueId) {
    throw "OpenCV requires a mounted, fixed $($letter): $fs workspace. No fallback."
}
$binRoot = [IO.Path]::GetPathRoot($bin)
if ($binRoot -notmatch '^[A-Za-z]:\\$') { throw "Expected a local DUT execution directory, got $bin" }
$root = [IO.Path]::Combine("$($letter):\", $bin.Substring($binRoot.Length), 'opencv_build_work')
$paths = [ordered]@{ root = $root }
if ($OpenCVVersion) {
    $paths.source = Join-Path $root "$OpenCVVersion\src"
    $paths.git = Join-Path $paths.source '.git'
    $paths.download_cache = Join-Path $paths.source '.cache'
}
if ($Group) {
    $paths.build = Join-Path $root "b-$Group"
    $paths.cache = Join-Path $paths.build 'CMakeCache.txt'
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
        if ($p -eq $paths.git -and -not $item.PSIsContainer) { throw "Expected a local Git directory at $p" }
    }
}
if ($CheckCache) {
    if (-not (Test-Path -LiteralPath $paths.download_cache -PathType Container)) {
        throw "Missing prepared OpenCV download cache: $($paths.download_cache)"
    }
    $expected = @{ CMAKE_HOME_DIRECTORY=$paths.source; CMAKE_CACHEFILE_DIR=$paths.build
        OPENCV_DOWNLOAD_PATH=$paths.download_cache; CMAKE_INSTALL_PREFIX=$paths.install }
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
[pscustomobject]@{ root=$root; drive=$letter; filesystem=$volume[0].FileSystem; volume_id=$volume[0].UniqueId; paths=$paths }
