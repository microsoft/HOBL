# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param([string]$BuildTool, [string]$Compiler, [string]$PreparedInstance)

# Prep and each measured loop run in separate RPC processes. Ninja needs the VS
# headers, libraries, SDK and tools in both, not just during installation.
$nativeArch = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()
if ($nativeArch -notin 'x64', 'arm64') { throw " ERROR - Unsupported Windows architecture: $nativeArch" }
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$pin = Join-Path (Split-Path $PSScriptRoot -Parent) 'prep_status\opencv_build_vs2022.txt'
if (Test-Path -LiteralPath $pin) {
    $vs = (Get-Content -LiteralPath $pin -Raw).Trim()
    if (-not $vs -or ($PreparedInstance -and $vs.TrimEnd('\') -ne $PreparedInstance.TrimEnd('\'))) {
        throw "Provisioned VS instance '$vs' does not match the prepared build '$PreparedInstance'. Repeat prep."
    }
} elseif ($PreparedInstance) {
    $vs = $PreparedInstance
} else {
    # An independently provisioned development host has no scenario install receipt.
    $component = if ($nativeArch -eq 'arm64') { 'ARM64' } else { 'x86.x64' }
    $vs = & $vswhere -latest -products '*' -version '[17.0,18.0)' -requires "Microsoft.VisualStudio.Component.VC.Tools.$component" -property installationPath
    if ($LASTEXITCODE -ne 0 -or -not $vs) { throw "Missing VS 2022 native C++ tools for $nativeArch." }
}
$vs = $vs.TrimEnd('\')
$requestedLlvm = if ($Compiler -eq 'clang-cl' -and $env:LLVMInstallDir) {
    [IO.Path]::Combine($env:LLVMInstallDir, 'bin')
}
$freshPath = @($env:Path, [Environment]::GetEnvironmentVariable('Path', 'Machine'),
    [Environment]::GetEnvironmentVariable('Path', 'User'), $requestedLlvm, "$env:ProgramFiles\CMake\bin", "$env:ProgramFiles\LLVM\bin",
    (Split-Path $vswhere))
$env:Path = ($freshPath -split ';' | Where-Object { $_ } | Select-Object -Unique) -join ';'
$preferred = foreach ($name in 'cmake.exe', 'ninja.exe', 'clang-cl.exe') {
    $tool = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($tool) { Split-Path $tool.Source }
}
$devCmd = Join-Path $vs 'Common7\Tools\VsDevCmd.bat'
if (-not (Test-Path -LiteralPath $devCmd)) { throw " ERROR - Missing VS environment script: $devCmd" }
$vars = & $env:ComSpec /d /c "call `"$devCmd`" -no_logo -arch=$nativeArch -host_arch=$nativeArch >nul && set"
if ($LASTEXITCODE -ne 0) { throw " ERROR - Could not initialize $devCmd for $nativeArch" }
foreach ($line in $vars) {
    if ($line -match '^([^=]+)=(.*)$') { [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process') }
}
if (-not $env:VSINSTALLDIR -or $env:VSINSTALLDIR.TrimEnd('\') -ne $vs.TrimEnd('\')) {
    throw "VS developer environment selected '$env:VSINSTALLDIR'; expected '$vs'."
}
$ninja = Join-Path $vs 'Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja'
$cmake = Join-Path $vs 'Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin'
$llvm = Join-Path $vs "VC\Tools\Llvm\$nativeArch\bin"
$env:Path = (@($preferred) + @($env:Path, $cmake, $ninja, $llvm, "$vs\VC\Tools\Llvm\bin") -join ';')
if ($requestedLlvm -and $BuildTool -eq 'msbuild') {
    # The ClangCL MSBuild toolset honors LLVMInstallDir regardless of the interactive PATH.
    if (-not (Test-Path -LiteralPath (Join-Path $requestedLlvm 'clang-cl.exe') -PathType Leaf)) {
        throw "The selected LLVMInstallDir '$env:LLVMInstallDir' does not contain bin\clang-cl.exe."
    }
    $env:Path = "$requestedLlvm;$env:Path"
}
$required = @('git', 'cmake', $(if ($BuildTool -eq 'ninja') { 'ninja' } else { 'MSBuild' }),
    $(if ($Compiler -eq 'msvc') { 'cl' } else { 'clang-cl' }))
$missing = foreach ($name in $required) {
    $tool = Get-Command "$name.exe" -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $tool) { $name }
    elseif ($name -in 'cl','MSBuild' -and -not $tool.Source.StartsWith("$vs\", [StringComparison]::OrdinalIgnoreCase)) {
        throw "Expected $name from '$vs', found '$($tool.Source)'."
    } else { Write-Host "OpenCV $name = $($tool.Source)" }
}
if ($missing) {
    throw "Missing OpenCV tools for $nativeArch/$BuildTool/$Compiler in the DUT execution account: $($missing -join ', '). VS: $vs"
}
