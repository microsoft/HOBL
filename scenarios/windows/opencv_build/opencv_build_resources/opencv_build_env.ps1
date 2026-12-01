# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Prep and each measured loop run in separate RPC processes. Ninja needs the VS
# headers, libraries, SDK and tools in both, not just during installation.
$nativeArch = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()
if ($nativeArch -notin 'x64', 'arm64') { throw " ERROR - Unsupported Windows architecture: $nativeArch" }
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
if (-not (Test-Path -LiteralPath $vswhere)) { throw " ERROR - Missing VS instance locator: $vswhere" }
$component = if ($nativeArch -eq 'arm64') { 'ARM64' } else { 'x86.x64' }
$vs = & $vswhere -latest -products '*' -version '[17.0,18.0)' -requires "Microsoft.VisualStudio.Component.VC.Tools.$component" -property installationPath
if (-not $vs) { throw " ERROR - Missing VS 2022 native C++ tools for $nativeArch" }
$env:Path += ';' + (Split-Path $vswhere)
$devCmd = Join-Path $vs 'Common7\Tools\VsDevCmd.bat'
if (-not (Test-Path -LiteralPath $devCmd)) { throw " ERROR - Missing VS environment script: $devCmd" }
$vars = & $env:ComSpec /d /c "call `"$devCmd`" -no_logo -arch=$nativeArch -host_arch=$nativeArch >nul && set"
if ($LASTEXITCODE -ne 0) { throw " ERROR - Could not initialize $devCmd for $nativeArch" }
foreach ($line in $vars) {
    if ($line -match '^([^=]+)=(.*)$') { [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process') }
}
$env:VSINSTALLDIR = $vs
$ninja = Join-Path $vs 'Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja'
$llvm = Join-Path $vs "VC\Tools\Llvm\$nativeArch\bin"
$env:Path += ";$ninja;$llvm"
