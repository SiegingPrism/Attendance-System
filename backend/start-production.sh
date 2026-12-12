#!/bin/sh
set -eu
cd "$(dirname "$0")"
export APP_ENV=production COOKIE_SECURE=1
export CORS_ORIGINS="${CORS_ORIGINS-}"
: "${DATABASE_URL:?Set DATABASE_URL via your secret manager}"
: "${APP_SECRET:?Set APP_SECRET via your secret manager}"
test -s ../dist/index.html || { echo "Build the frontend first" >&2; exit 1; }
python check_database.py
exec python -m uvicorn app.main:app --host "${HOST:-0.0.0.0}" --port "${PORT:-8000}" --no-access-log
