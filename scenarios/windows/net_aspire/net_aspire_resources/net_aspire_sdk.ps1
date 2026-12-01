# Copyright (c) Microsoft. All rights reserved.
# Licensed under the MIT license. See LICENSE file in the project root for full license information.

param(
    [Parameter(Mandatory)][string]$Checkout,
    [Parameter(Mandatory)][string]$SdkVersion,
    [switch]$Configure
)

try {
    $globalJson = Join-Path $Checkout "global.json"
    if (-not (Test-Path -LiteralPath $globalJson -PathType Leaf)) {
        throw "global.json is missing at $globalJson. Re-run prep."
    }
    $config = Get-Content -LiteralPath $globalJson -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
    if (-not $config.sdk -or -not $config.tools) { throw "Expected an Aspire global.json with sdk and tools sections." }
    if ($Configure) {
        $config.sdk | Add-Member -NotePropertyMembers @{
            version = $SdkVersion
            rollForward = "disable"
            allowPrerelease = $false
        } -Force
        $config.tools | Add-Member -NotePropertyName dotnet -NotePropertyValue $SdkVersion -Force
        $config | ConvertTo-Json -Depth 100 | Set-Content -LiteralPath $globalJson -Encoding utf8 -ErrorAction Stop
        "-- Pinned SDK and bootstrap SDK to $SdkVersion in $globalJson" | log
    } elseif ($config.sdk.version -ne $SdkVersion -or $config.sdk.rollForward -ne "disable" -or
        $config.sdk.allowPrerelease -ne $false -or $config.tools.dotnet -ne $SdkVersion) {
        throw "SDK pin in $globalJson is missing or changed. Re-run prep."
    }

    Set-Location -LiteralPath $Checkout -ErrorAction Stop
    $activeSdk = (dotnet --version 2>&1 | Out-String).Trim()
    $sdkExitCode = $LASTEXITCODE
    if ($sdkExitCode -ne 0 -or $activeSdk -ne $SdkVersion) {
        throw "Expected SDK $SdkVersion in $Checkout; dotnet --version returned '$activeSdk' (exit $sdkExitCode). Check the native SDK installation and re-run prep."
    }
    return $activeSdk
} catch {
    $message = " ERROR - .NET SDK $SdkVersion validation failed: $($_.Exception.Message)"
    $message | log
    throw $message
}
