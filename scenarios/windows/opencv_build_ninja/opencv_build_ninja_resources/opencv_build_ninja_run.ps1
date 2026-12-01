# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param([string]$startTime = (Get-Date).ToString('o'),
      [ValidateSet('NTFS', 'ReFS')][string]$WorkspaceFileSystem)

. (Join-Path $PSScriptRoot 'opencv_build_ninja_common.ps1')
# Keep the same ETW provider, event payload and stage boundaries as opencv_build.
Add-Type -TypeDefinition @'
using System.Diagnostics.Tracing;
[EventSource(Name = "HOBL-Scenario-Phases", Guid = "9f0f6e2e-8d06-4d2f-b8f5-6f1f2d5a1c01")]
public sealed class HoblRunPhaseProvider : EventSource {
    public static readonly HoblRunPhaseProvider Log = new HoblRunPhaseProvider();
    [Event(1, Level = EventLevel.Informational)]
    public void Phase(string marker, string scenario) { WriteEvent(1, marker, scenario); }
}
'@
function Write-RunPhaseMarker([string]$marker) {
    [HoblRunPhaseProvider]::Log.Phase($marker, 'opencv_build_ninja')
}
Write-RunPhaseMarker 'phase.run_prep.start'
Assert-OpenCvSource
if ($WorkspaceFileSystem) {
    & $workspaceAudit -BuildDirectory $buildDir -ExpectedFileSystem $WorkspaceFileSystem -ExpectedDriveLetter $workspace.DriveLetter
}
Set-Location -LiteralPath $buildDir
$cache = Get-Content -LiteralPath 'CMakeCache.txt'
$cxxPath = (Join-Path $llvmBin 'clang++.exe').Replace('\', '/')
if ($cache -notcontains 'CMAKE_GENERATOR:INTERNAL=Ninja' -or
    -not ($cache -match '^CMAKE_BUILD_TYPE:[^=]+=Release$') -or
    -not ($cache -match '^CMAKE_LINKER_TYPE:[^=]+=LLD$') -or
    -not ($cache -match ('^CMAKE_CXX_COMPILER:[^=]+=' + [regex]::Escape($cxxPath) + '$'))) {
    throw " ERROR - Expected the prepared Ninja/LLVM Release tree: $buildDir"
}
$prefix = Join-Path $dataDir 'opencv_build_ninja'
& $cmake --build . --target clean --config Release *> "${prefix}_clean.log"
if ($LASTEXITCODE -ne 0) { throw " ERROR - Clean failed; see ${prefix}_clean.log" }

# Match opencv_build on main: only the Release build is inside the wall-clock timer.
Write-RunPhaseMarker 'phase.run_prep.end'
Write-RunPhaseMarker 'phase.run_build.start'
$duration = Measure-Command { & $cmake --build . --config Release *> "${prefix}_build.log" }
if ($LASTEXITCODE -ne 0) { throw " ERROR - Build failed; see ${prefix}_build.log" }
$seconds = [math]::Round($duration.TotalSeconds, 2)
Write-RunPhaseMarker 'phase.run_build.end'
Write-RunPhaseMarker 'phase.run_results.start'

& $cmake --build . --target install --config Release *> "${prefix}_install.log"
if ($LASTEXITCODE -ne 0) { throw " ERROR - Install failed; see ${prefix}_install.log" }
if ($WorkspaceFileSystem) {
    & $workspaceAudit -BuildDirectory $buildDir -ExpectedFileSystem $WorkspaceFileSystem -ExpectedDriveLetter $workspace.DriveLetter -AfterInstall |
        Set-Content -LiteralPath "${prefix}_workspace.json" -Encoding utf8
}
$exe = @(Get-Content -LiteralPath 'install_manifest.txt' | Where-Object { (Split-Path $_ -Leaf) -eq 'opencv_version.exe' })
if ($exe.Count -ne 1) { throw ' ERROR - Expected exactly one installed opencv_version.exe.' }
$version = & $exe[0]
if ($LASTEXITCODE -ne 0 -or $version -ne '4.10.0') { throw " ERROR - Installed OpenCV version check failed: $version" }

Write-Host "OpenCV $version (Ninja/LLVM, $arch): build_time = scenario_runtime = $seconds s"
@("scenario_runtime,$seconds", "build_time,$seconds", "architecture,$arch") | Set-Content "${prefix}_results.csv" -Encoding utf8
$trace = "${prefix}_results.trace"
if (-not (Test-Path -LiteralPath $trace)) { Set-Content -LiteralPath $trace -Value 'Timestamp,opencv_build_time' -Encoding utf8 }
$elapsed = ((Get-Date) - [datetime]$startTime).TotalSeconds
Add-Content -LiteralPath $trace -Value "$elapsed,$seconds" -Encoding utf8
Write-RunPhaseMarker 'phase.run_results.end'
