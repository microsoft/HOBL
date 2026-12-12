# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)][ValidateSet('Apply', 'Restore')][string]$Action,
    [ValidateRange(0, 100)][int]$CpMinCores = 100,
    [ValidateRange(0, 100)][int]$Epp = 0,
    [ValidateRange(0, 5)][int]$SchedPolicy = 2,
    [string]$DataDir = (Join-Path (Split-Path -Parent $PSScriptRoot) 'hobl_data\ppm_tune')
)

$ErrorActionPreference = 'Stop'

# HOBL clears run data. Keep the recovery journal with the staged tool instead.
$stateFile = Join-Path $PSScriptRoot 'ppm_tune_saved_state.json'
if (Test-Path -LiteralPath (Join-Path $DataDir 'saved_state.json')) {
    throw 'A legacy PPM journal is present. Resolve the prior run and verify both power policies before using this tool.'
}
if ($Action -eq 'Restore' -and -not (Test-Path -LiteralPath $stateFile)) {
    Write-Host 'No saved PPM state to restore.'
    return
}
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

$subProc = '54533251-82be-4824-96c1-47b60b740d00'
$bestPerfOverlay = 'ded574b5-45a0-4f42-8737-46345c09c238'

$targets = @(
    @{ Name = 'CPMINCORES';       Guid = '0cc5b647-c1df-4637-891a-dec35c318583'; Value = $CpMinCores  },
    @{ Name = 'CPMINCORES1';      Guid = '0cc5b647-c1df-4637-891a-dec35c318584'; Value = $CpMinCores  },
    @{ Name = 'PERFEPP';          Guid = '36687f9e-e3a5-4dbf-b1dc-15eb381c6863'; Value = $Epp         },
    @{ Name = 'PERFEPP1';         Guid = '36687f9e-e3a5-4dbf-b1dc-15eb381c6864'; Value = $Epp         },
    @{ Name = 'SCHEDPOLICY';      Guid = '93b8b6dc-0698-4d1c-9ee4-0644e900c85d'; Value = $SchedPolicy },
    @{ Name = 'SHORTSCHEDPOLICY'; Guid = 'bae08b81-2d5e-4688-ad6a-13243356654b'; Value = $SchedPolicy }
)

if (-not ('HoblCpuSetProbe' -as [type])) {
    Add-Type -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;

public static class HoblCpuSetProbe {
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetSystemCpuSetInformation(IntPtr info, uint bufLen, out uint retLen, IntPtr proc, uint flags);

    public static string DumpParked() {
        uint len = 0;
        GetSystemCpuSetInformation(IntPtr.Zero, 0, out len, IntPtr.Zero, 0);
        if (len == 0) return " ERROR - GetSystemCpuSetInformation returned len=0";
        IntPtr buf = Marshal.AllocHGlobal((int)len);
        try {
            uint capacity = len;
            if (!GetSystemCpuSetInformation(buf, capacity, out len, IntPtr.Zero, 0) || len > capacity) {
                return " ERROR - GetSystemCpuSetInformation failed";
            }
            var lines = new List<string>();
            int parkedCount = 0, total = 0;
            uint off = 0;
            while (off < len) {
                uint size = (uint)Marshal.ReadInt32(buf, (int)off);
                uint type = (uint)Marshal.ReadInt32(buf, (int)off + 4);
                if (type == 0) {
                    byte cpu   = Marshal.ReadByte(buf, (int)off + 14);
                    byte llc   = Marshal.ReadByte(buf, (int)off + 16);
                    byte eff   = Marshal.ReadByte(buf, (int)off + 18);
                    byte flags = Marshal.ReadByte(buf, (int)off + 19);
                    byte sched = Marshal.ReadByte(buf, (int)off + 20);
                    int parked = flags & 1;
                    if (parked != 0) parkedCount++;
                    total++;
                    lines.Add(string.Format("cpu={0:D2} eff={1} sched={2} llc={3:D2} parked={4}", cpu, eff, sched, llc, parked));
                }
                if (size == 0) break;
                off += size;
            }
            lines.Insert(0, string.Format("SUMMARY: total={0} parked={1} awake={2}", total, parkedCount, total - parkedCount));
            return string.Join("\n", lines.ToArray());
        } finally {
            Marshal.FreeHGlobal(buf);
        }
    }
}
"@
}

function Invoke-PowerCfg([string[]]$PowerCfgArgs) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & powercfg @PowerCfgArgs 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($code -ne 0) { throw "powercfg $($PowerCfgArgs -join ' ') failed ($code): $out" }
    return $out
}

function Get-HiddenAcValue([string]$scheme, [string]$settingGuid) {
    $out = @(Invoke-PowerCfg @('/qh', $scheme, $subProc, $settingGuid))
    if (-not ($out -match [regex]::Escape($scheme))) { throw "No scheme receipt for $scheme / $settingGuid" }
    if (-not ($out -match [regex]::Escape($settingGuid))) { return $null }
    $line = @($out | Select-String '^\s*Current AC Power Setting Index:\s*(0x[0-9a-fA-F]+|None)\s*$')
    if ($line.Count -ne 1) { throw "Cannot verify the original AC value for $scheme / $settingGuid" }
    $value = $line[0].Matches[0].Groups[1].Value
    if ($value -eq 'None') { return $null }
    return [Convert]::ToInt32($value.Substring(2), 16)
}

function Read-Parking($phase, $label) {
    $parked = [HoblCpuSetProbe]::DumpParked()
    if ($parked -notmatch '^SUMMARY: total=[1-9]\d* ') { throw "CPU parking probe failed: $parked" }
    $parked | Set-Content -Encoding utf8 -LiteralPath (Join-Path $DataDir "parked_$phase.txt")
    Write-Host ("PPM {0}: {1}" -f $label, ($parked -split '\r?\n')[0])
}

function Set-AndVerify($saved, [ValidateSet('Original', 'Requested')][string]$field, $phase) {
    $restoreErrors = @()
    foreach ($entry in $saved.entries) {
        if ($null -eq $entry.Original) { continue }
        try {
            if ($field -eq 'Original' -and (Get-HiddenAcValue $entry.Scheme $entry.Guid) -eq $entry.Original) { continue }
            Invoke-PowerCfg @('/setacvalueindex', $entry.Scheme, $subProc, $entry.Guid, [string]$entry.$field) | Out-Null
        } catch {
            if ($field -ne 'Original') { throw }
            # One failed restore must not leave the remaining, independent settings tuned.
            $restoreErrors += $_.Exception.Message
        }
    }
    Invoke-PowerCfg @('/setactive', $saved.schemeGuid) | Out-Null
    if ($restoreErrors.Count) { throw "Incomplete PPM restore: $($restoreErrors -join '; ')" }
    $values = foreach ($entry in $saved.entries) {
        $actual = Get-HiddenAcValue $entry.Scheme $entry.Guid
        $expected = if ($null -ne $entry.Original) { $entry.$field }
        if ($actual -ne $expected) {
            throw "PPM $phase mismatch for $($entry.Scheme) / $($entry.Name): expected '$expected', read '$actual'"
        }
        "$($entry.Scheme) $($entry.Name) AC=$actual"
    }
    $values | Set-Content -Encoding utf8 -LiteralPath (Join-Path $DataDir "ppm_$phase.txt")
}

function Restore-Ppm {
    $saved = Get-Content -Raw -LiteralPath $stateFile | ConvertFrom-Json
    if ($saved.version -ne 1 -or -not $saved.entries -or -not $saved.schemeGuid) { throw "Invalid PPM journal: $stateFile" }
    Set-AndVerify $saved Original restored
    Start-Sleep -Seconds 1
    Read-Parking restored RESTORED
    Remove-Item -LiteralPath $stateFile -ErrorAction Stop
}

if ($Action -eq 'Restore') {
    Restore-Ppm
    return
}
if (Test-Path -LiteralPath $stateFile) { throw "A PPM recovery journal already exists; restore it before Apply: $stateFile" }
$active = Invoke-PowerCfg @('/getactivescheme')
if (($active -join ' ') -notmatch '\b[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\b') {
    throw "Cannot identify active power scheme: $active"
}
$schemeGuid = $Matches[0]
$entries = @(foreach ($scheme in (@($schemeGuid, $bestPerfOverlay) | Select-Object -Unique)) {
    foreach ($t in $targets) {
        $value = Get-HiddenAcValue $scheme $t.Guid
        if ($null -eq $value) {
            if ($scheme -eq $schemeGuid) { throw "Missing AC value for $($t.Name) in active scheme $scheme; no settings changed" }
            # Do not materialize an absent overlay override: changing the base is sufficient.
            Write-Host "PPM: no explicit overlay AC value for $($t.Name); preserving inheritance."
        }
        [pscustomobject]@{Scheme=$scheme; Name=$t.Name; Guid=$t.Guid; Original=$value; Requested=$t.Value}
    }
})
$saved = @{version=1; schemeGuid=$schemeGuid; entries=$entries}
Read-Parking before BEFORE
$json = $saved | ConvertTo-Json -Depth 4
$json | Set-Content -Encoding utf8 -LiteralPath (Join-Path $DataDir 'ppm_before.txt')
# Publish a complete journal without overwriting an outstanding experiment's original values.
$temp = "$stateFile.$([guid]::NewGuid()).tmp"
try {
    [IO.File]::WriteAllText($temp, $json)
    [IO.File]::Move($temp, $stateFile)
} finally {
    if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
}
try {
    Set-AndVerify $saved Requested after
    Start-Sleep -Seconds 2
    Read-Parking after FINAL
} catch {
    $applyError = $_
    try { Restore-Ppm } catch {
        throw "PPM Apply failed: $applyError; rollback also failed: $_. Recovery journal: $stateFile"
    }
    throw $applyError
}
