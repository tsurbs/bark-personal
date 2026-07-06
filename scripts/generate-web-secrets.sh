#!/bin/sh
# Print web auth secrets for .env (pairing code + session signing key).
set -e

if ! command -v openssl >/dev/null 2>&1; then
  echo "openssl is required" >&2
  exit 1
fi

printf '# Add these to .env for production web access\n'
printf 'WEB_SESSION_SECRET=%s\n' "$(openssl rand -hex 32)"
printf 'WEB_PAIRING_CODE=%s\n' "$(openssl rand -hex 8 | tr '[:lower:]' '[:upper:]')"
