#!/usr/bin/env sh
# Start the tai server in Docker (macOS, Linux, WSL, Git Bash).
# Builds the image first if it is not there yet; pass --build to rebuild anyway.
set -eu
cd "$(dirname "$0")/.."

IMAGE=tai:latest

if ! command -v docker >/dev/null 2>&1; then
  echo "docker not found: install Docker Desktop or Docker Engine first." >&2; exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running: start Docker Desktop (or the docker service) and try again." >&2; exit 1
fi
if [ ! -f .env ]; then
  echo ".env is missing: create it with OPENROUTER_API_KEY (see docs/running.md)." >&2; exit 1
fi
mkdir -p outputs   # so Docker does not create it owned by root

if [ "${1:-}" = "--build" ] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "Building $IMAGE ..."
  docker compose build
fi

docker compose up -d
echo "tai is starting on http://localhost:${TAI_PORT:-8000}/ui/"
echo "Push the environment (needed after every start):"
echo "  docker compose exec tai python scripts/push_environment.py --name bentonite"
echo "Stop it with scripts/stop.sh"
