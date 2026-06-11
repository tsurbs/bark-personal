#!/bin/sh
# Pull a pre-built Bark image from GHCR and start without compiling on the Pi.
# Usage:
#   export BARK_IMAGE=ghcr.io/OWNER/REPO:main
#   BARK_COMPOSE_PROFILE=pi ./scripts/pi-pull.sh
set -e

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
export BARK_COMPOSE_PROFILE="${BARK_COMPOSE_PROFILE:-pi}"

if [ -z "${BARK_IMAGE:-}" ]; then
  echo "Set BARK_IMAGE to a tag published by .github/workflows/docker.yml" >&2
  echo "Example: export BARK_IMAGE=ghcr.io/OWNER/REPO:main" >&2
  exit 1
fi

cd "$ROOT"
./scripts/pi-compose pull bark
./scripts/pi-compose up -d --no-build
