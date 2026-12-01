# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param([string]$WorkloadDrive, [string]$ExpectedVolumeId)

if (-not $WorkloadDrive) {
    $scriptDrive = Split-Path -Qualifier $PSScriptRoot
    return @{ Checkout = "$scriptDrive\aspire" }
}

try {
    if ($WorkloadDrive -cnotmatch '\A[A-Za-z]:\z') { throw "Expected a drive letter such as 'E:'." }
    $WorkloadDrive = $WorkloadDrive.ToUpperInvariant()
    $volume = Get-Volume -DriveLetter $WorkloadDrive[0] -ErrorAction Stop
    if ($volume.DriveType -notin 'Fixed', 'Removable' -or -not $volume.FileSystem -or -not $volume.UniqueId -or
        -not (Test-Path -LiteralPath "$WorkloadDrive\" -PathType Container)) {
        throw "Expected a mounted local filesystem volume."
    }
    if ($ExpectedVolumeId -and $volume.Path -ne "\\?\Volume{$ExpectedVolumeId}\") {
        throw "The volume mounted at $WorkloadDrive changed after HOBL checked prep. Restart the scenario."
    }

    $parent = "$WorkloadDrive\hobl_workloads"
    $scenarioRoot = "$parent\net_aspire"
    $root = "$scenarioRoot\dotnet11"
    $paths = @{
        Checkout = "$WorkloadDrive\aspire\dotnet11"
        SdkVersion = "11.0.100"
        Packages = "$root\nuget-packages"
        HttpCache = "$root\nuget-http-cache"
        PluginsCache = "$root\nuget-plugins-cache"
        Temp = "$root\tmp"
        DotnetHome = "$root\dotnet-home"
    }
    foreach ($dir in "$WorkloadDrive\", "$WorkloadDrive\aspire", $parent, $scenarioRoot, $root,
        $paths.Checkout, $paths.Packages, $paths.HttpCache, $paths.PluginsCache, $paths.Temp, $paths.DotnetHome) {
        if (Test-Path -LiteralPath $dir -ErrorAction Stop) {
            $item = Get-Item -LiteralPath $dir -Force -ErrorAction Stop
            if (-not $item.PSIsContainer) { throw "Expected a directory: $dir" }
            $actual = Get-Volume -FilePath $item.FullName -ErrorAction Stop
            if ($actual.UniqueId -ne $volume.UniqueId) {
                throw "$dir resolves to a different volume ($($actual.UniqueId)); expected $($volume.UniqueId)."
            }
        }
    }

    New-Item -ItemType Directory -Path $paths.Packages, $paths.HttpCache, $paths.PluginsCache, $paths.Temp, $paths.DotnetHome -Force -ErrorAction Stop | Out-Null
    $probe = Join-Path $paths.Temp ([IO.Path]::GetRandomFileName())
    New-Item -ItemType File -Path $probe -ErrorAction Stop | Remove-Item -ErrorAction Stop
} catch {
    $message = " ERROR - Cannot use Aspire workload drive '$WorkloadDrive': $($_.Exception.Message)"
    $message | log
    throw $message
}

$env:NUGET_PACKAGES = $paths.Packages
$env:NUGET_HTTP_CACHE_PATH = $paths.HttpCache
$env:NUGET_PLUGINS_CACHE_PATH = $paths.PluginsCache
$env:NUGET_SCRATCH = Join-Path $paths.Temp "NuGetScratch"
$env:DOTNET_CLI_HOME = $paths.DotnetHome
$env:TEMP = $env:TMP = $env:TMPDIR = $paths.Temp
"Aspire workload drive: $WorkloadDrive ($($volume.FileSystem)); volume: $($volume.UniqueId); checkout: $($paths.Checkout); required SDK: $($paths.SdkVersion); NuGet packages: $($paths.Packages); HTTP cache: $($paths.HttpCache); plugins cache: $($paths.PluginsCache); .NET CLI home: $($paths.DotnetHome); temp: $($paths.Temp)" | log
return $paths
