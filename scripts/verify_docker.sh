#!/usr/bin/env bash
# Checks a RUNNING Compose stack from the host: health, connectivity, and data persistence.
#
#   docker compose up -d --build
#   bash scripts/verify_docker.sh              # health + connectivity + create a ticket
#   bash scripts/verify_docker.sh --restart    # also stop/start the stack and re-read the ticket
#
# It creates one real ticket (title "docker verification") in your database; it never deletes
# anything and never runs `down -v`. It needs curl and python3 on the host.
set -u

BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-3000}"
N8N_PORT="${N8N_PORT:-5678}"
BACKEND="http://127.0.0.1:${BACKEND_PORT}"
FAILURES=0

ok()   { printf 'PASS  %s\n' "$1"; }
bad()  { printf 'FAIL  %s\n' "$1"; FAILURES=$((FAILURES + 1)); }
check() { # check "label" command...
  local label="$1"; shift
  if "$@" >/dev/null 2>&1; then ok "$label"; else bad "$label"; fi
}

wait_healthy() { # wait up to ~3 minutes for every service to report healthy
  local i
  for i in $(seq 1 36); do
    if ! docker compose ps --format '{{.Health}}' | grep -qv '^healthy$'; then return 0; fi
    sleep 5
  done
  return 1
}

echo "== 1. Services healthy =="
if wait_healthy; then ok "all services report healthy"; else bad "some service is not healthy (docker compose ps)"; fi
docker compose ps

echo; echo "== 2. Reachable from the host =="
check "backend  GET /health"        curl -fsS "${BACKEND}/health"
check "frontend GET /"              curl -fsS "http://127.0.0.1:${FRONTEND_PORT}/"
check "n8n      GET /healthz"       curl -fsS "http://127.0.0.1:${N8N_PORT}/healthz"

echo; echo "== 3. Container-to-container (what n8n really uses) =="
check "n8n container -> http://backend:8000/health" \
  docker compose exec -T n8n wget -q -O /dev/null http://backend:8000/health

echo; echo "== 4. Create a ticket =="
TICKET_JSON=$(curl -fsS -X POST "${BACKEND}/tickets" -H 'Content-Type: application/json' \
  -d '{"source":"web","requester":"verify@example.com","title":"docker verification","description":"Created by scripts/verify_docker.sh to check persistence."}') || TICKET_JSON=""
TICKET_ID=$(printf '%s' "$TICKET_JSON" | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])' 2>/dev/null || true)
if [ -n "$TICKET_ID" ]; then ok "created ticket id=${TICKET_ID}"; else bad "could not create a ticket"; fi

if [ "${1:-}" = "--restart" ] && [ -n "$TICKET_ID" ]; then
  echo; echo "== 5. Persistence across stop/start (volumes are kept) =="
  docker compose stop
  docker compose start
  if wait_healthy; then ok "healthy again after restart"; else bad "not healthy after restart"; fi
  check "ticket ${TICKET_ID} still exists" curl -fsS "${BACKEND}/tickets/${TICKET_ID}"
  echo "(n8n workflows/credentials persist in the n8n_data volume: check in the editor at http://localhost:${N8N_PORT})"
fi

echo
if [ "$FAILURES" -eq 0 ]; then echo "RESULT: all checks passed"; else echo "RESULT: ${FAILURES} check(s) failed"; fi
exit $((FAILURES > 0))
