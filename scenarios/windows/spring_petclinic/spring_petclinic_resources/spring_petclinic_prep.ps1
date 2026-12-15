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

"-- Installing git" | log
winget install --id git.git --source winget --accept-source-agreements --accept-package-agreements
$Env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\spring_petclinic_env.ps1"
Enter-PetClinic -Prep

"-- Configuring Windows Firewall for Java" | log
$javaExe = "$Env:JAVA_HOME\bin\java.exe"
if (Test-Path $javaExe) {
    try {
        $rule = "HOBL Spring PetClinic OpenJDK"
        Get-NetFirewallRule -DisplayName "$rule (Inbound *)" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
        New-NetFirewallRule -DisplayName "$rule (Inbound TCP)" -Direction Inbound -Program $javaExe -Action Allow -Profile Private,Public -Protocol TCP
        New-NetFirewallRule -DisplayName "$rule (Inbound UDP)" -Direction Inbound -Program $javaExe -Action Allow -Profile Private,Public -Protocol UDP

        "Added Windows Firewall rules for Java (TCP and UDP inbound) on private and public networks" | log
    } catch {
        "Warning: Failed to configure firewall rules for Java: $($_.Exception.Message)" | log
    }
} else {
    "Warning: Java executable not found at $javaExe" | log
}

"-- Setting up Maven local repository" | log
New-Item -ItemType Directory -Path $env:MAVEN_USER_HOME -Force -ErrorAction Stop | Out-Null

"-- Warming Maven cache online" | log
.\mvnw.cmd "-Dmaven.repo.local=$env:MAVEN_USER_HOME" "-DskipTests" dependency:go-offline
check($LASTEXITCODE)

"-- Verifying repo online" | log
$verifyLog = "$scriptDrive\hobl_data\spring_petclinic_maven_verify.log"
"-- Maven verify output: $verifyLog" | log
.\mvnw.cmd -V "-Dmaven.repo.local=$env:MAVEN_USER_HOME" clean verify *> $verifyLog
check($LASTEXITCODE)
& "$env:JAVA_HOME\bin\java.exe" -cp "$PSScriptRoot\petclinic" VerifyPetClinic $verifyLog "$scriptDrive\hobl_data\spring_petclinic_test_cases.tsv"
check($LASTEXITCODE)

"-- spring_petclinic prep completed" | log
Exit 0