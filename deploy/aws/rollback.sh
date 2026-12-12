#!/usr/bin/env bash
# Redeploys the previous release (same checks, same backup first). Run as root on the instance, or via SSM.
# This rolls the APPLICATION back only. It never touches the database: see "Rollback" in the README.
set -Eeuo pipefail
PREVIOUS="$(cat /opt/itsm/previous-release 2>/dev/null || true)"
[ -n "$PREVIOUS" ] || { echo "ERROR: there is no recorded previous release" >&2; exit 1; }
echo "rolling back to $PREVIOUS (currently $(cat /opt/itsm/current-release))"
exec "/opt/itsm/releases/$PREVIOUS/deploy/aws/deploy.sh" "$PREVIOUS"
