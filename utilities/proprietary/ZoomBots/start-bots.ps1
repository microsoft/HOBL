[CmdletBinding(DefaultParameterSetName = 'Individual')]
param(
    [Parameter(Mandatory = $true, ParameterSetName = 'Individual')]
    [ValidateNotNullOrEmpty()]
    [Alias('SdkKey')]
    [string]$ClientKey,
    [Parameter(Mandatory = $true, ParameterSetName = 'Individual')]
    [ValidateNotNullOrEmpty()]
    [Alias('SdkSecret')]
    [string]$ClientSecret,
    [Parameter(Mandatory = $true, ParameterSetName = 'Individual')]
    [ValidatePattern('^\d{9,11}$')]
    [Alias('MeetingNumber')]
    [string]$MeetingId,
    [Parameter(Mandatory = $true, ParameterSetName = 'Individual')]
    [ValidateNotNullOrEmpty()]
    [string]$MeetingPassword,
    [Parameter(Mandatory = $true, ParameterSetName = 'Combined')]
    [ValidateNotNullOrEmpty()]
    [string]$ConnectionString,
    [Parameter(Mandatory = $true)]
    [ValidateRange(1, 50)]
    [int]$BotCount,
    [ValidateRange(0, 3600)]
    [int]$JoinDelaySeconds = 5,
    [ValidatePattern('^[a-z0-9][a-z0-9_-]*$')]
    [string]$ProjectName = 'hoblzoom-release'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($PSCmdlet.ParameterSetName -eq 'Combined') {
    Import-Module (Join-Path $PSScriptRoot 'tools\connection-string.psm1') -Force
    $connection = ConvertFrom-ZoomConnectionString -ConnectionString $ConnectionString
    $ClientKey = $connection.ZOOM_MEETING_SDK_KEY
    $ClientSecret = $connection.ZOOM_MEETING_SDK_SECRET
    $MeetingId = $connection.ZOOM_MEETING_NUMBER
    $MeetingPassword = $connection.ZOOM_MEETING_PASSWORD
}
$composeArgs = @(
    'compose', '--project-name', $ProjectName,
    '-f', (Join-Path $PSScriptRoot 'config\compose.yml')
)
$settings = @{
    ZOOM_MEETING_SDK_KEY = $ClientKey
    ZOOM_MEETING_SDK_SECRET = $ClientSecret
    ZOOM_SDK_JWT = ''
    ZOOM_MEETING_NUMBER = $MeetingId
    ZOOM_MEETING_PASSWORD = $MeetingPassword
    ZOOM_MEETING_ROLE = '0'
    COMPOSE_DISABLE_ENV_FILE = '1'
    COMPOSE_ENV_FILES = ''
}
$savedEnvironment = @{}
foreach ($name in $settings.Keys) {
    $savedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

function Invoke-Docker {
    param([string[]]$Arguments)
    & docker @Arguments | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "Docker $($Arguments[0]) failed with exit code $LASTEXITCODE."
    }
}

try {
    foreach ($name in $settings.Keys) {
        [Environment]::SetEnvironmentVariable($name, $settings[$name], 'Process')
    }
    $running = @(& docker @composeArgs ps --status running -q bot)
    if ($LASTEXITCODE -ne 0) { throw 'Unable to query existing release bots.' }
    Invoke-Docker -Arguments ($composeArgs + @('build', 'bot'))
    $startCount = if ($running.Count -lt $BotCount) { $running.Count + 1 } else { $BotCount }
    for ($count = $startCount; $count -le $BotCount; $count++) {
        if ($count -gt $startCount -or ($running.Count -gt 0 -and $count -gt $running.Count)) {
            Start-Sleep -Seconds $JoinDelaySeconds
        }
        Invoke-Docker -Arguments ($composeArgs + @('up', '--no-build', '-d', '--scale', "bot=$count", 'bot'))
    }
    Start-Sleep -Seconds 3
    $running = @(& docker @composeArgs ps --status running -q bot)
    if ($LASTEXITCODE -ne 0 -or $running.Count -ne $BotCount) {
        throw "Expected $BotCount running bots; found $($running.Count). Inspect Compose logs using project '$ProjectName'."
    }
    Write-Host "$BotCount bot containers running. Meeting admission and media must be checked in Zoom."
    Write-Host "Stop: .\stop-bots.ps1 -ProjectName $ProjectName"
} finally {
    foreach ($name in $savedEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $savedEnvironment[$name], 'Process')
    }
}
