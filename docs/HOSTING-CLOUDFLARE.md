# Bark on Raspberry Pi + Cloudflare Tunnel

Expose the Bark web PWA over **HTTPS** from your home Pi — no router port forwarding, no separate frontend host. Telegram long polling and the web UI share one Docker stack.

## Architecture

```text
Internet ──► Cloudflare (TLS) ──► cloudflared container ──► bark:8080
                                                                    ├── FastAPI (REST + WebSocket)
                                                                    ├── SvelteKit PWA (static)
                                                                    └── Telegram polling
                                         postgres (Docker network only)
```

- **One origin** — cookies, WebSockets, and the service worker all work without CORS hacks.
- **Free** — Cloudflare Tunnel has no per-tunnel fee on the free plan (domain must be on Cloudflare).
- **Pi stays private** — only outbound connections; no inbound ports on your router.

## Prerequisites

| Item | Notes |
|------|--------|
| Pi 4B (2 GB+) | Same hardware guide as [PI_SETUP.md](../PI_SETUP.md) |
| Domain on Cloudflare | Add your domain and point nameservers to Cloudflare |
| Cloudflare account | Free tier is enough |
| Bark image | Pre-built from GHCR (`BARK_IMAGE` in `.env`) |

## 1. Pi base setup

Follow [PI_SETUP.md](../PI_SETUP.md) through Docker install and `.env` configuration (Telegram + OpenRouter tokens).

Generate web secrets:

```bash
cd /opt/bark
chmod +x scripts/generate-web-secrets.sh
./scripts/generate-web-secrets.sh
```

Add the output to `.env`:

```bash
WEB_SESSION_SECRET=<64-char hex>
WEB_PAIRING_CODE=<8-char hex, uppercase>
```

`WEB_PAIRING_CODE` is the one-time code you enter in the browser to pair your phone/laptop with Bark. Treat it like a password.

Pick a compose profile:

| Pi RAM | Profile | Command prefix |
|--------|---------|----------------|
| 2 GB | `pi-tunnel` | `BARK_COMPOSE_PROFILE=pi-tunnel` |
| 4 GB | `pi-4gb-tunnel` | `BARK_COMPOSE_PROFILE=pi-4gb-tunnel` |

Set in `.env`:

```bash
BARK_COMPOSE_PROFILE=pi-tunnel   # or pi-4gb-tunnel
BARK_IMAGE=ghcr.io/OWNER/REPO:main
```

`docker-compose.yml` already sets `WEB_ENABLED=true`, bundles the built PWA, and enables secure cookies for HTTPS.

## 2. Create a Cloudflare Tunnel

1. Open **[Cloudflare Zero Trust](https://one.dash.cloudflare.com/)** → **Networks** → **Tunnels**.
2. **Create a tunnel** → name it e.g. `bark-pi` → **Save tunnel**.
3. Choose **Docker** as the connector environment.
4. Copy the **tunnel token** (long string starting with `eyJ…`).
5. Add to `/opt/bark/.env`:

   ```bash
   CLOUDFLARE_TUNNEL_TOKEN=eyJhIjoi...
   ```

6. Under **Public Hostname** for this tunnel, add a route:

   | Field | Value |
   |-------|--------|
   | Subdomain | `bark` (or your choice) |
   | Domain | `yourdomain.com` |
   | Type | HTTP |
   | URL | `bark:8080` |

   `bark` is the Docker Compose service name — cloudflared resolves it on the internal network.

7. Optional: enable **WebSockets** (on by default for tunnels).

## 3. Start the stack

```bash
cd /opt/bark
./scripts/pi-auto-update.sh
```

Or manually:

```bash
BARK_COMPOSE_PROFILE=pi-tunnel ./scripts/pi-compose up -d --no-build
```

Verify containers:

```bash
./scripts/pi-compose ps
./scripts/pi-compose logs -f cloudflared bark
```

You should see cloudflared register the tunnel and Bark log `Serving web UI from /app/web/dist`.

## 4. Pair and use the web UI

1. Open `https://bark.yourdomain.com` (your public hostname).
2. Enter your `WEB_PAIRING_CODE` from `.env`.
3. Start chatting — WebSocket streaming and approvals work over the tunnel.

Telegram continues to work in parallel; both surfaces share the same memory and threads.

## 5. Updates

Same as the standard Pi flow — edit `BARK_IMAGE` and run:

```bash
./scripts/pi-auto-update.sh
```

Keep `BARK_COMPOSE_PROFILE=pi-tunnel` (or `pi-4gb-tunnel`) in `.env` so the tunnel container restarts with Bark.

## Security notes

- **Set `WEB_PAIRING_CODE`** — if unset, any non-empty code pairs (dev mode only).
- **Do not commit** `.env`, tunnel tokens, or pairing codes.
- **One Bark instance** — never run the same bot on Pi and a VPS simultaneously.
- Port `8080` is still published on the Pi host for LAN access; remove `ports:` under `bark` in a local override if you want tunnel-only access.
- Cloudflare Access (optional) can add an extra login gate in front of the tunnel.

## Optional: push notifications

Generate VAPID keys and add to `.env`:

```bash
npx web-push generate-vapid-keys
```

```bash
WEB_PUSH_VAPID_PUBLIC_KEY=...
WEB_PUSH_VAPID_PRIVATE_KEY=...
WEB_PUSH_VAPID_CLAIMS_EMAIL=mailto:you@example.com
```

## Troubleshooting

### `Set CLOUDFLARE_TUNNEL_TOKEN in .env`

You started with a `*-tunnel` profile but the token is missing. Create the tunnel in Zero Trust and paste the token.

### Tunnel connected but 502 / connection refused

- Check the public hostname URL is `http://bark:8080` (not `localhost`).
- `docker compose logs bark` — is FastAPI listening on `0.0.0.0:8080`?
- `docker compose ps` — is `bark` healthy?

### WebSocket disconnects

Confirm WebSockets are enabled on the tunnel route. Cloudflare supports them by default; avoid caching rules on `/ws`.

### Pairing fails

- Verify `WEB_PAIRING_CODE` in `.env` matches what you type (case-insensitive).
- After changing secrets, restart: `./scripts/pi-compose restart bark`.

### OOM on 2 GB Pi

Use `pi-tunnel` (not `pi-4gb-tunnel`). cloudflared is capped at 64 MB. Ensure 1 GB swap is enabled (see PI_SETUP.md).

## Related docs

- [PI_SETUP.md](../PI_SETUP.md) — Pi hardware, GHCR auth, backups
- [docs/HOSTING-PI.md](HOSTING-PI.md) — extended Pi operations
- [web/pwabuilder/README.md](../web/pwabuilder/README.md) — Android TWA packaging (needs this HTTPS origin)
