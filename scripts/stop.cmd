@echo off
rem Stop the tai server in Docker and remove its container (the image and outputs\ stay).
cd /d "%~dp0.."
docker compose down
