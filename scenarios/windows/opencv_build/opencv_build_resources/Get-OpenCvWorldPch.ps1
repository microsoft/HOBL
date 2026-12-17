# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)][string]$Build,
    [Parameter(Mandatory)][string]$BuildLog,
    [switch]$RequireCore
)
$ErrorActionPreference = 'Stop'
$world = Join-Path $Build 'modules\world'
$created = $false
$used = $false
$core = $false
$artifacts = @()
if (Test-Path -LiteralPath $world -PathType Container) {
    $artifacts = @(Get-ChildItem -LiteralPath $world -Filter '*.pch' -Recurse -File |
        Where-Object { $_.Length -gt 0 -and ($_.FullName -split '[\x5c/]') -contains 'opencv_world.dir' })
    $wrappers = Get-ChildItem -LiteralPath $world -Filter cmake_pch.hxx -Recurse -File |
        Where-Object { ($_.FullName -split '[\x5c/]') -contains 'opencv_world.dir' -and
            $_.Directory.Name -in 'Release','opencv_world.dir' }
    foreach ($header in $wrappers) {
        if (Select-String -LiteralPath $header.FullName -Pattern '^\s*#\s*include\s*[<"].*opencv2[/\x5c]core\.hpp[>"]' -Quiet) {
            $core = $true
        }
    }
    $tlogs = Get-ChildItem -LiteralPath $world -Filter CL.command.1.tlog -Recurse -File |
        Where-Object { ($_.FullName -split '[\x5c/]') -contains 'opencv_world.tlog' -and
            ($_.FullName -split '[\x5c/]') -contains 'Release' }
    foreach ($log in @($BuildLog) + @($tlogs.FullName)) {
        if (-not $log) { continue }
        foreach ($hit in Select-String -LiteralPath $log -Pattern '(?i)\s[/-]Y[cu]"?[^"]*?cmake_pch\.hxx') {
            if ($log -eq $BuildLog -and ($hit.Line -notmatch 'opencv_world\.dir' -or
                $hit.Line -notmatch '(?:^|[\s"/\x5c])cl(?:\.exe)?"?\s')) { continue }
            if ($hit.Matches[0].Value.TrimStart().Substring(1,2) -eq 'Yc') { $created = $true }
            else { $used = $true }
            if ($created -and $used) { break }
        }
        if ($created -and $used) { break }
    }
}
[pscustomobject]@{
    verified = [bool]($artifacts.Count -and $created -and $used -and (-not $RequireCore -or $core))
    artifacts = @($artifacts | ForEach-Object { [IO.Path]::GetRelativePath($Build, $_.FullName) })
    create_command = $created
    use_command = $used
    core_header_in_prefix = $core
}
