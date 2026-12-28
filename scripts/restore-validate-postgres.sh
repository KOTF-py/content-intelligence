#!/usr/bin/env sh
# Validate a Content Intelligence PostgreSQL backup by restoring it into a temporary database.
#
# Usage:
#   ./scripts/restore-validate-postgres.sh [/path/to/csip_YYYYMMDD_HHMMSS.sql.gz]
#
# Environment variables:
#   CSIP_DB_HOST       - PostgreSQL host (default: postgres)
#   CSIP_DB_PORT       - PostgreSQL port (default: 5432)
#   CSIP_DB_USER       - PostgreSQL user (default: csip)
#   CSIP_DB_NAME       - Production database name, protected from overwrite (default: csip)
#   PGPASSWORD         - PostgreSQL password (required by libpq when needed)
#   CSIP_BACKUP_DIR    - Backup directory for latest-file discovery (default: /backups)
#   CSIP_RESTORE_VALIDATE_DB - Temporary validation DB name (default: csip_restore_validate)
#   CSIP_RESTORE_KEEP_DB     - Set to 1 to keep validation DB after success/failure
#   CSIP_RESTORE_REQUIRE_CHECKSUM - Set to 1 to require BACKUP_FILE.sha256
#   CSIP_RESTORE_DOCUMENT_BACKUP_FILE - Optional csip_document_sources_*.tar.gz to verify
#   CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP - Set to 1 to require a retained-source archive
#   CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY - Set paired-document-archive to require retained-source archive validation
#   CSIP_EMBEDDING_DIMENSION - Expected vector_chunks.embedding dimension (default: 1024)

set -eu

DB_HOST="${CSIP_DB_HOST:-postgres}"
DB_PORT="${CSIP_DB_PORT:-5432}"
DB_USER="${CSIP_DB_USER:-csip}"
PROD_DB="${CSIP_DB_NAME:-csip}"
BACKUP_DIR="${CSIP_BACKUP_DIR:-/backups}"
VALIDATE_DB="${CSIP_RESTORE_VALIDATE_DB:-csip_restore_validate}"
KEEP_DB="${CSIP_RESTORE_KEEP_DB:-0}"
REQUIRE_CHECKSUM="${CSIP_RESTORE_REQUIRE_CHECKSUM:-0}"
BACKUP_FILE="${1:-${CSIP_RESTORE_BACKUP_FILE:-}}"
DOCUMENT_BACKUP_FILE="${CSIP_RESTORE_DOCUMENT_BACKUP_FILE:-}"
REQUIRE_DOCUMENT_BACKUP="${CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP:-0}"
DOCUMENT_STORAGE_RECOVERY_STRATEGY="$(printf '%s' "${CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY:-}" | tr '[:upper:]_' '[:lower:]-')"
EXPECTED_EMBEDDING_DIMENSION="${CSIP_EMBEDDING_DIMENSION:-1024}"

if [ -z "${BACKUP_FILE}" ]; then
    BACKUP_FILE="$(find "${BACKUP_DIR}" -maxdepth 1 -name 'csip_*.sql.gz' -type f | sort | tail -n 1)"
fi

if [ -z "${BACKUP_FILE}" ] || [ ! -f "${BACKUP_FILE}" ]; then
    echo "No backup file found. Pass one explicitly or set CSIP_BACKUP_DIR." >&2
    exit 1
fi

if [ "${VALIDATE_DB}" = "${PROD_DB}" ] || [ "${VALIDATE_DB}" = "postgres" ] || [ "${VALIDATE_DB}" = "template1" ]; then
    echo "Refusing to restore into protected database '${VALIDATE_DB}'." >&2
    exit 1
fi

case "${EXPECTED_EMBEDDING_DIMENSION}" in
    ''|*[!0-9]*)
        echo "CSIP_EMBEDDING_DIMENSION must be a positive integer." >&2
        exit 1
        ;;
esac
if [ "${EXPECTED_EMBEDDING_DIMENSION}" -lt 1 ]; then
    echo "CSIP_EMBEDDING_DIMENSION must be a positive integer." >&2
    exit 1
fi

psql_base() {
    psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" "$@"
}

verify_checksum() {
    file_to_check="$1"
    checksum_required="$2"
    checksum_file="${file_to_check}.sha256"
    if [ ! -f "${checksum_file}" ]; then
        if [ "${checksum_required}" = "1" ]; then
            echo "Checksum sidecar ${checksum_file} is required but missing." >&2
            exit 1
        fi
        echo "[$(date)] No checksum sidecar found for ${file_to_check}; continuing without checksum verification."
        return
    fi

    expected="$(awk 'NR == 1 {print $1}' "${checksum_file}")"
    if [ -z "${expected}" ]; then
        echo "Checksum sidecar ${checksum_file} is empty or malformed." >&2
        exit 1
    fi

    if command -v sha256sum >/dev/null 2>&1; then
        actual="$(sha256sum "${file_to_check}" | awk '{print $1}')"
    elif command -v shasum >/dev/null 2>&1; then
        actual="$(shasum -a 256 "${file_to_check}" | awk '{print $1}')"
    else
        echo "sha256sum or shasum is required to verify ${checksum_file}." >&2
        exit 1
    fi

    if [ "${actual}" != "${expected}" ]; then
        echo "Checksum verification failed for ${file_to_check}." >&2
        exit 1
    fi
    echo "[$(date)] Checksum verified for ${file_to_check}."
}

apply_document_storage_recovery_policy() {
    case "${DOCUMENT_STORAGE_RECOVERY_STRATEGY}" in
        "")
            ;;
        paired-document-archive)
            REQUIRE_DOCUMENT_BACKUP="1"
            echo "[$(date)] Retained-source recovery strategy requires paired document archive validation."
            ;;
        database-backup|database-pitr|database-provider-snapshots|database-recovery|bucket-replication|bucket-versioning|object-lock|provider-managed-recovery|provider-snapshots)
            echo "[$(date)] Retained-source recovery strategy '${DOCUMENT_STORAGE_RECOVERY_STRATEGY}' does not require a local document archive."
            ;;
        *)
            echo "Unsupported CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY='${DOCUMENT_STORAGE_RECOVERY_STRATEGY}'." >&2
            exit 1
            ;;
    esac
}

derive_document_backup_file() {
    if [ -n "${DOCUMENT_BACKUP_FILE}" ]; then
        return
    fi

    base_name="$(basename "${BACKUP_FILE}")"
    case "${base_name}" in
        csip_*.sql.gz)
            suffix="${base_name#csip_}"
            suffix="${suffix%.sql.gz}"
            candidate="$(dirname "${BACKUP_FILE}")/csip_document_sources_${suffix}.tar.gz"
            if [ -f "${candidate}" ]; then
                DOCUMENT_BACKUP_FILE="${candidate}"
            fi
            ;;
    esac
}

validate_document_backup_pair() {
    base_name="$(basename "${BACKUP_FILE}")"
    case "${base_name}" in
        csip_*.sql.gz)
            suffix="${base_name#csip_}"
            suffix="${suffix%.sql.gz}"
            expected_name="csip_document_sources_${suffix}.tar.gz"
            document_name="$(basename "${DOCUMENT_BACKUP_FILE}")"
            if [ "${document_name}" != "${expected_name}" ]; then
                echo "Retained-source archive ${document_name} does not match SQL backup ${base_name}; expected ${expected_name}." >&2
                exit 1
            fi
            ;;
    esac
}

document_checksum_required() {
    if [ "${REQUIRE_DOCUMENT_BACKUP}" = "1" ] || [ "${REQUIRE_CHECKSUM}" = "1" ]; then
        printf '1'
    else
        printf '0'
    fi
}

verify_document_backup() {
    derive_document_backup_file

    if [ -z "${DOCUMENT_BACKUP_FILE}" ]; then
        if [ "${REQUIRE_DOCUMENT_BACKUP}" = "1" ]; then
            echo "Retained-source archive is required but was not found." >&2
            exit 1
        fi
        echo "[$(date)] No retained-source archive provided; skipping filesystem source archive validation."
        return
    fi

    if [ ! -f "${DOCUMENT_BACKUP_FILE}" ]; then
        echo "Retained-source archive ${DOCUMENT_BACKUP_FILE} does not exist." >&2
        exit 1
    fi

    validate_document_backup_pair
    verify_checksum "${DOCUMENT_BACKUP_FILE}" "$(document_checksum_required)"
    tar -tzf "${DOCUMENT_BACKUP_FILE}" >/dev/null
    echo "[$(date)] Retained-source archive validated: ${DOCUMENT_BACKUP_FILE}."
}

cleanup() {
    if [ "${KEEP_DB}" != "1" ]; then
        dropdb -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" --if-exists "${VALIDATE_DB}" >/dev/null 2>&1 || true
    fi
}
trap cleanup EXIT INT TERM

echo "[$(date)] Validating backup ${BACKUP_FILE} into temporary database ${VALIDATE_DB}..."
apply_document_storage_recovery_policy
verify_checksum "${BACKUP_FILE}" "${REQUIRE_CHECKSUM}"
verify_document_backup

dropdb -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" --if-exists "${VALIDATE_DB}" >/dev/null 2>&1 || true
createdb -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" "${VALIDATE_DB}"

case "${BACKUP_FILE}" in
    *.gz)
        gzip -dc "${BACKUP_FILE}" | psql_base -d "${VALIDATE_DB}" -v ON_ERROR_STOP=1 >/dev/null
        ;;
    *)
        psql_base -d "${VALIDATE_DB}" -v ON_ERROR_STOP=1 -f "${BACKUP_FILE}" >/dev/null
        ;;
esac

psql_base -d "${VALIDATE_DB}" -v ON_ERROR_STOP=1 <<'SQL'
DO $$
DECLARE
    missing_enterprise_columns text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
        RAISE EXCEPTION 'pgvector extension is missing after restore';
    END IF;
    IF to_regclass('public.alembic_version') IS NULL THEN
        RAISE EXCEPTION 'alembic_version table is missing after restore';
    END IF;
    IF to_regclass('public.projects') IS NULL THEN
        RAISE EXCEPTION 'projects table is missing after restore';
    END IF;
    IF to_regclass('public.domains') IS NULL THEN
        RAISE EXCEPTION 'domains table is missing after restore';
    END IF;
    IF to_regclass('public.pages') IS NULL THEN
        RAISE EXCEPTION 'pages table is missing after restore';
    END IF;
    IF to_regclass('public.vector_chunks') IS NULL THEN
        RAISE EXCEPTION 'vector_chunks table is missing after restore';
    END IF;
    IF to_regclass('public.content_gaps') IS NULL THEN
        RAISE EXCEPTION 'content_gaps table is missing after restore';
    END IF;
    IF to_regclass('public.seo_data') IS NULL THEN
        RAISE EXCEPTION 'seo_data table is missing after restore';
    END IF;
    IF to_regclass('public.topic_nodes') IS NULL THEN
        RAISE EXCEPTION 'topic_nodes table is missing after restore';
    END IF;
    IF to_regclass('public.competitor_domains') IS NULL THEN
        RAISE EXCEPTION 'competitor_domains table is missing after restore';
    END IF;
    IF to_regclass('public.competitor_pages') IS NULL THEN
        RAISE EXCEPTION 'competitor_pages table is missing after restore';
    END IF;
    IF to_regclass('public.project_members') IS NULL THEN
        RAISE EXCEPTION 'project_members table is missing after restore';
    END IF;
    IF to_regclass('public.gap_comments') IS NULL THEN
        RAISE EXCEPTION 'gap_comments table is missing after restore';
    END IF;
    IF to_regclass('public.subscriptions') IS NULL THEN
        RAISE EXCEPTION 'subscriptions table is missing after restore';
    END IF;
    IF to_regclass('public.usage_records') IS NULL THEN
        RAISE EXCEPTION 'usage_records table is missing after restore';
    END IF;
    IF to_regclass('public.task_runs') IS NULL THEN
        RAISE EXCEPTION 'task_runs table is missing after restore';
    END IF;
    IF to_regclass('public.document_sources') IS NULL THEN
        RAISE EXCEPTION 'document_sources table is missing after restore';
    END IF;
    IF to_regclass('public.document_events') IS NULL THEN
        RAISE EXCEPTION 'document_events table is missing after restore';
    END IF;
    IF to_regclass('public.document_retention_approvals') IS NULL THEN
        RAISE EXCEPTION 'document_retention_approvals table is missing after restore';
    END IF;
    IF to_regclass('public.crawl_runs') IS NULL THEN
        RAISE EXCEPTION 'crawl_runs table is missing after restore';
    END IF;
    IF to_regclass('public.crawl_run_urls') IS NULL THEN
        RAISE EXCEPTION 'crawl_run_urls table is missing after restore';
    END IF;
    IF to_regclass('public.strategy_runs') IS NULL THEN
        RAISE EXCEPTION 'strategy_runs table is missing after restore';
    END IF;
    IF to_regclass('public.strategy_recommendations') IS NULL THEN
        RAISE EXCEPTION 'strategy_recommendations table is missing after restore';
    END IF;
    IF to_regclass('public.strategy_recommendation_gap_links') IS NULL THEN
        RAISE EXCEPTION 'strategy_recommendation_gap_links table is missing after restore';
    END IF;
    IF to_regclass('public.strategy_recommendation_events') IS NULL THEN
        RAISE EXCEPTION 'strategy_recommendation_events table is missing after restore';
    END IF;
    IF to_regclass('public.notifications') IS NULL THEN
        RAISE EXCEPTION 'notifications table is missing after restore';
    END IF;
    IF to_regclass('public.audit_events') IS NULL THEN
        RAISE EXCEPTION 'audit_events table is missing after restore';
    END IF;
    SELECT string_agg(
        expected.table_name || '.' || expected.column_name,
        ', ' ORDER BY expected.table_name, expected.column_name
    )
      INTO missing_enterprise_columns
      FROM (
        VALUES
            ('projects', 'billing_mode_override'),
            ('projects', 'billing_plan_override'),
            ('projects', 'billing_override_notes'),
            ('projects', 'billing_override_updated_by_user_id'),
            ('projects', 'billing_override_updated_at'),
            ('usage_records', 'project_id'),
            ('pages', 'sitemap_url'),
            ('pages', 'sitemap_lastmod'),
            ('pages', 'sitemap_changefreq'),
            ('pages', 'sitemap_priority'),
            ('pages', 'source_type'),
            ('pages', 'source_label'),
            ('pages', 'source_trust_label'),
            ('pages', 'created_by_user_id'),
            ('pages', 'updated_by_user_id'),
            ('pages', 'ingest_job_id'),
            ('competitor_pages', 'sitemap_url'),
            ('competitor_pages', 'sitemap_lastmod'),
            ('competitor_pages', 'sitemap_changefreq'),
            ('competitor_pages', 'sitemap_priority'),
            ('competitor_pages', 'created_by_user_id'),
            ('competitor_pages', 'updated_by_user_id'),
            ('document_sources', 'source_trust_label'),
            ('document_sources', 'storage_backend'),
            ('document_sources', 'storage_key'),
            ('document_sources', 'storage_bucket'),
            ('document_sources', 'storage_etag'),
            ('document_sources', 'extraction_status'),
            ('document_sources', 'extraction_method'),
            ('document_sources', 'ingest_job_id'),
            ('document_sources', 'created_by_user_id'),
            ('document_events', 'document_source_id'),
            ('document_events', 'retry_of_document_event_id'),
            ('document_events', 'actor_user_id'),
            ('document_events', 'event_type'),
            ('document_events', 'event_metadata'),
            ('content_gaps', 'assigned_to_user_id'),
            ('content_gaps', 'last_activity_at'),
            ('gap_comments', 'event_type'),
            ('gap_comments', 'event_metadata'),
            ('strategy_runs', 'initiated_by_user_id'),
            ('strategy_runs', 'llm_provider'),
            ('strategy_runs', 'llm_model'),
            ('strategy_runs', 'prompt_version'),
            ('strategy_runs', 'input_counts'),
            ('strategy_runs', 'source_timestamps'),
            ('strategy_runs', 'llm_attempts'),
            ('strategy_runs', 'sitemap_comparison_snapshot'),
            ('strategy_runs', 'recommendation_count'),
            ('strategy_recommendations', 'strategy_run_id'),
            ('strategy_recommendations', 'evidence_items'),
            ('strategy_recommendations', 'reasoning'),
            ('strategy_recommendations', 'status_updated_by_user_id'),
            ('strategy_recommendations', 'status_updated_at'),
            ('strategy_recommendation_gap_links', 'project_id'),
            ('strategy_recommendation_gap_links', 'recommendation_id'),
            ('strategy_recommendation_gap_links', 'gap_id')
    ) AS expected(table_name, column_name)
    WHERE NOT EXISTS (
        SELECT 1
        FROM information_schema.columns c
        WHERE c.table_schema = 'public'
          AND c.table_name = expected.table_name
          AND c.column_name = expected.column_name
    );

    IF missing_enterprise_columns IS NOT NULL THEN
        RAISE EXCEPTION 'critical enterprise feature columns are missing after restore: %',
            missing_enterprise_columns;
    END IF;
END $$;
SQL

psql_base -d "${VALIDATE_DB}" -v ON_ERROR_STOP=1 <<SQL
DO \$\$
DECLARE
    expected_embedding_dimension integer := ${EXPECTED_EMBEDDING_DIMENSION};
    actual_embedding_type text;
    actual_embedding_dimension integer;
BEGIN
    SELECT format_type(a.atttypid, a.atttypmod)
      INTO actual_embedding_type
      FROM pg_attribute a
      JOIN pg_class c ON c.oid = a.attrelid
      JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public'
       AND c.relname = 'vector_chunks'
       AND a.attname = 'embedding'
       AND NOT a.attisdropped;

    IF actual_embedding_type IS NULL THEN
        RAISE EXCEPTION 'vector_chunks.embedding column is missing after restore';
    END IF;

    actual_embedding_dimension := substring(actual_embedding_type FROM '^vector\\(([0-9]+)\\)$')::integer;
    IF actual_embedding_dimension IS NULL THEN
        RAISE EXCEPTION 'vector_chunks.embedding has unexpected type % after restore', actual_embedding_type;
    END IF;

    IF actual_embedding_dimension != expected_embedding_dimension THEN
        RAISE EXCEPTION 'vector_chunks.embedding is % but CSIP_EMBEDDING_DIMENSION=%',
            actual_embedding_type,
            expected_embedding_dimension;
    END IF;
END \$\$;
SQL

psql_base -d "${VALIDATE_DB}" -v ON_ERROR_STOP=1 <<'SQL'
SELECT
    (SELECT version_num FROM alembic_version LIMIT 1) AS alembic_version,
    (
        SELECT format_type(a.atttypid, a.atttypmod)
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname = 'vector_chunks'
          AND a.attname = 'embedding'
          AND NOT a.attisdropped
    ) AS vector_embedding_column_type,
    (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'public') AS public_table_count,
    (SELECT COUNT(*) FROM projects) AS project_count,
    (SELECT COUNT(*) FROM domains) AS domain_count,
    (SELECT COUNT(*) FROM pages) AS page_count,
    (SELECT COUNT(*) FROM vector_chunks) AS vector_chunk_count,
    (SELECT COUNT(*) FROM content_gaps) AS content_gap_count,
    (SELECT COUNT(*) FROM seo_data) AS seo_data_count,
    (SELECT COUNT(*) FROM topic_nodes) AS topic_node_count,
    (SELECT COUNT(*) FROM competitor_domains) AS competitor_domain_count,
    (SELECT COUNT(*) FROM competitor_pages) AS competitor_page_count,
    (SELECT COUNT(*) FROM project_members) AS project_member_count,
    (SELECT COUNT(*) FROM gap_comments) AS gap_comment_count,
    (SELECT COUNT(*) FROM subscriptions) AS subscription_count,
    (SELECT COUNT(*) FROM usage_records) AS usage_record_count,
    (SELECT COUNT(*) FROM task_runs) AS task_run_count,
    (SELECT COUNT(*) FROM document_sources) AS document_source_count,
    (SELECT COUNT(*) FROM document_events) AS document_event_count,
    (SELECT COUNT(*) FROM document_retention_approvals) AS document_retention_approval_count,
    (SELECT COUNT(*) FROM crawl_runs) AS crawl_run_count,
    (SELECT COUNT(*) FROM crawl_run_urls) AS crawl_run_url_count,
    (SELECT COUNT(*) FROM strategy_runs) AS strategy_run_count,
    (SELECT COUNT(*) FROM strategy_recommendations) AS strategy_recommendation_count,
    (SELECT COUNT(*) FROM strategy_recommendation_gap_links) AS strategy_recommendation_gap_link_count,
    (SELECT COUNT(*) FROM strategy_recommendation_events) AS strategy_recommendation_event_count,
    (SELECT COUNT(*) FROM notifications) AS notification_count,
    (SELECT COUNT(*) FROM audit_events) AS audit_event_count;
SQL

echo "[$(date)] Restore validation succeeded for ${BACKUP_FILE}."
