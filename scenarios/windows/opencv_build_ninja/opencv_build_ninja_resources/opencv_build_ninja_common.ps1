# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

$ErrorActionPreference = 'Stop'
$arch = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()
$targetCPU = @{ x64 = 'x86_64'; arm64 = 'aarch64' }[$arch]
if (-not $targetCPU) { throw " ERROR - Unsupported Windows architecture: $arch" }

$binDir = Split-Path $PSScriptRoot -Parent
$dataDir = Join-Path (Split-Path $binDir -Parent) 'hobl_data'
$workDir = Join-Path $binDir 'opencv_build_ninja_work'
$srcDir = Join-Path $workDir 'src'
$buildDir = Join-Path $workDir 'build'
if ($WorkspaceFileSystem) {
    $workspaceAudit = Join-Path $PSScriptRoot 'Get-OpenCvWorkspaceVolume.ps1'
    $workspace = & $workspaceAudit -Scenario opencv_build_ninja -ExpectedFileSystem $WorkspaceFileSystem
    $srcDir = $workspace.Source
    $buildDir = $workspace.Build
    $workDir = Split-Path $buildDir -Parent
    $dataDir = Join-Path ([IO.Path]::GetPathRoot($PSScriptRoot)) 'hobl_data'
    $env:OPENCV_DOWNLOAD_PATH = Join-Path $srcDir '.cache'
}
$opencvCommit = '71d3237a093b60a27601c20e9ee6c3e52154e8b1' # OpenCV 4.10.0
if (-not (Test-Path -LiteralPath $dataDir -PathType Container)) { throw " ERROR - No HOBL data directory: $dataDir" }

# A long-lived RPC host can predate a tool installation. Keep explicit process
# paths first, then consult the installed PATHs and standard tool locations.
$toolPaths = @(
    $env:Path
    [Environment]::GetEnvironmentVariable('Path', 'Machine')
    [Environment]::GetEnvironmentVariable('Path', 'User')
    (Join-Path $env:ProgramFiles 'CMake\bin')
    (Join-Path $env:ProgramFiles 'LLVM\bin')
)
$env:Path = ($toolPaths -split ';' | Where-Object { $_ } | Select-Object -Unique) -join ';'
$cmake = (Get-Command cmake.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$clang = (Get-Command clang.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$llvmBin = Split-Path $clang
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$component = if ($arch -eq 'arm64') { 'ARM64' } else { 'x86.x64' }
$vs = & $vswhere -latest -products '*' -version '[17.0,18.0)' -requires "Microsoft.VisualStudio.Component.VC.Tools.$component" -property installationPath
if (-not $vs) { throw " ERROR - Install VS 2022 native C++ tools and Windows SDK for $arch." }
$env:Path += ';' + (Split-Path $vswhere)
Import-Module (Join-Path $vs 'Common7\Tools\Microsoft.VisualStudio.DevShell.dll') -ErrorAction Stop
Enter-VsDevShell -VsInstallPath $vs -SkipAutomaticLocation -DevCmdArguments "-no_logo -arch=$arch -host_arch=$arch"
$env:Path = "$llvmBin;$env:Path"
$ninja = (Get-Command ninja.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$triple = & $clang -dumpmachine
if ($LASTEXITCODE -ne 0 -or $triple -notmatch "^${targetCPU}-[^\s]*windows-msvc") {
    throw " ERROR - Expected native Windows $arch LLVM; $clang reports '$triple'."
}

function Assert-OpenCvSource {
    $head = & git -C $srcDir rev-parse --verify HEAD
    if ($LASTEXITCODE -ne 0 -or $head -cne $opencvCommit) { throw " ERROR - Expected OpenCV 4.10.0 ($opencvCommit) in $srcDir." }
    $changes = & git -C $srcDir status --porcelain
    if ($LASTEXITCODE -ne 0 -or $changes) { throw " ERROR - OpenCV checkout is not clean: $srcDir" }
}
