#!/bin/sh
# Starts the API and the web app together and stops both on Ctrl-C.
# Usage: src/api/run-demo.sh start|dev   (called by `make demo` / `make dev`)
set -eu

MODE="${1:-start}"
API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-3000}"
DATASET="${DATASET:-danger}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

# Optional local settings (for example a model key). The file is never committed.
if [ -f .env ]; then
  set -a
  . ./.env
  set +a
fi

for port in "$API_PORT" "$WEB_PORT"; do
  if lsof -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Port $port is already in use. Stop whatever is on it, or run: make demo API_PORT=8001 WEB_PORT=3001" >&2
    exit 1
  fi
done

DEMO_DATASET="$DATASET" .venv/bin/uvicorn src.api.main:app --port "$API_PORT" --log-level warning &
API_PID=$!
trap 'kill "$API_PID" 2>/dev/null || true' EXIT INT TERM

tries=0
until curl -sf "http://localhost:$API_PORT/health" >/dev/null 2>&1; do
  tries=$((tries + 1))
  if [ "$tries" -gt 50 ] || ! kill -0 "$API_PID" 2>/dev/null; then
    echo "The API did not start. Run 'make api' to see why." >&2
    exit 1
  fi
  sleep 0.2
done

echo ""
echo "  API   http://localhost:$API_PORT   (dataset: $DATASET)"
echo "  App   http://localhost:$WEB_PORT/dashboard"
echo "  Ctrl-C stops both."
echo ""

cd web
if [ "$MODE" = "dev" ]; then
  API_URL="http://localhost:$API_PORT" npx next dev -p "$WEB_PORT"
else
  API_URL="http://localhost:$API_PORT" npx next start -p "$WEB_PORT"
fi
