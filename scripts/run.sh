#!/usr/bin/env sh
# Start the tai server in Docker (macOS, Linux, WSL, Git Bash).
# Builds the image first if it is not there yet; pass --build to rebuild anyway.
# --profile NAME picks the model catalog: prod, dev or smoke (config/model_catalog[.NAME].yaml).
# Default: dev (it overrides AGENT_MODEL_PROFILE in .env).
set -eu
cd "$(dirname "$0")/.."

IMAGE=tai:latest
BUILD=0
PROFILE=dev

usage() { echo "usage: scripts/run.sh [--build] [--profile prod|dev|smoke]" >&2; exit 2; }
while [ $# -gt 0 ]; do
  case "$1" in
    --build) BUILD=1 ;;
    --profile) [ $# -ge 2 ] || usage; PROFILE=$2; shift ;;
    --profile=*) PROFILE=${1#--profile=} ;;
    -h|--help) usage ;;
    *) echo "unknown option: $1" >&2; usage ;;
  esac
  shift
done

PROFILE=$(printf %s "$PROFILE" | tr 'A-Z' 'a-z')
if [ -n "$PROFILE" ]; then
  if [ "$PROFILE" = prod ]; then CATALOG=config/model_catalog.yaml; else CATALOG=config/model_catalog.$PROFILE.yaml; fi
  if [ ! -f "$CATALOG" ]; then
    echo "unknown profile '$PROFILE': $CATALOG does not exist." >&2; exit 1
  fi
  export AGENT_MODEL_PROFILE=$PROFILE
fi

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

if [ "$BUILD" = 1 ] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "Building $IMAGE ..."
  docker compose build
fi

docker compose up -d
echo "model profile: $PROFILE"
echo "tai is starting on http://localhost:${TAI_PORT:-8000}/ui/"
echo "Push the environment (needed after every start):"
echo "  docker compose exec tai python scripts/push_environment.py --name bentonite"
echo "Stop it with scripts/stop.sh"
