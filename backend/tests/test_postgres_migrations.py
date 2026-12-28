import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import Uuid

from config import Settings
from models import (  # noqa: F401
    audit,
    billing,
    competitor,
    domain,
    gap,
    notification,
    ontology,
    strategy,
    task_run,
)
from models.domain import Base
from storage import postgres

INTERNAL_UUID_COLUMNS = (
    ("projects", "id"),
    ("domains", "id"),
    ("domains", "project_id"),
    ("competitor_domains", "id"),
    ("competitor_domains", "project_id"),
    ("content_gaps", "id"),
    ("content_gaps", "project_id"),
    ("topic_nodes", "id"),
    ("topic_nodes", "project_id"),
    ("topic_nodes", "parent_id"),
    ("strategy_recommendations", "id"),
    ("strategy_recommendations", "project_id"),
    ("strategy_recommendations", "strategy_run_id"),
    ("pages", "id"),
    ("pages", "domain_id"),
    ("competitor_pages", "id"),
    ("competitor_pages", "competitor_domain_id"),
    ("seo_data", "id"),
    ("seo_data", "gap_id"),
    ("subscriptions", "id"),
    ("usage_records", "id"),
    ("usage_records", "project_id"),
    ("gap_comments", "id"),
    ("gap_comments", "gap_id"),
    ("gap_comments", "project_id"),
    ("crawl_runs", "id"),
    ("crawl_runs", "project_id"),
    ("crawl_runs", "domain_id"),
    ("crawl_runs", "retry_of_run_id"),
    ("strategy_runs", "id"),
    ("strategy_runs", "project_id"),
    ("document_sources", "id"),
    ("document_sources", "project_id"),
    ("document_sources", "page_id"),
    ("crawl_run_urls", "id"),
    ("crawl_run_urls", "crawl_run_id"),
    ("crawl_run_urls", "page_id"),
    ("document_events", "id"),
    ("document_events", "project_id"),
    ("document_events", "page_id"),
    ("document_events", "document_source_id"),
    ("document_events", "retry_of_document_event_id"),
    ("document_retention_approvals", "id"),
    ("document_retention_approvals", "project_id"),
    ("document_retention_approvals", "page_id"),
    ("document_retention_approvals", "document_source_id"),
    ("strategy_recommendation_events", "id"),
    ("strategy_recommendation_events", "project_id"),
    ("strategy_recommendation_events", "recommendation_id"),
    ("task_runs", "id"),
    ("task_runs", "project_id"),
    ("project_members", "id"),
    ("project_members", "project_id"),
    ("notifications", "id"),
    ("notifications", "project_id"),
    ("audit_events", "id"),
    ("audit_events", "project_id"),
    ("strategy_recommendation_gap_links", "id"),
    ("strategy_recommendation_gap_links", "project_id"),
    ("strategy_recommendation_gap_links", "recommendation_id"),
    ("strategy_recommendation_gap_links", "gap_id"),
)


def test_to_sync_database_url_converts_asyncpg_scheme():
    assert (
        postgres.to_sync_database_url("postgresql+asyncpg://csip:secret@postgres:5432/csip")
        == "postgresql+psycopg://csip:secret@postgres:5432/csip"
    )


def test_database_engine_options_use_settings(monkeypatch):
    monkeypatch.setattr(postgres.settings, "debug", True, raising=False)
    monkeypatch.setattr(postgres.settings, "db_echo", True, raising=False)
    monkeypatch.setattr(postgres.settings, "db_pool_size", 3, raising=False)
    monkeypatch.setattr(postgres.settings, "db_max_overflow", 4, raising=False)
    monkeypatch.setattr(postgres.settings, "db_pool_timeout", 5, raising=False)
    monkeypatch.setattr(postgres.settings, "db_pool_recycle", 600, raising=False)

    assert postgres.database_engine_options() == {
        "echo": True,
        "pool_pre_ping": True,
        "pool_size": 3,
        "max_overflow": 4,
        "pool_timeout": 5,
        "pool_recycle": 600,
    }


def test_database_engine_options_do_not_enable_echo_from_debug(monkeypatch):
    monkeypatch.setattr(postgres.settings, "debug", True, raising=False)
    monkeypatch.setattr(postgres.settings, "db_echo", False, raising=False)
    monkeypatch.setattr(postgres.settings, "db_pool_size", 3, raising=False)
    monkeypatch.setattr(postgres.settings, "db_max_overflow", 4, raising=False)
    monkeypatch.setattr(postgres.settings, "db_pool_timeout", 5, raising=False)
    monkeypatch.setattr(postgres.settings, "db_pool_recycle", 600, raising=False)

    assert postgres.database_engine_options()["echo"] is False


def test_settings_reject_invalid_database_pool_size():
    with pytest.raises(ValueError, match="CSIP_DB_POOL_SIZE"):
        Settings(debug=True, db_pool_size=0)


def test_settings_reject_development_database_credentials_outside_debug():
    for database_url in [
        "postgresql+asyncpg://csip:csip@postgres:5432/csip",
        "postgresql+asyncpg://csip:csip_dev_only@postgres:5432/csip",
    ]:
        with pytest.raises(ValueError, match="CSIP_DATABASE_URL cannot use development"):
            Settings(
                debug=False,
                openai_api_key="sk-proj-test",
                database_url=database_url,
            )


def test_settings_allow_development_database_credentials_in_debug():
    settings = Settings(
        debug=True,
        database_url="postgresql+asyncpg://csip:csip_dev_only@localhost:5433/csip",
    )

    assert settings.database_url.endswith("@localhost:5433/csip")


def test_settings_reject_empty_default_llm():
    with pytest.raises(ValueError, match="CSIP_DEFAULT_LLM"):
        Settings(debug=True, default_llm=" ")


def test_settings_reject_claude_default_llm_outside_debug():
    with pytest.raises(ValueError, match="CSIP_DEFAULT_LLM"):
        Settings(
            debug=False,
            openai_api_key="sk-proj-test",
            default_llm=" Claude-3-5-Sonnet-Latest ",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
        )


def test_settings_reject_non_openai_default_llm_outside_debug():
    with pytest.raises(ValueError, match="CSIP_DEFAULT_LLM"):
        Settings(
            debug=False,
            openai_api_key="sk-proj-test",
            default_llm="llama-3.1-70b",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
        )


def test_settings_require_openai_key_for_gpt_first_production_path():
    with pytest.raises(ValueError, match="CSIP_OPENAI_API_KEY"):
        Settings(
            debug=False,
            openai_api_key=None,
            anthropic_api_key="sk-ant-test",
            default_llm="gpt-4o-mini",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
        )


def test_settings_allow_explicit_anthropic_only_production_drill():
    settings = Settings(
        debug=False,
        anthropic_api_key="sk-ant-test",
        allow_anthropic_only_llm=True,
        default_llm=" Claude-3-5-Sonnet-Latest ",
        database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
    )

    assert settings.allow_anthropic_only_llm is True
    assert settings.default_llm == " Claude-3-5-Sonnet-Latest "


def test_settings_allow_openai_o_series_default_llm_outside_debug():
    settings = Settings(
        debug=False,
        openai_api_key="sk-proj-test",
        default_llm="o4-mini",
        database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
    )

    assert settings.default_llm == "o4-mini"


def test_settings_reject_invalid_anthropic_fallback_model():
    with pytest.raises(ValueError, match="CSIP_ANTHROPIC_FALLBACK_LLM"):
        Settings(
            debug=True,
            anthropic_api_key="sk-ant-test",
            allow_anthropic_fallback_llm=True,
            anthropic_fallback_llm="gpt-4o",
        )


def test_settings_ignore_invalid_anthropic_fallback_model_when_fallback_disabled():
    settings = Settings(
        debug=True,
        anthropic_api_key="sk-ant-test",
        allow_anthropic_fallback_llm=False,
        anthropic_fallback_llm="gpt-4o",
    )

    assert settings.allow_anthropic_fallback_llm is False
    assert settings.anthropic_fallback_llm == "gpt-4o"


def test_settings_reject_non_positive_llm_timeout():
    with pytest.raises(ValueError, match="CSIP_LLM_REQUEST_TIMEOUT_SECONDS"):
        Settings(debug=True, llm_request_timeout_seconds=0)


def test_settings_reject_sql_echo_outside_debug():
    with pytest.raises(ValueError, match="CSIP_DB_ECHO"):
        Settings(
            debug=False,
            openai_api_key="sk-proj-test",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
            db_echo=True,
        )


def test_settings_allow_explicit_sql_echo_in_debug():
    settings = Settings(
        debug=True,
        database_url="postgresql+asyncpg://csip:csip_dev_only@localhost:5433/csip",
        db_echo=True,
    )

    assert settings.db_echo is True


def test_settings_reject_docs_enabled_outside_debug():
    with pytest.raises(ValueError, match="CSIP_DOCS_ENABLED"):
        Settings(
            debug=False,
            openai_api_key="sk-proj-test",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
            docs_enabled=True,
        )


def test_settings_allow_docs_enabled_in_debug():
    settings = Settings(
        debug=True,
        database_url="postgresql+asyncpg://csip:csip_dev_only@localhost:5433/csip",
        docs_enabled=True,
    )

    assert settings.docs_enabled is True


def test_settings_reject_filesystem_document_storage_without_durability_outside_debug():
    with pytest.raises(ValueError, match="CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY"):
        Settings(
            debug=False,
            openai_api_key="sk-proj-test",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
            document_storage_backend="filesystem",
            document_storage_path="/app/data/document_sources",
            document_storage_recovery_strategy="paired-document-archive",
        )


def test_settings_reject_ephemeral_filesystem_document_storage_outside_debug():
    with pytest.raises(ValueError, match="CSIP_DOCUMENT_STORAGE_PATH cannot use"):
        Settings(
            debug=False,
            openai_api_key="sk-proj-test",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
            document_storage_backend="filesystem",
            document_storage_path="/tmp/csip/document_sources",
            document_storage_filesystem_durability="docker-volume",
            document_storage_recovery_strategy="paired-document-archive",
        )


def test_settings_reject_filesystem_document_storage_without_recovery_strategy_outside_debug():
    with pytest.raises(ValueError, match="CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY"):
        Settings(
            debug=False,
            openai_api_key="sk-proj-test",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
            document_storage_backend="filesystem",
            document_storage_path="/app/data/document_sources",
            document_storage_filesystem_durability="docker-volume",
        )


def test_settings_reject_invalid_filesystem_document_storage_recovery_strategy():
    with pytest.raises(ValueError, match="CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY"):
        Settings(
            debug=False,
            openai_api_key="sk-proj-test",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
            document_storage_backend="filesystem",
            document_storage_path="/app/data/document_sources",
            document_storage_filesystem_durability="docker-volume",
            document_storage_recovery_strategy="bucket-versioning",
        )


def test_settings_accept_filesystem_document_storage_with_declared_durability_and_recovery_outside_debug():
    settings = Settings(
        debug=False,
        openai_api_key="sk-proj-test",
        database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
        document_storage_backend="filesystem",
        document_storage_path="/app/data/document_sources",
        document_storage_filesystem_durability="docker-volume",
        document_storage_recovery_strategy="paired-document-archive",
    )

    assert settings.document_storage_filesystem_durability == "docker-volume"
    assert settings.document_storage_recovery_strategy == "paired-document-archive"


def test_settings_reject_s3_document_storage_without_recovery_strategy_outside_debug():
    with pytest.raises(ValueError, match="CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY"):
        Settings(
            debug=False,
            openai_api_key="sk-proj-test",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
            document_storage_backend="s3",
            document_storage_s3_bucket="csip-documents",
        )


def test_settings_reject_invalid_s3_document_storage_recovery_strategy():
    with pytest.raises(ValueError, match="CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY"):
        Settings(
            debug=False,
            openai_api_key="sk-proj-test",
            database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
            document_storage_backend="s3",
            document_storage_s3_bucket="csip-documents",
            document_storage_recovery_strategy="paired-document-archive",
        )


def test_settings_accept_s3_document_storage_with_declared_recovery_strategy_outside_debug():
    settings = Settings(
        debug=False,
        openai_api_key="sk-proj-test",
        database_url="postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
        document_storage_backend="s3",
        document_storage_s3_bucket="csip-documents",
        document_storage_recovery_strategy="bucket-versioning",
    )

    assert settings.document_storage_recovery_strategy == "bucket-versioning"


def test_settings_reject_invalid_document_storage_prefix():
    with pytest.raises(ValueError, match="CSIP_DOCUMENT_STORAGE_S3_PREFIX"):
        Settings(debug=True, document_storage_s3_prefix="/document-sources")

    with pytest.raises(ValueError, match="CSIP_DOCUMENT_STORAGE_S3_PREFIX"):
        Settings(debug=True, document_storage_s3_prefix="document-sources/../other")


def test_settings_accept_nested_document_storage_prefix():
    settings = Settings(debug=True, document_storage_s3_prefix="prod/document-sources")

    assert settings.document_storage_s3_prefix == "prod/document-sources"


def test_init_db_runs_migrations_under_advisory_lock(monkeypatch):
    events = []

    class FakeConnection:
        async def execute(self, statement, params=None):
            events.append((str(statement), params))

    class FakeBegin:
        async def __aenter__(self):
            return FakeConnection()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class FakeEngine:
        def begin(self):
            return FakeBegin()

    async def fake_to_thread(func):
        events.append(("run_migrations", func))

    monkeypatch.setattr(postgres, "engine", FakeEngine())
    monkeypatch.setattr(postgres.asyncio, "to_thread", fake_to_thread)

    asyncio.run(postgres.init_db())

    assert events == [
        ("SELECT pg_advisory_lock(:lock_id)", {"lock_id": postgres._MIGRATION_ADVISORY_LOCK_ID}),
        ("run_migrations", postgres.run_migrations),
        ("SELECT pg_advisory_unlock(:lock_id)", {"lock_id": postgres._MIGRATION_ADVISORY_LOCK_ID}),
    ]


def test_init_db_releases_migration_lock_when_migrations_fail(monkeypatch):
    events = []

    class FakeConnection:
        async def execute(self, statement, params=None):
            events.append((str(statement), params))

    class FakeBegin:
        async def __aenter__(self):
            return FakeConnection()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class FakeEngine:
        def begin(self):
            return FakeBegin()

    async def fake_to_thread(func):
        events.append(("run_migrations", func))
        raise RuntimeError("migration failed")

    monkeypatch.setattr(postgres, "engine", FakeEngine())
    monkeypatch.setattr(postgres.asyncio, "to_thread", fake_to_thread)

    with pytest.raises(RuntimeError, match="migration failed"):
        asyncio.run(postgres.init_db())

    assert events == [
        ("SELECT pg_advisory_lock(:lock_id)", {"lock_id": postgres._MIGRATION_ADVISORY_LOCK_ID}),
        ("run_migrations", postgres.run_migrations),
        ("SELECT pg_advisory_unlock(:lock_id)", {"lock_id": postgres._MIGRATION_ADVISORY_LOCK_ID}),
    ]


def test_foreign_key_columns_are_indexed_in_models():
    missing = []
    for table in Base.metadata.tables.values():
        for column in table.columns:
            if not column.foreign_keys:
                continue
            indexed = column.index or any(
                column.name in index.columns
                for index in table.indexes
            )
            if not indexed:
                missing.append(f"{table.name}.{column.name}")

    assert missing == []


def test_internal_id_columns_use_native_uuid_type_in_models():
    wrong_type = []
    for table_name, column_name in INTERNAL_UUID_COLUMNS:
        column = Base.metadata.tables[table_name].c[column_name]
        if not isinstance(column.type, Uuid):
            wrong_type.append(f"{table_name}.{column_name}:{column.type!r}")

    assert wrong_type == []


def test_alembic_upgrade_sql_renders_initial_schema():
    backend_root = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=backend_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "CREATE TABLE projects" in result.stdout
    assert "CREATE INDEX ix_domains_project_id" in result.stdout
    assert "CREATE INDEX ix_pages_domain_id" in result.stdout
    assert "CREATE INDEX ix_competitor_pages_competitor_domain_id" in result.stdout
    assert "CREATE INDEX ix_topic_nodes_parent_id" in result.stdout
    assert "CREATE INDEX ix_strategy_recommendations_project_id" in result.stdout
    assert "CREATE TABLE content_gaps" in result.stdout
    assert "CREATE EXTENSION IF NOT EXISTS vector" in result.stdout
    assert "CREATE TABLE vector_chunks" in result.stdout
    assert "CREATE TABLE gap_comments" in result.stdout
    assert "CREATE TABLE crawl_runs" in result.stdout
    assert "CREATE TABLE strategy_runs" in result.stdout
    assert "CREATE TABLE document_sources" in result.stdout
    assert "retry_of_run_id" in result.stdout
    assert "stale_at" in result.stdout
    assert "CREATE TABLE crawl_run_urls" in result.stdout
    assert "uq_crawl_run_urls_run_url" in result.stdout
    assert "sitemap_lastmod" in result.stdout
    assert "strategy-v2" in result.stdout
    assert "strategy-v3" in result.stdout
    assert "strategy-v4" in result.stdout
    assert "strategy-v5" in result.stdout
    assert "strategy-v6" in result.stdout
    assert "strategy-v7" in result.stdout
    assert "strategy-v8" in result.stdout
    assert "evidence_items" in result.stdout
    assert "evidence_quality" in result.stdout
    assert "billing_source" in result.stdout
    assert "source_type" in result.stdout
    assert "source_trust_label" in result.stdout
    assert "retention_policy" in result.stdout
    assert "legal_hold" in result.stdout
    assert "extraction_status" in result.stdout
    assert "extraction_method" in result.stdout
    assert "storage_key" in result.stdout
    assert "storage_bucket" in result.stdout
    assert "CREATE TABLE document_events" in result.stdout
    assert "ix_document_events_project_created_at" in result.stdout
    assert "retry_of_document_event_id" in result.stdout
    assert "ix_document_events_retry_of_document_event_id" in result.stdout
    assert "event_metadata ->> 'retry_of_document_event_id' IS NOT NULL" in result.stdout
    assert "event_metadata ? 'retry_of_document_event_id'" not in result.stdout
    assert "CREATE TABLE document_retention_approvals" in result.stdout
    assert "uq_doc_retention_approvals_project_reference" in result.stdout
    assert "ix_doc_retention_approvals_project_status" in result.stdout
    assert "CREATE TABLE strategy_recommendation_events" in result.stdout
    assert "ix_strategy_recommendation_events_project_created_at" in result.stdout
    assert "sitemap_comparison_snapshot" in result.stdout
    assert "llm_attempts" in result.stdout
    assert "ALTER TABLE competitor_domains ADD COLUMN sitemap_url" in result.stdout
    assert "ALTER TABLE competitor_pages ADD COLUMN created_by_user_id" in result.stdout
    assert "ix_competitor_pages_updated_by_user_id" in result.stdout
    assert "status_updated_by_user_id" in result.stdout
    assert "status_updated_at" in result.stdout
    assert "CREATE TABLE task_runs" in result.stdout
    assert "uq_task_runs_task_id" in result.stdout
    assert 'ALTER TABLE "projects" ALTER COLUMN "id" TYPE UUID' in result.stdout
    assert 'ALTER TABLE "strategy_recommendation_gap_links" ALTER COLUMN "gap_id" TYPE UUID' in result.stdout
    assert "crawl_delay_seconds" in result.stdout
    assert "crawl_robots_policy" in result.stdout
    assert "crawl_max_concurrency" in result.stdout
    assert "billing_mode_override" in result.stdout
    assert "billing_plan_override" in result.stdout
    assert "billing_override_updated_by_user_id" in result.stdout
    assert "project_id" in result.stdout
    assert "uq_usage_org_project_metric_period" in result.stdout
    assert "ix_usage_project_period" in result.stdout
    assert "CREATE TABLE project_members" in result.stdout
    assert "uq_project_members_project_user" in result.stdout
    assert "ix_project_members_user_id" in result.stdout
    assert "search_intent" in result.stdout
    assert "intent_confidence" in result.stdout
    assert "intent_signals" in result.stdout
    assert "ix_seo_data_search_intent" in result.stdout
    assert "CREATE TABLE notifications" in result.stdout
    assert "ix_notifications_user_unread_created" in result.stdout
    assert "CREATE TABLE audit_events" in result.stdout
    assert "ix_audit_events_org_created_at" in result.stdout
    assert "CREATE TABLE strategy_recommendation_gap_links" in result.stdout
    assert "uq_strategy_rec_gap_link" in result.stdout
    assert "ix_strategy_rec_gap_project_gap" in result.stdout
    assert "jsonb_array_elements_text(" in result.stdout
    assert "jsonb_typeof(sr.gap_ids::jsonb)" in result.stdout
    assert "DROP COLUMN gap_ids" in result.stdout
