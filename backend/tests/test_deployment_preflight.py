import importlib.util
import sys
from pathlib import Path

from services.deployment_preflight import run_deployment_preflight

REPO_ROOT = Path(__file__).resolve().parents[2]


def _production_env(**overrides):
    env = {
        "CSIP_DEBUG": "false",
        "CSIP_DOCS_ENABLED": "false",
        "CSIP_ALLOW_ANONYMOUS_AUTH": "false",
        "CSIP_CLERK_SECRET_KEY": "sk_test_clerk",
        "CSIP_API_TOKEN": "ops-token",
        "CSIP_API_TOKEN_ORG_ID": "org_ops",
        "CSIP_CORS_ORIGINS": "https://app.example.com",
        "CSIP_OPENAI_API_KEY": "sk-proj-test",
        "CSIP_DEFAULT_LLM": "gpt-4o-mini",
        "CSIP_DATABASE_URL": "postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
        "CSIP_REDIS_URL": "redis://:strong-redis@redis:6379/0",
        "CSIP_REDIS_PASSWORD": "strong-redis",
        "CSIP_RATE_LIMIT_ENABLED": "true",
        "CSIP_RATE_LIMIT_STORAGE_URL": "redis://:strong-redis@redis:6379/1",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "s3",
        "CSIP_DOCUMENT_STORAGE_S3_BUCKET": "csip-documents",
        "CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL": "https://s3.hel1.your-objectstorage.com",
        "CSIP_DOCUMENT_STORAGE_S3_ACCESS_KEY_ID": "access",
        "CSIP_DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY": "secret",
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "bucket-versioning",
        "CSIP_DATABASE_ENCRYPTION_AT_REST": "host-volume",
        "CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST": "s3-sse",
        "CSIP_BACKUP_ENCRYPTION_AT_REST": "s3-sse",
        "CSIP_DATABASE_RECOVERY_STRATEGY": "volume-snapshots",
        "CSIP_BILLING_MODE": "disabled",
        "CSIP_RESTORE_REQUIRE_CHECKSUM": "1",
        "CSIP_BACKUP_S3_BUCKET": "csip-backups",
    }
    env.update(overrides)
    return env


def _stripe_env(**overrides):
    return _production_env(
        CSIP_BILLING_MODE="stripe",
        CSIP_STRIPE_SECRET_KEY="sk_live_test",
        CSIP_STRIPE_WEBHOOK_SECRET="whsec_test",
        CSIP_STRIPE_PRICE_ID_PRO="price_pro",
        CSIP_STRIPE_PRICE_ID_ENTERPRISE="price_enterprise",
        **overrides,
    )


def _codes(report):
    return {finding["code"] for finding in report["findings"]}


def _finding(report, code):
    return next(finding for finding in report["findings"] if finding["code"] == code)


def test_hetzner_profile_accepts_safe_production_env():
    report = run_deployment_preflight(_production_env(), profile="hetzner")

    assert report["ok"] is True
    assert report["summary"]["fail"] == 0


def test_backend_preflight_rejects_unsupported_python_runtime():
    report = run_deployment_preflight(
        _production_env(),
        profile="hetzner",
        python_version=(3, 10, 14),
    )

    assert report["ok"] is False
    finding = _finding(report, "runtime.python_version")
    assert finding["level"] == "fail"
    assert "Python 3.11+" in finding["message"]
    assert "Python 3.10.14" in finding["detail"]


def test_local_preflight_rejects_unsupported_python_runtime():
    report = run_deployment_preflight(
        {
            "CSIP_CORS_ORIGINS": "http://localhost:3000",
            "CSIP_DATABASE_URL": "postgresql+asyncpg://csip:csip_dev_only@localhost:5433/csip",
            "CSIP_REDIS_URL": "redis://localhost:6379/0",
            "CSIP_EMBEDDING_MODEL": "hash",
            "CSIP_EMBEDDING_DIMENSION": "1024",
            "CSIP_EMBEDDING_BATCH_SIZE": "8",
        },
        profile="local",
        python_version=(3, 9, 6),
    )

    assert report["ok"] is False
    assert "runtime.python_version" in _codes(report)


def test_vercel_frontend_preflight_does_not_require_backend_python_runtime():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "https://api.example.com",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
        },
        profile="vercel-frontend",
        python_version=(3, 9, 6),
    )

    assert report["ok"] is True
    assert "runtime.python_version" not in _codes(report)


def test_preflight_cli_guard_reports_unsupported_python_before_backend_import():
    script_path = REPO_ROOT / "scripts" / "preflight-deployment.py"
    spec = importlib.util.spec_from_file_location("csip_preflight_deployment", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    message = module.unsupported_python_runtime_message((3, 9, 6))

    assert message is not None
    assert "Python 3.11+" in message
    assert "Python 3.9.6" in message


def test_preflight_cli_loads_repeatable_env_files_in_order(tmp_path, monkeypatch):
    script_path = REPO_ROOT / "scripts" / "preflight-deployment.py"
    spec = importlib.util.spec_from_file_location("csip_preflight_deployment", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    base_env = tmp_path / "base.env"
    override_env = tmp_path / "override.env"
    base_env.write_text("CSIP_PREFLIGHT_LAYERED=base\nCSIP_PREFLIGHT_SHARED=base\n")
    override_env.write_text("CSIP_PREFLIGHT_SHARED=override\n")
    monkeypatch.setenv("CSIP_PREFLIGHT_SHARED", "process")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "preflight-deployment.py",
            "--profile",
            "hetzner",
            "--env-file",
            str(base_env),
            "--env-file",
            str(override_env),
        ],
    )

    args = module.parse_args()
    env = module.build_env(args)

    assert args.env_file == [str(base_env), str(override_env)]
    assert env["CSIP_PREFLIGHT_LAYERED"] == "base"
    assert env["CSIP_PREFLIGHT_SHARED"] == "process"


def test_managed_backend_rejects_local_services_and_filesystem_storage():
    report = run_deployment_preflight(
        _production_env(
            CSIP_DATABASE_URL="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
            CSIP_REDIS_URL="redis://:strong-redis@redis:6379/0",
            CSIP_DOCUMENT_STORAGE_BACKEND="filesystem",
            CSIP_DOCUMENT_STORAGE_PATH="/app/data/document_sources",
            CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="paired-document-archive",
        ),
        profile="managed-backend",
    )

    assert report["ok"] is False
    assert {
        "database.managed_host",
        "redis.managed_host",
        "storage.filesystem_managed",
    }.issubset(_codes(report))


def test_database_pool_settings_are_validated():
    report = run_deployment_preflight(
        _production_env(
            CSIP_DB_POOL_SIZE="0",
            CSIP_DB_MAX_OVERFLOW="-1",
            CSIP_DB_POOL_TIMEOUT="not-a-number",
        ),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "database.pool_invalid" in _codes(report)


def test_crawl_and_sitemap_limits_are_validated():
    report = run_deployment_preflight(
        _production_env(
            CSIP_MAX_PAGES_PER_CRAWL="0",
            CSIP_CRAWL_DELAY_SECONDS="-1",
            CSIP_MAX_SITEMAP_BYTES="not-a-number",
            CSIP_MAX_SITEMAP_INDEX_CHILDREN="0",
            CSIP_CRAWL_ALLOWED_PORTS="443,abc,70000",
        ),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert {"crawler.limit_invalid", "crawler.ports"}.issubset(_codes(report))


def test_task_recovery_windows_are_validated():
    report = run_deployment_preflight(
        _production_env(
            CSIP_TASK_RUN_STALE_AFTER_MINUTES="10",
            CSIP_TASK_RUN_HEARTBEAT_SECONDS="600",
            CSIP_CELERY_VISIBILITY_TIMEOUT_SECONDS="300",
            CSIP_CELERY_WORKER_STOP_GRACE_PERIOD="5m",
        ),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert {"task.heartbeat_window", "task.visibility_timeout", "task.stop_grace_period"}.issubset(_codes(report))
    assert "heartbeat=600s" in _finding(report, "task.heartbeat_window")["detail"]
    assert "visibility_timeout=300s" in _finding(report, "task.visibility_timeout")["detail"]
    assert "stop_grace=300s" in _finding(report, "task.stop_grace_period")["detail"]


def test_runtime_ingest_ontology_and_seo_limits_are_validated():
    report = run_deployment_preflight(
        _production_env(
            CSIP_MAX_UPLOAD_BYTES="0",
            CSIP_TASK_RUN_STALE_AFTER_MINUTES="0",
            CSIP_TASK_RUN_HEARTBEAT_SECONDS="not-a-number",
            CSIP_CELERY_VISIBILITY_TIMEOUT_SECONDS="0",
            CSIP_CELERY_WORKER_STOP_GRACE_PERIOD="not-a-duration",
            CSIP_PDF_OCR_MAX_PAGES="0",
            CSIP_PDF_OCR_DPI="500",
            CSIP_PDF_OCR_LANGUAGE="",
            CSIP_ONTOLOGY_MAX_DEPTH="0",
            CSIP_ONTOLOGY_MAX_NODES="not-a-number",
            CSIP_ONTOLOGY_MAX_CHILDREN_PER_NODE="0",
            CSIP_SEO_SERP_INTENT_LIMIT="-1",
        ),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert {
        "runtime.limit_invalid",
        "task.resilience_invalid",
        "ingest.pdf_ocr_invalid",
        "ingest.pdf_ocr_language",
        "ontology.limit_invalid",
        "seo.intent_limit_invalid",
    }.issubset(_codes(report))


def test_production_preflight_rejects_development_database_credentials():
    report = run_deployment_preflight(
        _production_env(
            CSIP_DATABASE_URL="postgresql+asyncpg://csip:csip_dev_only@postgres:5432/csip",
        ),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "database.dev_credentials" in _codes(report)


def test_local_preflight_allows_development_database_credentials():
    report = run_deployment_preflight(
        {
            "CSIP_CORS_ORIGINS": "http://localhost:3000",
            "CSIP_DATABASE_URL": "postgresql+asyncpg://csip:csip_dev_only@localhost:5433/csip",
            "CSIP_REDIS_URL": "redis://localhost:6379/0",
            "CSIP_EMBEDDING_MODEL": "hash",
            "CSIP_EMBEDDING_DIMENSION": "1024",
            "CSIP_EMBEDDING_BATCH_SIZE": "8",
        },
        profile="local",
    )

    assert report["ok"] is True
    assert "database.dev_credentials" not in _codes(report)


def test_production_preflight_rejects_sql_echo():
    report = run_deployment_preflight(
        _production_env(CSIP_DB_ECHO="true"),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "database.echo" in _codes(report)


def test_production_preflight_rejects_docs_enabled():
    report = run_deployment_preflight(
        _production_env(CSIP_DOCS_ENABLED="true"),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "runtime.docs" in _codes(report)


def test_managed_backend_warns_when_pool_capacity_is_high():
    report = run_deployment_preflight(
        _production_env(
            CSIP_DATABASE_URL="postgresql+asyncpg://csip:strong-password@db.example.com:5432/csip",
            CSIP_REDIS_URL="redis://:strong-redis@redis.example.com:6379/0",
            CSIP_RATE_LIMIT_STORAGE_URL="redis://:strong-redis@redis.example.com:6379/1",
            CSIP_DB_POOL_SIZE="15",
            CSIP_DB_MAX_OVERFLOW="10",
            CSIP_DATABASE_ENCRYPTION_AT_REST="managed-provider",
            CSIP_DATABASE_RECOVERY_STRATEGY="managed-pitr",
        ),
        profile="managed-backend",
    )

    assert report["ok"] is True
    assert "database.pool_managed_size" in _codes(report)


def test_production_preflight_requires_encryption_at_rest_declarations():
    report = run_deployment_preflight(
        _production_env(
            CSIP_DATABASE_ENCRYPTION_AT_REST="",
            CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST="",
            CSIP_BACKUP_ENCRYPTION_AT_REST="",
        ),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert {
        "storage.encryption_database",
        "storage.encryption_documents",
        "storage.encryption_backups",
    }.issubset(_codes(report))


def test_managed_backend_requires_provider_managed_database_encryption():
    report = run_deployment_preflight(
        _production_env(
            CSIP_DATABASE_URL="postgresql+asyncpg://csip:strong-password@db.example.com:5432/csip",
            CSIP_REDIS_URL="redis://:strong-redis@redis.example.com:6379/0",
            CSIP_RATE_LIMIT_STORAGE_URL="redis://:strong-redis@redis.example.com:6379/1",
            CSIP_DATABASE_ENCRYPTION_AT_REST="host-volume",
            CSIP_DATABASE_RECOVERY_STRATEGY="managed-pitr",
        ),
        profile="managed-backend",
    )

    assert report["ok"] is False
    assert "storage.encryption_database" in _codes(report)


def test_postgres_document_storage_can_inherit_database_encryption():
    report = run_deployment_preflight(
        _production_env(
            CSIP_DOCUMENT_STORAGE_BACKEND="postgres",
            CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST="database",
            CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="database-backup",
        ),
        profile="hetzner",
    )

    assert report["ok"] is True


def test_filesystem_document_storage_requires_absolute_non_ephemeral_path():
    relative_report = run_deployment_preflight(
        _production_env(
            CSIP_DOCUMENT_STORAGE_BACKEND="filesystem",
            CSIP_DOCUMENT_STORAGE_PATH="data/document_sources",
            CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY="docker-volume",
            CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="paired-document-archive",
            CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST="host-volume",
            CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP="1",
        ),
        profile="hetzner",
    )
    ephemeral_report = run_deployment_preflight(
        _production_env(
            CSIP_DOCUMENT_STORAGE_BACKEND="filesystem",
            CSIP_DOCUMENT_STORAGE_PATH="/tmp/csip/document_sources",
            CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY="docker-volume",
            CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="paired-document-archive",
            CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST="host-volume",
            CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP="1",
        ),
        profile="hetzner",
    )
    durable_report = run_deployment_preflight(
        _production_env(
            CSIP_DOCUMENT_STORAGE_BACKEND="filesystem",
            CSIP_DOCUMENT_STORAGE_PATH="/app/data/document_sources",
            CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY="docker-volume",
            CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="paired-document-archive",
            CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST="host-volume",
            CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP="1",
        ),
        profile="hetzner",
    )

    assert "storage.filesystem_absolute" in _codes(relative_report)
    assert "storage.filesystem_ephemeral" in _codes(ephemeral_report)
    assert durable_report["ok"] is True


def test_filesystem_document_storage_requires_declared_durability_boundary():
    missing_report = run_deployment_preflight(
        _production_env(
            CSIP_DOCUMENT_STORAGE_BACKEND="filesystem",
            CSIP_DOCUMENT_STORAGE_PATH="/app/data/document_sources",
            CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY="",
            CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="paired-document-archive",
            CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST="host-volume",
            CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP="1",
        ),
        profile="hetzner",
    )
    invalid_report = run_deployment_preflight(
        _production_env(
            CSIP_DOCUMENT_STORAGE_BACKEND="filesystem",
            CSIP_DOCUMENT_STORAGE_PATH="/app/data/document_sources",
            CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY="container-layer",
            CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="paired-document-archive",
            CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST="host-volume",
            CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP="1",
        ),
        profile="hetzner",
    )

    assert missing_report["ok"] is False
    assert invalid_report["ok"] is False
    assert "storage.filesystem_durability" in _codes(missing_report)
    assert "storage.filesystem_durability" in _codes(invalid_report)


def test_filesystem_document_storage_requires_restore_document_archive():
    report = run_deployment_preflight(
        _production_env(
            CSIP_DOCUMENT_STORAGE_BACKEND="filesystem",
            CSIP_DOCUMENT_STORAGE_PATH="/app/data/document_sources",
            CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY="docker-volume",
            CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="paired-document-archive",
            CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST="host-volume",
            CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP="0",
        ),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "backup.document_archive_required" in _codes(report)


def test_hetzner_s3_document_storage_requires_https_endpoint():
    missing_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL=""),
        profile="hetzner",
    )
    insecure_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL="http://s3.hel1.your-objectstorage.com"),
        profile="hetzner",
    )
    managed_aws_default_report = run_deployment_preflight(
        _production_env(
            CSIP_DATABASE_URL="postgresql+asyncpg://csip:strong-password@db.example.com:5432/csip",
            CSIP_REDIS_URL="redis://:strong-redis@redis.example.com:6379/0",
            CSIP_RATE_LIMIT_STORAGE_URL="redis://:strong-redis@redis.example.com:6379/1",
            CSIP_DATABASE_ENCRYPTION_AT_REST="managed-provider",
            CSIP_DATABASE_RECOVERY_STRATEGY="managed-pitr",
            CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL="",
        ),
        profile="managed-backend",
    )

    assert missing_report["ok"] is False
    assert "storage.s3_endpoint" in _codes(missing_report)
    assert insecure_report["ok"] is False
    assert "storage.s3_endpoint" in _codes(insecure_report)
    assert managed_aws_default_report["ok"] is True
    assert "storage.s3_endpoint" not in _codes(managed_aws_default_report)


def test_production_s3_document_storage_rejects_private_or_credentialed_endpoint_without_leaking_secret():
    private_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL="https://10.0.0.12"),
        profile="hetzner",
    )
    credentialed_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL="https://access:source-secret@s3.example.com"),
        profile="hetzner",
    )
    path_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL="https://s3.example.com/private?token=source-secret"),
        profile="hetzner",
    )

    assert private_report["ok"] is False
    assert credentialed_report["ok"] is False
    assert path_report["ok"] is False
    assert "storage.s3_endpoint" in _codes(private_report)
    assert "storage.s3_endpoint" in _codes(credentialed_report)
    assert "storage.s3_endpoint" in _codes(path_report)
    assert "private" in _finding(private_report, "storage.s3_endpoint")["detail"]
    assert "credentials" in _finding(credentialed_report, "storage.s3_endpoint")["detail"]
    assert "origin only" in _finding(path_report, "storage.s3_endpoint")["detail"]
    assert "source-secret" not in str(credentialed_report)
    assert "source-secret" not in str(path_report)


def test_s3_document_storage_requires_recovery_strategy():
    missing_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY=""),
        profile="hetzner",
    )
    invalid_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="paired-document-archive"),
        profile="hetzner",
    )
    bucket_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="bucket-replication"),
        profile="hetzner",
    )

    assert missing_report["ok"] is False
    assert invalid_report["ok"] is False
    assert "storage.document_recovery_strategy" in _codes(missing_report)
    assert "storage.document_recovery_strategy" in _codes(invalid_report)
    assert bucket_report["ok"] is True


def test_document_storage_preflight_rejects_unsafe_prefixes():
    empty_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_S3_PREFIX=""),
        profile="hetzner",
    )
    absolute_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_S3_PREFIX="/document-sources"),
        profile="hetzner",
    )
    traversal_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_S3_PREFIX="document-sources/../other"),
        profile="hetzner",
    )
    nested_report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_S3_PREFIX="prod/document-sources"),
        profile="hetzner",
    )

    assert "storage.prefix" in _codes(empty_report)
    assert "storage.prefix" in _codes(absolute_report)
    assert "storage.prefix" in _codes(traversal_report)
    assert nested_report["ok"] is True


def test_filesystem_document_storage_requires_paired_archive_recovery_strategy():
    missing_report = run_deployment_preflight(
        _production_env(
            CSIP_DOCUMENT_STORAGE_BACKEND="filesystem",
            CSIP_DOCUMENT_STORAGE_PATH="/app/data/document_sources",
            CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY="docker-volume",
            CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="",
            CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST="host-volume",
            CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP="1",
        ),
        profile="hetzner",
    )
    invalid_report = run_deployment_preflight(
        _production_env(
            CSIP_DOCUMENT_STORAGE_BACKEND="filesystem",
            CSIP_DOCUMENT_STORAGE_PATH="/app/data/document_sources",
            CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY="docker-volume",
            CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY="bucket-versioning",
            CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST="host-volume",
            CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP="1",
        ),
        profile="hetzner",
    )

    assert missing_report["ok"] is False
    assert invalid_report["ok"] is False
    assert "storage.document_recovery_strategy" in _codes(missing_report)
    assert "storage.document_recovery_strategy" in _codes(invalid_report)


def test_local_s3_document_storage_allows_http_endpoint():
    report = run_deployment_preflight(
        _production_env(CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL="http://localhost:9000"),
        profile="local",
    )

    assert "storage.s3_endpoint" not in _codes(report)


def test_production_preflight_requires_database_recovery_strategy():
    missing_report = run_deployment_preflight(
        _production_env(CSIP_DATABASE_RECOVERY_STRATEGY=""),
        profile="hetzner",
    )
    invalid_report = run_deployment_preflight(
        _production_env(CSIP_DATABASE_RECOVERY_STRATEGY="manual"),
        profile="hetzner",
    )

    assert missing_report["ok"] is False
    assert invalid_report["ok"] is False
    assert "database.recovery_strategy" in _codes(missing_report)
    assert "database.recovery_strategy" in _codes(invalid_report)


def test_production_preflight_warns_when_retention_approval_queue_is_not_required():
    report = run_deployment_preflight(
        _production_env(CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVED_REQUEST="false"),
        profile="hetzner",
    )

    assert report["ok"] is True
    assert "retention.approval_request" in _codes(report)


def test_production_preflight_accepts_retention_approval_queue_requirement():
    report = run_deployment_preflight(
        _production_env(CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVED_REQUEST="true"),
        profile="hetzner",
    )

    assert report["ok"] is True
    assert "retention.approval_request" not in _codes(report)


def test_managed_backend_requires_pitr_or_provider_snapshots():
    weak_report = run_deployment_preflight(
        _production_env(
            CSIP_DATABASE_URL="postgresql+asyncpg://csip:strong-password@db.example.com:5432/csip",
            CSIP_REDIS_URL="redis://:strong-redis@redis.example.com:6379/0",
            CSIP_RATE_LIMIT_STORAGE_URL="redis://:strong-redis@redis.example.com:6379/1",
            CSIP_DATABASE_ENCRYPTION_AT_REST="managed-provider",
            CSIP_DATABASE_RECOVERY_STRATEGY="scheduled-backups",
        ),
        profile="managed-backend",
    )
    pitr_report = run_deployment_preflight(
        _production_env(
            CSIP_DATABASE_URL="postgresql+asyncpg://csip:strong-password@db.example.com:5432/csip",
            CSIP_REDIS_URL="redis://:strong-redis@redis.example.com:6379/0",
            CSIP_RATE_LIMIT_STORAGE_URL="redis://:strong-redis@redis.example.com:6379/1",
            CSIP_DATABASE_ENCRYPTION_AT_REST="managed-provider",
            CSIP_DATABASE_RECOVERY_STRATEGY="managed-pitr",
        ),
        profile="managed-backend",
    )

    assert weak_report["ok"] is False
    assert "database.recovery_strategy" in _codes(weak_report)
    assert pitr_report["ok"] is True


def test_vercel_frontend_requires_public_api_origin_and_clerk_key():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "http://localhost:8001",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is False
    assert {"vercel.api_origin_https", "vercel.clerk_publishable"}.issubset(_codes(report))


def test_vercel_frontend_rejects_private_api_origin():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "https://10.0.0.12",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is False
    finding = _finding(report, "vercel.api_origin_https")
    assert finding["level"] == "fail"
    assert "private" in finding["detail"]


def test_vercel_frontend_rejects_credentialed_api_origin_without_leaking_secret():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "https://user:backend-secret@api.example.com",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is False
    finding = _finding(report, "vercel.api_origin_https")
    assert finding["level"] == "fail"
    assert "credentials" in finding["detail"]
    assert "backend-secret" not in str(report)


def test_vercel_frontend_rejects_api_origin_path_query_or_fragment_without_leaking_query():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "https://api.example.com",
            "NEXT_PUBLIC_API_URL": "https://api.example.com/api/v1?token=browser-secret#fragment",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is False
    finding = _finding(report, "vercel.api_origin_https")
    assert finding["level"] == "fail"
    assert "NEXT_PUBLIC_API_URL" in finding["detail"]
    assert "origin only" in finding["detail"]
    assert "browser-secret" not in str(report)


def test_vercel_frontend_accepts_clean_frontend_env():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "https://api.example.com",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is True


def test_vercel_frontend_accepts_public_browser_api_origin_without_server_origin():
    report = run_deployment_preflight(
        {
            "NEXT_PUBLIC_API_URL": "https://api.example.com",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is True


def test_vercel_frontend_rejects_unsafe_browser_api_origin_even_with_safe_server_origin():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "https://api.example.com",
            "NEXT_PUBLIC_API_URL": "http://localhost:8001",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is False
    finding = _finding(report, "vercel.api_origin_https")
    assert finding["level"] == "fail"
    assert "NEXT_PUBLIC_API_URL" in finding["detail"]
    assert "HTTPS" in finding["detail"]


def test_vercel_frontend_rejects_backend_runtime_env_and_secrets():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "https://api.example.com",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
            "CSIP_DATABASE_URL": "postgresql+asyncpg://csip:secret@db.example.com:5432/csip",
            "CSIP_REDIS_URL": "redis://:secret@redis.example.com:6379/0",
            "CSIP_RATE_LIMIT_STORAGE_URL": "redis://:secret@redis.example.com:6379/1",
            "CSIP_DOCUMENT_STORAGE_BACKEND": "s3",
            "CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY": "docker-volume",
            "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "bucket-versioning",
            "CSIP_DOCUMENT_STORAGE_S3_BUCKET": "csip-documents",
            "CSIP_DEFAULT_LLM": "gpt-4o-mini",
            "CSIP_LLM_REQUEST_TIMEOUT_SECONDS": "90",
            "CSIP_ANTHROPIC_FALLBACK_LLM": "claude-haiku-4-5",
            "CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM": "true",
            "CSIP_ALLOW_ANTHROPIC_ONLY_LLM": "true",
            "CSIP_API_TOKEN_ROLE": "owner",
            "CSIP_EMBEDDING_DIMENSION": "1024",
            "CSIP_INTERNAL_CONTRACT_DEFAULT_PLAN": "enterprise",
            "CSIP_LOG_LEVEL": "INFO",
            "CSIP_RAG_CONTEXT_MIN_RELEVANCE": "0.3",
            "CSIP_TASK_RUN_HEARTBEAT_SECONDS": "30",
            "CSIP_CELERY_WORKER_STOP_GRACE_PERIOD": "10m",
            "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVAL_REFERENCE": "true",
            "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVED_REQUEST": "true",
            "CSIP_MAX_SITEMAP_BYTES": "10485760",
            "CSIP_NEW_BACKEND_SETTING": "future-backend-only",
            "CSIP_OPENAI_API_KEY": "sk-proj-secret",
            "CSIP_STRIPE_SECRET_KEY": "sk_live_secret",
            "CSIP_DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY": "source-storage-secret",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is False
    assert _finding(report, "vercel.backend_env")["level"] == "fail"
    assert _finding(report, "vercel.backend_secret")["level"] == "fail"
    assert "CSIP_DATABASE_URL" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_DEFAULT_LLM" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_LLM_REQUEST_TIMEOUT_SECONDS" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_ANTHROPIC_FALLBACK_LLM" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_ALLOW_ANTHROPIC_ONLY_LLM" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_API_TOKEN_ROLE" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_EMBEDDING_DIMENSION" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_INTERNAL_CONTRACT_DEFAULT_PLAN" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_LOG_LEVEL" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_RAG_CONTEXT_MIN_RELEVANCE" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_TASK_RUN_HEARTBEAT_SECONDS" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_CELERY_WORKER_STOP_GRACE_PERIOD" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVAL_REFERENCE" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVED_REQUEST" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_MAX_SITEMAP_BYTES" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_NEW_BACKEND_SETTING" in _finding(report, "vercel.backend_env")["detail"]
    assert "CSIP_OPENAI_API_KEY" in _finding(report, "vercel.backend_secret")["detail"]
    assert "sk-proj-secret" not in str(report)
    assert "source-storage-secret" not in str(report)


def test_vercel_frontend_rejects_unprefixed_backend_env_and_secrets():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "https://api.example.com",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
            "DATABASE_URL": "postgresql://csip:db-secret@db.example.com:5432/csip",
            "POSTGRES_PRISMA_URL": "postgresql://csip:pool-secret@db.example.com:5432/csip",
            "REDIS_URL": "redis://:redis-secret@redis.example.com:6379/0",
            "UPSTASH_REDIS_REST_URL": "https://redis.example.com",
            "UPSTASH_REDIS_REST_TOKEN": "upstash-secret",
            "DOCUMENT_STORAGE_S3_BUCKET": "csip-document-sources",
            "DOCUMENT_STORAGE_S3_ENDPOINT_URL": "https://s3.example.com",
            "DOCUMENT_STORAGE_S3_REGION": "hel1",
            "DOCUMENT_STORAGE_S3_ACCESS_KEY_ID": "document-access-key",
            "DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY": "document-secret-key",
            "BACKUP_S3_BUCKET": "csip-backups",
            "BACKUP_S3_ACCESS_KEY_ID": "backup-access-key",
            "BACKUP_S3_SECRET_ACCESS_KEY": "backup-secret-key",
            "AWS_SESSION_TOKEN": "temporary-aws-token",
            "OPENAI_API_KEY": "sk-proj-unprefixed",
            "ANTHROPIC_API_KEY": "sk-ant-unprefixed",
            "CLERK_SECRET_KEY": "sk_live_clerk_secret",
            "STRIPE_SECRET_KEY": "sk_live_secret",
            "STRIPE_WEBHOOK_SECRET": "whsec_secret",
            "STRIPE_PRICE_ID_PRO": "price_pro",
            "STRIPE_PUBLISHABLE_KEY": "pk_live_backend_only",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is False
    runtime_finding = _finding(report, "vercel.backend_env")
    secret_finding = _finding(report, "vercel.backend_secret")
    assert runtime_finding["level"] == "fail"
    assert secret_finding["level"] == "fail"
    assert "DATABASE_URL" in runtime_finding["detail"]
    assert "BACKUP_S3_BUCKET" in runtime_finding["detail"]
    assert "DOCUMENT_STORAGE_S3_BUCKET" in runtime_finding["detail"]
    assert "DOCUMENT_STORAGE_S3_ENDPOINT_URL" in runtime_finding["detail"]
    assert "DOCUMENT_STORAGE_S3_REGION" in runtime_finding["detail"]
    assert "REDIS_URL" in runtime_finding["detail"]
    assert "STRIPE_PRICE_ID_PRO" in runtime_finding["detail"]
    assert "STRIPE_PUBLISHABLE_KEY" in runtime_finding["detail"]
    assert "UPSTASH_REDIS_REST_URL" in runtime_finding["detail"]
    assert "AWS_SESSION_TOKEN" in secret_finding["detail"]
    assert "BACKUP_S3_ACCESS_KEY_ID" in secret_finding["detail"]
    assert "BACKUP_S3_SECRET_ACCESS_KEY" in secret_finding["detail"]
    assert "DATABASE_URL" in secret_finding["detail"]
    assert "DOCUMENT_STORAGE_S3_ACCESS_KEY_ID" in secret_finding["detail"]
    assert "DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY" in secret_finding["detail"]
    assert "POSTGRES_PRISMA_URL" in secret_finding["detail"]
    assert "REDIS_URL" in secret_finding["detail"]
    assert "UPSTASH_REDIS_REST_TOKEN" in secret_finding["detail"]
    assert "OPENAI_API_KEY" in secret_finding["detail"]
    assert "ANTHROPIC_API_KEY" in secret_finding["detail"]
    assert "CLERK_SECRET_KEY" in secret_finding["detail"]
    assert "STRIPE_SECRET_KEY" in secret_finding["detail"]
    assert "db-secret" not in str(report)
    assert "redis-secret" not in str(report)
    assert "backup-secret-key" not in str(report)
    assert "document-access-key" not in str(report)
    assert "document-secret-key" not in str(report)
    assert "temporary-aws-token" not in str(report)
    assert "sk-proj-unprefixed" not in str(report)
    assert "upstash-secret" not in str(report)


def test_vercel_frontend_rejects_backend_billing_runtime_env():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "https://api.example.com",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
            "CSIP_BILLING_MODE": "stripe",
            "CSIP_STRIPE_PUBLISHABLE_KEY": "pk_live_backend_only",
            "CSIP_STRIPE_PRICE_ID_PRO": "price_pro",
            "CSIP_STRIPE_PRICE_ID_ENTERPRISE": "price_enterprise",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is False
    finding = _finding(report, "vercel.backend_env")
    assert finding["level"] == "fail"
    assert "CSIP_BILLING_MODE" in finding["detail"]
    assert "CSIP_STRIPE_PRICE_ID_PRO" in finding["detail"]
    assert "pk_live_backend_only" not in str(report)


def test_vercel_frontend_rejects_local_clerk_middleware_bypass():
    report = run_deployment_preflight(
        {
            "CSIP_SERVER_API_ORIGIN": "https://api.example.com",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_live_test",
            "CSIP_BYPASS_CLERK_MIDDLEWARE": "true",
        },
        profile="vercel-frontend",
    )

    assert report["ok"] is False
    finding = _finding(report, "vercel.clerk_bypass")
    assert finding["level"] == "fail"
    assert "local-only" in finding["message"]


def test_stripe_mode_requires_gateway_secrets():
    report = run_deployment_preflight(
        _production_env(CSIP_BILLING_MODE="stripe"),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "billing.stripe_missing" in _codes(report)


def test_stripe_mode_accepts_public_https_redirect_origin():
    report = run_deployment_preflight(_stripe_env(), profile="hetzner")

    assert report["ok"] is True
    assert "billing.redirect_origins" not in _codes(report)
    assert "billing.stripe_missing" not in _codes(report)


def test_local_stripe_mode_allows_localhost_redirect_origin():
    report = run_deployment_preflight(
        _stripe_env(CSIP_CORS_ORIGINS="http://localhost:3001"),
        profile="local",
    )

    assert report["ok"] is True
    assert "billing.redirect_origins" not in _codes(report)


def test_stripe_mode_requires_public_https_redirect_origin():
    report = run_deployment_preflight(
        _stripe_env(CSIP_CORS_ORIGINS="http://app.example.com"),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "billing.redirect_origins" in _codes(report)
    assert _finding(report, "billing.redirect_origins")["message"] == (
        "Stripe billing needs at least one public HTTPS frontend origin in "
        "CSIP_CORS_ORIGINS for checkout and portal redirects"
    )


def test_openai_key_required_by_default_but_can_be_overridden():
    env = _production_env(CSIP_OPENAI_API_KEY="", CSIP_ANTHROPIC_API_KEY="sk-ant-test")

    strict_report = run_deployment_preflight(env, profile="hetzner")
    override_report = run_deployment_preflight(env, profile="hetzner", allow_anthropic_only=True)
    env_override_report = run_deployment_preflight(
        {
            **env,
            "CSIP_ALLOW_ANTHROPIC_ONLY_LLM": "true",
        },
        profile="hetzner",
    )

    assert "llm.openai" in _codes(strict_report)
    assert "llm.openai" not in _codes(override_report)
    assert "llm.openai" not in _codes(env_override_report)


def test_gpt_first_preflight_rejects_anthropic_only_overrides():
    env = _production_env(
        CSIP_OPENAI_API_KEY="sk-proj-secret",
        CSIP_ANTHROPIC_API_KEY="sk-ant-test",
        CSIP_ALLOW_ANTHROPIC_ONLY_LLM="true",
    )

    env_override_report = run_deployment_preflight(env, profile="hetzner", require_gpt_first=True)
    cli_override_report = run_deployment_preflight(
        _production_env(CSIP_OPENAI_API_KEY="sk-proj-secret", CSIP_ANTHROPIC_API_KEY="sk-ant-test"),
        profile="hetzner",
        allow_anthropic_only=True,
        require_gpt_first=True,
    )

    assert "llm.gpt_first" in _codes(env_override_report)
    assert "llm.gpt_first" in _codes(cli_override_report)


def test_production_preflight_rejects_empty_default_llm():
    report = run_deployment_preflight(
        _production_env(CSIP_DEFAULT_LLM=""),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "llm.default_model" in _codes(report)


def test_production_preflight_rejects_claude_default_case_insensitively():
    report = run_deployment_preflight(
        _production_env(CSIP_DEFAULT_LLM=" Claude-3-5-Sonnet-Latest "),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "llm.default_model" in _codes(report)


def test_production_preflight_rejects_unknown_non_openai_default_model():
    report = run_deployment_preflight(
        _production_env(CSIP_DEFAULT_LLM="llama-3.1-70b"),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "llm.default_model" in _codes(report)


def test_production_preflight_allows_openai_o_series_default_model():
    report = run_deployment_preflight(
        _production_env(CSIP_DEFAULT_LLM="o4-mini"),
        profile="hetzner",
    )

    assert "llm.default_model" not in _codes(report)


def test_anthropic_only_preflight_still_rejects_unknown_default_model():
    env = _production_env(
        CSIP_OPENAI_API_KEY="",
        CSIP_ANTHROPIC_API_KEY="sk-ant-test",
        CSIP_DEFAULT_LLM="mistral-large",
    )
    report = run_deployment_preflight(env, profile="hetzner", allow_anthropic_only=True)

    assert report["ok"] is False
    assert "llm.default_model" in _codes(report)


def test_anthropic_only_preflight_allows_explicit_claude_default_model():
    env = _production_env(
        CSIP_OPENAI_API_KEY="",
        CSIP_ANTHROPIC_API_KEY="sk-ant-test",
        CSIP_DEFAULT_LLM="claude-3-5-sonnet-latest",
        CSIP_ALLOW_ANTHROPIC_ONLY_LLM="true",
    )

    report = run_deployment_preflight(env, profile="hetzner")

    assert report["ok"] is True
    assert "llm.openai" not in _codes(report)
    assert "llm.default_model" not in _codes(report)


def test_production_preflight_rejects_invalid_anthropic_fallback_model():
    report = run_deployment_preflight(
        _production_env(
            CSIP_ANTHROPIC_API_KEY="sk-ant-test",
            CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM="true",
            CSIP_ANTHROPIC_FALLBACK_LLM="gpt-4o",
        ),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "llm.anthropic_fallback_model" in _codes(report)


def test_production_preflight_warns_when_anthropic_key_is_configured_but_fallback_disabled():
    report = run_deployment_preflight(
        _production_env(CSIP_ANTHROPIC_API_KEY="sk-ant-test"),
        profile="hetzner",
    )

    assert report["ok"] is True
    assert "llm.anthropic_fallback_disabled" in _codes(report)


def test_production_preflight_ignores_invalid_anthropic_fallback_model_when_disabled():
    report = run_deployment_preflight(
        _production_env(
            CSIP_ANTHROPIC_API_KEY="sk-ant-test",
            CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM="false",
            CSIP_ANTHROPIC_FALLBACK_LLM="gpt-4o",
        ),
        profile="hetzner",
    )

    assert "llm.anthropic_fallback_model" not in _codes(report)


def test_production_preflight_rejects_non_numeric_llm_timeout():
    report = run_deployment_preflight(
        _production_env(CSIP_LLM_REQUEST_TIMEOUT_SECONDS="slow"),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "llm.timeout" in _codes(report)


def test_production_preflight_rejects_subsecond_llm_timeout():
    report = run_deployment_preflight(
        _production_env(CSIP_LLM_REQUEST_TIMEOUT_SECONDS="0.5"),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "llm.timeout" in _codes(report)


def test_openai_embedding_model_requires_openai_key_even_with_anthropic_generation_override():
    env = _production_env(
        CSIP_OPENAI_API_KEY="",
        CSIP_ANTHROPIC_API_KEY="sk-ant-test",
        CSIP_EMBEDDING_MODEL="text-embedding-3-small",
    )

    report = run_deployment_preflight(env, profile="hetzner", allow_anthropic_only=True)

    assert report["ok"] is False
    assert "embedding.openai_key" in _codes(report)


def test_embedding_dimension_must_match_current_pgvector_column():
    report = run_deployment_preflight(
        _production_env(CSIP_EMBEDDING_DIMENSION="1536"),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "embedding.dimension" in _codes(report)


def test_embedding_batch_size_is_validated():
    report = run_deployment_preflight(
        _production_env(CSIP_EMBEDDING_BATCH_SIZE="0"),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert "embedding.batch_size" in _codes(report)


def test_production_preflight_validates_rag_and_coverage_tuning():
    report = run_deployment_preflight(
        _production_env(
            CSIP_RAG_BM25_CACHE_TTL_SECONDS="0",
            CSIP_RAG_CHUNK_MAX_CHARS="100",
            CSIP_RAG_CHUNK_OVERLAP_CHARS="100",
            CSIP_RAG_SEARCH_OVERSAMPLE_FACTOR="0",
            CSIP_RAG_CONTEXT_MIN_RELEVANCE="1.2",
            CSIP_RAG_CONTEXT_FALLBACK_RESULTS="0",
            CSIP_COVERAGE_SEARCH_RESULTS="0",
            CSIP_COVERAGE_MISSING_THRESHOLD="0.7",
            CSIP_COVERAGE_SHALLOW_THRESHOLD="0.6",
            CSIP_COVERAGE_STALE_FRESHNESS_THRESHOLD="1.5",
        ),
        profile="hetzner",
    )

    assert report["ok"] is False
    assert {
        "rag.tuning_invalid",
        "rag.chunk_overlap",
        "rag.relevance",
        "coverage.tuning_invalid",
        "coverage.threshold_invalid",
        "coverage.threshold_order",
    }.issubset(_codes(report))


def test_local_preflight_validates_rag_chunk_overlap_before_startup():
    report = run_deployment_preflight(
        {
            "CSIP_CORS_ORIGINS": "http://localhost:3000",
            "CSIP_DATABASE_URL": "postgresql+asyncpg://csip:csip_dev_only@localhost:5433/csip",
            "CSIP_REDIS_URL": "redis://localhost:6379/0",
            "CSIP_EMBEDDING_MODEL": "hash",
            "CSIP_EMBEDDING_DIMENSION": "1024",
            "CSIP_EMBEDDING_BATCH_SIZE": "8",
            "CSIP_RAG_CHUNK_MAX_CHARS": "128",
            "CSIP_RAG_CHUNK_OVERLAP_CHARS": "128",
        },
        profile="local",
    )

    assert report["ok"] is False
    assert "rag.chunk_overlap" in _codes(report)


def test_hash_embeddings_are_rejected_for_production_profiles_but_allowed_locally():
    production_report = run_deployment_preflight(
        _production_env(CSIP_EMBEDDING_MODEL="hash"),
        profile="hetzner",
    )
    local_report = run_deployment_preflight(
        {
            "CSIP_CORS_ORIGINS": "http://localhost:3000",
            "CSIP_DATABASE_URL": "postgresql+asyncpg://csip:csip_dev_only@postgres:5432/csip",
            "CSIP_REDIS_URL": "redis://redis:6379/0",
            "CSIP_EMBEDDING_MODEL": "hash",
            "CSIP_EMBEDDING_DIMENSION": "1024",
            "CSIP_EMBEDDING_BATCH_SIZE": "8",
        },
        profile="local",
    )

    assert production_report["ok"] is False
    assert "embedding.hash_model" in _codes(production_report)
    assert "embedding.hash_model" not in _codes(local_report)


def test_production_preflight_warns_when_using_local_transformer_embeddings():
    local_model_report = run_deployment_preflight(
        _production_env(CSIP_EMBEDDING_MODEL="BAAI/bge-m3"),
        profile="hetzner",
    )
    openai_model_report = run_deployment_preflight(
        _production_env(CSIP_EMBEDDING_MODEL="text-embedding-3-small"),
        profile="hetzner",
    )

    local_model_finding = _finding(local_model_report, "embedding.local_transformer_model")
    assert local_model_report["ok"] is True
    assert local_model_finding["level"] == "warn"
    assert "image-size" in local_model_finding["message"]
    assert "embedding.local_transformer_model" not in _codes(openai_model_report)


def test_production_requires_shared_rate_limit_storage():
    missing_report = run_deployment_preflight(
        _production_env(CSIP_RATE_LIMIT_STORAGE_URL=""),
        profile="hetzner",
    )
    disabled_report = run_deployment_preflight(
        _production_env(CSIP_RATE_LIMIT_ENABLED="false"),
        profile="hetzner",
    )

    assert "rate_limit.storage" in _codes(missing_report)
    assert "rate_limit.disabled" in _codes(disabled_report)
