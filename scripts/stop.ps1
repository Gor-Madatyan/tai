# Stop the tai server in Docker and remove its container (the image and outputs/ stay).
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
docker compose down
exit $LASTEXITCODE
