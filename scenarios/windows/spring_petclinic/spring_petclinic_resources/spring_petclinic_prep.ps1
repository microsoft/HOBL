# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [string]$logFile = ""
)

$scriptDrive = Split-Path -Qualifier $PSScriptRoot
if (-not (Test-Path "$scriptDrive\hobl_data")) {
    Write-Host " ERROR - Required directory not found: $scriptDrive\hobl_data" -ForegroundColor Red
    Exit 1
}
if (-not (Test-Path "$scriptDrive\hobl_bin")) {
    Write-Host " ERROR - Required directory not found: $scriptDrive\hobl_bin" -ForegroundColor Red
    Exit 1
}
if (-not $logFile) { $logFile = "$scriptDrive\hobl_data\spring_petclinic_prep.log" }

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function log {
    [CmdletBinding()] Param([Parameter(ValueFromPipeline)] $msg)
    process {
        if ($msg -Match " ERROR - ") {
            Write-Host $msg -ForegroundColor Red
        } else {
            Write-Host $msg
        }
        Add-Content -Path $logFile -encoding utf8 "$msg"
    }
}

function check {
    param($code)
    if ($code -ne 0) {
        " ERROR - Last command failed." | log
        Exit $code
    }
}

function checkCmd {
    param($code)
    if ($code -ne "True") {
        " ERROR - Last command failed." | log
        Exit 1
    }
}

Set-Content -Path $logFile -encoding utf8 "-- spring_petclinic prep started"

# --- Remove the msstore source before any winget install so a broken pinned
# certificate on that source cannot fail the command (winget 0x8a15005e /
# -1978335138) behind an SSL-inspecting proxy. All needed packages are on 'winget'. ---
try {
    if ((winget source list 2>$null) -match "msstore") {
        "Removing msstore winget source to avoid pinned-certificate failures (0x8a15005e)" | log
        winget source remove msstore 2>&1 | log
    }
} catch {
    "Could not remove msstore source (continuing): $($_.Exception.Message)" | log
}

"-- Installing OpenJDK 25" | log
# Keep the JDK and PetClinic pins in sync with spring_petclinic_run.ps1, both macOS scripts and README.md.
# When changing pins, bump prep_version on affected platforms and refresh both macOS hashes for JDK updates.
$jdkVersion = "25.0.5.103"  # WinGet version of Microsoft OpenJDK 25.0.5.1-1
winget install --id Microsoft.OpenJDK.25 --source winget --version $jdkVersion --accept-source-agreements --accept-package-agreements 2>&1 | log
# WinGet can return nonzero when the pinned version is already installed.
"winget exit code: $LASTEXITCODE" | log

"-- Installing git" | log
winget install --id git.git --source winget --accept-source-agreements --accept-package-agreements
$Env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

"-- Setting up Java 25 environment" | log
$javaHome = Get-ItemPropertyValue -Path "HKLM:\SOFTWARE\Microsoft\JDK\$jdkVersion\hotspot\MSI" -Name Path -ErrorAction SilentlyContinue

if ($javaHome -and (Test-Path "$javaHome\bin\java.exe")) {
    $Env:JAVA_HOME = $javaHome
    "Set JAVA_HOME to: $javaHome" | log
} else {
    $installed = Get-ChildItem "HKLM:\SOFTWARE\Microsoft\JDK" -ErrorAction SilentlyContinue | ForEach-Object PSChildName
    if (-not $installed) { $installed = "none found" }
    "Installed Microsoft JDK versions: $($installed -join ', ')" | log
    winget list --id Microsoft.OpenJDK.25 --source winget --disable-interactivity 2>&1 | log
    " ERROR - Could not find Microsoft OpenJDK $jdkVersion after installation" | log
    Exit 1
}

# Refresh PATH to include new Java
$Env:Path = "$Env:JAVA_HOME\bin;" + $Env:Path
"Updated PATH to prioritize Java 25" | log

# Verify Java version
"-- Verifying Java version" | log
java -version 2>&1 | log

"-- Configuring Windows Firewall for Java" | log
$javaExe = "$Env:JAVA_HOME\bin\java.exe"
if (Test-Path $javaExe) {
    try {
        # Remove existing Java firewall rules to avoid conflicts
        Get-NetFirewallRule -DisplayName "*OpenJDK Platform binary*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
        
        # Add firewall rules for Java on both private and public networks
        New-NetFirewallRule -DisplayName "OpenJDK Platform binary (Inbound TCP)" -Direction Inbound -Program $javaExe -Action Allow -Profile Private,Public -Protocol TCP
        New-NetFirewallRule -DisplayName "OpenJDK Platform binary (Inbound UDP)" -Direction Inbound -Program $javaExe -Action Allow -Profile Private,Public -Protocol UDP

        "Added Windows Firewall rules for Java (TCP and UDP inbound) on private and public networks" | log
    } catch {
        "Warning: Failed to configure firewall rules for Java: $($_.Exception.Message)" | log
    }
} else {
    "Warning: Java executable not found at $javaExe" | log
}

$commit = "1a87d2987d2cb7bd4247859db286b068cad1c40c"
"-- Checking out Spring PetClinic $commit" | log
$repo = "$scriptDrive\spring-petclinic"
if (Test-Path -LiteralPath "$repo\.git") {
    $changes = git -C $repo status --porcelain --untracked-files=all
    if ($LASTEXITCODE -ne 0) {
        " ERROR - Cannot check Spring PetClinic working tree at $repo." | log
        Exit 1
    }
    if ($changes) {
        " ERROR - Spring PetClinic checkout contains local changes at $repo. Resolve them before re-running prep:" | log
        $changes | log
        Exit 1
    }
    "-- Spring PetClinic working tree is clean" | log
    git -C $repo fetch origin $commit
} else {
    git clone --no-checkout https://github.com/spring-projects/spring-petclinic.git $repo
}
check($LASTEXITCODE)
git -C $repo checkout --detach $commit
check($LASTEXITCODE)
$rev = git -C $repo rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $rev -ne $commit) {
    " ERROR - PetClinic revision is '$rev', expected $commit." | log
    Exit 1
}
"PetClinic revision: $rev" | log

"-- Setting up Maven local repository" | log
if (Test-Path "$scriptDrive\temp\m2-spring-petclinic") {
    Remove-Item -Path "$scriptDrive\temp\m2-spring-petclinic" -Recurse -Force
    "Removed existing Maven repository" | log
}
mkdir "$scriptDrive\temp\m2-spring-petclinic"
"Created fresh Maven repository directory" | log

"-- Verify repo" | log
Set-Location -LiteralPath $repo -ErrorAction Stop
"-- Warming Maven cache online" | log
.\mvnw.cmd "-Dmaven.repo.local=$scriptDrive\temp\m2-spring-petclinic" "-DskipTests" dependency:go-offline
check($LASTEXITCODE)

"-- Verifying repo online" | log
.\mvnw.cmd "-Dmaven.repo.local=$scriptDrive\temp\m2-spring-petclinic" clean verify
check($LASTEXITCODE)

"-- spring_petclinic prep completed" | log
Exit 0