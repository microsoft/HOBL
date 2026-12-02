# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# Returns the Aspire checkout (<drive>\aspire). With -WorkloadDrive, NuGet caches and
# TEMP for this process also move to that drive so the whole build I/O stays on it.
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
New-Item -ItemType Directory -Force -Path $env:NUGET_PACKAGES, $env:NUGET_HTTP_CACHE_PATH, $env:TEMP | Out-Null
"-- Aspire workload drive: $WorkloadDrive ($((Get-Volume -DriveLetter $WorkloadDrive[0]).FileSystem)); NuGet packages, HTTP cache and TEMP under $cache" | log
return "$WorkloadDrive\aspire"
