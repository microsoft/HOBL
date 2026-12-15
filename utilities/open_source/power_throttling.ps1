# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)][ValidateSet('Apply', 'Restore')][string]$Action,
    [switch]$NoAutoDiscover,
    [string]$Apps = '',
    [string]$Paths = ''
)

$ErrorActionPreference = 'Stop'

$scriptDrive = Split-Path -Qualifier $PSScriptRoot
$dataDir = Join-Path "$scriptDrive\hobl_data" 'power_throttling'
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
$stateFile = Join-Path $dataDir 'saved_state.json'

$defaultApps = @(
    'java.exe',
    'node.exe',
    'dotnet.exe',
    'python.exe',
    'cl.exe',
    'link.exe',
    'clang.exe',
    'clang++.exe',
    'cmake.exe',
    'ninja.exe',
    'MSBuild.exe',
    'ollama.exe',
    'pwsh.exe'
)

function Invoke-PowerCfg([string[]]$PowerCfgArgs) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & powercfg @PowerCfgArgs 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    return @{ ExitCode = $code; Output = $out }
}

function Get-ConfiguredThrottlingPaths([object[]]$ListOutput) {
    $existing = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($line in $ListOutput) {
        $text = "$line"
        if ($text -match '^\s*Application:\s*(.+?)\s*$') {
            $p = $Matches[1].Trim()
            if ($p) { [void]$existing.Add($p) }
        }
    }
    return ,$existing
}

function Resolve-AppList([string]$RawApps) {
    $trimmed = $RawApps.Trim()
    if (-not $trimmed) { return $defaultApps }
    $append = $trimmed.StartsWith('+')
    if ($append) { $trimmed = $trimmed.Substring(1) }
    $parsed = @($trimmed -split '[,;]' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($append) {
        return @($defaultApps + $parsed | Select-Object -Unique)
    }
    return $parsed
}

function Add-CandidateExe([System.Collections.Generic.HashSet[string]]$Set, [string]$Candidate) {
    if (-not $Candidate) { return }
    $p = $Candidate.Trim().Trim('"')
    if (-not $p -or -not ($p.EndsWith('.exe', [System.StringComparison]::OrdinalIgnoreCase))) { return }
    # Skip Windows Store App Execution Aliases (zero-byte reparse points rejected by powercfg)
    if ($p -match '\\Microsoft\\WindowsApps\\') { return }
    if ([System.IO.File]::Exists($p)) {
        try {
            $item = [System.IO.FileInfo]::new($p)
            if ($item.Length -eq 0 -and ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) { return }
            $resolved = (Resolve-Path -LiteralPath $p -ErrorAction Stop).ProviderPath
            [void]$Set.Add($resolved)
        } catch {
            [void]$Set.Add($p)
        }
    }
}

function Discover-Executables([string[]]$AppNames) {
    $found = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    $appSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($a in $AppNames) { [void]$appSet.Add($a) }

    # 1. Machine + User PATH lookup
    $pathDirs = @()
    foreach ($scope in @('Machine', 'User')) {
        $rawPath = [System.Environment]::GetEnvironmentVariable('Path', $scope)
        if ($rawPath) { $pathDirs += ($rawPath -split ';') }
    }
    $pathDirs = @($pathDirs | ForEach-Object { $_.Trim().Trim('"') } | Where-Object { $_ -and [System.IO.Directory]::Exists($_) } | Select-Object -Unique)
    foreach ($dir in $pathDirs) {
        foreach ($app in $AppNames) {
            $candidate = Join-Path $dir $app
            # Skip pyenv shim batch wrappers; real python.exe is discovered via pyenv/venv below
            if ($app -ieq 'python.exe' -and $candidate -match 'pyenv-win\\shims') { continue }
            Add-CandidateExe $found $candidate
        }
    }

    # 2. Java (JAVA_HOME, Microsoft OpenJDK registry, and HOBL volume workspaces)
    if ($appSet.Contains('java.exe')) {
        if ($env:JAVA_HOME) { Add-CandidateExe $found (Join-Path $env:JAVA_HOME 'bin\java.exe') }
        $jdkRegRoot = 'HKLM:\SOFTWARE\Microsoft\JDK'
        if (Test-Path -LiteralPath $jdkRegRoot) {
            Get-ChildItem -LiteralPath $jdkRegRoot -ErrorAction SilentlyContinue | ForEach-Object {
                $msiKey = Join-Path $_.PSPath 'hotspot\MSI'
                if (Test-Path -LiteralPath $msiKey) {
                    $jdkPath = Get-ItemPropertyValue -LiteralPath $msiKey -Name Path -ErrorAction SilentlyContinue
                    if ($jdkPath) { Add-CandidateExe $found (Join-Path $jdkPath 'bin\java.exe') }
                }
            }
        }
        # Local fixed volumes hosting HOBL scenario workspaces (e.g. ReFS E:\hobl-petclinic-volume\jdk\bin\java.exe)
        Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue | ForEach-Object {
            $root = $_.Root
            if ($root -and $root.Length -ge 2) {
                Add-CandidateExe $found (Join-Path $root 'hobl-petclinic-volume\jdk\bin\java.exe')
            }
        }
    }

    # 3. Python via pyenv-win and per-scenario HOBL venvs (never shim .bat)
    if ($appSet.Contains('python.exe')) {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $pyenvPython = (& pyenv which python 2>$null)
            if ($LASTEXITCODE -eq 0 -and $pyenvPython) {
                Add-CandidateExe $found ("$pyenvPython".Trim())
            }
        } catch {} finally {
            $ErrorActionPreference = $prev
        }
        $hoblBin = "$scriptDrive\hobl_bin"
        if (Test-Path -LiteralPath $hoblBin) {
            Get-ChildItem -LiteralPath $hoblBin -Directory -Filter '*_resources' -ErrorAction SilentlyContinue | ForEach-Object {
                Add-CandidateExe $found (Join-Path $_.FullName '.venv\Scripts\python.exe')
            }
        }
    }

    # 4. Visual Studio / BuildTools compilers via vswhere.exe
    $vsApps = @(@('cl.exe', 'link.exe', 'MSBuild.exe', 'cmake.exe', 'ninja.exe', 'clang.exe', 'clang++.exe') | Where-Object { $appSet.Contains($_) })
    if ($vsApps.Count -gt 0) {
        $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
        if ([System.IO.File]::Exists($vswhere)) {
            $vsRoots = @(& $vswhere -all -products * -property installationPath 2>$null | Where-Object { $_ -and [System.IO.Directory]::Exists($_) })
            foreach ($vsRoot in $vsRoots) {
                if ($appSet.Contains('MSBuild.exe')) {
                    Get-ChildItem -Path (Join-Path $vsRoot 'MSBuild\Current\Bin') -Filter 'MSBuild.exe' -Recurse -Depth 2 -ErrorAction SilentlyContinue | ForEach-Object {
                        Add-CandidateExe $found $_.FullName
                    }
                }
                if ($appSet.Contains('cl.exe') -or $appSet.Contains('link.exe')) {
                    $msvcRoot = Join-Path $vsRoot 'VC\Tools\MSVC'
                    if (Test-Path -LiteralPath $msvcRoot) {
                        Get-ChildItem -LiteralPath $msvcRoot -Directory -ErrorAction SilentlyContinue | ForEach-Object {
                            $binRoot = Join-Path $_.FullName 'bin'
                            if (Test-Path -LiteralPath $binRoot) {
                                foreach ($tool in @('cl.exe', 'link.exe')) {
                                    if ($appSet.Contains($tool)) {
                                        Get-ChildItem -Path $binRoot -Filter $tool -Recurse -Depth 2 -ErrorAction SilentlyContinue | ForEach-Object {
                                            Add-CandidateExe $found $_.FullName
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                foreach ($tool in @('cmake.exe', 'ninja.exe', 'clang.exe', 'clang++.exe')) {
                    if ($appSet.Contains($tool)) {
                        $cmakeRoot = Join-Path $vsRoot 'Common7\IDE\CommonExtensions\Microsoft\CMake'
                        if (Test-Path -LiteralPath $cmakeRoot) {
                            Get-ChildItem -Path $cmakeRoot -Filter $tool -Recurse -Depth 3 -ErrorAction SilentlyContinue | ForEach-Object {
                                Add-CandidateExe $found $_.FullName
                            }
                        }
                        $llvmRoot = Join-Path $vsRoot 'VC\Tools\Llvm'
                        if (Test-Path -LiteralPath $llvmRoot) {
                            Get-ChildItem -Path $llvmRoot -Filter $tool -Recurse -Depth 2 -ErrorAction SilentlyContinue | ForEach-Object {
                                Add-CandidateExe $found $_.FullName
                            }
                        }
                    }
                }
            }
        }
    }

    return @($found | Sort-Object)
}

if ($Action -eq 'Apply') {
    $beforeRes = Invoke-PowerCfg @('/powerthrottling', 'list')
    if ($beforeRes.ExitCode -ne 0) {
        Write-Host " ERROR - powercfg /powerthrottling list failed (exit=$($beforeRes.ExitCode))."
        exit 1
    }
    $beforeRes.Output | Set-Content -Encoding utf8 -LiteralPath (Join-Path $dataDir 'before.txt')
    $alreadyConfigured = Get-ConfiguredThrottlingPaths $beforeRes.Output

    $explicitTargets = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    $targets = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)

    if ($Paths.Trim()) {
        foreach ($rawPath in ($Paths -split ';')) {
            $p = $rawPath.Trim().Trim('"')
            if (-not $p) { continue }
            if (-not ([System.IO.File]::Exists($p))) {
                Write-Host " ERROR - Explicit power_throttling path not found: $p"
                exit 1
            }
            Add-CandidateExe $explicitTargets $p
            Add-CandidateExe $targets $p
        }
    }

    if (-not $NoAutoDiscover) {
        $appList = Resolve-AppList $Apps
        foreach ($exe in @(Discover-Executables $appList)) {
            if ($exe) { [void]$targets.Add($exe) }
        }
    }

    $toModify = @($targets | Where-Object { -not $alreadyConfigured.Contains($_) } | Sort-Object)
    Write-Host "POWER_THROTTLING BEFORE: existing=$($alreadyConfigured.Count) discovered=$($targets.Count) to_disable=$($toModify.Count)"

    # Persist paths to restore BEFORE modifying any setting so crash-recovery Restore always cleans up
    $saved = @{
        disabledPaths = @($toModify)
    }
    $saved | ConvertTo-Json -Depth 3 | Set-Content -Encoding utf8 -LiteralPath $stateFile

    $appliedPaths = New-Object 'System.Collections.Generic.List[string]'
    $skippedCount = 0
    foreach ($exe in $toModify) {
        $res = Invoke-PowerCfg @('/powerthrottling', 'disable', '/path', $exe)
        if ($res.ExitCode -ne 0) {
            if ($explicitTargets.Contains($exe)) {
                Write-Host " ERROR - powercfg /powerthrottling disable failed (exit=$($res.ExitCode)) for explicit path: $exe"
                exit 1
            }
            $skippedCount++
            Write-Host "POWER_THROTTLING SKIPPED (exit=$($res.ExitCode)): $exe"
            continue
        }
        [void]$appliedPaths.Add($exe)
        Write-Host "POWER_THROTTLING DISABLED: $exe"
    }

    # Update saved state to the exact set of successfully applied paths
    @{ disabledPaths = @($appliedPaths) } | ConvertTo-Json -Depth 3 | Set-Content -Encoding utf8 -LiteralPath $stateFile

    $afterRes = Invoke-PowerCfg @('/powerthrottling', 'list')
    $afterRes.Output | Set-Content -Encoding utf8 -LiteralPath (Join-Path $dataDir 'after.txt')
    Write-Host "POWER_THROTTLING FINAL: applied=$($appliedPaths.Count) skipped=$skippedCount"
} elseif ($Action -eq 'Restore') {
    if (-not (Test-Path -LiteralPath $stateFile)) {
        Write-Host "No saved power_throttling state to restore."
        return
    }
    $saved = Get-Content -Raw -LiteralPath $stateFile | ConvertFrom-Json
    $pathsToReset = @($saved.disabledPaths | Where-Object { $_ })

    $restoredCount = 0
    foreach ($exe in $pathsToReset) {
        $res = Invoke-PowerCfg @('/powerthrottling', 'reset', '/path', "$exe")
        if ($res.ExitCode -eq 0) {
            $restoredCount++
        } else {
            Write-Host " ERROR - powercfg /powerthrottling reset failed (exit=$($res.ExitCode)) for: $exe"
        }
    }

    $restoredRes = Invoke-PowerCfg @('/powerthrottling', 'list')
    $restoredRes.Output | Set-Content -Encoding utf8 -LiteralPath (Join-Path $dataDir 'restored.txt')
    Remove-Item -LiteralPath $stateFile -Force -ErrorAction SilentlyContinue
    Write-Host "POWER_THROTTLING RESTORED: count=$restoredCount"
}
