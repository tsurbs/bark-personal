#!/bin/sh
# First-time Raspberry Pi host prep for Bark.
# Run on the Pi after cloning to e.g. /opt/bark:
#   chmod +x scripts/pi-setup.sh && ./scripts/pi-setup.sh
set -e

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

warn() {
  printf 'warning: %s\n' "$*" >&2
}

info() {
  printf '==> %s\n' "$*"
}

ARCH="$(uname -m)"
case "$ARCH" in
  aarch64|arm64) ;;
  *)
    warn "Expected aarch64/arm64 (64-bit Pi OS), got $ARCH. Bark on 32-bit OS is unsupported."
    ;;
esac

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is not installed." >&2
  echo "Install Docker Engine for Debian/Raspberry Pi OS, then re-run this script:" >&2
  echo "  https://docs.docker.com/engine/install/debian/" >&2
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "Docker Compose v2 plugin is required (docker compose)." >&2
  exit 1
fi

MEM_KB="$(awk '/MemTotal/ {print $2}' /proc/meminfo)"
MEM_MB=$((MEM_KB / 1024))
info "Detected ${MEM_MB} MB RAM"

if [ "$MEM_MB" -lt 1800 ]; then
  warn "Less than 2 GB RAM — Bark may OOM. A 2 GB Pi 4 is the practical minimum."
elif [ "$MEM_MB" -ge 3500 ]; then
  info "4 GB+ RAM detected — use BARK_COMPOSE_PROFILE=pi-4gb when starting Bark."
  export BARK_COMPOSE_PROFILE=pi-4gb
else
  info "2 GB RAM — using the default pi compose profile."
  export BARK_COMPOSE_PROFILE=pi
fi

SWAP_KB="$(awk '/SwapTotal/ {print $2}' /proc/meminfo)"
SWAP_MB=$((SWAP_KB / 1024))
if [ "$SWAP_MB" -lt 512 ]; then
  warn "Swap is ${SWAP_MB} MB. For a 2 GB Pi, add 1 GB swap before production use:"
  warn "  sudo dphys-swapfile swapoff && sudo sed -i 's/CONF_SWAPSIZE=.*/CONF_SWAPSIZE=1024/' /etc/dphys-swapfile && sudo dphys-swapfile setup && sudo dphys-swapfile swapon"
fi

if [ ! -f .env ]; then
  cp .env.example .env
  info "Created .env from .env.example — edit it with your tokens before starting."
else
  info ".env already exists"
fi

mkdir -p backups
chmod +x scripts/backup-db.sh scripts/pi-compose scripts/pi-pull.sh scripts/pi-auto-update.sh scripts/generate-web-secrets.sh 2>/dev/null || true

if [ ! -f /etc/systemd/system/docker.service ] && [ ! -f /lib/systemd/system/docker.service ]; then
  warn "Could not find docker systemd unit; ensure Docker starts on boot."
else
  if command -v systemctl >/dev/null 2>&1; then
    if systemctl is-enabled docker >/dev/null 2>&1; then
      info "Docker is enabled on boot"
    else
      warn "Enable Docker on boot: sudo systemctl enable --now docker"
    fi
  fi
fi

info "Next steps:"
echo "  1. Edit $ROOT/.env (TELEGRAM_BOT_TOKEN, OWNER_TELEGRAM_ID, OPENROUTER_API_KEY, LOGFIRE_TOKEN)"
echo "  2. Web UI + HTTPS tunnel: ./scripts/generate-web-secrets.sh → add to .env, then docs/HOSTING-CLOUDFLARE.md"
echo "  3. Set BARK_IMAGE=ghcr.io/OWNER/REPO:main in .env"
echo "     Telegram only:  BARK_COMPOSE_PROFILE=${BARK_COMPOSE_PROFILE:-pi}"
echo "     Web + tunnel:   BARK_COMPOSE_PROFILE=${BARK_COMPOSE_PROFILE:-pi}-tunnel  (or pi-4gb-tunnel on 4 GB)"
echo "  4. Start (pull CI image):  ./scripts/pi-auto-update.sh"
echo "     Or build on Pi:         BARK_COMPOSE_PROFILE=... ./scripts/pi-compose up -d --build"
echo "  5. Optional auto-updates:  see docs/HOSTING-PI.md §5 (systemd timer)"
echo "  6. Watch logs:       ./scripts/pi-compose logs -f bark"
echo "  7. Read the full guide: docs/HOSTING-PI.md (Pi) or docs/HOSTING-CLOUDFLARE.md (web + tunnel)"
