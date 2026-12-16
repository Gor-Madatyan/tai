#!/usr/bin/env sh
# Stop the tai server in Docker and remove its container (the image and outputs/ stay).
set -eu
cd "$(dirname "$0")/.."
docker compose down
