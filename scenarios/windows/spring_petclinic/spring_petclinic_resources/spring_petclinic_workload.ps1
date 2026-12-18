# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param([string]$WorkloadDrive, [switch]$DiscoverDevDrive)

function Test-DevDrive([string]$Drive) {
    $ErrorActionPreference = 'Continue'
    $PSNativeCommandUseErrorActionPreference = $false
    $lines = @(& fsutil.exe devdrv query $Drive 2>&1 | ForEach-Object { $_.ToString().Trim() })
    if ($LASTEXITCODE -ne 0) { throw " ERROR - fsutil devdrv query $Drive failed: $($lines -join ' ')" }
    switch -Exact ($lines[0]) {
        'This is a trusted developer volume.' { return $true }
        'This is not a developer volume.' { return $false }
        'The volume is formatted as a developer volume but is not trusted on this machine.' { return $false }
        default { throw " ERROR - Unexpected fsutil devdrv query $Drive output: '$($lines[0])'" }
    }
}

$ErrorActionPreference = 'Stop'
if ($DiscoverDevDrive) {
    Get-Volume | Where-Object {
        $_.DriveLetter -match '\A[A-Z]\z' -and $_.DriveType -eq 'Fixed' -and $_.FileSystem -eq 'ReFS' -and
            (Test-Path -LiteralPath "$($_.DriveLetter):\" -PathType Container) -and (Test-DevDrive "$($_.DriveLetter):")
    } | Sort-Object DriveLetter | ForEach-Object { "$($_.DriveLetter):" }
    return
}

if (-not $WorkloadDrive) {
    $scriptDrive = Split-Path -Qualifier $PSScriptRoot
    return @{ Checkout = "$scriptDrive\spring-petclinic"; Repository = "$scriptDrive\temp\m2-spring-petclinic" }
}

if ($WorkloadDrive -cnotmatch '\A[A-Za-z]:\z') { throw " ERROR - Expected a drive letter such as 'E:'." }
$volume = Get-Volume -DriveLetter $WorkloadDrive[0]
if ($volume.DriveType -notin 'Fixed', 'Removable' -or -not $volume.FileSystem -or
    -not (Test-Path -LiteralPath "$WorkloadDrive\" -PathType Container)) {
    throw " ERROR - Expected a mounted local filesystem volume at $WorkloadDrive"
}

$root = "$WorkloadDrive\hobl_workloads\spring_petclinic"
New-Item -ItemType Directory -Path "$root\home", "$root\tmp", "$root\m2\repository" -Force | Out-Null
$env:USERPROFILE = $env:HOME = "$root\home"
$env:TEMP = $env:TMP = $env:TMPDIR = "$root\tmp"
$env:MAVEN_USER_HOME = "$root\m2"
$env:MAVEN_SKIP_RC = '1'
$env:JAVA_TOOL_OPTIONS = "$env:JAVA_TOOL_OPTIONS -Duser.home=$root\home -Djava.io.tmpdir=$root\tmp".Trim()
"PetClinic workload drive: $WorkloadDrive ($($volume.FileSystem)); root=$root" | log
return @{ Checkout = "$root\spring-petclinic"; Repository = "$root\m2\repository"; Runtime = "$root\jdk" }
