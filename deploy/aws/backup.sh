#!/usr/bin/env bash
# Logical PostgreSQL backup streamed to the private, encrypted S3 bucket. Usage: backup.sh LABEL
# Runs nightly (systemd timer) and before every deployment. The dump is in custom format (pg_restore).
set -Eeuo pipefail
LABEL="${1:-manual}"
[[ "$LABEL" =~ ^[a-z0-9-]{1,30}$ ]] || { echo "ERROR: invalid label" >&2; exit 2; }
# shellcheck disable=SC1091
source /etc/itsm/instance.env

CID="$(docker ps -q --filter label=com.docker.compose.project=itsm-ai-agent --filter label=com.docker.compose.service=database)"
[ -n "$CID" ] || { echo "ERROR: the database container is not running; nothing was backed up" >&2; exit 1; }

KEY="backups/db/$(date -u +%Y%m%dT%H%M%SZ)-$LABEL.dump"
docker exec "$CID" sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' \
  | aws s3 cp - "s3://$BACKUP_BUCKET/$KEY" --sse AES256 --region "$AWS_REGION"

SIZE="$(aws s3api head-object --bucket "$BACKUP_BUCKET" --key "$KEY" --region "$AWS_REGION" --query ContentLength --output text)"
[ "$SIZE" -gt 1024 ] || { echo "ERROR: backup $KEY is suspiciously small ($SIZE bytes)" >&2; exit 1; }
echo "backup ok: $KEY ($SIZE bytes)"
