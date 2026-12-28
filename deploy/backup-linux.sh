#!/usr/bin/env bash
# Nightly PostgreSQL backup for the campus server (PRD_Idea1.md v1.3).
# Keeps the newest BACKUP_KEEP (default 14) dumps on BACKUP_DIR.
# Schedule weekly off-server copy of BACKUP_DIR via IT backup share / rsync.
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/var/backups/labregister}"
BACKUP_KEEP="${BACKUP_KEEP:-14}"
DB_NAME="${DB_NAME:-labregister}"
TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
OUT_FILE="${BACKUP_DIR}/${DB_NAME}-${TIMESTAMP}.dump"

mkdir -p "${BACKUP_DIR}"
pg_dump --format=custom --compress=9 --file="${OUT_FILE}" "${DB_NAME}"
echo "$(date -Iseconds) OK ${OUT_FILE}" >> "${BACKUP_DIR}/backup.log"

# Keep only the newest BACKUP_KEEP dump files.
ls -1t "${BACKUP_DIR}/${DB_NAME}-"*.dump 2>/dev/null | tail -n +"$((BACKUP_KEEP + 1))" | xargs -r rm -f
