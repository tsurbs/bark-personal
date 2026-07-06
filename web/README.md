# Bark Web (SvelteKit PWA)

Personal command surface and artifact viewer for Bark.

## Development

```bash
cd web
npm install
npm run dev
```

Vite proxies API and WebSocket traffic to the FastAPI backend at `http://localhost:8080`:

| Path | Backend |
|------|---------|
| `/ws` | WebSocket |
| `/threads`, `/upload`, `/auth`, `/push`, `/files`, `/approval` | REST |

Start the backend separately:

```bash
uv run python -m bark.web
```

Open [http://localhost:5173](http://localhost:5173).

## Build

```bash
npm run build
npm run preview
```

## PWA audit

```bash
npm run lighthouse:pwa
```

## Layout

- **Threads sidebar** (240px) — list, switch, new thread
- **Chat rail** (400px) — composer, streaming, tool status, connection pill
- **Content stage** (flex) — markdown, code (shiki), mermaid; mobile full-screen sheet

## Android (Play Store)

See [pwabuilder/README.md](./pwabuilder/README.md) for TWA packaging and `assetlinks.json`.
