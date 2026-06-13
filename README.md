# Bark

A personal AI assistant on Telegram. One Pydantic AI agent, Postgres + pgvector memory, and APScheduler for reminders.

Re-architected from BarkPack: Telegram-first, no Slack/web dashboard, typed tools, streaming replies, and approval-gated destructive actions.

## Quick start (local dev)

### CLI (recommended for local testing)

Full Telegram parity: memory, history, streaming, approvals, reminders, MCP tools, `/image`, `/voice`, `/file`.

```bash
cp .env.example .env   # TELEGRAM_BOT_TOKEN, OWNER_TELEGRAM_ID, OPENROUTER_API_KEY, DATABASE_URL
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d postgres
uv sync
uv run alembic upgrade head
uv run bark-cli chat
```

One-shot: `uv run bark-cli ask "remind me in 5 minutes to stretch"`

### Telegram bot

```bash
# same .env + postgres setup as above
uv run python -m bark
```

## Production (Raspberry Pi 4B)

Bark uses Telegram long polling — **no port forwarding or public IP required**. A Pi 4B (2 GB minimum, 4 GB recommended) with USB SSD and 64-bit Raspberry Pi OS works well.

```bash
git clone <repo> /opt/bark && cd /opt/bark
chmod +x scripts/pi-setup.sh scripts/pi-compose scripts/backup-db.sh
./scripts/pi-setup.sh
# edit .env, then:
BARK_COMPOSE_PROFILE=pi ./scripts/pi-compose up -d --build   # 2 GB
# BARK_COMPOSE_PROFILE=pi-4gb ./scripts/pi-compose up -d --build   # 4 GB
```

Full walkthrough (OS prep, swap, Docker, backups, Tailscale, troubleshooting):
**[docs/HOSTING-PI.md](docs/HOSTING-PI.md)**

## Production (VPS + Docker)

Bark uses Telegram long polling and APScheduler — run **exactly one instance**, always on (no autoscaling, no scale-to-zero).

1. Provision a small Linux VPS (2 vCPU / 2–4 GB RAM is plenty) with Docker and Docker Compose.
2. Clone this repo on the server, e.g. `/opt/bark`.
3. Create `.env` from the template and fill in required secrets:

   ```bash
   cp .env.example .env
   ```

   Required: `TELEGRAM_BOT_TOKEN`, `OWNER_TELEGRAM_ID`, `OPENROUTER_API_KEY`.  
   `DATABASE_URL` is set automatically by `docker-compose.yml` — do not point it at localhost inside the container.

4. Build and start (or pull a CI-built image — see [docs/DOCKER.md](docs/DOCKER.md)):

   ```bash
   docker compose up -d --build
   # or: export BARK_IMAGE=ghcr.io/OWNER/REPO:main && docker compose pull bark && docker compose up -d --no-build
   ```

   The container runs migrations on startup, then starts the bot.

5. Verify: `docker compose logs -f bark` — you should see `Bark is polling`.

6. **Backups** (recommended):

   ```bash
   chmod +x scripts/backup-db.sh
   ./scripts/backup-db.sh
   ```

   Schedule daily, e.g. cron at 3:00 UTC (`BARK_COMPOSE_PROFILE=prod` on a VPS, `pi` on a Pi):

   ```cron
   0 3 * * * cd /opt/bark && BARK_COMPOSE_PROFILE=prod ./scripts/backup-db.sh >> /var/log/bark-backup.log 2>&1
   ```

7. **Updates**: `git pull && docker compose up -d --build` (VPS). On a Pi with GHCR: set `BARK_IMAGE` in `.env` and enable the systemd timer in [docs/HOSTING-PI.md](docs/HOSTING-PI.md) §5.

Optional mounts (add under `bark.volumes` in `docker-compose.yml`):

- Google OAuth: `./google-credentials.json:/app/secrets/google-credentials.json:ro` and set `GOOGLE_CREDENTIALS_PATH=/app/secrets/google-credentials.json`
- MCP config: `./mcp.json:/app/mcp.json:ro` and set `MCP_CONFIG_PATH=/app/mcp.json`

Set `LOGFIRE_TOKEN` in `.env` and configure an alert if logs stop arriving — the main failure mode is the process dying silently.

## Project layout

```
src/bark/
  agent/       # Pydantic AI agent + prompts
  telegram/    # aiogram bot, streaming, approval flow
  tools/       # Typed tool functions (web, google, github, shell, …)
  memory/      # History, compaction, embeddings
  db/          # SQLAlchemy models + sessions
  scheduler.py # Reminders + optional digest
```

## Commands

| Command | Purpose |
|---------|---------|
| `uv run bark-cli chat` | Interactive local CLI (Telegram parity) |
| `uv run bark-cli ask "…"` | Single message, full pipeline |
| `uv run python -m bark` | Start the Telegram bot |
| `uv run python -m bark.agent.core "…"` | Legacy entry → same pipeline as `bark-cli ask` |
| `uv run alembic upgrade head` | Apply migrations |
| `uv run pytest` | Run tests |

## Optional integrations

Set keys in `.env` as needed: `TAVILY_API_KEY`, `FIRECRAWL_API_KEY`, `NOTION_API_KEY`, `GITHUB_TOKEN`, Google vars (`GOOGLE_CREDENTIALS_PATH` or `GOOGLE_CLIENT_*`), S3 vars, `MCP_CONFIG_PATH`, `DIGEST_CRON`. See [docs/GOOGLE.md](docs/GOOGLE.md) for Workspace setup.

### Browser use

For interactive web tasks (logins, forms, JS-heavy apps), Bark can drive a headless Chromium instance via CDP. The browserless container is **opt-in** — it does not start with a normal `docker compose up`:

```bash
docker compose --profile browser up -d
```

Set `BROWSER_CDP_URL=ws://browserless:3000` in `.env` (same Docker network; no host port needed). Load the `browse` skill with `read_skill` for the full workflow.

Not recommended on the Raspberry Pi — the browserless service needs ~768 MB RAM on top of Postgres and Bark, which exceeds the Pi tuning targets in [docs/HOSTING-PI.md](docs/HOSTING-PI.md).

## CI and container images

GitHub Actions runs tests on every PR and builds multi-arch (`amd64`, `arm64`) images to `ghcr.io` on push to `main`. See [docs/DOCKER.md](docs/DOCKER.md).

See [AGENTS.md](AGENTS.md) for contributor rules.
