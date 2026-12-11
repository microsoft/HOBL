function Use-PetClinicJdk {
    param([string]$Root, [switch]$Install)
    $ErrorActionPreference = 'Stop'
    if ([Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString() -ne 'Arm64') {
        throw ' ERROR - PetClinic requires an ARM64 DUT'
    }
    $hash = 'f227cc459fbd65a42c1b28123d68e207eb500899c1c78238f21a038cd33688a3'
    $jdk = Join-Path $Root 'jdk-25.0.5.0.2+1'
    if ($Install -and !(Test-Path -LiteralPath $jdk)) {
        $stage = New-Item -ItemType Directory -Path (Join-Path $Root ("jdk-stage-" + [guid]::NewGuid()))
        $zip = Join-Path $stage.FullName 'jdk.zip'
        curl.exe --fail --location --silent --show-error --retry 2 -o $zip 'https://aka.ms/download-jdk/microsoft-jdk-25.0.5.0.2-windows-aarch64.zip'
        if ($LASTEXITCODE -or (Get-FileHash -LiteralPath $zip).Hash -ne $hash) { throw " ERROR - JDK download or SHA-256 verification failed: $zip" }
        tar.exe -xf $zip -C $stage.FullName
        if ($LASTEXITCODE) { throw " ERROR - JDK extraction failed: $zip" }
        Move-Item -LiteralPath (Join-Path $stage.FullName (Split-Path -Leaf $jdk)) -Destination $jdk
        Remove-Item -LiteralPath $zip
        [IO.Directory]::Delete($stage.FullName)
    }
    $release = Get-Content -LiteralPath "$jdk\release"
    if ($release -notcontains 'JAVA_RUNTIME_VERSION="25.0.5.0.2+1-LTS"' -or
        $release -notcontains 'IMPLEMENTOR="Microsoft"' -or $release -notcontains 'OS_ARCH="aarch64"' -or
        $release -notcontains 'SOURCE=".:git:fff88c64340d"' -or
        !(Test-Path -LiteralPath "$jdk\bin\javac.exe") -or !(Test-Path -LiteralPath "$jdk\bin\java.exe")) {
        throw " ERROR - Expected Microsoft JDK 25.0.5.0.2+1-LTS (ARM64) at $jdk; re-prep required"
    }
    $env:JAVA_HOME = $jdk
    $env:Path = "$jdk\bin;$env:Path"
    "Using Microsoft JDK 25.0.5.0.2+1-LTS (ARM64): $jdk" | log
}
