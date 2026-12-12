#!/usr/bin/env bash
# Proves a backup can be restored. Restores into a SEPARATE scratch database (itsm_restore_test) inside
# the same PostgreSQL server, compares it with the live database, then drops the scratch database.
# The live database is only read. Usage: restore-test.sh [S3_KEY]   (default: the newest backup)
set -Eeuo pipefail
# shellcheck disable=SC1091
source /etc/itsm/instance.env
SCRATCH=itsm_restore_test
TABLES="tickets audit_events knowledge_documents knowledge_chunks"

CID="$(docker ps -q --filter label=com.docker.compose.project=itsm-ai-agent --filter label=com.docker.compose.service=database)"
[ -n "$CID" ] || { echo "ERROR: the database container is not running" >&2; exit 1; }

KEY="${1:-$(aws s3api list-objects-v2 --bucket "$BACKUP_BUCKET" --prefix backups/db/ --region "$AWS_REGION" \
  --query 'sort_by(Contents,&LastModified)[-1].Key' --output text)}"
[ -n "$KEY" ] && [ "$KEY" != "None" ] || { echo "ERROR: no backup found" >&2; exit 1; }
echo "restoring $KEY into scratch database $SCRATCH"

FILE="$(mktemp)"; trap 'rm -f "$FILE"; docker exec "$CID" sh -c "dropdb --if-exists -U \"\$POSTGRES_USER\" $SCRATCH" >/dev/null 2>&1 || true' EXIT
aws s3 cp "s3://$BACKUP_BUCKET/$KEY" "$FILE" --region "$AWS_REGION" --only-show-errors

docker exec "$CID" sh -c "dropdb --if-exists -U \"\$POSTGRES_USER\" $SCRATCH && createdb -U \"\$POSTGRES_USER\" $SCRATCH"
docker exec -i "$CID" sh -c "pg_restore -U \"\$POSTGRES_USER\" -d $SCRATCH --no-owner --exit-on-error" < "$FILE"

count() { docker exec "$CID" sh -c "psql -U \"\$POSTGRES_USER\" -d $1 -tAc 'SELECT count(*) FROM $2'"; }
LIVE_DB="$(docker exec "$CID" sh -c 'echo "$POSTGRES_DB"')"
[ "$LIVE_DB" != "$SCRATCH" ] || { echo "ERROR: scratch and live database names collide" >&2; exit 1; }

FAIL=0
printf '%-22s %10s %10s\n' table restored live
for t in $TABLES; do
  r="$(count "$SCRATCH" "$t" 2>/dev/null || echo MISSING)"; l="$(count "$LIVE_DB" "$t" 2>/dev/null || echo MISSING)"
  printf '%-22s %10s %10s\n' "$t" "$r" "$l"
  if [ "$r" = "MISSING" ]; then FAIL=1; fi
  # More rows in the backup than in the live database would mean something is wrong.
  if [ "$r" != "MISSING" ] && [ "$l" != "MISSING" ] && [ "$r" -gt "$l" ]; then FAIL=1; fi
done
[ "$FAIL" -eq 0 ] && echo "RESTORE TEST PASSED (counts may be lower than live if the backup is older)" || { echo "RESTORE TEST FAILED" >&2; exit 1; }
