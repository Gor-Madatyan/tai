@echo off
rem Start the tai server in Docker (Windows cmd). Builds the image first if it is not there yet;
rem pass --build to rebuild anyway.
rem --profile NAME picks the model catalog: prod, dev or smoke (config\model_catalog[.NAME].yaml).
rem Default: dev (it overrides AGENT_MODEL_PROFILE in .env).
setlocal
cd /d "%~dp0.."

set "BUILD="
set "PROFILE=dev"
:args
if "%~1"=="" goto argsdone
if /i "%~1"=="--build" (set "BUILD=1" & shift & goto args)
if /i "%~1"=="--profile" (
  if "%~2"=="" goto usage
  set "PROFILE=%~2" & shift & shift & goto args
)
echo unknown option: %~1 1>&2
:usage
echo usage: scripts\run.cmd [--build] [--profile prod^|dev^|smoke] 1>&2
exit /b 2
:argsdone

if not defined PROFILE goto profiledone
set "CATALOG=config\model_catalog.%PROFILE%.yaml"
if /i "%PROFILE%"=="prod" set "CATALOG=config\model_catalog.yaml"
if not exist "%CATALOG%" (echo unknown profile '%PROFILE%': %CATALOG% does not exist. 1>&2 & exit /b 1)
set "AGENT_MODEL_PROFILE=%PROFILE%"
:profiledone

where docker >nul 2>&1 || (echo docker not found: install Docker Desktop first. 1>&2 & exit /b 1)
docker info >nul 2>&1 || (echo Docker is not running: start Docker Desktop and try again. 1>&2 & exit /b 1)
if not exist .env (echo .env is missing: create it with OPENROUTER_API_KEY, see docs\running.md. 1>&2 & exit /b 1)
if not exist outputs mkdir outputs

if defined BUILD goto build
docker image inspect tai:latest >nul 2>&1 && goto up
:build
echo Building tai:latest ...
docker compose build || exit /b 1
:up
docker compose up -d || exit /b 1
if "%TAI_PORT%"=="" (set "PORT=8000") else (set "PORT=%TAI_PORT%")
echo model profile: %PROFILE%
echo tai is starting on http://localhost:%PORT%/ui/
echo Push the environment (needed after every start):
echo   docker compose exec tai python scripts/push_environment.py --name bentonite
echo Stop it with scripts\stop.cmd
