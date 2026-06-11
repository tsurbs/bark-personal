#!/bin/sh
# Backup Postgres from the running docker-compose stack.
# Usage: ./scripts/backup-db.sh [output-dir]
# Cron example (daily at 3am): 0 3 * * * cd /opt/bark && ./scripts/backup-db.sh >> /var/log/bark-backup.log 2>&1

set -e

ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
. "$ROOT/scripts/compose-env.sh"
OUT_DIR="${1:-$ROOT/backups}"
STAMP="$(date -u +%Y%m%d-%H%M%S)"
FILE="$OUT_DIR/bark-$STAMP.sql.gz"

mkdir -p "$OUT_DIR"
cd "$ROOT"

# BARK_COMPOSE_PROFILE: dev (default), pi, pi-4gb, prod
# shellcheck disable=SC2046
docker compose $(compose_files) exec -T postgres pg_dump -U bark -d bark | gzip > "$FILE"
echo "Wrote $FILE"

# Keep the 14 most recent backups.
ls -1t "$OUT_DIR"/bark-*.sql.gz 2>/dev/null | tail -n +15 | while IFS= read -r old; do
  rm -f "$old"
done
