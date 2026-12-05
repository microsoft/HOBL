# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Returns the Aspire checkout (<drive>\aspire). With -WorkloadDrive, NuGet caches, TEMP and
# the .NET install (a prep-time copy of C:\Program Files\dotnet) used by this process also
# move to that drive so the whole build I/O stays on it.
param([string]$WorkloadDrive = "")

if (-not $WorkloadDrive) {
    return "$(Split-Path -Qualifier $PSScriptRoot)\aspire"
}
if ($WorkloadDrive -notmatch '\A[A-Za-z]:\z' -or -not (Test-Path -LiteralPath "$WorkloadDrive\")) {
    " ERROR - Aspire workload drive not found: $WorkloadDrive" | log
    throw "Aspire workload drive not found: $WorkloadDrive"
}

$cache = "$WorkloadDrive\aspire_cache"
$env:NUGET_PACKAGES = "$cache\nuget-packages"
$env:NUGET_HTTP_CACHE_PATH = "$cache\nuget-http-cache"
$env:TEMP = $env:TMP = "$cache\tmp"
$env:DOTNET_ROOT = "$cache\dotnet"
$env:DOTNET_MULTILEVEL_LOOKUP = "0"
$env:Path = "$env:DOTNET_ROOT;$env:Path"
New-Item -ItemType Directory -Force -Path $env:NUGET_PACKAGES, $env:NUGET_HTTP_CACHE_PATH, $env:TEMP | Out-Null
"-- Aspire workload drive: $WorkloadDrive ($((Get-Volume -DriveLetter $WorkloadDrive[0]).FileSystem)); .NET, NuGet packages, HTTP cache and TEMP under $cache" | log
"-- fsutil devdrv query ${WorkloadDrive} -> $((fsutil devdrv query $WorkloadDrive 2>&1 | Out-String).Trim() -replace '\s*\r?\n\s*', ' ')" | log
return "$WorkloadDrive\aspire"
