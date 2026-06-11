#!/bin/sh
set -e

echo "Running database migrations..."
attempt=1
while ! alembic upgrade head; do
  if [ "$attempt" -ge 10 ]; then
    echo "Migrations failed after 10 attempts" >&2
    exit 1
  fi
  echo "Database not ready, retrying in 2s... (attempt $attempt/10)"
  attempt=$((attempt + 1))
  sleep 2
done

echo "Starting Bark..."
exec python -m bark
