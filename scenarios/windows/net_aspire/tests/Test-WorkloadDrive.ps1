# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

# In-memory DUT mocks: no installation, real volume access, or process termination.
$ErrorActionPreference = "Stop"
$resources = Join-Path (Split-Path $PSScriptRoot -Parent) "net_aspire_resources"
$helper = Join-Path $resources "net_aspire_workload.ps1"
$testDir = Join-Path ([IO.Path]::GetTempPath()) ("hobl-aspire-drive-" + [guid]::NewGuid())
[IO.Directory]::CreateDirectory($testDir) | Out-Null
$savedEnv = @{}
$envNames = @("NUGET_PACKAGES", "NUGET_HTTP_CACHE_PATH", "NUGET_PLUGINS_CACHE_PATH",
    "NUGET_SCRATCH", "DOTNET_CLI_HOME", "DOTNET_INSTALL_DIR", "TEMP", "TMP", "TMPDIR",
    "PATH", "PROCESSOR_ARCHITECTURE", "PLAYWRIGHT_DOWNLOAD_CONNECTION_TIMEOUT")
foreach ($name in $envNames) { $savedEnv[$name] = [Environment]::GetEnvironmentVariable($name, "Process") }
$global:HoblAspireDriveTest = @{}

function Reset-State {
    $global:HoblAspireDriveTest = @{
        VolumeId = "11111111-2222-3333-4444-555555555555"
        DriveType = "Fixed"
        FileSystem = "ReFS"
        Missing = $false
        CrossVolume = ""
        Unwritable = $false
        FailBuild = $false
        RepoExists = $false
        CloneExitCode = 0
        CheckoutExitCode = 0
        Location = ""
        Created = [Collections.Generic.List[string]]::new()
        Removed = [Collections.Generic.List[string]]::new()
        Commands = [Collections.Generic.List[object]]::new()
        Writes = @{}
    }
}
function Assert($condition, [string]$message) {
    if (-not $condition) { throw " ERROR - $message" }
}
function log {
    param([Parameter(ValueFromPipeline)]$msg)
    process {}
}
function Get-Volume {
    [CmdletBinding()] param([char]$DriveLetter, [string]$FilePath)
    $state = $global:HoblAspireDriveTest
    if ($state.Missing) { throw "Volume is not mounted" }
    $id = if ($FilePath -and $FilePath -eq $state.CrossVolume) { "other-volume" } else { $state.VolumeId }
    [pscustomobject]@{
        DriveType = $state.DriveType; FileSystem = $state.FileSystem
        UniqueId = $id; Path = "\\?\Volume{$id}\"
    }
}
function Test-Path {
    [CmdletBinding()] param([string]$Path, [string]$LiteralPath, [string]$PathType)
    if ($LiteralPath -like "*\aspire\.git") { return $global:HoblAspireDriveTest.RepoExists }
    return $true
}
function Get-Item {
    [CmdletBinding()] param([string]$LiteralPath, [switch]$Force)
    [pscustomobject]@{ FullName = $LiteralPath; PSIsContainer = $true }
}
function Join-Path {
    param([string]$Path, [string]$ChildPath)
    [IO.Path]::Combine($Path, $ChildPath)
}
function New-Item {
    [CmdletBinding()] param([string[]]$Path, [string]$ItemType, [switch]$Force)
    if ($global:HoblAspireDriveTest.Unwritable) { throw "Access denied" }
    foreach ($entry in $Path) {
        $global:HoblAspireDriveTest.Created.Add($entry)
        if ($ItemType -eq "File") { $entry }
    }
}
function Remove-Item {
    [CmdletBinding()] param([Parameter(ValueFromPipeline)]$InputObject, [string]$LiteralPath, [switch]$Force)
    process {
        $global:HoblAspireDriveTest.Removed.Add($(if ($LiteralPath) { $LiteralPath } else { $InputObject }))
    }
}
function Set-Content {
    [CmdletBinding(PositionalBinding=$false)]
    param([string]$Path, [string]$LiteralPath, [Parameter(Position=0)]$Value, [string]$Encoding, [switch]$NoNewline)
    $target = if ($LiteralPath) { $LiteralPath } else { $Path }
    $global:HoblAspireDriveTest.Writes[$target] = $Value
}
function Add-Content {
    [CmdletBinding(PositionalBinding=$false)]
    param([string]$Path, [Parameter(Position=0)]$Value, [string]$Encoding)
    $global:HoblAspireDriveTest.Writes[$Path] += $Value
}
function Set-Location {
    param([string]$Path)
    $global:HoblAspireDriveTest.Location = $Path
}
function Get-Location { $global:HoblAspireDriveTest.Location }
function Get-CimInstance {
    param([string]$ClassName)
    [pscustomobject]@{ OSArchitecture = "64-bit" }
}
function Get-Command {
    [CmdletBinding()] param([string]$Name)
    [pscustomobject]@{ Source = "D:\custom-sdk\dotnet.exe" }
}
function Add-Type { param([string]$TypeDefinition) }
function Get-Process {
    [CmdletBinding()] param([string]$Name)
    return @()
}
function Stop-Process { throw " ERROR - A test must never terminate a real process." }
function winget { $global:LASTEXITCODE = 0 }
function git {
    $global:HoblAspireDriveTest.Commands.Add(@{ Tool = "git"; Args = @($args) })
    $global:LASTEXITCODE = switch ($args[0]) {
        "clone" {
            $global:HoblAspireDriveTest.RepoExists = $true
            $global:HoblAspireDriveTest.CloneExitCode
        }
        "checkout" { $global:HoblAspireDriveTest.CheckoutExitCode }
        default { 0 }
    }
}
function dotnet {
    $global:HoblAspireDriveTest.Commands.Add(@{
        Tool = "dotnet"; Args = @($args); Location = $global:HoblAspireDriveTest.Location
        Packages = $env:NUGET_PACKAGES; Temp = $env:TEMP; Sdk = $env:DOTNET_INSTALL_DIR
    })
    $global:LASTEXITCODE = if ($global:HoblAspireDriveTest.FailBuild -and $args[0] -eq "build") { 7 } else { 0 }
}

try {
    Reset-State
    $before = @{}
    foreach ($name in $envNames) { $before[$name] = [Environment]::GetEnvironmentVariable($name, "Process") }
    $paths = & $helper
    Assert ($paths.Checkout -eq "$(Split-Path -Qualifier $resources)\aspire") "Default checkout changed."
    foreach ($name in $envNames) {
        Assert ([Environment]::GetEnvironmentVariable($name, "Process") -ceq $before[$name]) "Default changed $name."
    }
    Assert ($global:HoblAspireDriveTest.Created.Count -eq 0) "Default created workload directories."

    $paths = & $helper -WorkloadDrive "e:" -ExpectedVolumeId $global:HoblAspireDriveTest.VolumeId
    Assert ($paths.Checkout -eq "E:\hobl_workloads\net_aspire\aspire") "Checkout is not on the selected drive."
    foreach ($name in $envNames[0..8]) {
        if ($name -eq "DOTNET_INSTALL_DIR") { continue }
        Assert ([Environment]::GetEnvironmentVariable($name, "Process").StartsWith("E:\hobl_workloads\net_aspire\")) "$name is outside the workload."
    }
    Assert ($global:HoblAspireDriveTest.Removed.Count -eq 1) "Write probe was not cleaned up."

    foreach ($failure in @("invalid", "missing", "changed", "junction", "network", "unwritable")) {
        Reset-State
        $drive = "E:"
        $expected = $global:HoblAspireDriveTest.VolumeId
        switch ($failure) {
            "invalid" { $drive = "E:\checkout" }
            "missing" { $global:HoblAspireDriveTest.Missing = $true }
            "changed" { $expected = "66666666-7777-8888-9999-aaaaaaaaaaaa" }
            "junction" { $global:HoblAspireDriveTest.CrossVolume = "E:\hobl_workloads" }
            "network" { $global:HoblAspireDriveTest.DriveType = "Network" }
            "unwritable" { $global:HoblAspireDriveTest.Unwritable = $true }
        }
        $caught = $false
        try { & $helper -WorkloadDrive $drive -ExpectedVolumeId $expected | Out-Null }
        catch {
            $caught = $true
            Assert ($_.Exception.Message.Contains(" ERROR - Cannot use Aspire workload drive")) "Failure lacks an actionable error."
        }
        Assert $caught "Expected rejection for $failure."
        Assert ($global:HoblAspireDriveTest.Created.Count -eq 0) "Rejected volume was modified."
    }

    $env:PROCESSOR_ARCHITECTURE = "AMD64"
    $receipt = "net_aspire_drive_test.ready"
    $scriptDrive = Split-Path -Qualifier $resources
    foreach ($selected in @("", "E:")) {
        Reset-State
        foreach ($phase in @("prep", "run", "teardown")) {
            # HOBL starts a fresh process for each phase; don't inherit prep's paths.
            foreach ($name in $envNames[0..8]) { [Environment]::SetEnvironmentVariable($name, "D:\old-default", "Process") }
            $global:HoblAspireDriveTest.Location = "D:\unrelated"
            $options = @{ logFile = Join-Path $testDir "$phase.log" }
            if ($selected) {
                $options.WorkloadDrive = $selected
                $options.ExpectedVolumeId = $global:HoblAspireDriveTest.VolumeId
                if ($phase -eq "prep") { $options.PrepReceipt = $receipt }
            }
            & (Join-Path $resources "net_aspire_$phase.ps1") @options
            Assert ($LASTEXITCODE -eq 0) "$phase failed."
        }
        $checkout = if ($selected) { "E:\hobl_workloads\net_aspire\aspire" } else { "$scriptDrive\aspire" }
        $packages = if ($selected) { "E:\hobl_workloads\net_aspire\nuget-packages" } else { "D:\old-default" }
        $temp = if ($selected) { "E:\hobl_workloads\net_aspire\tmp" } else { "D:\old-default" }
        $commands = $global:HoblAspireDriveTest.Commands
        $clone = @($commands | Where-Object { $_.Tool -eq "git" -and $_.Args[0] -eq "clone" })
        Assert ($clone.Count -eq 1 -and $clone[0].Args[-1] -eq $checkout) "Prep cloned to the wrong drive."
        if ($selected) {
            Write-Output ("SELECTED_CLONE_ARGUMENTS=" + ($clone[0].Args | ConvertTo-Json -Compress))
        } else {
            Assert ($clone[0].Args.Count -eq 3) "Default clone command changed."
        }
        $builds = @($commands | Where-Object { $_.Tool -eq "dotnet" -and $_.Args[0] -in "clean", "restore", "build" })
        Assert ($builds.Count -eq 6) "Prep/run/teardown did not execute all build phases."
        foreach ($command in $builds) {
            Assert ($command.Location -eq $checkout) "Build phase used the wrong checkout."
            Assert ($command.Packages -eq $packages) "Build phase used the wrong NuGet cache."
            Assert ($command.Temp -eq $temp) "Build phase used the wrong temp directory."
            Assert ($command.Sdk -eq "D:\custom-sdk") "Build phase did not preserve the discovered system SDK."
        }
        Assert ($builds[4].Args -contains "--no-restore") "Timed build command changed."
        $writes = $global:HoblAspireDriveTest.Writes
        if ($selected) {
            Assert ($writes.ContainsKey("$checkout\$receipt")) "Prep success receipt was not written."
        }
        Assert ($writes.ContainsKey("$scriptDrive\hobl_data\net_aspire_results.csv")) "Metrics moved away from HOBL data."
        Assert ($writes.ContainsKey("$scriptDrive\hobl_data\net_aspire_results.trace")) "Trace moved away from HOBL data."
        foreach ($removed in $global:HoblAspireDriveTest.Removed) {
            Assert ($removed -eq "$checkout\$receipt" -or $removed.StartsWith("E:\hobl_workloads\net_aspire\tmp\")) "Teardown removed a prep dependency."
        }
    }

    Reset-State
    $global:HoblAspireDriveTest.FailBuild = $true
    & (Join-Path $resources "net_aspire_prep.ps1") -WorkloadDrive "E:" -PrepReceipt $receipt -logFile (Join-Path $testDir "failed-prep.log")
    Assert ($LASTEXITCODE -ne 0) "Failed prep was reported as successful."
    Assert (-not $global:HoblAspireDriveTest.Writes.ContainsKey("E:\hobl_workloads\net_aspire\aspire\$receipt")) "Failed prep wrote a success receipt."

    foreach ($failure in @("clone", "existing-checkout")) {
        Reset-State
        if ($failure -eq "clone") {
            $global:HoblAspireDriveTest.CloneExitCode = 128
        } else {
            $global:HoblAspireDriveTest.RepoExists = $true
            $global:HoblAspireDriveTest.CheckoutExitCode = 1
        }
        & (Join-Path $resources "net_aspire_prep.ps1") -WorkloadDrive "E:" -PrepReceipt $receipt -logFile (Join-Path $testDir "$failure.log")
        Assert ($LASTEXITCODE -ne 0) "Failed $failure was reported as successful."
        $commands = $global:HoblAspireDriveTest.Commands
        Assert (@($commands | Where-Object { $_.Tool -eq "dotnet" -and $_.Args[0] -in "restore", "build" }).Count -eq 0) "Failed $failure continued to build."
        Assert (-not $global:HoblAspireDriveTest.Writes.ContainsKey("E:\hobl_workloads\net_aspire\aspire\$receipt")) "Failed $failure wrote a success receipt."
        if ($failure -eq "clone") {
            Assert (@($commands | Where-Object { $_.Args[0] -eq "checkout" }).Count -eq 0) "Failed clone was treated as an existing repository."
        } else {
            $config = @($commands | Where-Object { $_.Args -contains "core.longpaths" })
            Assert ($config.Count -eq 1 -and $config[0].Args -contains "--local") "Existing checkout did not enable repository-local long paths."
        }
        Assert (@($commands | Where-Object { $_.Args -contains "--force" -or $_.Args[0] -in "reset", "clean" }).Count -eq 0) "Failed checkout was destructively reset."
    }
    Write-Host "Workload-drive helper and lifecycle tests passed."
} finally {
    foreach ($name in $envNames) { [Environment]::SetEnvironmentVariable($name, $savedEnv[$name], "Process") }
    Remove-Variable -Name HoblAspireDriveTest -Scope Global
    Microsoft.PowerShell.Management\Remove-Item -LiteralPath $testDir -Recurse -Force
}
