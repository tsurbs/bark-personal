# Hosting Bark on a Raspberry Pi 4B

Bark runs well on a Pi 4B. The bot uses Telegram **long polling** (outbound HTTPS only), so you do **not** need port forwarding, a public IP, or a reverse proxy.

This guide targets a **Pi 4 Model B (2018)** with **64-bit Raspberry Pi OS** and a **USB SSD** for storage. A 2 GB board is the practical minimum; 4 GB is more comfortable.

## What you need

| Item | Notes |
|------|--------|
| Pi 4B | 2 GB RAM minimum; 4 GB recommended |
| Storage | USB SSD (strongly recommended). Avoid running Postgres on an SD card long-term. |
| OS | Raspberry Pi OS Lite **64-bit** (Bookworm or newer) |
| Network | Stable home internet with outbound HTTPS |
| Power | Official 3 A USB-C supply; a small UPS helps against reminder gaps |

Estimated idle load: ~0.5–1.0 GB RAM for Bark + tuned Postgres + Docker. LLM work happens on OpenRouter, not on the Pi.

## 1. Prepare the Pi

### Boot from USB SSD

1. Flash **Raspberry Pi OS Lite (64-bit)** with [Raspberry Pi Imager](https://www.raspberrypi.com/software/).
2. In Imager advanced options: enable SSH, set hostname (e.g. `bark-pi`), user/password.
3. Boot from USB SSD ([official USB boot guide](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#usb-mass-storage-boot)).

### System updates

```bash
sudo apt update && sudo apt full-upgrade -y
sudo reboot
```

### Swap (important on 2 GB models)

Add 1 GB swap so Docker builds and migrations do not OOM:

```bash
sudo dphys-swapfile swapoff
sudo sed -i 's/CONF_SWAPSIZE=.*/CONF_SWAPSIZE=1024/' /etc/dphys-swapfile
sudo dphys-swapfile setup
sudo dphys-swapfile swapon
```

### Install Docker

Follow the [Docker Engine install guide for Debian](https://docs.docker.com/engine/install/debian/). On Raspberry Pi OS:

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker "$USER"
newgrp docker
sudo systemctl enable --now docker
```

Verify:

```bash
docker compose version
uname -m    # should print aarch64
```

## 2. Deploy Bark

```bash
sudo mkdir -p /opt/bark
sudo chown "$USER:$USER" /opt/bark
git clone <your-repo-url> /opt/bark
cd /opt/bark
chmod +x scripts/pi-setup.sh scripts/pi-compose scripts/pi-pull.sh scripts/pi-auto-update.sh scripts/backup-db.sh
./scripts/pi-setup.sh
```

Edit secrets:

```bash
nano .env
```

Required:

- `TELEGRAM_BOT_TOKEN`
- `OWNER_TELEGRAM_ID`
- `OPENROUTER_API_KEY`

Strongly recommended:

- `LOGFIRE_TOKEN` — alert if the process dies silently

`DATABASE_URL` is set inside Docker Compose; do not point it at `localhost` in `.env` for containerized runs.

### Start — pull pre-built image (recommended)

GitHub Actions builds **linux/arm64** images on every push to `main` (see [docs/DOCKER.md](DOCKER.md)). Pulling skips the slow on-device compile.

```bash
# Public package, or after: echo $CR_PAT | docker login ghcr.io -u USER --password-stdin
export BARK_IMAGE=ghcr.io/OWNER/REPO:main

BARK_COMPOSE_PROFILE=pi ./scripts/pi-pull.sh          # 2 GB
# BARK_COMPOSE_PROFILE=pi-4gb ./scripts/pi-pull.sh    # 4 GB
```

Replace `OWNER/REPO` with your GitHub repository (lowercase), e.g. `ghcr.io/you/bark-personal:main`.

### Start — build on the Pi (offline or no GHCR access)

```bash
BARK_COMPOSE_PROFILE=pi ./scripts/pi-compose up -d --build          # 2 GB
# BARK_COMPOSE_PROFILE=pi-4gb ./scripts/pi-compose up -d --build     # 4 GB
```

The first build can take **15–30 minutes** on a Pi 4. Later rebuilds are faster.

### Verify

```bash
./scripts/pi-compose logs -f bark
```

You should see `Bark is polling`. Send a Telegram message to your bot.

## 3. Compose profiles

Bark uses layered Compose files:

| Profile | Files | Use case |
|---------|-------|----------|
| `pi` | `docker-compose.yml` + `docker-compose.pi.yml` | Pi 4B with 2 GB RAM |
| `pi-4gb` | above + `docker-compose.pi-4gb.yml` | Pi 4B with 4 GB RAM |
| `prod` | `docker-compose.yml` only | VPS / generic Linux server |
| `dev` | `docker-compose.yml` + `docker-compose.dev.yml` | Local dev with Postgres on `:5432` |

Helper script (Pi):

```bash
BARK_COMPOSE_PROFILE=pi ./scripts/pi-compose <command>
```

Raw compose equivalent:

```bash
docker compose -f docker-compose.yml -f docker-compose.pi.yml up -d --build
```

Postgres is **not** exposed on the host in production/Pi profiles — only the `bark` container talks to it over the Docker network.

## 4. Backups

Backups use the same compose profile as production:

```bash
BARK_COMPOSE_PROFILE=pi ./scripts/backup-db.sh
# or: BARK_COMPOSE_PROFILE=pi-4gb ./scripts/backup-db.sh
```

Output: `backups/bark-YYYYMMDD-HHMMSS.sql.gz` (last 14 kept).

Daily cron (adjust profile and path):

```cron
0 3 * * * cd /opt/bark && BARK_COMPOSE_PROFILE=pi ./scripts/backup-db.sh >> /var/log/bark-backup.log 2>&1
```

Copy backups off the Pi periodically (another machine, S3, etc.).

## 5. Updates

### Auto-update from GHCR (recommended)

If you deploy with `BARK_IMAGE` and `pi-pull.sh`, enable scheduled pulls so the Pi tracks `main` without manual SSH.

1. Set in `/opt/bark/.env`:

   ```bash
   BARK_IMAGE=ghcr.io/OWNER/REPO:main
   BARK_COMPOSE_PROFILE=pi          # or pi-4gb on 4 GB boards
   ```

2. Install the systemd timer (runs daily at 04:00 UTC with up to 30 minutes jitter):

   ```bash
   sudo cp scripts/systemd/bark-auto-update.{service,timer} /etc/systemd/system/
   # Edit User/Group/WorkingDirectory/EnvironmentFile if not using /opt/bark and user bark:
   sudo nano /etc/systemd/system/bark-auto-update.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now bark-auto-update.timer
   ```

3. Verify:

   ```bash
   sudo systemctl list-timers bark-auto-update.timer
   sudo systemctl start bark-auto-update.service   # one-shot test
   journalctl -u bark-auto-update.service -n 50
   ```

The update script is `scripts/pi-auto-update.sh` — it reads `BARK_IMAGE` and `BARK_COMPOSE_PROFILE` from the environment or `.env`, then runs `pi-pull.sh`. Migrations run automatically on container start.

**Cron alternative** (same script):

```cron
0 4 * * * cd /opt/bark && ./scripts/pi-auto-update.sh >> /var/log/bark-update.log 2>&1
```

For private GHCR packages, ensure the Pi user has run `docker login ghcr.io` (see [docs/DOCKER.md](DOCKER.md)).

### Manual update (build on Pi)

```bash
cd /opt/bark
git pull
BARK_COMPOSE_PROFILE=pi ./scripts/pi-compose up -d --build
```

Migrations run automatically on container start.

## 6. Remote admin (optional)

Bark does **not** need inbound internet access. For SSH from outside your home, use **[Tailscale](https://tailscale.com/)** instead of port forwarding:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

Then SSH to the Pi’s Tailscale IP. No router changes required.

## 7. Monitoring

- **Logfire**: set `LOGFIRE_TOKEN` and create an alert when logs stop.
- **Docker**: `docker ps` should show `bark` and `postgres` healthy.
- **Disk**: `df -h` — Postgres data lives in the `bark_pgdata` Docker volume.

## 8. Optional integrations

Add volume mounts under `bark.volumes` in `docker-compose.yml` (or a local override file):

```yaml
    volumes:
      - bark_workspace:/app/workspace
      - ./google-credentials.json:/app/secrets/google-credentials.json:ro
      - ./mcp.json:/app/mcp.json:ro
```

Set matching paths in `.env` (`GOOGLE_CREDENTIALS_PATH`, `MCP_CONFIG_PATH`).

**Shell tool**: commands run **on the Pi**. Useful for home automation; treat approvals seriously.

## Troubleshooting

### Build runs out of memory

- Confirm 1 GB swap is enabled.
- Build with swap active; close other services.
- Retry: `./scripts/pi-compose build bark`

### `Bark is polling` never appears

```bash
./scripts/pi-compose ps
./scripts/pi-compose logs postgres
./scripts/pi-compose logs bark
```

Postgres on a Pi can take longer to become ready; the Pi overlay uses a longer health-check `start_period`.

### Bot stops after power loss

Ensure Docker starts on boot (`sudo systemctl enable docker`). Containers use `restart: unless-stopped`.

### Slow or stuck replies

Usually network or OpenRouter latency, not the Pi. Check `OPENROUTER_API_KEY` and home internet.

### SD card corruption

Move to USB SSD and restore from the latest `backups/*.sql.gz` if needed.

## Hardware notes (Pi 4B, 2018)

- **1 GB models**: not recommended; Postgres + Docker will be tight even with swap.
- **Heat**: a small heatsink or fan avoids thermal throttling during the first Docker build.
- **Wi‑Fi vs Ethernet**: Ethernet is more reliable for an always-on bot.
- **Exactly one instance**: never run Bark on the Pi and a VPS at the same time (Telegram long polling + scheduler).

## Quick reference

```bash
# Status
BARK_COMPOSE_PROFILE=pi ./scripts/pi-compose ps

# Logs
BARK_COMPOSE_PROFILE=pi ./scripts/pi-compose logs -f bark

# Restart
BARK_COMPOSE_PROFILE=pi ./scripts/pi-compose restart bark

# Stop everything
BARK_COMPOSE_PROFILE=pi ./scripts/pi-compose down

# Backup
BARK_COMPOSE_PROFILE=pi ./scripts/backup-db.sh

# Manual GHCR update (same as the systemd timer)
./scripts/pi-auto-update.sh
```
