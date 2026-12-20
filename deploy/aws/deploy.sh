#!/usr/bin/env bash
# Deploys one release on the instance. Run as root by AWS Systems Manager Run Command (never by hand
# unless you are recovering). Usage: deploy.sh RELEASE_ID
#
#   backup -> fetch secrets -> pull images -> start -> health + smoke test -> record the release
#   If anything fails after the new release started, the previous release is started again, and this
#   script still exits NON-ZERO, so a failed deployment is never reported as a success.
set -Eeuo pipefail

RELEASE="${1:-}"
[[ "$RELEASE" =~ ^[A-Za-z0-9._-]{1,64}$ ]] || { echo "ERROR: invalid release id" >&2; exit 2; }
APP="${ITSM_APP_DIR:-/opt/itsm}"   # overridable only so the control flow can be tested
# shellcheck disable=SC1091
source "${ITSM_INSTANCE_ENV:-/etc/itsm/instance.env}"

NEW_DIR="$APP/releases/$RELEASE"
[ -f "$NEW_DIR/compose.yaml" ] || { echo "ERROR: release bundle missing at $NEW_DIR" >&2; exit 2; }
PREVIOUS="$(cat "$APP/current-release" 2>/dev/null || true)"

log() { printf '%s deploy[%s] %s\n' "$(date -u +%FT%TZ)" "$RELEASE" "$*" | tee -a "$APP/deploy.log"; }

write_env() {
  # SecureString values are read with the instance role and written to a root-only file; never printed.
  umask 077
  aws ssm get-parameters-by-path --region "$AWS_REGION" --path "/$PROJECT/" --with-decryption \
    --query 'Parameters[].[Name,Value]' --output text \
    | awk -F'\t' '{n=$1; sub(".*/","",n); print n "=" $2}' > "$APP/.env.new"
  printf 'AWS_REGION=%s\nECR_REGISTRY=%s\n' "$AWS_REGION" "$ECR_REGISTRY" >> "$APP/.env.new"
  mv "$APP/.env.new" "$APP/.env"
}

compose() { # compose RELEASE_DIR IMAGE_TAG args...
  local dir="$1" tag="$2"; shift 2
  IMAGE_TAG="$tag" docker compose --project-directory "$dir" \
    -f "$dir/compose.yaml" -f "$dir/deploy/aws/compose.aws.yaml" --env-file "$APP/.env" "$@"
}

# Waits until the four long-running services report healthy. Polled with `docker inspect` rather than `up --wait`,
# which can treat the finished one-shot `migrate` container as a failure on some Compose versions.
wait_healthy() { # wait_healthy RELEASE_DIR RELEASE_ID
  local i svc cid state all
  for i in $(seq 1 "${ITSM_HEALTH_TRIES:-60}"); do   # about 5 minutes by default; overridable only so the logic can be tested
    all=1
    for svc in database backend frontend n8n; do
      cid="$(compose "$1" "$2" ps -q "$svc" 2>/dev/null)"
      state="$([ -n "$cid" ] && docker inspect --format '{{.State.Health.Status}}' "$cid" 2>/dev/null || true)"
      [ "$state" = "healthy" ] || { all=0; break; }
    done
    [ "$all" = 1 ] && return 0
    sleep "${ITSM_HEALTH_SLEEP:-5}"
  done
  return 1
}

# NOTE: this function is called from an `if`, where bash IGNORES `set -e`. Every step therefore ends in
# `|| return 1`; without that, an early failure (for example a missing secret) could be hidden by a later
# command succeeding, and a failed deployment would be reported as a success.
start_release() { # start_release RELEASE_DIR RELEASE_ID
  compose "$1" "$2" config --quiet || return 1           # fails loudly if a required secret is missing
  compose "$1" "$2" pull || return 1
  # The one-shot `migrate` service runs first (the backend depends on it): if the migration fails, `up` fails here
  # and the previous release is restored, with the database exactly as the failed migration left it (it is transactional).
  compose "$1" "$2" up -d --no-build || return 1
  wait_healthy "$1" "$2" || return 1
  curl -fsS --max-time 10 http://127.0.0.1:8000/health >/dev/null || return 1
  curl -fsS --max-time 10 http://127.0.0.1:3000/ >/dev/null || return 1
  curl -fsS --max-time 10 http://127.0.0.1:5678/healthz >/dev/null || return 1
  local n8n
  n8n="$(docker ps -q --filter label=com.docker.compose.project=itsm-ai-agent --filter label=com.docker.compose.service=n8n)" || return 1
  [ -n "$n8n" ] || return 1
  docker exec "$n8n" wget -q -O /dev/null http://backend:8000/health || return 1   # n8n reaches the backend by service name
}

log "starting (previous: ${PREVIOUS:-none})"
write_env
aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$ECR_REGISTRY" >/dev/null

# A backup before every deployment. It is skipped only when no database is running yet (first deployment).
if [ -n "$(docker ps -q --filter label=com.docker.compose.project=itsm-ai-agent --filter label=com.docker.compose.service=database)" ]; then
  "$NEW_DIR/deploy/aws/backup.sh" pre-deploy
else
  log "no database running yet: first deployment, nothing to back up"
fi

if start_release "$NEW_DIR" "$RELEASE"; then
  echo "$PREVIOUS" > "$APP/previous-release"
  echo "$RELEASE" > "$APP/current-release"
  ln -sfn "$NEW_DIR" "$APP/current"
  log "SUCCESS: $RELEASE is live"
  exit 0
fi

log "FAILED: $RELEASE did not become healthy"
docker compose -p itsm-ai-agent ps -a || true
if [ -n "$PREVIOUS" ] && [ -f "$APP/releases/$PREVIOUS/compose.yaml" ]; then
  log "restoring previous release $PREVIOUS (data is untouched)"
  if start_release "$APP/releases/$PREVIOUS" "$PREVIOUS"; then
    log "previous release $PREVIOUS is running again"
  else
    log "CRITICAL: the previous release also failed to start; manual recovery needed"
  fi
else
  log "no previous release to restore"
fi
exit 1   # the deployment failed, whatever happened during recovery
