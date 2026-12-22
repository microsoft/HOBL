# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)][ValidateSet('B', 'C', 'Recover')][string]$Variant,
    [ValidateRange(1, 2147483647)][int]$Loops = 1,
    [string]$StartTime = (Get-Date).ToString('o'),
    [switch]$Binlog
)

$ErrorActionPreference = 'Stop'
$scriptDrive = Split-Path -Qualifier $PSScriptRoot
$pending = "$scriptDrive\hobl_bin\net_aspire_roslyn.pending"
$patchHash = '51BF168831E815D277402B6BBF7EB4C6E7544DFB66D99ABE7B1142BD63C6E065'
$mainHash = '0B1CDDC0F43A8C82CB5A56364FF9B020CB47D53909740ADF0E210CEB896B5428'
$stockHashes = @(
    '34FBEC0FE27FB2A42A25072CE6F411C1304209A2314760259DE6A786F1ECCDD0' # ARM64
    'BD75CA5C3D4248E48DDBADCE0F1B3C1DB516DC14B65009330CA2DFE4F70903FE' # x64
)

function Get-Hash($file) {
    (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
}

function Stop-CompilerServer($server) {
    & $dotnet $server -shutdown
    if ($LASTEXITCODE) { throw " ERROR - Could not shut down compiler server: $server" }
}

function Restore-CompilerServer {
    if (!(Test-Path -LiteralPath $pending)) { return }
    $record = Get-Content -LiteralPath $pending -Raw | ConvertFrom-Json
    if ($record.path -ne $stock -or $record.hash -notin $stockHashes) {
        throw " ERROR - Pending SDK recovery does not match $stock. Check $pending."
    }
    $current = Get-Hash $stock
    if ($current -eq $patchHash) {
        if ((Get-Hash $backup) -ne $record.hash) { throw " ERROR - Invalid backup: $backup" }
        Stop-CompilerServer $stock
        [IO.File]::Move($backup, $stock, $true)
    }
    if ((Get-Hash $stock) -ne $record.hash) {
        throw " ERROR - SDK changed unexpectedly. Retaining recovery information at $pending."
    }
    Remove-Item -LiteralPath $pending
    Write-Host "-- Verified original SDK compiler server: $stock"
}

function Install-CompilerServer {
    $source = Join-Path $PSScriptRoot 'VBCSCompiler.dll'
    if ((Get-Hash $source) -ne $patchHash) { throw " ERROR - Invalid compiler patch: $source" }
    if (Test-Path -LiteralPath $backup) { throw " ERROR - Existing SDK backup: $backup" }
    Stop-CompilerServer $stock
    # Replace on the SDK volume so the backup and the swap are one operation.
    $stage = "$stock.$([Guid]::NewGuid()).tmp"
    try {
        [IO.File]::Copy($source, $stage)
        if ((Get-Hash $stage) -ne $patchHash -or (Get-Hash $stock) -ne $original) {
            throw ' ERROR - SDK or patch changed during staging.'
        }
        @{path=$stock; hash=$original} | ConvertTo-Json | Set-Content -LiteralPath $pending
        [IO.File]::Replace($stage, $stock, $backup)
        if ((Get-Hash $backup) -ne $original) { throw " ERROR - SDK backup mismatch: $backup" }
    } finally {
        if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage }
    }
}

function Use-RoslynMain {
    $zip = Join-Path $PSScriptRoot 'roslyn-main.zip'
    if ((Get-Hash $zip) -ne 'E82DA457DDD346C1FAEF022C60447CFB6AA3713782CD34186FCBDBBAEB70E157') {
        throw " ERROR - Unexpected Roslyn main toolset: $zip"
    }
    # MSBuild workers can keep task assemblies open across loops and resource uploads.
    $tools = "$scriptDrive\hobl_bin\net_aspire_roslyn_643def47"
    if (!(Test-Path -LiteralPath $tools)) {
        $staging = "$tools.$([Guid]::NewGuid())"
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $staging)
        foreach ($name in 'VBCSCompiler', 'csc', 'vbc') {
            Copy-Item -LiteralPath "$bin\$name.runtimeconfig.json" -Destination "$staging\bincore" -Force
        }
        [IO.Directory]::Move($staging, $tools)
    }
    if ((Get-Item -LiteralPath $tools).LinkType -or (Get-Item -LiteralPath "$tools\bincore").LinkType -or
        (Get-Hash "$tools\Microsoft.Build.Tasks.CodeAnalysis.dll") -ne '29CFD1359DBBB0F4D215BA60F42D0B8F82EDE5D71B2E45B5A4F53A2351477BFE' -or
        (Get-Hash "$tools\bincore\VBCSCompiler.dll") -ne $mainHash) {
        throw " ERROR - Unexpected private Roslyn toolset: $tools"
    }
    $env:RoslynCompilerType = 'Custom'
    $env:RoslynTasksAssembly = "$tools\Microsoft.Build.Tasks.CodeAnalysis.dll"
    $env:RoslynCoreAssembliesPath = "$tools\bincore\"
    $env:RoslynAssembliesPath = $env:RoslynCoreAssembliesPath
    $env:CSharpCoreTargetsPath = "$tools\Microsoft.CSharp.Core.targets"
    $env:VisualBasicCoreTargetsPath = "$tools\Microsoft.VisualBasic.Core.targets"
    $env:MSBUILDNODEHANDSHAKESALT = 'net_aspire_roslyn_643def47'
    return "$tools\bincore\VBCSCompiler.dll"
}

$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
$dotnet = (Get-Command dotnet.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$bin = Join-Path (Split-Path $dotnet) 'sdk\11.0.100\Roslyn\bincore'
$stock = Join-Path $bin 'VBCSCompiler.dll'
$backup = "$stock.hobl-original"
Write-Host "-- Roslyn variant $Variant, dotnet: $dotnet"

$lock = [Threading.Mutex]::new($false, 'Global\HOBL_net_aspire_roslyn')
try {
    try { $acquired = $lock.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $acquired = $true }
    if (!$acquired) { throw ' ERROR - Another Roslyn experiment is running.' }
    Restore-CompilerServer
    if ($Variant -eq 'Recover') { return }
    Set-Location -LiteralPath "$scriptDrive\aspire"
    $version = & $dotnet --version
    if ($LASTEXITCODE -or $version -ne '11.0.100') { throw " ERROR - Expected .NET SDK 11.0.100, found $version." }
    $original = Get-Hash $stock
    if ($original -notin $stockHashes) { throw " ERROR - Unexpected SDK compiler server: $stock" }
    if ($Variant -eq 'B') {
        $server = $stock
        $expected = $patchHash
        Install-CompilerServer
    } else {
        $server = Use-RoslynMain
        $expected = $mainHash
        Stop-CompilerServer $server
    }
    if ((Get-Hash $server) -ne $expected) { throw " ERROR - Wrong compiler server: $server" }
    Write-Host "-- Roslyn $Variant server: $server SHA256=$expected"
    $lastCpu = 0
    foreach ($round in 1..$Loops) {
        Write-Host "-- Running loop $round"
        & "$PSScriptRoot\net_aspire_run.ps1" -startTime $StartTime -binlog:$Binlog
        if ($LASTEXITCODE) { throw " ERROR - Aspire run failed at loop $round." }
        $processes = @(Get-CimInstance Win32_Process -Filter "Name='VBCSCompiler.exe' OR Name='dotnet.exe'" | Where-Object {
            $_.ExecutablePath -eq [IO.Path]::ChangeExtension($server, 'exe') -or
                ($_.Name -eq 'dotnet.exe' -and $_.CommandLine -and $_.CommandLine.Contains($server, [StringComparison]::OrdinalIgnoreCase))
        })
        if ($processes.Count -ne 1) { throw " ERROR - Expected one compiler server for $server." }
        $proc = Get-Process -Id $processes[0].ProcessId
        $cpu = $proc.CPU
        if ($cpu -le $lastCpu) { throw " ERROR - No compiler server activity at loop $round." }
        Write-Host "-- Roslyn $Variant PID=$($proc.Id) CPU seconds=$([math]::Round($cpu - $lastCpu, 2))"
        $lastCpu = $cpu
    }
} finally {
    try {
        if ($acquired -and $Variant -eq 'B') { Restore-CompilerServer }
        if ($acquired -and $Variant -eq 'C' -and $server) { Stop-CompilerServer $server }
    } finally {
        if ($acquired) { $lock.ReleaseMutex() }
        $lock.Dispose()
    }
}
