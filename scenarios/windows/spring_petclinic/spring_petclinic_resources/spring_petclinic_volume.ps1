# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

function Assert-PetClinicLayout {
    param([string]$Root)

    # Check components in parent-first order. Do not warm the Maven cache by scanning its contents.
    foreach ($relative in '', 'home', 'tmp', 'm2', 'm2\repository', 'm2\wrapper', 'm2\wrapper\dists',
                          'jdk-25.0.5.0.2+1', 'jdk-25.0.5.0.2+1\bin', 'jdk-25.0.5.0.2+1\bin\java.exe', 'spring-petclinic', 'spring-petclinic\target',
                          'spring-petclinic\mvnw.cmd') {
        $path = if ($relative) { Join-Path $Root $relative } else { $Root }
        try {
            $attributes = [IO.File]::GetAttributes($path)
        } catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] {
            continue
        }
        if ($attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw " ERROR - Redirected PetClinic workload path: $path"
        }
    }
}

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
    Assert-PetClinicLayout $root
    $marker = Join-Path $root '.hobl-petclinic-v1'
    if ($Prep -and !(Test-Path -LiteralPath $root)) {
        New-Item -ItemType Directory -Path $root | Out-Null
        New-Item -ItemType File -Path $marker | Out-Null
    }
    if (!(Test-Path -LiteralPath $marker -PathType Leaf)) {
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
