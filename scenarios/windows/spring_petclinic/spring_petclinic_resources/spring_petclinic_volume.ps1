# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

function Set-PetClinicVolume {
    param([ValidatePattern('^[a-zA-Z]$')][string]$Drive, [switch]$Prep,
          [string]$ExpectedVolumeId, [string]$ExpectedFileSystem)

    $ErrorActionPreference = 'Stop'
    $volume = [IO.DriveInfo]::new("${Drive}:\")
    if (!$volume.IsReady -or $volume.DriveType -ne 'Fixed') {
        throw " ERROR - Expected a ready local fixed volume at ${Drive}:"
    }
    if ($ExpectedVolumeId -and (Get-Volume -DriveLetter $Drive -ErrorAction Stop).Path -ne "\\?\Volume{$ExpectedVolumeId}\") {
        throw " ERROR - Volume identity changed at ${Drive}:"
    }
    if ($ExpectedFileSystem -and $volume.DriveFormat -ne $ExpectedFileSystem) {
        throw " ERROR - Expected $ExpectedFileSystem at ${Drive}:, found $($volume.DriveFormat)"
    }
    $root = Join-Path $volume.RootDirectory 'hobl-petclinic-volume'
    $marker = Join-Path $root '.hobl-petclinic-v1'
    if ($Prep -and !(Test-Path -LiteralPath $root)) {
        New-Item -ItemType Directory -Path $root | Out-Null
        New-Item -ItemType File -Path $marker | Out-Null
    }
    if (!(Test-Path -LiteralPath $marker -PathType Leaf) -or
        ((Get-Item -LiteralPath $root).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw " ERROR - Missing or unmanaged PetClinic workspace: $root"
    }
    if ($Prep) {
        foreach ($dir in 'home', 'tmp', 'm2') {
            New-Item -ItemType Directory -Force -Path (Join-Path $root $dir) | Out-Null
        }
    }
    $env:USERPROFILE = $env:HOME = "$root\home"
    $env:TEMP = $env:TMP = "$root\tmp"
    $env:MAVEN_USER_HOME = "$root\m2"
    $env:MAVEN_SKIP_RC = '1'
    $env:JAVA_TOOL_OPTIONS = "$env:JAVA_TOOL_OPTIONS -Duser.home=$root\home -Djava.io.tmpdir=$root\tmp".Trim()
    "PetClinic volume: $($volume.Name) ($($volume.DriveFormat)); root=$root" | log
    return $root
}
