# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)][string]$Driver,
    [Parameter(Mandatory)][ValidateSet('ninja','msbuild')][string]$BuildTool,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$ExpectedHash,
    [Parameter(Mandatory)][string]$Receipt,
    [switch]$WriteReceipt,
    [string]$CVersion,
    [string]$CxxVersion
)
$ErrorActionPreference = 'Stop'
function Get-Identity([string]$File) {
    $item = Get-Item -LiteralPath $File -ErrorAction Stop
    if ($item.PSIsContainer) { throw "Expected a package file: $File" }
    [ordered]@{path=$item.FullName; sha256=(Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash.ToLowerInvariant()}
}
$clang = Get-Identity $Driver
if ($clang.sha256 -ne $ExpectedHash) { throw "Pinned clang-cl changed since prep: $Driver" }
$bin = Split-Path $clang.path -Parent
$root = Split-Path $bin -Parent
$banner = @(& $clang.path --version)
if ($LASTEXITCODE -ne 0 -or -not $banner -or $banner[0] -notmatch '^clang version (\d+\.\d+\.\d+)([A-Za-z0-9.+_-]*)(?:\s|$)') {
    throw "Cannot identify selected clang-cl: $Driver"
}
$numeric = $Matches[1]
$version = $numeric + $Matches[2]
if ($WriteReceipt) {
    foreach ($v in $CVersion,$CxxVersion) {
        if ($v -notmatch '^\d+\.\d+\.\d+' -or $Matches[0] -ne $numeric) {
            throw "Selected clang-cl reports $version but CMake configured $v."
        }
    }
}
$identity = [ordered]@{root=$root; driver=$clang; version=$version; banner=$banner[0]; provenance=$null}
if ($BuildTool -eq 'msbuild') {
    $resource = @(& $clang.path '/clang:-print-resource-dir')
    if ($LASTEXITCODE -ne 0 -or $resource.Count -ne 1 -or -not [IO.Path]::IsPathFullyQualified($resource[0])) {
        throw "Cannot resolve builtin headers for $Driver"
    }
    $leaf = if ([version]$numeric -ge [version]'16.0') { $numeric.Split('.')[0] } else { $numeric }
    if ([IO.Path]::GetFullPath($resource[0]).TrimEnd('\') -ne (Join-Path $root "lib\clang\$leaf")) {
        throw "Driver resource directory is outside the selected package layout: $resource"
    }
    $identity.builtin_header = Get-Identity (Join-Path $resource[0] 'include\stddef.h')
    $identity.linker = Get-Identity (Join-Path $bin 'lld-link.exe')
    $identity.librarian = Get-Identity (Join-Path $bin 'llvm-lib.exe')
}
$manifest = Join-Path $root '.hobl-llvm-package.json'
if (Test-Path -LiteralPath $manifest) {
    $p = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
    if ($p.packageSha256 -notmatch '^[0-9a-f]{64}$' -or $p.revision -notmatch '^[0-9a-f]{40}$' -or
        $p.clangClSha256 -ne $clang.sha256 -or ($banner -join "`n") -notmatch [regex]::Escape($p.revision)) {
        throw "Package provenance does not match the selected compiler: $manifest"
    }
    $identity.provenance = [ordered]@{packageSha256=$p.packageSha256; revision=$p.revision;
                                      buildConfig=$p.buildConfig; trainingId=$p.trainingId}
}
if ($WriteReceipt) {
    $identity | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $Receipt -Encoding utf8
} else {
    $prior = Get-Content -LiteralPath $Receipt -Raw | ConvertFrom-Json
    if (($identity | ConvertTo-Json -Depth 4 -Compress) -cne ($prior | ConvertTo-Json -Depth 4 -Compress)) {
        throw "LLVM package changed since prep: $root"
    }
}
Write-Host "OpenCV selected clang-cl: $($clang.path) ($version, SHA-256 $($clang.sha256))"
