# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)][ValidatePattern('^([45]\.x|[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9]+)?|[0-9a-f]{40})$')][string]$OpenCVVersion,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$Commit,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{16}$')][string]$Group,
    [Parameter(Mandatory)][ValidateSet('warmup', 'measured', 'parts')][string]$Phase,
    [Parameter(Mandatory)][ValidateRange(1, 2147483647)][int]$Loop,
    [ValidatePattern('^(default|[A-Z]-(NTFS|ReFS))$')][string]$WorkspaceVolume = 'default',
    [string]$logFile = "",
    [string]$startTime = (Get-Date).ToString("o"),
    [switch]$TunedMSBuild,
    [ValidatePattern('^[0-9a-fA-F]{64}$')][string]$ExpectedClangHash
)

$binDir = Split-Path $PSScriptRoot -Parent
$dataDir = Join-Path (Split-Path $binDir -Parent) 'hobl_data'
if (-not (Test-Path -LiteralPath $dataDir -PathType Container)) {
    Write-Host " ERROR - Required directory not found: $dataDir" -ForegroundColor Red
    Exit 1
}

$ErrorActionPreference = 'Stop'
$raw = Join-Path $dataDir "opencv_raw\$Group"
$prefix = "${Phase}_$Loop"
if (-not $logFile) { $logFile = Join-Path $raw "${prefix}_run.log" }

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# 9F0F6E2E-8D06-4D2F-B8F5-6F1F2D5A1C01 is a custom provider we use to emit phase markers from the scenario script (optional, may not be present)
if (-not ('HoblRunPhaseProvider' -as [type])) {
    Add-Type -TypeDefinition @"
using System.Diagnostics.Tracing;

[EventSource(Name = "HOBL-Scenario-Phases", Guid = "9f0f6e2e-8d06-4d2f-b8f5-6f1f2d5a1c01")]
public sealed class HoblRunPhaseProvider : EventSource
{
    public static readonly HoblRunPhaseProvider Log = new HoblRunPhaseProvider();

    [Event(1, Level = EventLevel.Informational)]
    public void Phase(string marker, string scenario)
    {
        WriteEvent(1, marker, scenario);
    }
}
"@
}

function Write-RunPhaseMarker {
    param([string]$Marker)

    try {
        [HoblRunPhaseProvider]::Log.Phase($Marker, "opencv_build")
    } catch {
    }
}

function log {
    [CmdletBinding()] Param([Parameter(ValueFromPipeline)] $msg)
    process {
        if ($msg -Match " ERROR - ") {
            Write-Host $msg -ForegroundColor Red
        } else {
            Write-Host $msg
        }
        Add-Content -Path $logFile -encoding utf8 "$msg"
    }
}

Set-Content -Path $logFile -encoding utf8 "-- OpenCV $OpenCVVersion at $Commit ($Phase $Loop)"
Write-RunPhaseMarker "phase.run_prep.start"

$config = @{}
foreach ($line in Get-Content -LiteralPath "$raw\configuration.txt") {
    $key, $value = $line -split '=', 2
    $config[$key] = $value
}
if (-not $config.vs_instance -or $config.workspace_volume -ne $WorkspaceVolume) {
    throw "Missing VS instance or mismatched workspace in prepared group $Group. Repeat prep."
}
if (($Phase -eq 'parts') -ne [bool]$config.parts_python) { throw 'Diagnostic and scored build trees must not be mixed.' }
if ([IO.Path]::GetFileName($config.cmake_executable) -ne 'cmake.exe' -or
    [IO.Path]::GetFileName($config.git_executable) -ne 'git.exe') {
    throw "Invalid prepared CMake or Git executable for $Group. Repeat prep."
}
$compilers = @((Get-Content -LiteralPath "$raw\toolchains.json" -Raw | ConvertFrom-Json).toolchains |
    Where-Object { $_.language -in 'C','CXX' } | ForEach-Object { $_.compiler.path })
if ($compilers.Count -ne 2) { throw "Missing prepared C/C++ toolchains for $Group. Repeat prep." }
$llvmEnv = @{}
if ($ExpectedClangHash -or $config.pinned_clang_cl) {
    if (-not $config.pinned_clang_cl -or $config.pinned_clang_sha256 -ne $ExpectedClangHash) {
        throw 'Missing or inconsistent pinned compiler receipt. Repeat prep.'
    }
    $driver = [IO.Path]::GetFullPath($config.pinned_clang_cl)
    foreach ($tool in $compilers) {
        if ([IO.Path]::GetFullPath($tool) -ne $driver) { throw "Prepared compiler is not the pinned clang-cl: $tool" }
    }
    & (Join-Path $PSScriptRoot 'Get-OpenCvLlvmIdentity.ps1') -Driver $driver -BuildTool $config.build_tool `
        -ExpectedHash $ExpectedClangHash -Receipt "$raw\llvm-package.json"
    $llvmBin = Split-Path $driver -Parent
    $llvmEnv.LlvmRoot = Split-Path $llvmBin -Parent
    if ($config.build_tool -eq 'msbuild' -and (-not $config.llvm_install_dir -or
        [IO.Path]::GetFullPath($config.llvm_install_dir).TrimEnd('\') -ne $llvmEnv.LlvmRoot)) {
        throw 'MSBuild LLVM root does not match the prepared driver. Repeat prep.'
    }
}
$preparedDirs = foreach ($tool in (@($config.cmake_executable, $config.git_executable, $config.builder) + $compilers)) {
    if (-not $tool -or -not [IO.Path]::IsPathFullyQualified($tool) -or -not (Test-Path -LiteralPath $tool -PathType Leaf)) {
        throw "Prepared OpenCV tool '$tool' is unavailable for $Group. Repeat prep."
    }
    [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($tool))
}
$env:Path = (@($preparedDirs | Select-Object -Unique) + $env:Path) -join ';'
if ($config.compiler -eq 'clang-cl') {
    # --target controls the objects, not whether the compiler itself runs under emulation.
    $hostMachine = @{ X64='Amd64'; Arm64='Arm64' }[[Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()]
    foreach ($path in ($compilers | Select-Object -Unique)) {
        $stream = [IO.File]::OpenRead($path)
        try {
            $pe = [Reflection.PortableExecutable.PEReader]::new($stream)
            try { $machine = $pe.PEHeaders.CoffHeader.Machine.ToString() }
            finally { $pe.Dispose() }
        } finally { $stream.Dispose() }
        if ($machine -ne $hostMachine) { throw "Non-native clang-cl: this DUT needs $hostMachine, but '$path' is $machine. Repeat prep with native LLVM." }
    }
}
if ($config.build_tool -eq 'msbuild') {
    $env:VCTargetsPath = $config.vc_targets_path
    if ($config.compiler -eq 'clang-cl') {
        $env:LLVMInstallDir = $config.llvm_install_dir
        $env:LLVMToolsVersion = $config.llvm_tools_version
    }
}
. (Join-Path $PSScriptRoot 'opencv_build_env.ps1') -BuildTool $config.build_tool -Compiler $config.compiler -PreparedInstance $config.vs_instance @llvmEnv
$workspaceScript = Join-Path $PSScriptRoot 'Get-OpenCvWorkspace.ps1'
$placement = @{ WorkspaceVolume=$WorkspaceVolume; OpenCVVersion=$OpenCVVersion; Group=$Group; CheckCache=$true; BuildConfig=$config.recipe }
if ($WorkspaceVolume -ne 'default') {
    if ($config.storage_policy -ne 'selected-volume-v1' -or -not $config.workspace_volume_id) {
        throw 'Missing selected-volume storage policy or volume ID. Repeat prep.'
    }
    $placement.PreparedVolumeId = $config.workspace_volume_id
}
$workspace = & $workspaceScript @placement -ApplyProcessStorage

$time = Get-Date -Format "HH:mm:ss"
"$time - Clean build files" | log

$work = Join-Path $workspace.root $OpenCVVersion
$build = Join-Path $workspace.root "b-$Group"
$actual = & $config.git_executable -c core.longpaths=true -C "$work\src" rev-parse --verify HEAD
if ($LASTEXITCODE -ne 0 -or $actual -cne $Commit -or
    (Get-Content -LiteralPath "$build\.hobl-opencv-commit" -Raw) -cne $Commit) {
    " ERROR - OpenCV $OpenCVVersion is not prepared at $Commit." | log
    Exit 1
}

Set-Location -LiteralPath $build
$null = & (Join-Path $PSScriptRoot 'Get-OpenCvBuildStorage.ps1') -Source "$work\src" -Build $build -Workspace $workspace `
    -Receipt "$raw\${prefix}_build_storage.json"
"Building OpenCV $OpenCVVersion at $Commit (loop $Loop)" | log
# Redirect cmake output to per-phase logs preserved in hobl_data. Without
# redirection, stdout goes only to the RPC buffer (lost on timeout); inside
# Measure-Command, stdout is silently discarded entirely.
$logDir = Split-Path $logFile -Parent
$cleanLog = "$logDir\${prefix}_clean.log"
$buildLog = "$logDir\${prefix}_build.log"
$installLog = "$logDir\${prefix}_install.log"
"Clean output: $cleanLog" | log
$parallel = $config.parallel_jobs
$releaseArgs = @('--build', '.', '--config', 'Release')
if ($parallel -match '^[1-9][0-9]*$') { $releaseArgs += @('--parallel', $parallel) }
elseif ($parallel -ne 'default') { throw " ERROR - Invalid prepared parallelism: $parallel" }
$alignedMSBuild = $config.recipe -eq 'aligned_workload' -and $config.build_tool -eq 'msbuild'
$msbuildArgs = @()
if ($Phase -eq 'parts' -and $config.build_tool -eq 'msbuild') {
    $drivers = @($compilers | Select-Object -Unique)
    if ($drivers.Count -ne 1 -or [IO.Path]::GetFileName($drivers[0]) -ine 'cl.exe') {
        throw 'Expected one prepared MSVC C/C++ driver for the diagnostic CPU replay.'
    }
    $env:HOBL_PART_MSVC_COMPILER = $drivers[0]
}
if ($TunedMSBuild) {
    if (-not $alignedMSBuild -or $parallel -eq 'default') {
        throw 'Tuned MSBuild requires aligned_workload, MSBuild and a prepared processor count.'
    }
    $msbuildArgs = @('/p:MultiProcCL=true', "/p:MultiProcMaxCount=$parallel",
                     '/p:EnforceProcessCountAcrossBuilds=true')
    if ($config.compiler -eq 'msvc') { $msbuildArgs += '/p:EnableClServerMode=true' }
}
$nativeArgs = $msbuildArgs
$logMsvcLinks = $Phase -ne 'parts' -and $config.compiler -eq 'msvc'
$logNinjaLinks = $logMsvcLinks -and $config.build_tool -eq 'ninja'
if ($logNinjaLinks) { $nativeArgs += @('-d', 'keeprsp') }
elseif ($logMsvcLinks) { $nativeArgs += '/clp:ShowCommandLine' }
if ($ExpectedClangHash -and $config.build_tool -eq 'msbuild') {
    $nativeArgs += @("/p:LLVMInstallDir=$($llvmEnv.LlvmRoot)", "/p:LLVMToolsVersion=$env:LLVMToolsVersion",
                     "/p:CLToolPath=$llvmBin", '/p:CLToolExe=clang-cl.exe',
                     "/p:LinkToolPath=$llvmBin", '/p:LinkToolExe=lld-link.exe',
                     "/p:LibToolPath=$llvmBin", '/p:LibToolExe=llvm-lib.exe')
}
if ($nativeArgs.Count) { $releaseArgs += @('--') + $nativeArgs }
function Write-FailedLoop([string]$stage, [string]$evidence = "${prefix}_$stage.log") {
    "HOBL_OPENCV_LOOP=" + (@{status='failed'; reason="$stage failed; see $evidence"; seconds=$buildTime} | ConvertTo-Json -Compress)
    exit 1
}
& $config.cmake_executable --build . --target clean --config Release *> $cleanLog
if ($LASTEXITCODE -ne 0) { Write-FailedLoop 'clean' }

$time = Get-Date -Format "HH:mm:ss"
"$time - Build OpenCV Project" | log
"Build output: $buildLog" | log
if (($alignedMSBuild -or $ExpectedClangHash) -and $Phase -ne 'parts') {
    $command = [ordered]@{tuned_msbuild=$TunedMSBuild.IsPresent; parallel_jobs=$parallel;
                          executable=$config.cmake_executable; arguments=$releaseArgs}
    "HOBL_OPENCV_BUILD_COMMAND=$($command | ConvertTo-Json -Compress)" | log
}
Write-RunPhaseMarker "phase.run_prep.end"
Write-RunPhaseMarker "phase.run_build.start"

$previousVerbose = $env:VERBOSE
try {
    # CMake's vs_link helpers print the link.exe invocation, not just the Ninja rule.
    if ($logNinjaLinks) { $env:VERBOSE = '1' }
    $buildDuration = Measure-Command {
        if ($Phase -eq 'parts') {
            & $config.parts_python (Join-Path $PSScriptRoot 'part_build.py') build $config.cmake_executable $config.builder `
                $config.build_tool $parallel "$raw\${prefix}_actions.json" $Group $Commit $Loop @msbuildArgs *> $buildLog
        } else {
            & $config.cmake_executable @releaseArgs *> $buildLog
        }
    }
} finally {
    if ($logNinjaLinks) { $env:VERBOSE = $previousVerbose }
}
if ($lastexitcode -ne 0) {
    " ERROR - cmake build failed. See $buildLog for details." | log
    Write-FailedLoop 'build'
}

$buildTime = $buildDuration.TotalSeconds
$scenarioRuntime = $buildTime
Write-RunPhaseMarker "phase.run_build.end"
Write-RunPhaseMarker "phase.run_results.start"

if ($config.compiler -eq 'msvc' -and
    ($config.cmake_defines -split ',' -match '^(ENABLE_WORLD_PRECOMPILED_HEADERS|OPENCV_WORLD_PCH_INCLUDE_CORE)=ON$')) {
    $core = 'OPENCV_WORLD_PCH_INCLUDE_CORE=ON' -in ($config.cmake_defines -split ',')
    $proof = & (Join-Path $PSScriptRoot 'Get-OpenCvWorldPch.ps1') -Build $build -BuildLog $buildLog -RequireCore:$core
    $proof | ConvertTo-Json | Set-Content -LiteralPath "$raw\${prefix}_world_pch.json" -Encoding utf8
    if (-not $proof.verified) { Write-FailedLoop 'world_pch' "${prefix}_world_pch.json" }
}

if ($logNinjaLinks) {
    # Ninja can pass objects and options via @files. Preserve just the issued links'
    # generated response files before another clean or successful tree removal.
    $responses = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($line in (Select-String -LiteralPath $buildLog -Pattern '(?:^|[\s"/\x5c])link[.]exe"?\s')) {
        foreach ($match in [regex]::Matches($line.Line, '(?i)(?<=\s)(?:@"(?<rsp>[^"]+[.]rsp)"|"@(?<rsp>[^"]+[.]rsp)"|@(?<rsp>[^\s"]+[.]rsp)(?=\s|$))')) {
            $null = $responses.Add($match.Groups['rsp'].Value)
        }
    }
    & {
        foreach ($name in ($responses | Sort-Object)) {
            "@$name"
            $path = [IO.Path]::GetFullPath($name, $build)
            if ($path.StartsWith("$build\", [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $path -PathType Leaf)) {
                Get-Content -LiteralPath $path -Raw
            } else {
                '[response contents unavailable]'
            }
        }
    } | Set-Content -LiteralPath "$raw\${prefix}_link_responses.log" -Encoding utf8
}

$time = Get-Date -Format "HH:mm:ss"
"$time - OpenCV build completed in ${buildTime}s" | log

$time = Get-Date -Format "HH:mm:ss"
"$time - Build OpenCV Install Project" | log
"Install output: $installLog" | log
& $config.cmake_executable --install . --config Release *> $installLog
if ($lastexitcode -ne 0) {
    " ERROR - cmake INSTALL failed. See $installLog for details." | log
    Write-FailedLoop 'install'
}

$time = Get-Date -Format "HH:mm:ss"
"$time - OpenCV completed building" | log


$time = Get-Date -Format "HH:mm:ss"
"$time - Confirm build by running opencv_version.exe" | log
$versionExe = @(Get-Content -LiteralPath 'install_manifest.txt' -ErrorAction Stop |
    Where-Object { (Split-Path $_ -Leaf) -eq 'opencv_version.exe' })
if ($versionExe.Count -ne 1 -or -not (Test-Path -LiteralPath $versionExe[0] -PathType Leaf)) {
    " ERROR - INSTALL did not produce one opencv_version.exe." | log
    Write-FailedLoop 'install'
}
if ($WorkspaceVolume -ne 'default') {
    & $workspaceScript @placement -InstalledProgram $versionExe[0] |
        ConvertTo-Json -Depth 4 | Set-Content -LiteralPath "$raw\${prefix}_workspace.json"
}
& $versionExe[0] *> "$raw\${prefix}_check.log"
if ($LASTEXITCODE -ne 0) { Write-FailedLoop 'check' }

# Print metrics summary
"" | log
"========================================" | log
"OpenCV Build Metrics Summary" | log
"========================================" | log
"Build Time:       ${buildTime}s" | log
"Architecture:     $nativeArch" | log
"Scenario Runtime: ${scenarioRuntime}s" | log
"========================================" | log

$traceFile = Join-Path $raw 'opencv_build_results.trace'

 # create .trace header if not exists
if (-not (Test-Path $traceFile)) {
    "Creating trace file with header: $traceFile" | log
    Set-Content -Path $traceFile -Value "Timestamp,opencv_build_time" -Encoding UTF8
}

$elapsedTime = ((Get-Date) - [DateTime]$startTime).TotalSeconds
$traceContent = @"
$elapsedTime,$buildTime
"@

"Appending build time to trace file: $traceFile" | log  
Add-Content -Path $traceFile -Value $traceContent -Encoding UTF8


"-- opencv_build_run completed ($nativeArch version)" | log
Write-RunPhaseMarker "phase.run_results.end"
$receipt = @{status='passed'; seconds=$buildTime}
if ($Phase -eq 'parts') {
    $receipt.parts_sha256 = (Get-FileHash -LiteralPath "$raw\${prefix}_actions.json" -Algorithm SHA256).Hash.ToLowerInvariant()
}
"HOBL_OPENCV_LOOP=" + ($receipt | ConvertTo-Json -Compress)

Exit 0
