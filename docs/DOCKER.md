# Docker images and GitHub Actions

Bark ships one application image (built from `Dockerfile`). Postgres uses the upstream `pgvector/pgvector:pg16` image and is not built in CI.

## Workflows

| Workflow | Trigger | What it does |
|----------|---------|--------------|
| [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) | PR + push to `main` | `ruff check`, `pytest` |
| [`.github/workflows/docker.yml`](../.github/workflows/docker.yml) | PR (Dockerfile changes), push to `main`, tags `v*`, manual | Multi-arch build (`amd64` + `arm64`) |

### Image registry

Images are published to **GitHub Container Registry**:

```text
ghcr.io/<owner>/<repo>:<tag>
```

Tags on push to `main`:

- `latest`
- `main`
- `sha-<commit>` (short git SHA)

Version tags (`v1.2.3`) also publish `1.2.3` and `1.2`.

Pull requests **build** both architectures to verify the Dockerfile but do **not** push.

## Deploy with a pre-built image

Set `BARK_IMAGE` and start without `--build`:

```bash
export BARK_IMAGE=ghcr.io/OWNER/REPO:main

# VPS
docker compose pull bark
docker compose up -d --no-build

# Pi
BARK_COMPOSE_PROFILE=pi ./scripts/pi-pull.sh
```

Postgres still starts from Docker Hub (`pgvector/pgvector:pg16`).

## Private repositories

GHCR packages from private repos require authentication on the host:

1. Create a GitHub PAT with `read:packages`.
2. Log in on the server:

   ```bash
   echo "$CR_PAT" | docker login ghcr.io -u YOUR_GITHUB_USER --password-stdin
   ```

3. Link the package to your repo under **GitHub → Packages → bark → Package settings** if needed.

## Build locally

```bash
docker build -t bark-local:latest .
# or
docker compose -f docker-compose.yml -f docker-compose.dev.yml build bark
```

## Manual CI run

In GitHub: **Actions → Docker → Run workflow**.
