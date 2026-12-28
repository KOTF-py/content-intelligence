#!/usr/bin/env sh
# Content Intelligence PostgreSQL Backup Script
# Usage: ./scripts/backup-postgres.sh
#
# Environment variables:
#   CSIP_DB_HOST       - PostgreSQL host (default: postgres)
#   CSIP_DB_PORT       - PostgreSQL port (default: 5432)
#   CSIP_DB_USER       - PostgreSQL user (default: csip)
#   CSIP_DB_NAME       - Database name (default: csip)
#   PGPASSWORD         - PostgreSQL password (required)
#   CSIP_BACKUP_DIR    - Local backup directory (default: /backups)
#   CSIP_BACKUP_RETAIN_DAYS - Days to retain (default: 7)
#   CSIP_BACKUP_S3_BUCKET   - S3 bucket for remote backup (optional)
#   CSIP_BACKUP_S3_ENDPOINT - S3-compatible endpoint URL (optional)
#   CSIP_DOCUMENT_STORAGE_BACKEND - postgres, filesystem, or s3 (default: postgres)
#   CSIP_DOCUMENT_STORAGE_PATH    - Filesystem retained-source path when backend=filesystem
#   CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY - Recovery boundary for retained sources
#   CSIP_BACKUP_LOCK_DIR - Optional lock directory path for serialized backup runs
#
# Backups are written to hidden temporary files first. A dump/archive is only
# promoted to its final timestamped name after generation, gzip validation, and
# checksum sidecar creation succeed, so interrupted runs are not mistaken for
# usable restore points. Filesystem retained-source archives are promoted before
# their paired SQL dumps so the latest visible SQL restore point never outruns
# its required retained-source archive. A per-backup-directory lock prevents
# concurrent runs from racing the same timestamped restore-point names.

set -eu
if (set -o pipefail) 2>/dev/null; then
    set -o pipefail
fi

DB_HOST="${CSIP_DB_HOST:-postgres}"
DB_PORT="${CSIP_DB_PORT:-5432}"
DB_USER="${CSIP_DB_USER:-csip}"
DB_NAME="${CSIP_DB_NAME:-csip}"
BACKUP_DIR="${CSIP_BACKUP_DIR:-/backups}"
RETAIN_DAYS="${CSIP_BACKUP_RETAIN_DAYS:-7}"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
FILENAME="csip_${TIMESTAMP}.sql.gz"
DOCUMENT_STORAGE_BACKEND="${CSIP_DOCUMENT_STORAGE_BACKEND:-postgres}"
DOCUMENT_STORAGE_PATH="${CSIP_DOCUMENT_STORAGE_PATH:-/app/data/document_sources}"
DOCUMENT_STORAGE_RECOVERY_STRATEGY="$(printf '%s' "${CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY:-}" | tr '[:upper:]_' '[:lower:]-')"
DOCUMENT_FILENAME="csip_document_sources_${TIMESTAMP}.tar.gz"
SQL_BACKUP_PATH="${BACKUP_DIR}/${FILENAME}"
SQL_PLAIN_TMP="${BACKUP_DIR}/.${FILENAME}.$$.sql.tmp"
SQL_BACKUP_TMP="${BACKUP_DIR}/.${FILENAME}.$$.tmp"
SQL_CHECKSUM_TMP="${SQL_BACKUP_TMP}.sha256"
DOCUMENT_BACKUP_PATH="${BACKUP_DIR}/${DOCUMENT_FILENAME}"
DOCUMENT_BACKUP_TMP="${BACKUP_DIR}/.${DOCUMENT_FILENAME}.$$.tmp"
DOCUMENT_CHECKSUM_TMP="${DOCUMENT_BACKUP_TMP}.sha256"
LOCK_DIR="${CSIP_BACKUP_LOCK_DIR:-${BACKUP_DIR}/.csip-backup.lock}"
LOCK_ACQUIRED=0

mkdir -p "${BACKUP_DIR}"

cleanup_tmp_files() {
    rm -f \
        "${SQL_PLAIN_TMP}" \
        "${SQL_BACKUP_TMP}" \
        "${SQL_CHECKSUM_TMP}" \
        "${DOCUMENT_BACKUP_TMP}" \
        "${DOCUMENT_CHECKSUM_TMP}"
    if [ "${LOCK_ACQUIRED}" = "1" ]; then
        rm -f "${LOCK_DIR}/owner"
        rmdir "${LOCK_DIR}" 2>/dev/null || true
    fi
}

acquire_backup_lock() {
    if mkdir "${LOCK_DIR}" 2>/dev/null; then
        LOCK_ACQUIRED=1
        {
            printf 'pid=%s\n' "$$"
            printf 'started_at=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
            printf 'backup_dir=%s\n' "${BACKUP_DIR}"
        } > "${LOCK_DIR}/owner" 2>/dev/null || true
        return
    fi

    echo "Another Content Intelligence backup is already running or a stale backup lock exists at ${LOCK_DIR}." >&2
    echo "Remove the lock only after confirming no backup process is active." >&2
    exit 1
}

write_checksum() {
    file_to_check="$1"
    checksum_file="$2"
    checksum_name="$3"
    if command -v sha256sum >/dev/null 2>&1; then
        checksum_value="$(sha256sum "${file_to_check}" | awk '{print $1}')"
    else
        checksum_value="$(shasum -a 256 "${file_to_check}" | awk '{print $1}')"
    fi
    printf '%s  %s\n' "${checksum_value}" "${checksum_name}" > "${checksum_file}"
}

validate_document_storage_recovery_policy() {
    case "${DOCUMENT_STORAGE_BACKEND}" in
        postgres)
            case "${DOCUMENT_STORAGE_RECOVERY_STRATEGY}" in
                ""|database-backup|database-pitr|database-provider-snapshots|database-recovery)
                    ;;
                *)
                    echo "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY='${DOCUMENT_STORAGE_RECOVERY_STRATEGY}' is not valid for postgres document storage." >&2
                    exit 1
                    ;;
            esac
            ;;
        filesystem)
            if [ "${DOCUMENT_STORAGE_RECOVERY_STRATEGY}" != "paired-document-archive" ]; then
                echo "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY=paired-document-archive is required when CSIP_DOCUMENT_STORAGE_BACKEND=filesystem." >&2
                exit 1
            fi
            ;;
        s3)
            case "${DOCUMENT_STORAGE_RECOVERY_STRATEGY}" in
                bucket-replication|bucket-versioning|object-lock|provider-managed-recovery|provider-snapshots)
                    ;;
                *)
                    echo "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY must declare bucket-versioning, bucket-replication, object-lock, provider-snapshots, or provider-managed-recovery when CSIP_DOCUMENT_STORAGE_BACKEND=s3." >&2
                    exit 1
                    ;;
            esac
            ;;
        *)
            echo "Unsupported CSIP_DOCUMENT_STORAGE_BACKEND='${DOCUMENT_STORAGE_BACKEND}'." >&2
            exit 1
            ;;
    esac
}

trap cleanup_tmp_files EXIT
trap 'cleanup_tmp_files; exit 130' HUP INT TERM

echo "[$(date)] Starting backup of ${DB_NAME}..."
acquire_backup_lock
validate_document_storage_recovery_policy

pg_dump -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${DB_NAME}" \
    --no-owner --no-privileges --format=plain > "${SQL_PLAIN_TMP}"
gzip -c "${SQL_PLAIN_TMP}" > "${SQL_BACKUP_TMP}"
rm -f "${SQL_PLAIN_TMP}"

gzip -t "${SQL_BACKUP_TMP}"
write_checksum "${SQL_BACKUP_TMP}" "${SQL_CHECKSUM_TMP}" "${FILENAME}"

DOCUMENT_BACKUP_CREATED=0
if [ "${DOCUMENT_STORAGE_BACKEND}" = "filesystem" ]; then
    if [ ! -d "${DOCUMENT_STORAGE_PATH}" ]; then
        echo "Filesystem document storage path '${DOCUMENT_STORAGE_PATH}' does not exist." >&2
        exit 1
    fi
    echo "[$(date)] Archiving filesystem retained source bytes from ${DOCUMENT_STORAGE_PATH}..."
    tar \
        --exclude='*.tmp' \
        --exclude='*/.readiness' \
        --exclude='*/.readiness/*' \
        -C "${DOCUMENT_STORAGE_PATH}" \
        -czf "${DOCUMENT_BACKUP_TMP}" \
        .
    gzip -t "${DOCUMENT_BACKUP_TMP}"
    write_checksum "${DOCUMENT_BACKUP_TMP}" "${DOCUMENT_CHECKSUM_TMP}" "${DOCUMENT_FILENAME}"
    DOCUMENT_BACKUP_CREATED=1
elif [ "${DOCUMENT_STORAGE_BACKEND}" = "postgres" ]; then
    echo "[$(date)] Retained source bytes are stored in PostgreSQL and will be covered by ${FILENAME}."
elif [ "${DOCUMENT_STORAGE_BACKEND}" = "s3" ]; then
    echo "[$(date)] Retained source bytes are stored in S3-compatible storage; monitor bucket durability separately."
else
    echo "Unsupported CSIP_DOCUMENT_STORAGE_BACKEND='${DOCUMENT_STORAGE_BACKEND}'." >&2
    exit 1
fi

if [ "${DOCUMENT_BACKUP_CREATED}" = "1" ]; then
    mv "${DOCUMENT_BACKUP_TMP}" "${DOCUMENT_BACKUP_PATH}"
    mv "${DOCUMENT_CHECKSUM_TMP}" "${DOCUMENT_BACKUP_PATH}.sha256"
    DOC_SIZE=$(du -h "${DOCUMENT_BACKUP_PATH}" | cut -f1)
    echo "[$(date)] Retained source backup complete: ${DOCUMENT_FILENAME} (${DOC_SIZE})"
fi

mv "${SQL_BACKUP_TMP}" "${SQL_BACKUP_PATH}"
mv "${SQL_CHECKSUM_TMP}" "${SQL_BACKUP_PATH}.sha256"
SIZE=$(du -h "${SQL_BACKUP_PATH}" | cut -f1)
echo "[$(date)] Backup complete: ${FILENAME} (${SIZE})"

# Clean up old backups
echo "[$(date)] Removing backups older than ${RETAIN_DAYS} days..."
find "${BACKUP_DIR}" -name "csip_*.sql.gz" -mtime "+${RETAIN_DAYS}" -delete
find "${BACKUP_DIR}" -name "csip_*.sql.gz.sha256" -mtime "+${RETAIN_DAYS}" -delete
find "${BACKUP_DIR}" -name "csip_document_sources_*.tar.gz" -mtime "+${RETAIN_DAYS}" -delete
find "${BACKUP_DIR}" -name "csip_document_sources_*.tar.gz.sha256" -mtime "+${RETAIN_DAYS}" -delete
find "${BACKUP_DIR}" -name ".csip_*.tmp" -mtime "+${RETAIN_DAYS}" -delete
find "${BACKUP_DIR}" -name ".csip_*.tmp.sha256" -mtime "+${RETAIN_DAYS}" -delete

# Optional S3 upload
if [ -n "${CSIP_BACKUP_S3_BUCKET:-}" ]; then
    if ! command -v aws >/dev/null 2>&1; then
        if command -v apk >/dev/null 2>&1; then
            echo "[$(date)] Installing aws-cli for remote backup upload..."
            apk add --no-cache aws-cli >/dev/null
        else
            echo "aws CLI is required when CSIP_BACKUP_S3_BUCKET is set." >&2
            exit 1
        fi
    fi
    S3_ARGS=""
    if [ -n "${CSIP_BACKUP_S3_ENDPOINT:-}" ]; then
        S3_ARGS="--endpoint-url ${CSIP_BACKUP_S3_ENDPOINT}"
    fi
    if [ "${DOCUMENT_BACKUP_CREATED}" = "1" ]; then
        echo "[$(date)] Uploading retained source archive to" \
            "s3://${CSIP_BACKUP_S3_BUCKET}/csip-backups/${DOCUMENT_FILENAME}..."
        aws s3 cp ${S3_ARGS} "${DOCUMENT_BACKUP_PATH}" \
            "s3://${CSIP_BACKUP_S3_BUCKET}/csip-backups/${DOCUMENT_FILENAME}"
        aws s3 cp ${S3_ARGS} "${DOCUMENT_BACKUP_PATH}.sha256" \
            "s3://${CSIP_BACKUP_S3_BUCKET}/csip-backups/${DOCUMENT_FILENAME}.sha256"
    fi
    echo "[$(date)] Uploading to s3://${CSIP_BACKUP_S3_BUCKET}/csip-backups/${FILENAME}..."
    aws s3 cp ${S3_ARGS} "${SQL_BACKUP_PATH}" \
        "s3://${CSIP_BACKUP_S3_BUCKET}/csip-backups/${FILENAME}"
    aws s3 cp ${S3_ARGS} "${SQL_BACKUP_PATH}.sha256" \
        "s3://${CSIP_BACKUP_S3_BUCKET}/csip-backups/${FILENAME}.sha256"
    echo "[$(date)] S3 upload complete."
fi

echo "[$(date)] Backup finished successfully."
