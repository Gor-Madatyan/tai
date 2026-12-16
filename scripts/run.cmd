@echo off
rem Start the tai server in Docker (Windows cmd). Builds the image first if it is not there yet;
rem pass --build to rebuild anyway.
setlocal
cd /d "%~dp0.."

where docker >nul 2>&1 || (echo docker not found: install Docker Desktop first. 1>&2 & exit /b 1)
docker info >nul 2>&1 || (echo Docker is not running: start Docker Desktop and try again. 1>&2 & exit /b 1)
if not exist .env (echo .env is missing: create it with OPENROUTER_API_KEY, see docs\running.md. 1>&2 & exit /b 1)
if not exist outputs mkdir outputs

if /i "%~1"=="--build" goto build
docker image inspect tai:latest >nul 2>&1 && goto up
:build
echo Building tai:latest ...
docker compose build || exit /b 1
:up
docker compose up -d || exit /b 1
if "%TAI_PORT%"=="" (set "PORT=8000") else (set "PORT=%TAI_PORT%")
echo tai is starting on http://localhost:%PORT%/ui/
echo Push the environment (needed after every start):
echo   docker compose exec tai python scripts/push_environment.py --name bentonite
echo Stop it with scripts\stop.cmd
