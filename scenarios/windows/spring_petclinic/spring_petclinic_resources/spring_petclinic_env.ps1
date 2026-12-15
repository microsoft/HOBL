# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

function Get-PetClinicArchitecture {
    switch ([Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()) {
        'Arm64' { 'ARM64' }
        'X64'   { 'x64' }
        default { throw " ERROR - Unsupported PetClinic architecture: $_" }
    }
}

function Enter-PetClinic {
    param([switch]$Prep)

    $ErrorActionPreference = 'Stop'
    $common = Join-Path $PSScriptRoot 'petclinic'
    $pins = ConvertFrom-StringData (Get-Content -Raw -LiteralPath "$common\baseline.properties")
    $arch = if ((Get-PetClinicArchitecture) -eq 'ARM64') { 'aarch64' } else { 'x64' }
    $jdk = Join-Path $PSScriptRoot ("jdk-" + $pins.jdk_runtime.Split('-')[0])
    if ($Prep -and !(Test-Path -LiteralPath $jdk)) {
        $url = "https://aka.ms/download-jdk/microsoft-jdk-$($pins.jdk_version)-windows-$arch.zip"
        $zip = New-TemporaryFile
        try {
            "Downloading Microsoft OpenJDK from $url" | log
            Invoke-WebRequest -Uri $url -OutFile $zip.FullName
            if ((Get-FileHash -LiteralPath $zip.FullName).Hash -ne $pins["windows_${arch}_archive"]) {
                throw " ERROR - OpenJDK archive checksum mismatch: $url"
            }
            tar.exe -xf $zip.FullName -C $PSScriptRoot
            check $LASTEXITCODE
        } finally {
            Remove-Item -LiteralPath $zip.FullName
        }
    }

    $jvm = Join-Path $jdk 'bin\server\jvm.dll'
    if (!(Test-Path -LiteralPath "$jdk\bin\java.exe" -PathType Leaf) -or
        !(Test-Path -LiteralPath "$jdk\bin\javac.exe" -PathType Leaf) -or
        !(Test-Path -LiteralPath $jvm -PathType Leaf) -or
        (Get-FileHash -LiteralPath $jvm).Hash -ne $pins["windows_${arch}_jvm"]) {
        throw " ERROR - Expected Microsoft OpenJDK $($pins.jdk_runtime) ($arch) at $jdk. Re-run prep."
    }
    foreach ($name in 'JAVA_TOOL_OPTIONS', 'JDK_JAVA_OPTIONS', '_JAVA_OPTIONS', 'JDK_JAVAC_OPTIONS',
             'MAVEN_OPTS', 'MAVEN_ARGS', 'MAVEN_DEBUG_OPTS', 'JVM_CONFIG_MAVEN_OPTS', 'MAVEN_BASEDIR',
             'MAVEN_PROJECTBASEDIR', 'MAVEN_CONFIG', 'MVNW_REPOURL', 'MVNW_VERBOSE',
             'MVNW_USERNAME', 'MVNW_PASSWORD') {
        Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
    }
    $env:JAVA_HOME = $jdk
    $env:Path = "$jdk\bin;$env:Path"
    $env:MAVEN_SKIP_RC = '1'
    $env:MAVEN_USER_HOME = "$scriptDrive\temp\m2-spring-petclinic"
    "Using Microsoft OpenJDK $($pins.jdk_runtime) ($arch) at $jdk" | log

    $repo = "$scriptDrive\spring-petclinic"
    $origin = 'https://github.com/spring-projects/spring-petclinic.git'
    if ($Prep -and !(Test-Path -LiteralPath $repo)) {
        git clone $origin $repo
        check $LASTEXITCODE
    }
    if (!(Test-Path -LiteralPath "$repo\.git") -or (git -C $repo config --get remote.origin.url) -cne $origin) {
        throw " ERROR - Expected a Spring PetClinic checkout at $repo. Check the directory and re-run prep."
    }
    Set-Location -LiteralPath $repo
    $changes = git status --porcelain --untracked-files=all
    if ($LASTEXITCODE -or $changes) {
        throw " ERROR - Expected a clean Spring PetClinic checkout at $repo. Review local changes before re-running prep."
    }
    if ($Prep) {
        git fetch origin $pins.commit
        check $LASTEXITCODE
        git checkout --detach --no-overwrite-ignore $pins.commit
        check $LASTEXITCODE
    }
    $head = git rev-parse HEAD
    if ($LASTEXITCODE -or $head -cne $pins.commit) {
        throw " ERROR - Expected Spring PetClinic $($pins.commit) at $repo, found $head. Re-run prep."
    }
    "Using Spring PetClinic $head at $repo" | log
    if ($Prep) {
        & "$jdk\bin\javac.exe" -d $common "$common\VerifyPetClinic.java"
        check $LASTEXITCODE
    }
}
