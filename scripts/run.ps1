# Start the tai server in Docker (Windows PowerShell or PowerShell 7 on any OS).
# Builds the image first if it is not there yet; pass -Build to rebuild anyway.
# -Profile NAME picks the model catalog: prod, dev or smoke (config\model_catalog[.NAME].yaml).
# Default: dev (it overrides AGENT_MODEL_PROFILE in .env).
param([switch]$Build, [string]$Profile = 'dev')
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')

$Image = 'tai:latest'

if ($Profile) {
    $Profile = $Profile.ToLower()
    $Catalog = if ($Profile -eq 'prod') { 'config/model_catalog.yaml' } else { "config/model_catalog.$Profile.yaml" }
    if (-not (Test-Path $Catalog)) { Write-Error "unknown profile '$Profile': $Catalog does not exist."; exit 1 }
    $env:AGENT_MODEL_PROFILE = $Profile
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Error 'docker not found: install Docker Desktop first.'; exit 1
}
docker info *> $null
if ($LASTEXITCODE -ne 0) { Write-Error 'Docker is not running: start Docker Desktop and try again.'; exit 1 }
if (-not (Test-Path .env)) { Write-Error '.env is missing: create it with OPENROUTER_API_KEY (see docs/running.md).'; exit 1 }
New-Item -ItemType Directory -Force outputs | Out-Null

docker image inspect $Image *> $null
if ($Build -or $LASTEXITCODE -ne 0) {
    Write-Host "Building $Image ..."
    docker compose build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

docker compose up -d
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$Port = if ($env:TAI_PORT) { $env:TAI_PORT } else { '8000' }
Write-Host "model profile: $Profile"
Write-Host "tai is starting on http://localhost:$Port/ui/"
Write-Host 'Push the environment (needed after every start):'
Write-Host '  docker compose exec tai python scripts/push_environment.py --name bentonite'
Write-Host 'Stop it with scripts\stop.ps1'
