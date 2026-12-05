param([string]$TargetParent = [IO.Path]::GetTempPath())

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\..\spring_petclinic_resources\spring_petclinic_volume.ps1"
$name = 'petclinic-test-' + [guid]::NewGuid().ToString('N')
$root = Join-Path ([IO.Path]::GetTempPath()) $name
$target = Join-Path $TargetParent "$name-target"
$link = Join-Path $root 'm2\repository'
try {
    Assert-PetClinicLayout $root
    [void](New-Item -ItemType Directory -Path "$root\m2" -Force)
    [void](New-Item -ItemType Directory -Path $target)
    Assert-PetClinicLayout $root
    [void](New-Item -ItemType Junction -Path $link -Target $target)
    try {
        Assert-PetClinicLayout $root
        throw ' ERROR - Accepted a redirected Maven repository'
    } catch {
        if ($_.Exception.Message -ne " ERROR - Redirected PetClinic workload path: $link") { throw }
    }
} finally {
    if (Test-Path -LiteralPath $link) { [IO.Directory]::Delete($link) }
    foreach ($dir in "$root\m2", $root, $target) {
        if (Test-Path -LiteralPath $dir) { [IO.Directory]::Delete($dir) }
    }
}
