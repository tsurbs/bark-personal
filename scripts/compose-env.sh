#!/bin/sh
# Source from other scripts to set COMPOSE_FILE for the current host profile.
# Profiles: dev (default for local), pi, pi-4gb

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"

compose_files() {
  profile="${BARK_COMPOSE_PROFILE:-dev}"
  case "$profile" in
    dev)
      printf '%s' "-f $ROOT/docker-compose.yml -f $ROOT/docker-compose.dev.yml"
      ;;
    pi)
      printf '%s' "-f $ROOT/docker-compose.yml -f $ROOT/docker-compose.pi.yml"
      ;;
    pi-4gb)
      printf '%s' "-f $ROOT/docker-compose.yml -f $ROOT/docker-compose.pi.yml -f $ROOT/docker-compose.pi-4gb.yml"
      ;;
    prod)
      printf '%s' "-f $ROOT/docker-compose.yml"
      ;;
    *)
      echo "Unknown BARK_COMPOSE_PROFILE: $profile (use dev, pi, pi-4gb, or prod)" >&2
      return 1
      ;;
  esac
}
