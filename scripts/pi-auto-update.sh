#!/bin/sh
# Pull the latest pre-built Bark image from GHCR and restart without rebuilding on the Pi.
#
# Requires BARK_IMAGE (env var or uncommented in .env), e.g.:
#   BARK_IMAGE=ghcr.io/OWNER/REPO:main
#
# Optional: BARK_COMPOSE_PROFILE=pi or pi-4gb (defaults to pi).
#
# Schedule with systemd (recommended) or cron — see docs/HOSTING-PI.md §5.
set -e

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

info() {
  printf '[%s] %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*"
}

# Read a single KEY=value from .env when not already exported.
load_env_var() {
  key="$1"
  eval "current=\${$key-}"
  if [ -n "$current" ]; then
    return 0
  fi
  if [ ! -f .env ]; then
    return 0
  fi
  line="$(grep -E "^${key}=" .env | tail -1 || true)"
  if [ -z "$line" ]; then
    return 0
  fi
  value="${line#*=}"
  # Trim optional surrounding quotes.
  value="${value%\"}"
  value="${value#\"}"
  value="${value%\'}"
  value="${value#\'}"
  export "$key=$value"
}

load_env_var BARK_IMAGE
load_env_var BARK_COMPOSE_PROFILE

export BARK_COMPOSE_PROFILE="${BARK_COMPOSE_PROFILE:-pi}"

if [ -z "${BARK_IMAGE:-}" ]; then
  echo "BARK_IMAGE is not set. Add to .env, e.g. BARK_IMAGE=ghcr.io/OWNER/REPO:main" >&2
  exit 1
fi

info "Updating Bark (profile=${BARK_COMPOSE_PROFILE}, image=${BARK_IMAGE})"
exec "$ROOT/scripts/pi-pull.sh"
