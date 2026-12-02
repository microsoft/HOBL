function Use-PetClinicJdk {
    param([string]$Root, [switch]$Install)
    $ErrorActionPreference = 'Stop'
    switch ([Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()) {
        'Arm64' { $cpu = 'aarch64'; $arch = 'aarch64'; $hash = '7d1489ade6ba540211efe5a288c73e8315584d5023da1d2a341428ad15640c9c' }
        'X64' { $cpu = 'x64'; $arch = 'x86_64'; $hash = '0c5f4cbd780990d48727d7b65a7be042936548938b286587748f1c71415cf8ee' }
        default { throw ' ERROR - Unsupported JDK architecture' }
    }
    $jdk = Join-Path $Root 'jdk-25.0.5.1+2'
    if ($Install -and !(Test-Path -LiteralPath $jdk)) {
        $stage = New-Item -ItemType Directory -Path (Join-Path $Root ("jdk-stage-" + [guid]::NewGuid()))
        $zip = Join-Path $stage.FullName 'jdk.zip'
        curl.exe --fail --location --silent --show-error --retry 2 -o $zip "https://aka.ms/download-jdk/microsoft-jdk-25.0.5.1-1-windows-$cpu.zip"
        if ($LASTEXITCODE -or (Get-FileHash -LiteralPath $zip).Hash -ne $hash) { throw " ERROR - JDK download or SHA-256 verification failed: $zip" }
        tar.exe -xf $zip -C $stage.FullName
        if ($LASTEXITCODE) { throw " ERROR - JDK extraction failed: $zip" }
        Move-Item -LiteralPath (Join-Path $stage.FullName 'jdk-25.0.5.1+2') -Destination $jdk
        Remove-Item -LiteralPath $zip
        [IO.Directory]::Delete($stage.FullName)
    }
    $release = Get-Content -LiteralPath "$jdk\release"
    if ($release -notcontains 'JAVA_RUNTIME_VERSION="25.0.5.1+2-LTS"' -or
        $release -notcontains 'IMPLEMENTOR="Microsoft"' -or $release -notcontains "OS_ARCH=`"$arch`"" -or
        !(Test-Path -LiteralPath "$jdk\bin\javac.exe") -or !(Test-Path -LiteralPath "$jdk\bin\java.exe")) {
        throw " ERROR - Expected Microsoft JDK 25.0.5.1+2-LTS ($arch) at $jdk; re-prep required"
    }
    $env:JAVA_HOME = $jdk
    $env:Path = "$jdk\bin;$env:Path"
    "Using Microsoft JDK 25.0.5.1+2-LTS ($arch): $jdk" | log
}
