# Bark on Raspberry Pi — setup guide

Run Bark on a Pi 4B using a **pre-built image from GitHub Container Registry (GHCR)**. No local compile, no Python/`uv` on the Pi.

The bot uses Telegram **long polling** (outbound HTTPS only). You do **not** need port forwarding, a public IP, or a reverse proxy.

---

## What you need


| Item         | Notes                                                                   |
| ------------ | ----------------------------------------------------------------------- |
| **Hardware** | Raspberry Pi 4 Model B — 2 GB RAM minimum, 4 GB recommended             |
| **Storage**  | USB SSD (strongly recommended). Avoid long-term Postgres on an SD card. |
| **OS**       | Raspberry Pi OS Lite **64-bit** (Bookworm or newer)                     |
| **Network**  | Stable home internet with outbound HTTPS                                |
| **Power**    | Official 3 A USB-C supply; a small UPS helps against reminder gaps      |
| **Accounts** | Telegram bot token, OpenRouter API key                                  |


**How this deploy works:** you clone the repo once for **Docker Compose files, scripts, and `.env`** — not to build the app. The application (code, dependencies, migrations) lives inside the GHCR image.

---

## 1. Flash and boot the Pi

1. Install [Raspberry Pi Imager](https://www.raspberrypi.com/software/).
2. Flash **Raspberry Pi OS Lite (64-bit)** to your USB SSD.
3. In Imager **advanced options**: enable SSH, set hostname (e.g. `bark-pi`), user, and password.
4. Boot from USB ([USB mass-storage boot guide](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#usb-mass-storage-boot)).
5. SSH in: `ssh youruser@bark-pi.local` (or the Pi’s IP).

### System updates

```bash
sudo apt update && sudo apt full-upgrade -y
sudo reboot
```

### Swap (important on 2 GB boards)

Add 1 GB swap so Docker pulls and Postgres migrations do not run out of memory:

```bash
sudo dphys-swapfile swapoff
sudo sed -i 's/CONF_SWAPSIZE=.*/CONF_SWAPSIZE=1024/' /etc/dphys-swapfile
sudo dphys-swapfile setup
sudo dphys-swapfile swapon
```

### Install Docker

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

---

## 2. Clone Bark (config only)

Clone gives you compose overlays, helper scripts, and `.env.example`. You will **not** build from source.

```bash
sudo mkdir -p /opt/bark
sudo chown "$USER:$USER" /opt/bark
git clone https://github.com/tsurbs/bark-personal.git /opt/bark
cd /opt/bark
chmod +x scripts/pi-setup.sh scripts/pi-compose scripts/pi-pull.sh scripts/pi-auto-update.sh scripts/backup-db.sh
./scripts/pi-setup.sh
```

`pi-setup.sh` checks Docker, RAM, swap, creates `.env` from the template, and picks `pi` vs `pi-4gb` based on memory.

---

## 3. Configure `.env`

```bash
nano /opt/bark/.env
```

### Required


| Variable             | Description                               |
| -------------------- | ----------------------------------------- |
| `TELEGRAM_BOT_TOKEN` | From [@BotFather](https://t.me/BotFather) |
| `OWNER_TELEGRAM_ID`  | Your numeric Telegram user ID             |
| `OPENROUTER_API_KEY` | From [OpenRouter](https://openrouter.ai/) |


### Image and compose profile

Add these lines (adjust tag and profile for your board):

```bash
# Pre-built arm64 image from GitHub Actions (no local build)
BARK_IMAGE=ghcr.io/tsurbs/bark-personal:sha-bdfdd72

# 2 GB Pi 4B:
BARK_COMPOSE_PROFILE=pi

# 4 GB Pi 4B — use this instead of pi:
# BARK_COMPOSE_PROFILE=pi-4gb
```

**Image tags** (published on every push to `main`):


| Tag            | Meaning                                          |
| -------------- | ------------------------------------------------ |
| `sha-<commit>` | Pinned to a specific commit (e.g. `sha-bdfdd72`) |
| `main`         | Latest build from `main`                         |
| `latest`       | Same as `main`                                   |


See [docs/DOCKER.md](docs/DOCKER.md) for the full tagging scheme.

### Strongly recommended

```bash
LOGFIRE_TOKEN=your_logfire_token
```

Set up an alert in Logfire if logs stop — the main failure mode is the process dying silently.

### Do not change for Docker deploys

Leave `DATABASE_URL` as-is in `.env`. `docker-compose.yml` overrides it inside the container to point at the `postgres` service:

```text
postgresql+asyncpg://bark:bark@postgres:5432/bark
```

### Optional integrations

Set as needed: `FIRECRAWL_API_KEY`, `NOTION_API_KEY`, `GITHUB_TOKEN`, `GOOGLE_CREDENTIALS_PATH`, `MCP_CONFIG_PATH`, `DIGEST_CRON`, S3 vars. See [.env.example](.env.example).

---

## 4. Log in to GHCR (required for private packages)

`ghcr.io/tsurbs/bark-personal` is **private** — the Pi must authenticate before `docker pull`.

### Create a token (classic PAT — most reliable)

Fine-grained tokens can work, but classic PATs are simpler for GHCR on a home server.

1. Open **[GitHub → Settings → Developer settings → Personal access tokens → Tokens (classic)](https://github.com/settings/tokens)**.
2. **Generate new token (classic)**.
3. Scopes — enable **both**:
  - `read:packages` — pull container images
  - `repo` — required when the package is tied to a **private** repository (yours is)
4. Generate and **copy the token once** (you will not see it again).

Direct link with scopes pre-selected:

```text
https://github.com/settings/tokens/new?scopes=read:packages,repo&description=bark-pi-ghcr
```

### Log in on the Pi

Use your **GitHub username** (`tsurbs`), not your email and not the repo name.

```bash
# Clear any bad cached credentials first
docker logout ghcr.io 2>/dev/null || true

# Paste token when prompted (not echoed). Leading space keeps it out of shell history:
read -s CR_PAT && echo "$CR_PAT" | docker login ghcr.io -u tsurbs --password-stdin
unset CR_PAT
```

Or export then login (check the variable is non-empty):

```bash
export CR_PAT='ghp_xxxxxxxxxxxx'   # your classic PAT
[ -n "$CR_PAT" ] || { echo "CR_PAT is empty"; exit 1; }
echo "$CR_PAT" | docker login ghcr.io -u tsurbs --password-stdin
unset CR_PAT
```

Success looks like:

```text
Login Succeeded
```

Verify pull:

```bash
docker pull ghcr.io/tsurbs/bark-personal:sha-bdfdd72
```

Credentials are stored in `~/.docker/config.json` and survive reboots.

### Make the package public (optional — skip login entirely)

If this is a personal project and you do not need a private image:

1. GitHub → **Your profile → Packages** → `bark-personal`
2. **Package settings** → **Change visibility** → **Public**

Then skip `docker login` and pull directly. The repo can stay private; only the package visibility changes.

---

## 5. Pull the image and start

### Option A — recommended (`pi-auto-update.sh`)

Reads `BARK_IMAGE` and `BARK_COMPOSE_PROFILE` from `.env`:

```bash
cd /opt/bark
./scripts/pi-auto-update.sh
```

This pulls `ghcr.io/tsurbs/bark-personal:sha-bdfdd72` (or whatever you set) and starts the stack with `--no-build`.

### Option B — explicit pull script

`pi-pull.sh` requires `BARK_IMAGE` in the shell environment:

```bash
cd /opt/bark
export BARK_IMAGE=ghcr.io/tsurbs/bark-personal:sha-bdfdd72
BARK_COMPOSE_PROFILE=pi ./scripts/pi-pull.sh
```

One-liner:

```bash
BARK_IMAGE=ghcr.io/tsurbs/bark-personal:sha-bdfdd72 BARK_COMPOSE_PROFILE=pi ./scripts/pi-pull.sh
```

### Option C — manual `docker` commands

```bash
cd /opt/bark
docker pull ghcr.io/tsurbs/bark-personal:sha-bdfdd72
BARK_IMAGE=ghcr.io/tsurbs/bark-personal:sha-bdfdd72 \
  docker compose -f docker-compose.yml -f docker-compose.pi.yml up -d --no-build
```

Use `-f docker-compose.pi-4gb.yml` as a third file on 4 GB boards (see [Compose profiles](#compose-profiles)).

### What starts


| Container  | Image                                 | Role                     |
| ---------- | ------------------------------------- | ------------------------ |
| `postgres` | `pgvector/pgvector:pg16` (Docker Hub) | Database + vector search |
| `bark`     | Your `BARK_IMAGE` (GHCR)              | Telegram bot             |


On first start, the `bark` container runs **Alembic migrations** automatically, then starts polling Telegram.

Postgres is **not** exposed on the host — only the `bark` container talks to it over the Docker network.

---

## 6. Verify

```bash
cd /opt/bark
./scripts/pi-compose ps
./scripts/pi-compose logs -f bark
```

You should see:

```text
Running database migrations...
Starting Bark...
Bark is polling
```

Send a message to your Telegram bot. If it replies, you are done.

---

## Compose profiles


| Profile  | Files                                          | Use when                |
| -------- | ---------------------------------------------- | ----------------------- |
| `pi`     | `docker-compose.yml` + `docker-compose.pi.yml` | Pi 4B with **2 GB** RAM |
| `pi-4gb` | above + `docker-compose.pi-4gb.yml`            | Pi 4B with **4 GB** RAM |


Set `BARK_COMPOSE_PROFILE` in `.env` or export it before running scripts.

Helper script (always uses the Pi overlays):

```bash
BARK_COMPOSE_PROFILE=pi ./scripts/pi-compose <command>
```

---

## 7. Day-to-day commands

All commands assume `cd /opt/bark` and the same `BARK_COMPOSE_PROFILE` you used at install.

```bash
# Status
./scripts/pi-compose ps

# Live logs
./scripts/pi-compose logs -f bark

# Restart the bot
./scripts/pi-compose restart bark

# Stop everything
./scripts/pi-compose down

# Start again (no rebuild)
./scripts/pi-auto-update.sh
```

---

## 8. Backups

```bash
cd /opt/bark
BARK_COMPOSE_PROFILE=pi ./scripts/backup-db.sh
```

Output: `backups/bark-YYYYMMDD-HHMMSS.sql.gz` (last 14 kept).

Daily cron at 03:00 UTC:

```cron
0 3 * * * cd /opt/bark && BARK_COMPOSE_PROFILE=pi ./scripts/backup-db.sh >> /var/log/bark-backup.log 2>&1
```

Copy backups off the Pi periodically (another machine, S3, etc.).

---

## 9. Updates

### Pin a specific commit (manual)

Edit `.env`:

```bash
BARK_IMAGE=ghcr.io/tsurbs/bark-personal:sha-NEW_SHA
```

Then:

```bash
cd /opt/bark
./scripts/pi-auto-update.sh
```

Migrations run automatically on container start.

### Track `main` automatically

Set in `.env`:

```bash
BARK_IMAGE=ghcr.io/tsurbs/bark-personal:main
BARK_COMPOSE_PROFILE=pi
```

Install the systemd timer (runs daily ~04:00 UTC with jitter):

```bash
sudo cp /opt/bark/scripts/systemd/bark-auto-update.{service,timer} /etc/systemd/system/
```

Edit the service if your user or path is not `bark` / `/opt/bark`:

```bash
sudo nano /etc/systemd/system/bark-auto-update.service
```

Set `User`, `Group`, `WorkingDirectory`, and `EnvironmentFile` to match your setup.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now bark-auto-update.timer
```

Test once:

```bash
sudo systemctl start bark-auto-update.service
journalctl -u bark-auto-update.service -n 50
```

**Cron alternative:**

```cron
0 4 * * * cd /opt/bark && ./scripts/pi-auto-update.sh >> /var/log/bark-update.log 2>&1
```

---

## 10. Remote admin (optional)

Bark does not need inbound internet access. For SSH from outside your home, use [Tailscale](https://tailscale.com/) instead of port forwarding:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

SSH to the Pi’s Tailscale IP. No router changes required.

---

## 11. Optional integrations

Add volume mounts under `bark.volumes` in `docker-compose.yml` (or a local override file):

```yaml
    volumes:
      - bark_workspace:/app/workspace
      - ./google-credentials.json:/app/secrets/google-credentials.json:ro
      - ./mcp.json:/app/mcp.json:ro
```

Set matching paths in `.env`:

```bash
GOOGLE_CREDENTIALS_PATH=/app/secrets/google-credentials.json
MCP_CONFIG_PATH=/app/mcp.json
```

**Shell tool:** commands run **on the Pi**. Useful for home automation; treat Telegram approvals seriously.

---

## 12. Troubleshooting

### `BARK_IMAGE is not set`

Add `BARK_IMAGE=...` to `.env` and run `./scripts/pi-auto-update.sh`, or export `BARK_IMAGE` before `./scripts/pi-pull.sh`.

### `denied: denied` on `docker login` (or `unauthorized` on pull)

The registry rejected your credentials. Work through these in order:


| Check                       | Fix                                                                                                                  |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| **Empty `CR_PAT`**          | `echo "$CR_PAT" | wc -c` should be > 1. If you never exported it, use `read -s CR_PAT` (see §4).                     |
| **Wrong username**          | Must be GitHub login (`tsurbs`), not email, not `YOUR_GITHUB_USER` literally.                                        |
| **Missing `repo` scope**    | Private repo packages need classic PAT with `read:packages` **and** `repo`.                                          |
| **Fine-grained PAT**        | Needs **Packages: Read** and access to the `bark-personal` repository. Prefer a classic PAT instead.                 |
| **Expired / revoked token** | Create a new PAT and log in again.                                                                                   |
| **Stale credentials**       | `docker logout ghcr.io` then log in again.                                                                           |
| **Org + SAML SSO**          | N/A for personal `tsurbs/`* packages. For org packages: authorize the PAT under **Configure SSO** on the token page. |


Quick diagnostic:

```bash
docker logout ghcr.io
read -s CR_PAT && echo "$CR_PAT" | docker login ghcr.io -u tsurbs --password-stdin && \
  docker pull ghcr.io/tsurbs/bark-personal:sha-bdfdd72
unset CR_PAT
```

If login succeeds but pull says `not found`, the tag may not exist — check **Packages** on GitHub for available tags (`main`, `sha-…`).

### `Bark is polling` never appears

```bash
./scripts/pi-compose ps
./scripts/pi-compose logs postgres
./scripts/pi-compose logs bark
```

Postgres on a Pi can take longer to become ready; the Pi overlay uses a longer health-check `start_period`.

### Out of memory

- Confirm 1 GB swap is enabled on 2 GB boards.
- Use `BARK_COMPOSE_PROFILE=pi`, not `pi-4gb`, on 2 GB hardware.
- Close other services during the first pull.

### Bot stops after power loss

```bash
sudo systemctl enable docker
```

Containers use `restart: unless-stopped`.

### Slow replies

Usually network or OpenRouter latency, not the Pi. Check `OPENROUTER_API_KEY` and home internet.

### SD card corruption

Move to USB SSD and restore from the latest `backups/*.sql.gz` if needed.

### Two instances running

Run Bark in **exactly one place** (Pi **or** VPS, not both). Telegram long polling and the reminder scheduler conflict if two copies are up.

---

## 13. Minimal deploy without `git clone`

You only need compose files and `.env` on disk — not the full source tree. Clone is still the easiest way to get them.

Bare minimum files:

- `docker-compose.yml`
- `docker-compose.pi.yml` (and `docker-compose.pi-4gb.yml` on 4 GB)
- `.env`
- `scripts/compose-env.sh` (if using helper scripts)

Then:

```bash
docker pull ghcr.io/tsurbs/bark-personal:sha-bdfdd72
BARK_IMAGE=ghcr.io/tsurbs/bark-personal:sha-bdfdd72 \
  docker compose -f docker-compose.yml -f docker-compose.pi.yml up -d --no-build
```

---

## Quick reference

```bash
# First-time (after .env is configured)
cd /opt/bark && ./scripts/pi-auto-update.sh

# Logs
./scripts/pi-compose logs -f bark

# Backup
BARK_COMPOSE_PROFILE=pi ./scripts/backup-db.sh

# Update to a new image tag
# 1. Edit BARK_IMAGE in .env
# 2. ./scripts/pi-auto-update.sh
```

---

## Related docs

- [docs/HOSTING-PI.md](docs/HOSTING-PI.md) — extended Pi notes (hardware, monitoring, build-on-Pi fallback)
- [docs/HOSTING-CLOUDFLARE.md](docs/HOSTING-CLOUDFLARE.md) — web PWA over HTTPS via Cloudflare Tunnel
- [docs/DOCKER.md](docs/DOCKER.md) — CI image tags and GHCR auth
- [README.md](README.md) — project overview and local dev

