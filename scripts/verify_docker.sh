#!/usr/bin/env bash
# Checks a RUNNING Compose stack from the host: health, connectivity, and data persistence.
#
#   docker compose up -d --build
#   bash scripts/verify_docker.sh              # health + connectivity + create a ticket
#   bash scripts/verify_docker.sh --restart    # also stop/start the stack and re-read the ticket
#
# Every endpoint but /health needs a signed-in user, so give it the credentials of one:
#   VERIFY_USERNAME=... VERIFY_PASSWORD=... bash scripts/verify_docker.sh
# (create the account first: docker compose run --rm backend python -m scripts.manage_users create ...)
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

wait_healthy() { # wait up to ~3 minutes for the four long-running services to report healthy
  # (the one-shot `migrate` service has exited by then, so it is not part of this check)
  local i svc cid state all
  for i in $(seq 1 36); do
    all=1
    for svc in database backend frontend n8n; do
      cid="$(docker compose ps -q "$svc" 2>/dev/null)"
      state="$([ -n "$cid" ] && docker inspect --format '{{.State.Health.Status}}' "$cid" 2>/dev/null || true)"
      [ "$state" = "healthy" ] || { all=0; break; }
    done
    [ "$all" = 1 ] && return 0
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

echo; echo "== 4. Sign in and create a ticket =="
JAR="$(mktemp)"; trap 'rm -f "$JAR"' EXIT
CSRF=""
if [ -z "${VERIFY_USERNAME:-}" ] || [ -z "${VERIFY_PASSWORD:-}" ]; then
  bad "VERIFY_USERNAME and VERIFY_PASSWORD are not set (every endpoint but /health needs a signed-in user)"
else
  LOGIN_BODY=$(python3 -c 'import json,os; print(json.dumps({"username":os.environ["VERIFY_USERNAME"],"password":os.environ["VERIFY_PASSWORD"]}))')
  LOGIN_JSON=$(curl -fsS -c "$JAR" -X POST "${BACKEND}/auth/login" -H 'Content-Type: application/json' -d "$LOGIN_BODY") || LOGIN_JSON=""
  CSRF=$(printf '%s' "$LOGIN_JSON" | python3 -c 'import sys,json; print(json.load(sys.stdin)["csrf_token"])' 2>/dev/null || true)
  if [ -n "$CSRF" ]; then ok "signed in"; else bad "could not sign in"; fi
fi
auth_curl() { curl -fsS -b "$JAR" -H "X-CSRF-Token: ${CSRF}" "$@"; }
check "an anonymous request is refused (401)" bash -c "[ \"\$(curl -s -o /dev/null -w '%{http_code}' ${BACKEND}/tickets)\" = 401 ]"
TICKET_JSON=$([ -n "$CSRF" ] && auth_curl -X POST "${BACKEND}/tickets" -H 'Content-Type: application/json' \
  -d '{"source":"web","requester":"verify@example.com","title":"docker verification","description":"Created by scripts/verify_docker.sh to check persistence."}') || TICKET_JSON=""
TICKET_ID=$(printf '%s' "$TICKET_JSON" | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])' 2>/dev/null || true)
if [ -n "$TICKET_ID" ]; then ok "created ticket id=${TICKET_ID}"; else bad "could not create a ticket"; fi

if [ "${1:-}" = "--restart" ] && [ -n "$TICKET_ID" ]; then
  echo; echo "== 5. Persistence across stop/start (volumes are kept) =="
  docker compose stop
  docker compose start
  if wait_healthy; then ok "healthy again after restart"; else bad "not healthy after restart"; fi
  # the stop/start ended nothing: the session lives in the database, so the same cookie still works
  check "ticket ${TICKET_ID} still exists (same session)" auth_curl "${BACKEND}/tickets/${TICKET_ID}"
  echo "(n8n workflows/credentials persist in the n8n_data volume: check in the editor at http://localhost:${N8N_PORT})"
fi

echo
if [ "$FAILURES" -eq 0 ]; then echo "RESULT: all checks passed"; else echo "RESULT: ${FAILURES} check(s) failed"; fi
exit $((FAILURES > 0))
