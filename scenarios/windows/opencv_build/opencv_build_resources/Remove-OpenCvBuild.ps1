# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)][string]$WorkspaceVolume,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{16}$')][string]$Group,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{32}$')][string]$Owner
)
$ErrorActionPreference = 'Stop'
$root = (& (Join-Path $PSScriptRoot 'Get-OpenCvWorkspace.ps1') -WorkspaceVolume $WorkspaceVolume).root
$build = Join-Path $root "b-$Group"
$marker = Join-Path $build '.hobl-opencv-owner'
for ($p = $marker; $p; $p = Split-Path -Parent $p) {
    if ((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing to clean a redirected OpenCV path: $p"
    }
}
if ([IO.File]::ReadAllText($marker) -cne $Owner) { throw "OpenCV build owner changed: $build" }
# PowerShell 7 treats nested junctions as leaves; -Force also covers read-only outputs.
Remove-Item -LiteralPath $build -Recurse -Force -ErrorAction Stop
