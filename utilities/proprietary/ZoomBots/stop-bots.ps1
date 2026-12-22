param(
    [ValidatePattern('^[a-z0-9][a-z0-9_-]*$')]
    [string]$ProjectName = 'hoblzoom-release'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$savedEnvironment = @{}
foreach ($name in @('COMPOSE_DISABLE_ENV_FILE', 'COMPOSE_ENV_FILES')) {
    $savedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
try {
    $env:COMPOSE_DISABLE_ENV_FILE = '1'
    $env:COMPOSE_ENV_FILES = ''
    & docker compose --project-name $ProjectName -f (Join-Path $PSScriptRoot 'config\compose.yml') down --timeout 30
    if ($LASTEXITCODE -ne 0) {
        throw "Stopping release bots failed with exit code $LASTEXITCODE."
    }
} finally {
    foreach ($name in $savedEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $savedEnvironment[$name], 'Process')
    }
}
Write-Host "Stopped and removed bot containers in project '$ProjectName'."
