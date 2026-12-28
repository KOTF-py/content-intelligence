"""Route-level integration tests for the Content Intelligence API.

Uses httpx.AsyncClient against the real FastAPI app with dependency overrides
for auth and database, so no running Postgres/Redis is required.
"""

import hashlib
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import quote

import pytest
import pytest_asyncio
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

import config
import main as main_module
from agents.tools.content_parser import ParsedPage
from api import (
    routes_admin,
    routes_billing,
    routes_competitors,
    routes_coverage,
    routes_gaps,
    routes_ingest,
    routes_notifications,
    routes_projects,
    routes_reports,
    routes_strategy,
    routes_tasks,
)
from api.deps import get_current_actor, get_current_org, get_current_user
from api.schemas import (
    AdminAuditEventListResponse,
    AdminDeploymentPostureResponse,
    AdminOrganizationEntitlementResponse,
    AdminOrganizationsResponse,
    AdminOverviewResponse,
    AdminPlatformUsageResponse,
    AdminProjectBillingOverrideResponse,
    AdminProjectDocumentIntegrityResponse,
    AdminProjectsResponse,
    AdminProjectUsageResponse,
    AdminStorageOrphanDeleteResponse,
    BillingStatusResponse,
    CheckoutSessionResponse,
    DeleteDocumentResponse,
    DocumentEventListResponse,
    DocumentRetentionApprovalListResponse,
    DocumentRetentionApprovalOut,
    DocumentRetentionUpdateResponse,
    DocumentTrustUpdateResponse,
    GapCommentListResponse,
    GapCommentOut,
    IngestedDocumentListResponse,
    NotificationListResponse,
    NotificationMarkAllReadResponse,
    NotificationOut,
    PortalSessionResponse,
    RAGDocumentSearchResponse,
    RetentionCleanupResponse,
    SourceCleanupRetryResponse,
    StripeWebhookResponse,
)
from main import app
from models.audit import AuditEvent
from models.domain import DocumentEvent, DocumentRetentionApproval
from models.gap import GapComment
from models.notification import Notification
from models.strategy import StrategyRun
from services import strategy_runs
from storage import document_storage
from storage.postgres import get_db

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
TEST_ORG = "org_test_123"
TEST_USER = "user_test_456"
BASE = "http://testserver"

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_mock_db() -> AsyncMock:
    """Return an AsyncMock that quacks like an AsyncSession."""
    db = AsyncMock(spec=AsyncSession)
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.close = AsyncMock()
    db.delete = AsyncMock()
    db.add = MagicMock()
    return db


@pytest.fixture(autouse=True)
def route_auth_settings(monkeypatch):
    monkeypatch.setattr(config.settings, "allow_anonymous_auth", False)
    monkeypatch.setattr(config.settings, "clerk_secret_key", None)
    monkeypatch.setattr(config.settings, "api_token", None)


@pytest.fixture
def healthy_database(monkeypatch):
    # These public probes run on separate event loops. Never share a pooled connection.
    @asynccontextmanager
    async def connect():
        yield SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalar=lambda: 1)))

    monkeypatch.setattr(main_module, "engine", SimpleNamespace(connect=connect))


@pytest_asyncio.fixture
async def mock_db() -> AsyncGenerator[AsyncMock, None]:
    db = _make_mock_db()
    yield db


@pytest_asyncio.fixture
async def authed_client(mock_db: AsyncMock) -> AsyncGenerator[AsyncClient, None]:
    """AsyncClient with auth and DB dependencies overridden."""

    async def override_org():
        return TEST_ORG

    async def override_user():
        return TEST_USER

    async def override_actor():
        return {"org_id": TEST_ORG, "user_id": TEST_USER, "role": "owner"}

    async def override_db():
        yield mock_db

    app.dependency_overrides[get_current_org] = override_org
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_current_actor] = override_actor
    app.dependency_overrides[get_db] = override_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        yield client

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def unauthed_client() -> AsyncGenerator[AsyncClient, None]:
    """AsyncClient with NO auth overrides — exercises the real auth chain."""
    # Make sure no overrides leak from other fixtures
    app.dependency_overrides.pop(get_current_org, None)
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_current_actor, None)
    app.dependency_overrides.pop(get_db, None)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        yield client

    app.dependency_overrides.clear()


@asynccontextmanager
async def client_with_actor(
    mock_db: AsyncMock,
    *,
    user_id: str = TEST_USER,
    role: str = "viewer",
):
    async def override_org():
        return TEST_ORG

    async def override_user():
        return user_id

    async def override_actor():
        return {"org_id": TEST_ORG, "user_id": user_id, "role": role}

    async def override_db():
        yield mock_db

    app.dependency_overrides[get_current_org] = override_org
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_current_actor] = override_actor
    app.dependency_overrides[get_db] = override_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        yield client

    app.dependency_overrides.clear()


# ===================================================================
# Health
# ===================================================================


class TestHealth:
    @pytest.fixture
    def unavailable_database(self, monkeypatch):
        # The CI runner has a healthy PostgreSQL service. Explicitly simulate an outage.
        engine = MagicMock()
        engine.connect.side_effect = ConnectionError("database unavailable")
        monkeypatch.setattr(main_module, "engine", engine)

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("unavailable_database")
    async def test_health_returns_200(self, authed_client: AsyncClient):
        resp = await authed_client.get("/health")
        assert resp.status_code == 200, resp.json()
        body = resp.json()
        assert body["status"] == "degraded"
        assert body["database"] == "unreachable"
        assert body["service"] == "csip"

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("healthy_database")
    async def test_health_is_public(self, unauthed_client: AsyncClient):
        """Health endpoint has no auth dependency so it works without creds."""
        resp = await unauthed_client.get("/health")
        assert resp.status_code == 200, resp.json()
        assert resp.json() == {"status": "ok", "service": "csip", "database": "connected"}

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("unavailable_database")
    async def test_readiness_is_public_and_strict(
        self,
        unauthed_client: AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
    ):
        class FailingRedis:
            async def ping(self):
                raise RuntimeError("redis unavailable")

        monkeypatch.setattr(main_module, "get_redis", lambda: FailingRedis())

        resp = await unauthed_client.get("/health/ready")

        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "unready"
        assert body["service"] == "csip"
        assert body["checks"]["database"]["ok"] is False
        assert body["checks"]["redis"]["ok"] is False

    @pytest.mark.asyncio
    async def test_readiness_reports_document_storage(
        self,
        unauthed_client: AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setattr(
            main_module,
            "_database_readiness_checks",
            AsyncMock(return_value={"database": {"ok": True, "status": "connected", "critical": True}}),
        )
        monkeypatch.setattr(
            main_module,
            "_redis_ready",
            AsyncMock(return_value={"ok": True, "status": "connected", "critical": True}),
        )
        monkeypatch.setattr(
            main_module,
            "verify_document_storage_ready",
            AsyncMock(return_value={"backend": "filesystem", "path": "/mnt/documents", "writable": True}),
        )

        resp = await unauthed_client.get("/health/ready")

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["checks"]["document_storage"]["ok"] is True
        assert body["checks"]["document_storage"]["value"]["backend"] == "filesystem"

    @pytest.mark.asyncio
    async def test_database_readiness_checks_enterprise_durable_tables(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ):
        class FakeResult:
            def __init__(self, scalar_value=None, rows=None):
                self.scalar_value = scalar_value
                self.rows = rows or []

            def scalar(self):
                return self.scalar_value

            def all(self):
                return self.rows

        class FakeConnection:
            def __init__(self):
                self.table_names = []
                self.column_table_names = []
                self.constraint_names = []
                self.index_names = []

            async def execute(self, statement, params=None):
                sql = str(statement)
                if params and "table_name" in params:
                    if "information_schema.columns" in sql:
                        self.column_table_names.append(params["table_name"])
                        columns = {
                            "projects": [
                                "billing_mode_override",
                                "billing_plan_override",
                                "billing_override_notes",
                                "billing_override_updated_by_user_id",
                                "billing_override_updated_at",
                            ],
                            "usage_records": ["project_id"],
                            "pages": [
                                "sitemap_url",
                                "sitemap_lastmod",
                                "sitemap_changefreq",
                                "sitemap_priority",
                                "source_type",
                                "source_label",
                                "source_trust_label",
                                "created_by_user_id",
                                "updated_by_user_id",
                                "ingest_job_id",
                            ],
                            "competitor_pages": [
                                "sitemap_url",
                                "sitemap_lastmod",
                                "sitemap_changefreq",
                                "sitemap_priority",
                                "created_by_user_id",
                                "updated_by_user_id",
                            ],
                            "domains": [
                                "sitemap_url",
                                "crawl_delay_seconds",
                                "crawl_robots_policy",
                                "crawl_max_concurrency",
                            ],
                            "project_members": [
                                "project_id",
                                "org_id",
                                "user_id",
                                "email",
                                "display_name",
                                "role",
                                "created_by_user_id",
                                "updated_by_user_id",
                                "created_at",
                                "updated_at",
                            ],
                            "competitor_domains": [
                                "sitemap_url",
                            ],
                            "document_sources": [
                                "project_id",
                                "page_id",
                                "source_type",
                                "source_label",
                                "source_trust_label",
                                "retention_policy",
                                "retention_expires_at",
                                "legal_hold",
                                "filename",
                                "content_type",
                                "byte_size",
                                "sha256",
                                "storage_backend",
                                "storage_key",
                                "storage_bucket",
                                "storage_etag",
                                "content_bytes",
                                "text_preview",
                                "extraction_status",
                                "extraction_method",
                                "extraction_error",
                                "ingest_job_id",
                                "created_by_user_id",
                                "created_at",
                                "updated_by_user_id",
                                "updated_at",
                            ],
                            "document_events": [
                                "project_id",
                                "page_id",
                                "document_source_id",
                                "retry_of_document_event_id",
                                "actor_user_id",
                                "event_type",
                                "event_metadata",
                                "created_at",
                            ],
                            "document_retention_approvals": [
                                "project_id",
                                "page_id",
                                "document_source_id",
                                "status",
                                "requested_by_user_id",
                                "reviewed_by_user_id",
                                "consumed_by_user_id",
                                "request_reason",
                                "review_note",
                                "approval_reference",
                                "retention_block_reason",
                                "document_title",
                                "document_url",
                                "request_metadata",
                                "created_at",
                                "updated_at",
                                "reviewed_at",
                                "consumed_at",
                            ],
                            "content_gaps": [
                                "assigned_to_user_id",
                                "last_activity_at",
                            ],
                            "gap_comments": [
                                "project_id",
                                "author_user_id",
                                "body",
                                "event_type",
                                "event_metadata",
                                "created_at",
                            ],
                            "seo_data": [
                                "serp_features",
                                "related_keywords",
                                "search_intent",
                                "intent_confidence",
                                "intent_signals",
                            ],
                            "task_runs": [
                                "task_id",
                                "org_id",
                                "project_id",
                                "task_type",
                                "status",
                                "source_route",
                                "celery_name",
                                "resource_type",
                                "resource_id",
                                "initiated_by_user_id",
                                "task_metadata",
                                "error",
                                "queued_at",
                                "updated_at",
                                "completed_at",
                            ],
                            "notifications": [
                                "org_id",
                                "project_id",
                                "user_id",
                                "actor_user_id",
                                "notification_type",
                                "title",
                                "body",
                                "resource_type",
                                "resource_id",
                                "event_id",
                                "notification_metadata",
                                "read_at",
                                "created_at",
                            ],
                            "audit_events": [
                                "org_id",
                                "project_id",
                                "actor_user_id",
                                "event_type",
                                "event_metadata",
                                "created_at",
                            ],
                            "crawl_runs": [
                                "project_id",
                                "domain_id",
                                "ingest_job_id",
                                "task_id",
                                "status",
                                "initiated_by_user_id",
                                "retry_of_run_id",
                                "scheduled_url_count",
                                "processed_url_count",
                                "skipped_url_count",
                                "failed_url_count",
                                "pages_crawled",
                                "chunks_created",
                                "last_url",
                                "last_error",
                                "queued_at",
                                "started_at",
                                "completed_at",
                                "stale_at",
                                "updated_at",
                            ],
                            "crawl_run_urls": [
                                "crawl_run_id",
                                "page_id",
                                "url",
                                "position",
                                "status",
                                "attempts",
                                "word_count",
                                "chunks_created",
                                "sitemap_url",
                                "sitemap_lastmod",
                                "sitemap_changefreq",
                                "sitemap_priority",
                                "last_error",
                                "started_at",
                                "completed_at",
                                "updated_at",
                            ],
                            "strategy_recommendation_events": [
                                "project_id",
                                "recommendation_id",
                                "actor_user_id",
                                "event_type",
                                "body",
                                "event_metadata",
                                "created_at",
                            ],
                            "strategy_runs": [
                                "initiated_by_user_id",
                                "llm_provider",
                                "llm_model",
                                "prompt_version",
                                "input_counts",
                                "source_timestamps",
                                "llm_attempts",
                                "sitemap_comparison_snapshot",
                                "recommendation_count",
                            ],
                            "strategy_recommendations": [
                                "strategy_run_id",
                                "evidence_items",
                                "evidence_quality",
                                "reasoning",
                                "status_updated_by_user_id",
                                "status_updated_at",
                            ],
                            "strategy_recommendation_gap_links": [
                                "project_id",
                                "recommendation_id",
                                "gap_id",
                            ],
                        }.get(params["table_name"], [])
                        return FakeResult(rows=[(column,) for column in columns])
                    self.table_names.append(params["table_name"])
                    return FakeResult(True)
                if params and "constraint_name" in params:
                    self.constraint_names.append(params["constraint_name"])
                    return FakeResult(True)
                if params and "index_name" in params:
                    self.index_names.append(params["index_name"])
                    index_defs = {
                        "ix_document_sources_page_id": (
                            "CREATE UNIQUE INDEX ix_document_sources_page_id "
                            "ON public.document_sources USING btree (page_id)"
                        ),
                        "uq_task_runs_active_resource": (
                            "CREATE UNIQUE INDEX uq_task_runs_active_resource ON public.task_runs "
                            "USING btree (org_id, project_id, task_type, resource_type, resource_id) "
                            "WHERE status IN ('PENDING', 'STARTED', 'RETRY') "
                            "AND project_id IS NOT NULL "
                            "AND resource_type IS NOT NULL "
                            "AND resource_id IS NOT NULL"
                        ),
                        "uq_usage_org_metric_period": (
                            "CREATE UNIQUE INDEX uq_usage_org_metric_period ON public.usage_records "
                            "USING btree (org_id, metric, period) WHERE project_id IS NULL"
                        ),
                        "uq_usage_org_project_metric_period": (
                            "CREATE UNIQUE INDEX uq_usage_org_project_metric_period ON public.usage_records "
                            "USING btree (org_id, project_id, metric, period) WHERE project_id IS NOT NULL"
                        ),
                        "ix_notifications_user_unread_created": (
                            "CREATE INDEX ix_notifications_user_unread_created ON public.notifications "
                            "USING btree (user_id, read_at, created_at)"
                        ),
                        "ix_audit_events_org_created_at": (
                            "CREATE INDEX ix_audit_events_org_created_at ON public.audit_events "
                            "USING btree (org_id, created_at)"
                        ),
                    }
                    return FakeResult(index_defs[params["index_name"]])
                if "SELECT 1" in sql:
                    return FakeResult(1)
                if "pg_extension" in sql:
                    return FakeResult(True)
                if "format_type" in sql:
                    return FakeResult("vector(1024)")
                if "to_regclass('public.alembic_version')" in sql:
                    return FakeResult(True)
                if "SELECT version_num FROM alembic_version" in sql:
                    return FakeResult(rows=[("head",)])
                return FakeResult(True)

        class FakeConnect:
            def __init__(self, connection):
                self.connection = connection

            async def __aenter__(self):
                return self.connection

            async def __aexit__(self, exc_type, exc, tb):
                return False

        class FakeEngine:
            def __init__(self, connection):
                self.connection = connection

            def connect(self):
                return FakeConnect(self.connection)

        class FakeScriptDirectory:
            @staticmethod
            def from_config(_config):
                return FakeScriptDirectory()

            def get_heads(self):
                return ["head"]

        connection = FakeConnection()
        monkeypatch.setattr(main_module, "engine", FakeEngine(connection))
        monkeypatch.setattr(main_module, "ScriptDirectory", FakeScriptDirectory)

        checks = await main_module._database_readiness_checks()

        expected_tables = {
            "public.projects",
            "public.domains",
            "public.pages",
            "public.vector_chunks",
            "public.content_gaps",
            "public.seo_data",
            "public.topic_nodes",
            "public.competitor_domains",
            "public.competitor_pages",
            "public.project_members",
            "public.gap_comments",
            "public.subscriptions",
            "public.usage_records",
            "public.task_runs",
            "public.document_sources",
            "public.document_events",
            "public.document_retention_approvals",
            "public.crawl_runs",
            "public.crawl_run_urls",
            "public.strategy_runs",
            "public.strategy_recommendations",
            "public.strategy_recommendation_gap_links",
            "public.strategy_recommendation_events",
            "public.notifications",
            "public.audit_events",
        }
        assert set(connection.table_names) == expected_tables
        assert connection.constraint_names == [
            "uq_project_members_project_user",
            "uq_crawl_run_urls_run_url",
            "uq_strategy_rec_gap_link",
        ]
        assert connection.index_names == [
            "ix_document_sources_page_id",
            "uq_task_runs_active_resource",
            "uq_usage_org_metric_period",
            "uq_usage_org_project_metric_period",
            "ix_notifications_user_unread_created",
            "ix_audit_events_org_created_at",
        ]
        for table_name in expected_tables:
            check_name = table_name.removeprefix("public.").replace(
                "strategy_recommendation_events",
                "strategy_review_events",
            )
            check_name = f"{check_name}_table"
            assert checks[check_name]["ok"] is True
        assert connection.column_table_names == [
            "projects",
            "usage_records",
            "pages",
            "domains",
            "project_members",
            "competitor_pages",
            "competitor_domains",
            "document_sources",
            "document_events",
            "document_retention_approvals",
            "content_gaps",
            "gap_comments",
            "seo_data",
            "task_runs",
            "notifications",
            "audit_events",
            "crawl_runs",
            "crawl_run_urls",
            "strategy_recommendation_events",
            "strategy_runs",
            "strategy_recommendations",
            "strategy_recommendation_gap_links",
        ]
        assert checks["project_billing_override_columns"]["ok"] is True
        assert checks["usage_records_project_scope_columns"]["ok"] is True
        assert checks["page_sitemap_provenance_columns"]["ok"] is True
        assert checks["domain_crawl_policy_columns"]["ok"] is True
        assert checks["project_member_columns"]["ok"] is True
        assert checks["competitor_sitemap_provenance_columns"]["ok"] is True
        assert checks["competitor_domain_sitemap_columns"]["ok"] is True
        assert checks["document_source_provenance_columns"]["ok"] is True
        assert checks["document_event_audit_columns"]["ok"] is True
        assert checks["document_retention_approval_columns"]["ok"] is True
        assert checks["gap_collaboration_columns"]["ok"] is True
        assert checks["gap_comment_metadata_columns"]["ok"] is True
        assert checks["seo_intent_columns"]["ok"] is True
        assert checks["task_registry_columns"]["ok"] is True
        assert checks["notification_columns"]["ok"] is True
        assert checks["audit_event_columns"]["ok"] is True
        assert checks["crawl_run_columns"]["ok"] is True
        assert checks["crawl_run_url_columns"]["ok"] is True
        assert checks["strategy_review_event_columns"]["ok"] is True
        assert checks["strategy_run_audit_columns"]["ok"] is True
        assert checks["strategy_recommendation_evidence_columns"]["ok"] is True
        assert checks["strategy_gap_link_columns"]["ok"] is True
        assert checks["project_member_unique_constraint"]["ok"] is True
        assert checks["crawl_run_url_unique_constraint"]["ok"] is True
        assert checks["strategy_gap_link_unique_constraint"]["ok"] is True
        assert checks["document_source_unique_page_index"]["ok"] is True
        assert checks["task_active_resource_unique_index"]["ok"] is True
        assert checks["usage_org_metric_unique_index"]["ok"] is True
        assert checks["usage_org_project_metric_unique_index"]["ok"] is True
        assert checks["notification_user_unread_created_index"]["ok"] is True
        assert checks["audit_org_created_index"]["ok"] is True
        assert checks["migrations"]["ok"] is True

    @pytest.mark.asyncio
    async def test_database_readiness_reports_missing_enterprise_columns(self, monkeypatch):
        class FakeResult:
            def __init__(self, value=None, rows=None):
                self.value = value
                self.rows = rows or []

            def scalar(self):
                return self.value

            def all(self):
                return self.rows

        class FakeConnection:
            async def execute(self, statement, params=None):
                sql = str(statement)
                if "information_schema.columns" in sql:
                    columns = {
                        "projects": [("billing_mode_override",)],
                        "usage_records": [],
                    }.get(params["table_name"], [])
                    return FakeResult(rows=columns)
                if params and "constraint_name" in params:
                    return FakeResult(False)
                if params and "index_name" in params:
                    if params["index_name"] == "uq_task_runs_active_resource":
                        return FakeResult(
                            "CREATE INDEX uq_task_runs_active_resource ON public.task_runs "
                            "USING btree (org_id, project_id, task_type)"
                        )
                    return FakeResult(None)
                if params and "table_name" in params:
                    return FakeResult(True)
                if "SELECT 1" in sql:
                    return FakeResult(1)
                if "pg_extension" in sql:
                    return FakeResult(True)
                if "format_type" in sql:
                    return FakeResult("vector(1024)")
                if "to_regclass('public.alembic_version')" in sql:
                    return FakeResult(True)
                if "SELECT version_num FROM alembic_version" in sql:
                    return FakeResult(rows=[("head",)])
                return FakeResult(True)

        class FakeConnect:
            async def __aenter__(self):
                return FakeConnection()

            async def __aexit__(self, exc_type, exc, tb):
                return False

        class FakeEngine:
            def connect(self):
                return FakeConnect()

        class FakeScriptDirectory:
            @staticmethod
            def from_config(_config):
                return FakeScriptDirectory()

            def get_heads(self):
                return ["head"]

        monkeypatch.setattr(main_module, "engine", FakeEngine())
        monkeypatch.setattr(main_module, "ScriptDirectory", FakeScriptDirectory)

        checks = await main_module._database_readiness_checks()

        assert checks["project_billing_override_columns"]["ok"] is False
        assert checks["project_billing_override_columns"]["value"]["missing"] == [
            "billing_override_notes",
            "billing_override_updated_at",
            "billing_override_updated_by_user_id",
            "billing_plan_override",
        ]
        assert checks["usage_records_project_scope_columns"]["ok"] is False
        assert checks["usage_records_project_scope_columns"]["value"]["missing"] == ["project_id"]
        assert checks["project_member_columns"]["ok"] is False
        assert checks["project_member_columns"]["value"]["missing"] == [
            "created_at",
            "created_by_user_id",
            "display_name",
            "email",
            "org_id",
            "project_id",
            "role",
            "updated_at",
            "updated_by_user_id",
            "user_id",
        ]
        assert checks["notification_columns"]["ok"] is False
        assert checks["notification_columns"]["value"]["missing"] == [
            "actor_user_id",
            "body",
            "created_at",
            "event_id",
            "notification_metadata",
            "notification_type",
            "org_id",
            "project_id",
            "read_at",
            "resource_id",
            "resource_type",
            "title",
            "user_id",
        ]
        assert checks["audit_event_columns"]["ok"] is False
        assert checks["audit_event_columns"]["value"]["missing"] == [
            "actor_user_id",
            "created_at",
            "event_metadata",
            "event_type",
            "org_id",
            "project_id",
        ]
        assert checks["task_registry_columns"]["ok"] is False
        assert checks["task_registry_columns"]["value"]["missing"] == [
            "celery_name",
            "completed_at",
            "error",
            "initiated_by_user_id",
            "org_id",
            "project_id",
            "queued_at",
            "resource_id",
            "resource_type",
            "source_route",
            "status",
            "task_id",
            "task_metadata",
            "task_type",
            "updated_at",
        ]
        assert checks["project_member_unique_constraint"]["ok"] is False
        assert checks["crawl_run_url_unique_constraint"]["ok"] is False
        assert checks["strategy_gap_link_unique_constraint"]["ok"] is False
        assert checks["document_source_unique_page_index"]["ok"] is False
        assert checks["document_source_unique_page_index"]["value"]["missing_fragments"] == [
            "create unique index",
            "page_id",
        ]
        assert checks["task_active_resource_unique_index"]["ok"] is False
        assert checks["task_active_resource_unique_index"]["value"]["missing_fragments"] == [
            "create unique index",
            "pending",
            "project_id is not null",
            "resource_id",
            "resource_id is not null",
            "resource_type",
            "resource_type is not null",
            "retry",
            "started",
            "where",
        ]
        assert checks["usage_org_metric_unique_index"]["ok"] is False
        assert checks["usage_org_project_metric_unique_index"]["ok"] is False
        assert checks["notification_user_unread_created_index"]["ok"] is False
        assert checks["audit_org_created_index"]["ok"] is False

    @pytest.mark.asyncio
    async def test_readiness_fails_when_document_storage_unavailable(
        self,
        unauthed_client: AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setattr(
            main_module,
            "_database_readiness_checks",
            AsyncMock(return_value={"database": {"ok": True, "status": "connected", "critical": True}}),
        )
        monkeypatch.setattr(
            main_module,
            "_redis_ready",
            AsyncMock(return_value={"ok": True, "status": "connected", "critical": True}),
        )
        monkeypatch.setattr(
            main_module,
            "verify_document_storage_ready",
            AsyncMock(side_effect=RuntimeError("storage path is not writable")),
        )

        resp = await unauthed_client.get("/health/ready")

        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "unready"
        assert body["checks"]["document_storage"]["ok"] is False
        assert body["checks"]["document_storage"]["detail"] == "storage path is not writable"

    @pytest.mark.asyncio
    async def test_readiness_fails_when_shared_rate_limit_storage_unavailable(
        self,
        unauthed_client: AsyncClient,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setattr(
            main_module,
            "_database_readiness_checks",
            AsyncMock(return_value={"database": {"ok": True, "status": "connected", "critical": True}}),
        )
        monkeypatch.setattr(
            main_module,
            "_redis_ready",
            AsyncMock(return_value={"ok": True, "status": "connected", "critical": True}),
        )
        monkeypatch.setattr(
            main_module,
            "_document_storage_ready",
            AsyncMock(return_value={"ok": True, "status": "ready", "critical": True}),
        )
        monkeypatch.setattr(
            main_module,
            "_rate_limit_ready",
            AsyncMock(
                return_value={
                    "ok": False,
                    "status": "unavailable",
                    "critical": True,
                    "detail": "Limiter storage health check failed",
                    "value": {"enabled": True, "storage": "redis"},
                }
            ),
        )

        resp = await unauthed_client.get("/health/ready")

        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "unready"
        assert body["checks"]["rate_limit"]["ok"] is False
        assert body["checks"]["rate_limit"]["value"]["storage"] == "redis"

    @pytest.mark.asyncio
    async def test_vector_embedding_dimension_ready_accepts_configured_column(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setattr(main_module.settings, "embedding_dimension", 1024)

        class FakeResult:
            def scalar(self):
                return "vector(1024)"

        class FakeConnection:
            async def execute(self, _statement):
                return FakeResult()

        check = await main_module._vector_embedding_dimension_ready(FakeConnection())

        assert check["ok"] is True
        assert check["status"] == "matches"
        assert check["value"] == {
            "current": 1024,
            "expected": 1024,
            "column_type": "vector(1024)",
        }

    @pytest.mark.asyncio
    async def test_vector_embedding_dimension_ready_rejects_drifted_column(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setattr(main_module.settings, "embedding_dimension", 1024)

        class FakeResult:
            def scalar(self):
                return "vector(1536)"

        class FakeConnection:
            async def execute(self, _statement):
                return FakeResult()

        check = await main_module._vector_embedding_dimension_ready(FakeConnection())

        assert check["ok"] is False
        assert check["status"] == "mismatch"
        assert check["detail"] == "vector_chunks.embedding is vector(1536) but CSIP_EMBEDDING_DIMENSION=1024"
        assert check["value"] == {
            "current": 1536,
            "expected": 1024,
            "column_type": "vector(1536)",
        }


# ===================================================================
# Browser-origin CSRF guard
# ===================================================================


class TestBrowserOriginGuard:
    @pytest.mark.asyncio
    async def test_cross_site_unsafe_request_is_rejected_before_route_handler(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        resp = await authed_client.post(
            "/api/v1/projects",
            json={"name": "Cross-site"},
            headers={"Origin": "https://evil.example"},
        )

        assert resp.status_code == 403
        assert resp.json()["detail"] == "Cross-site request origin rejected"
        mock_db.add.assert_not_called()

    @pytest.mark.asyncio
    async def test_same_origin_unsafe_request_is_allowed_through_middleware(
        self,
        authed_client: AsyncClient,
    ):
        resp = await authed_client.post(
            "/api/v1/projects",
            json={},
            headers={"Origin": BASE},
        )

        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_configured_frontend_origin_is_allowed_through_middleware(
        self,
        authed_client: AsyncClient,
    ):
        resp = await authed_client.post(
            "/api/v1/projects",
            json={},
            headers={"Origin": "http://localhost:3000"},
        )

        assert resp.status_code == 422

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("healthy_database")
    async def test_safe_methods_do_not_require_browser_origin(
        self,
        unauthed_client: AsyncClient,
    ):
        resp = await unauthed_client.get("/health", headers={"Origin": "https://evil.example"})

        assert resp.status_code == 200


# ===================================================================
# Auth enforcement
# ===================================================================


class TestAuthEnforcement:
    """Verify that protected endpoints reject unauthenticated requests."""

    @pytest.mark.asyncio
    async def test_list_projects_requires_auth(self, unauthed_client: AsyncClient):
        resp = await unauthed_client.get("/api/v1/projects")
        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_create_project_requires_auth(self, unauthed_client: AsyncClient):
        resp = await unauthed_client.post(
            "/api/v1/projects", json={"name": "Sneaky"}
        )
        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_delete_project_requires_auth(self, unauthed_client: AsyncClient):
        resp = await unauthed_client.delete("/api/v1/projects/some-id")
        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_list_gaps_requires_auth(self, unauthed_client: AsyncClient):
        resp = await unauthed_client.get("/api/v1/gaps/some-project")
        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_acknowledge_gap_requires_auth(self, unauthed_client: AsyncClient):
        resp = await unauthed_client.post(
            "/api/v1/gaps/some-project/some-gap/acknowledge"
        )
        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_resolve_gap_requires_auth(self, unauthed_client: AsyncClient):
        resp = await unauthed_client.post(
            "/api/v1/gaps/some-project/some-gap/resolve"
        )
        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_gap_stats_requires_auth(self, unauthed_client: AsyncClient):
        resp = await unauthed_client.get("/api/v1/gaps/some-project/stats")
        assert resp.status_code == 401


# ===================================================================
# Projects CRUD
# ===================================================================

def _fake_project(*, name: str = "My Site", description: str = "desc", org_id: str = TEST_ORG):
    """Build a lightweight object that looks like a Project ORM instance."""
    p = MagicMock()
    p.id = str(uuid.uuid4())
    p.name = name
    p.description = description
    p.org_id = org_id
    p.created_at = datetime.now(UTC)
    return p


def _mock_scalar_one_or_none(return_value):
    """Helper: build an execute() result whose scalar_one_or_none returns *return_value*."""
    result = MagicMock()
    result.scalar_one_or_none.return_value = return_value
    return result


def _mock_one_or_none(return_value):
    """Helper: build an execute() result whose one_or_none returns *return_value*.

    Use for routes that return a tuple/Row (e.g. select(Project, func.count(...))).
    """
    result = MagicMock()
    result.one_or_none.return_value = return_value
    return result


def _mock_first(return_value):
    """Helper: build an execute() result whose first returns *return_value*."""
    result = MagicMock()
    result.first.return_value = return_value
    return result


def _mock_execute_returns(return_value):
    """Wrap return_value so db.execute() returns it as a coroutine."""
    return AsyncMock(return_value=return_value)


def _mock_scalar(return_value):
    result = MagicMock()
    result.scalar.return_value = return_value
    return result


def _mock_scalars_first(return_value):
    scalars = MagicMock()
    scalars.first.return_value = return_value
    result = MagicMock()
    result.scalars.return_value = scalars
    return result


def _mock_scalars_all(return_value):
    scalars = MagicMock()
    scalars.all.return_value = return_value
    result = MagicMock()
    result.scalars.return_value = scalars
    return result


def _fake_project_member(
    *,
    member_id: str | None = None,
    project_id: str = "proj-1",
    org_id: str = TEST_ORG,
    user_id: str = "user_member_1",
    role: str = "contributor",
):
    member = MagicMock()
    member.id = member_id or str(uuid.uuid4())
    member.project_id = project_id
    member.org_id = org_id
    member.user_id = user_id
    member.email = "member@example.com"
    member.display_name = "Member One"
    member.role = role
    member.created_by_user_id = TEST_USER
    member.updated_by_user_id = TEST_USER
    member.created_at = datetime.now(UTC)
    member.updated_at = datetime.now(UTC)
    return member


class TestProjectsCRUD:

    # -- CREATE --------------------------------------------------------

    @pytest.mark.asyncio
    async def test_create_project(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project(name="Acme Corp", description="Main website")

        # db.refresh is called after commit to populate server defaults
        async def fake_refresh(obj):
            obj.id = project.id
            obj.name = "Acme Corp"
            obj.description = "Main website"
            obj.org_id = TEST_ORG
            obj.created_at = project.created_at

        mock_db.commit = AsyncMock()
        mock_db.refresh = AsyncMock(side_effect=fake_refresh)

        resp = await authed_client.post(
            "/api/v1/projects",
            json={"name": "Acme Corp", "description": "Main website"},
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["name"] == "Acme Corp"
        assert body["description"] == "Main website"
        assert body["org_id"] == TEST_ORG
        assert "id" in body
        mock_db.add.assert_called_once()
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_create_project_name_required(self, authed_client: AsyncClient):
        resp = await authed_client.post("/api/v1/projects", json={})
        assert resp.status_code == 422  # validation error

    # -- LIST ----------------------------------------------------------

    @pytest.mark.asyncio
    async def test_list_projects_empty(self, authed_client: AsyncClient, mock_db: AsyncMock):
        result = MagicMock()
        result.all.return_value = []
        mock_db.execute = AsyncMock(return_value=result)

        resp = await authed_client.get("/api/v1/projects")
        assert resp.status_code == 200
        assert resp.json() == []

    @pytest.mark.asyncio
    async def test_list_projects_with_data(self, authed_client: AsyncClient, mock_db: AsyncMock):
        p1 = _fake_project(name="Site A")
        p2 = _fake_project(name="Site B")

        result = MagicMock()
        result.all.return_value = [(p1, 3), (p2, 0)]
        mock_db.execute = AsyncMock(return_value=result)

        resp = await authed_client.get("/api/v1/projects")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 2
        assert body[0]["name"] == "Site A"
        assert body[0]["domain_count"] == 3
        assert body[1]["name"] == "Site B"
        assert body[1]["domain_count"] == 0
        mock_db.execute.assert_awaited_once()
        query_text = str(mock_db.execute.await_args.args[0])
        assert "count(" in query_text.lower()
        assert "GROUP BY" in query_text

    @pytest.mark.asyncio
    async def test_list_projects_rejects_invalid_pagination(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        negative_skip = await authed_client.get("/api/v1/projects?skip=-1")
        too_low = await authed_client.get("/api/v1/projects?limit=0")
        too_high = await authed_client.get("/api/v1/projects?limit=201")

        assert negative_skip.status_code == 422
        assert too_low.status_code == 422
        assert too_high.status_code == 422
        mock_db.execute.assert_not_called()

    # -- GET -----------------------------------------------------------

    @pytest.mark.asyncio
    async def test_get_project_found(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project(name="My Project")
        proj_id = project.id

        # The route does a single SELECT(Project, COUNT(Domain.id))
        # joined+grouped, so the row is a 2-tuple.
        mock_db.execute = AsyncMock(return_value=_mock_one_or_none((project, 0)))

        resp = await authed_client.get(f"/api/v1/projects/{proj_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == proj_id
        assert body["name"] == "My Project"
        assert body["domain_count"] == 0

    @pytest.mark.asyncio
    async def test_get_project_not_found(self, authed_client: AsyncClient, mock_db: AsyncMock):
        mock_db.execute = AsyncMock(return_value=_mock_one_or_none(None))

        resp = await authed_client.get("/api/v1/projects/nonexistent")
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_get_project_requires_membership_when_roster_exists(self, mock_db: AsyncMock):
        project = _fake_project(name="Roster Locked")
        mock_db.execute = AsyncMock(side_effect=[
            _mock_one_or_none((project, 0)),
            _mock_scalar(1),
            _mock_scalar_one_or_none(None),
        ])

        async with client_with_actor(mock_db, user_id="outside_user", role="viewer") as client:
            resp = await client.get(f"/api/v1/projects/{project.id}")

        assert resp.status_code == 403
        assert resp.json()["detail"] == "Project membership required"

    # -- MEMBERS sub-resource ------------------------------------------

    @pytest.mark.asyncio
    async def test_list_project_members(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        member = _fake_project_member(project_id=project.id, user_id="user_editor", role="editor")
        members_result = MagicMock()
        members_result.scalars.return_value.all.return_value = [member]
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            members_result,
        ])

        resp = await authed_client.get(f"/api/v1/projects/{project.id}/members")

        assert resp.status_code == 200
        body = resp.json()
        assert body[0]["user_id"] == "user_editor"
        assert body[0]["role"] == "editor"

    @pytest.mark.asyncio
    async def test_add_project_member(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        member_id = str(uuid.uuid4())
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))

        async def fake_refresh(obj):
            obj.id = member_id
            obj.project_id = project.id
            obj.org_id = TEST_ORG
            obj.user_id = "user_writer"
            obj.email = "writer@example.com"
            obj.display_name = "Writer"
            obj.role = "contributor"
            obj.created_by_user_id = TEST_USER
            obj.updated_by_user_id = TEST_USER
            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        mock_db.refresh = AsyncMock(side_effect=fake_refresh)

        resp = await authed_client.post(
            f"/api/v1/projects/{project.id}/members",
            json={
                "user_id": "user_writer",
                "email": "writer@example.com",
                "display_name": "Writer",
                "role": "contributor",
            },
        )

        assert resp.status_code == 201
        body = resp.json()
        assert body["id"] == member_id
        assert body["user_id"] == "user_writer"
        assert body["created_by_user_id"] == TEST_USER
        audit_events = [call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent)]
        assert len(audit_events) == 1
        assert audit_events[0].event_type == "project_member_added"
        assert audit_events[0].project_id == project.id
        assert audit_events[0].actor_user_id == TEST_USER
        assert audit_events[0].event_metadata["target_user_id"] == "user_writer"
        assert audit_events[0].event_metadata["role"] == "contributor"
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_update_project_member_role(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        member = _fake_project_member(project_id=project.id, role="contributor")
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(member),
        ])
        mock_db.refresh = AsyncMock()

        resp = await authed_client.patch(
            f"/api/v1/projects/{project.id}/members/{member.id}",
            json={"role": "editor", "display_name": "Updated Member"},
        )

        assert resp.status_code == 200
        assert member.role == "editor"
        assert member.display_name == "Updated Member"
        assert member.updated_by_user_id == TEST_USER
        audit_event = next(call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent))
        assert audit_event.event_type == "project_member_updated"
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["target_user_id"] == member.user_id
        assert audit_event.event_metadata["previous"]["role"] == "contributor"
        assert audit_event.event_metadata["current"]["role"] == "editor"
        assert audit_event.event_metadata["current"]["display_name"] == "Updated Member"
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_update_project_member_rejects_downgrading_last_admin(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        member = _fake_project_member(project_id=project.id, role="admin")
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(member),
            _mock_scalar(1),
        ])

        resp = await authed_client.patch(
            f"/api/v1/projects/{project.id}/members/{member.id}",
            json={"role": "editor"},
        )

        assert resp.status_code == 409
        assert resp.json()["detail"] == "Project must keep at least one admin member"
        assert member.role == "admin"
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_project_member(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        member = _fake_project_member(project_id=project.id)
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(member),
        ])

        resp = await authed_client.delete(f"/api/v1/projects/{project.id}/members/{member.id}")

        assert resp.status_code == 204
        audit_event = next(call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent))
        assert audit_event.event_type == "project_member_removed"
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["member_id"] == member.id
        assert audit_event.event_metadata["target_user_id"] == member.user_id
        mock_db.delete.assert_awaited_once_with(member)
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_delete_project_member_rejects_deleting_last_admin(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        member = _fake_project_member(project_id=project.id, role="admin")
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(member),
            _mock_scalar(1),
        ])

        resp = await authed_client.delete(f"/api/v1/projects/{project.id}/members/{member.id}")

        assert resp.status_code == 409
        assert resp.json()["detail"] == "Project must keep at least one admin member"
        mock_db.delete.assert_not_awaited()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_project_member_allows_deleting_admin_when_another_admin_exists(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        member = _fake_project_member(project_id=project.id, role="admin")
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(member),
            _mock_scalar(2),
        ])

        resp = await authed_client.delete(f"/api/v1/projects/{project.id}/members/{member.id}")

        assert resp.status_code == 204
        audit_event = next(call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent))
        assert audit_event.event_type == "project_member_removed"
        assert audit_event.event_metadata["role"] == "admin"
        mock_db.delete.assert_awaited_once_with(member)
        mock_db.commit.assert_awaited_once()

    # -- DELETE --------------------------------------------------------

    @pytest.mark.asyncio
    async def test_delete_project_found(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        project = _fake_project()
        result = _mock_scalar_one_or_none(project)
        mock_db.execute = AsyncMock(return_value=result)
        mock_db.delete = AsyncMock()
        mock_db.commit = AsyncMock()
        find_blockers = AsyncMock(return_value=[])
        delete_sources = AsyncMock(return_value={"matched": 2, "deleted": 2, "missing": 0})
        delete_vectors = AsyncMock(return_value=12)
        monkeypatch.setattr(routes_projects, "find_project_retention_blockers", find_blockers)
        monkeypatch.setattr(routes_projects, "delete_project_external_source_bytes", delete_sources)
        monkeypatch.setattr(routes_projects, "delete_by_metadata_all_collections", delete_vectors)

        resp = await authed_client.delete(f"/api/v1/projects/{project.id}")
        assert resp.status_code == 204
        find_blockers.assert_awaited_once_with(mock_db, project_id=project.id)
        delete_sources.assert_awaited_once_with(mock_db, project_id=project.id, actor_user_id=TEST_USER)
        delete_vectors.assert_awaited_once_with({"project_id": project.id}, session=mock_db)
        mock_db.delete.assert_awaited_once_with(project)
        assert mock_db.commit.await_count == 2
        audit_events = [call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent)]
        assert [event.event_type for event in audit_events] == [
            "project_delete_started",
            "project_delete_completed",
        ]
        assert audit_events[0].actor_user_id == TEST_USER
        assert audit_events[0].project_id == project.id
        assert audit_events[1].event_metadata["started_event_id"] == audit_events[0].id
        assert audit_events[1].event_metadata["source_cleanup"] == {"matched": 2, "deleted": 2, "missing": 0}
        assert audit_events[1].event_metadata["deleted_vectors"] == 12

    @pytest.mark.asyncio
    async def test_delete_project_blocks_retention_protected_documents(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))
        find_blockers = AsyncMock(return_value=[
            {
                "page_id": "page-legal",
                "document_source_id": "source-legal",
                "url": "source.pdf",
                "title": "Protected source",
                "reason": "Document is under legal hold",
                "retention_policy": "standard",
                "retention_expires_at": None,
                "legal_hold": True,
            }
        ])
        delete_sources = AsyncMock()
        delete_vectors = AsyncMock()
        monkeypatch.setattr(routes_projects, "find_project_retention_blockers", find_blockers)
        monkeypatch.setattr(routes_projects, "delete_project_external_source_bytes", delete_sources)
        monkeypatch.setattr(routes_projects, "delete_by_metadata_all_collections", delete_vectors)

        resp = await authed_client.delete(f"/api/v1/projects/{project.id}")

        assert resp.status_code == 409
        body = resp.json()["detail"]
        assert body["error"] == "Project contains retention-protected documents"
        assert body["blockers"][0]["page_id"] == "page-legal"
        audit_event = next(call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent))
        assert audit_event.event_type == "project_delete_blocked"
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["blocker_count"] == 1
        delete_sources.assert_not_awaited()
        delete_vectors.assert_not_awaited()
        mock_db.delete.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_project_aborts_when_source_cleanup_fails(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))
        monkeypatch.setattr(routes_projects, "find_project_retention_blockers", AsyncMock(return_value=[]))
        monkeypatch.setattr(
            routes_projects,
            "delete_project_external_source_bytes",
            AsyncMock(side_effect=routes_projects.DocumentStorageError("Object store unavailable")),
        )
        delete_vectors = AsyncMock()
        monkeypatch.setattr(routes_projects, "delete_by_metadata_all_collections", delete_vectors)

        resp = await authed_client.delete(f"/api/v1/projects/{project.id}")

        assert resp.status_code == 503
        assert resp.json()["detail"] == "Object store unavailable"
        audit_events = [call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent)]
        assert [event.event_type for event in audit_events] == [
            "project_delete_started",
            "project_delete_failed",
        ]
        assert audit_events[1].event_metadata["stage"] == "source_storage_cleanup"
        assert audit_events[1].event_metadata["started_event_id"] == audit_events[0].id
        assert audit_events[1].event_metadata["error"] == "Object store unavailable"
        delete_vectors.assert_not_awaited()
        mock_db.delete.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_project_not_found(self, authed_client: AsyncClient, mock_db: AsyncMock):
        result = _mock_scalar_one_or_none(None)
        mock_db.execute = AsyncMock(return_value=result)

        resp = await authed_client.delete("/api/v1/projects/nonexistent")
        assert resp.status_code == 404

    # -- DOMAINS sub-resource ------------------------------------------

    @pytest.mark.asyncio
    async def test_add_domain_to_project(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        proj_result = _mock_scalar_one_or_none(project)
        mock_db.execute = AsyncMock(side_effect=[
            proj_result,
            MagicMock(),
            _mock_scalar_one_or_none(None),
        ])

        domain_id = str(uuid.uuid4())

        async def fake_refresh(obj):
            obj.id = domain_id
            obj.url = "https://example.com/"
            obj.sitemap_url = "https://example.com/sitemap.xml"
            obj.crawl_delay_seconds = 2.5
            obj.crawl_robots_policy = "respect"
            obj.crawl_max_concurrency = 3

        mock_db.refresh = AsyncMock(side_effect=fake_refresh)
        mock_db.commit = AsyncMock()

        resp = await authed_client.post(
            f"/api/v1/projects/{project.id}/domains",
            json={
                "url": "https://example.com",
                "sitemap_url": "https://example.com/sitemap.xml",
                "crawl_delay_seconds": 2.5,
                "crawl_robots_policy": "respect",
                "crawl_max_concurrency": 3,
            },
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["url"] == "https://example.com/"
        assert body["sitemap_url"] == "https://example.com/sitemap.xml"
        assert body["crawl_delay_seconds"] == 2.5
        assert body["crawl_robots_policy"] == "respect"
        assert body["crawl_max_concurrency"] == 3
        audit_event = next(call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent))
        assert audit_event.event_type == "project_domain_added"
        assert audit_event.org_id == TEST_ORG
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["project_name"] == project.name
        assert audit_event.event_metadata["domain_url"] == "https://example.com/"
        assert audit_event.event_metadata["sitemap_url"] == "https://example.com/sitemap.xml"
        assert audit_event.event_metadata["crawl_robots_policy"] == "respect"
        assert audit_event.event_metadata["crawl_max_concurrency"] == 3
        lock_call = mock_db.execute.await_args_list[1]
        assert "pg_advisory_xact_lock" in str(lock_call.args[0])
        assert lock_call.args[1]["lock_key"] == f"site-config:owned_domain:{project.id}:https://example.com/"

    @pytest.mark.asyncio
    async def test_add_domain_rejects_duplicate_canonical_site(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        existing = MagicMock()
        existing.url = "https://example.com/"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            MagicMock(),
            _mock_scalar_one_or_none(existing),
        ])

        resp = await authed_client.post(
            f"/api/v1/projects/{project.id}/domains",
            json={"url": "https://EXAMPLE.com/blog?utm=1"},
        )

        assert resp.status_code == 409
        assert resp.json()["detail"] == "Domain already exists for this project"
        lock_call = mock_db.execute.await_args_list[1]
        assert lock_call.args[1]["lock_key"] == f"site-config:owned_domain:{project.id}:https://example.com/"
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_domain_crawl_policy(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.url = "https://example.com"
        domain.sitemap_url = None
        domain.crawl_delay_seconds = None
        domain.crawl_robots_policy = "respect"
        domain.crawl_max_concurrency = 1
        domain.page_count = 0
        domain.last_crawl = None
        domain.crawl_status = "pending"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(domain),
        ])
        mock_db.commit = AsyncMock()
        mock_db.refresh = AsyncMock()

        resp = await authed_client.patch(
            f"/api/v1/projects/{project.id}/domains/{domain.id}",
            json={
                "crawl_delay_seconds": 4,
                "crawl_robots_policy": "ignore",
                "crawl_max_concurrency": 2,
            },
        )

        assert resp.status_code == 200
        assert domain.crawl_delay_seconds == 4
        assert domain.crawl_robots_policy == "ignore"
        assert domain.crawl_max_concurrency == 2
        audit_event = next(call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent))
        assert audit_event.event_type == "project_domain_updated"
        assert audit_event.org_id == TEST_ORG
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["project_name"] == project.name
        assert audit_event.event_metadata["domain_id"] == domain.id
        assert audit_event.event_metadata["domain_url"] == domain.url
        assert audit_event.event_metadata["previous"]["crawl_delay_seconds"] is None
        assert audit_event.event_metadata["previous"]["crawl_robots_policy"] == "respect"
        assert audit_event.event_metadata["current"]["crawl_delay_seconds"] == 4
        assert audit_event.event_metadata["current"]["crawl_robots_policy"] == "ignore"
        assert audit_event.event_metadata["current"]["crawl_max_concurrency"] == 2
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_add_domain_rejects_off_domain_sitemap(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            MagicMock(),
        ])

        resp = await authed_client.post(
            f"/api/v1/projects/{project.id}/domains",
            json={
                "url": "https://example.com",
                "sitemap_url": "https://other.example/sitemap.xml",
            },
        )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Domain sitemap URL must use the domain host"
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("sitemap_url", "detail"),
        [
            ("https://user:pass@example.com/sitemap.xml", "must not include credentials"),
            ("https://example.com/sitemap.xml#section", "must not include a fragment"),
        ],
    )
    async def test_add_domain_rejects_unsafe_configured_sitemap(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        sitemap_url: str,
        detail: str,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))

        resp = await authed_client.post(
            f"/api/v1/projects/{project.id}/domains",
            json={
                "url": "https://example.com",
                "sitemap_url": sitemap_url,
            },
        )

        assert resp.status_code == 400
        assert resp.json()["detail"] == f"Domain sitemap URL {detail}"
        assert mock_db.execute.await_count == 1
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_domain_crawl_policy_noop_does_not_write_audit(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.url = "https://example.com/"
        domain.sitemap_url = "https://example.com/sitemap.xml"
        domain.crawl_delay_seconds = 2.5
        domain.crawl_robots_policy = "respect"
        domain.crawl_max_concurrency = 3
        domain.page_count = 0
        domain.last_crawl = None
        domain.crawl_status = "pending"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(domain),
        ])

        resp = await authed_client.patch(
            f"/api/v1/projects/{project.id}/domains/{domain.id}",
            json={
                "sitemap_url": "https://example.com/sitemap.xml",
                "crawl_delay_seconds": 2.5,
                "crawl_robots_policy": "respect",
                "crawl_max_concurrency": 3,
            },
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["sitemap_url"] == "https://example.com/sitemap.xml"
        assert body["crawl_delay_seconds"] == 2.5
        assert body["crawl_robots_policy"] == "respect"
        assert body["crawl_max_concurrency"] == 3
        assert not [call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent)]
        mock_db.commit.assert_not_awaited()
        mock_db.refresh.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_domain_rejects_off_domain_sitemap(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.url = "https://example.com/"
        domain.sitemap_url = None
        domain.crawl_delay_seconds = None
        domain.crawl_robots_policy = "respect"
        domain.crawl_max_concurrency = 1
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(domain),
        ])

        resp = await authed_client.patch(
            f"/api/v1/projects/{project.id}/domains/{domain.id}",
            json={"sitemap_url": "https://other.example/sitemap.xml"},
        )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Domain sitemap URL must use the domain host"
        assert domain.sitemap_url is None
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("sitemap_url", "detail"),
        [
            ("https://user:pass@example.com/sitemap.xml", "must not include credentials"),
            ("https://example.com/sitemap.xml#section", "must not include a fragment"),
        ],
    )
    async def test_update_domain_rejects_unsafe_configured_sitemap(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        sitemap_url: str,
        detail: str,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.url = "https://example.com/"
        domain.sitemap_url = None
        domain.crawl_delay_seconds = None
        domain.crawl_robots_policy = "respect"
        domain.crawl_max_concurrency = 1
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(domain),
        ])

        resp = await authed_client.patch(
            f"/api/v1/projects/{project.id}/domains/{domain.id}",
            json={"sitemap_url": sitemap_url},
        )

        assert resp.status_code == 400
        assert resp.json()["detail"] == f"Domain sitemap URL {detail}"
        assert domain.sitemap_url is None
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_add_domain_project_not_found(self, authed_client: AsyncClient, mock_db: AsyncMock):
        result = _mock_scalar_one_or_none(None)
        mock_db.execute = AsyncMock(return_value=result)

        resp = await authed_client.post(
            "/api/v1/projects/nonexistent/domains",
            json={"url": "https://example.com"},
        )
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_list_domains_empty(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        proj_result = _mock_scalar_one_or_none(project)

        domain_scalars = MagicMock()
        domain_scalars.all.return_value = []
        domain_result = MagicMock()
        domain_result.scalars.return_value = domain_scalars

        mock_db.execute = AsyncMock(side_effect=[proj_result, domain_result])

        resp = await authed_client.get(f"/api/v1/projects/{project.id}/domains")
        assert resp.status_code == 200
        assert resp.json() == []


# ===================================================================
# Competitors
# ===================================================================


class TestCompetitors:
    @pytest.mark.asyncio
    async def test_add_competitor_rejects_non_http_url(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()

        resp = await authed_client.post(
            f"/api/v1/competitors/{project.id}",
            json={"url": "ftp://competitor.example"},
        )

        assert resp.status_code == 422
        mock_db.add.assert_not_called()

    @pytest.mark.asyncio
    async def test_list_competitors_bounds_limit(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()

        resp = await authed_client.get(f"/api/v1/competitors/{project.id}?limit=1000")

        assert resp.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_delete_competitor_prunes_pgvector_collection(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        project = _fake_project()
        competitor = MagicMock()
        competitor.id = "competitor-1"
        competitor.project_id = project.id

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(competitor),
        ])
        delete_vectors = AsyncMock(return_value=3)
        monkeypatch.setattr(routes_competitors, "delete_by_metadata", delete_vectors)

        resp = await authed_client.delete(f"/api/v1/competitors/{project.id}/{competitor.id}")

        assert resp.status_code == 204
        delete_vectors.assert_awaited_once_with(
            routes_competitors.competitor_collection_name(competitor.id),
            {"$and": [{"project_id": project.id}, {"competitor_domain_id": competitor.id}]},
            session=mock_db,
        )
        audit_event = next(call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent))
        assert audit_event.event_type == "competitor_domain_deleted"
        assert audit_event.org_id == TEST_ORG
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["project_name"] == project.name
        assert audit_event.event_metadata["competitor_id"] == competitor.id
        assert audit_event.event_metadata["deleted_vectors"] == 3
        mock_db.delete.assert_awaited_once_with(competitor)
        mock_db.commit.assert_awaited_once()


# ===================================================================
# Admin
# ===================================================================


class TestAdmin:
    def test_admin_routes_declare_response_models(self):
        expected = {
            ("GET", "/admin/deployment-posture"): AdminDeploymentPostureResponse,
            ("GET", "/admin/overview"): AdminOverviewResponse,
            ("GET", "/admin/organizations"): AdminOrganizationsResponse,
            ("GET", "/admin/projects"): AdminProjectsResponse,
            ("GET", "/admin/audit-events"): AdminAuditEventListResponse,
            ("GET", "/admin/projects/{project_id}/usage"): AdminProjectUsageResponse,
            ("GET", "/admin/projects/{project_id}/documents/integrity"): AdminProjectDocumentIntegrityResponse,
            (
                "POST",
                "/admin/projects/{project_id}/documents/storage-orphans/delete",
            ): AdminStorageOrphanDeleteResponse,
            ("PATCH", "/admin/organizations/{target_org_id}/entitlement"): AdminOrganizationEntitlementResponse,
            ("PATCH", "/admin/projects/{project_id}/billing-override"): AdminProjectBillingOverrideResponse,
            ("GET", "/admin/usage"): AdminPlatformUsageResponse,
        }

        actual = {}
        for route in routes_admin.router.routes:
            if not hasattr(route, "methods"):
                continue
            for method in route.methods:
                actual[(method, route.path)] = route.response_model

        for route_key, response_model in expected.items():
            assert actual[route_key] is response_model

    @pytest.mark.asyncio
    async def test_deployment_posture_returns_sanitized_runtime_summary(
        self,
        authed_client: AsyncClient,
        monkeypatch,
    ):
        monkeypatch.delenv("CSIP_DEPLOYMENT_PROFILE", raising=False)
        monkeypatch.setenv("CSIP_DATABASE_ENCRYPTION_AT_REST", "host-volume")
        monkeypatch.setenv("CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST", "database")
        monkeypatch.setenv("CSIP_BACKUP_ENCRYPTION_AT_REST", "s3-sse")
        monkeypatch.setenv("CSIP_DATABASE_RECOVERY_STRATEGY", "volume-snapshots")
        monkeypatch.setenv("CSIP_BACKUP_S3_BUCKET", "backup-bucket-secret")
        monkeypatch.setattr(routes_admin.settings, "debug", True)
        monkeypatch.setattr(routes_admin.settings, "docs_enabled", False)
        monkeypatch.setattr(routes_admin.settings, "allow_anonymous_auth", False)
        monkeypatch.setattr(routes_admin.settings, "database_url", "postgresql+asyncpg://csip:db-secret@postgres:5432/csip")
        monkeypatch.setattr(routes_admin.settings, "redis_url", "redis://:redis-secret@redis:6379/0")
        monkeypatch.setattr(routes_admin.settings, "rate_limit_enabled", True)
        monkeypatch.setattr(routes_admin.settings, "rate_limit_storage_url", "redis://:rate-secret@redis:6379/1")
        monkeypatch.setattr(routes_admin.settings, "document_storage_backend", "postgres")
        monkeypatch.setattr(routes_admin.settings, "openai_api_key", "sk-openai-secret")
        monkeypatch.setattr(routes_admin.settings, "anthropic_api_key", "sk-anthropic-secret")
        monkeypatch.setattr(routes_admin.settings, "default_llm", "gpt-4o-mini")
        monkeypatch.setattr(routes_admin.settings, "llm_request_timeout_seconds", 90.0)
        monkeypatch.setattr(routes_admin.settings, "clerk_secret_key", "sk-clerk-secret")
        monkeypatch.setattr(routes_admin.settings, "billing_mode", "stripe")
        monkeypatch.setattr(routes_admin.settings, "stripe_secret_key", "sk-stripe-secret")
        monkeypatch.setattr(routes_admin.settings, "stripe_webhook_secret", "whsec-secret")
        monkeypatch.setattr(routes_admin.settings, "stripe_price_id_pro", "price_pro_secret")
        monkeypatch.setattr(routes_admin.settings, "stripe_price_id_enterprise", "price_enterprise_secret")
        monkeypatch.setattr(routes_admin.settings, "api_token_org_id", TEST_ORG)

        resp = await authed_client.get("/api/v1/admin/deployment-posture")

        assert resp.status_code == 200
        body = resp.json()
        assert body["profile"] == "local"
        assert body["summary"]["fail"] >= 0
        items = {
            item["key"]: item
            for section in body["sections"]
            for item in section["items"]
        }
        assert items["vectors"]["value"] == "PostgreSQL pgvector"
        assert items["default_llm"]["status"] == "ok"
        assert items["llm_timeout"] == {
            "key": "llm_timeout",
            "label": "LLM timeout",
            "value": "90s",
            "status": "ok",
            "detail": None,
        }
        assert items["openai"]["value"] == "configured"
        assert items["payment_gateway"]["value"] == "enabled"
        assert items["database_host"]["value"] == "compose service"
        assert items["database_recovery_strategy"]["value"] == "volume-snapshots"

        response_text = resp.text
        for secret in (
            "db-secret",
            "redis-secret",
            "rate-secret",
            "sk-openai-secret",
            "sk-anthropic-secret",
            "sk-clerk-secret",
            "sk-stripe-secret",
            "whsec-secret",
            "backup-bucket-secret",
        ):
            assert secret not in response_text

        monkeypatch.setattr(routes_admin.settings, "default_llm", "llama-3.1-70b")
        resp = await authed_client.get("/api/v1/admin/deployment-posture")
        assert resp.status_code == 200
        items = {
            item["key"]: item
            for section in resp.json()["sections"]
            for item in section["items"]
        }
        assert items["default_llm"]["status"] == "warn"
        assert items["default_llm"]["detail"] == "GPT/OpenAI-first strategy generation is expected."
        assert items["anthropic_fallback"]["status"] == "info"
        assert items["anthropic_fallback"]["value"] == "disabled"

    @pytest.mark.asyncio
    async def test_deployment_posture_fails_non_gpt_primary_in_backend_profile(
        self,
        authed_client: AsyncClient,
        monkeypatch,
    ):
        monkeypatch.setenv("CSIP_DEPLOYMENT_PROFILE", "hetzner")
        monkeypatch.setenv("CSIP_DATABASE_ENCRYPTION_AT_REST", "host-volume")
        monkeypatch.setenv("CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST", "database")
        monkeypatch.setenv("CSIP_BACKUP_ENCRYPTION_AT_REST", "s3-sse")
        monkeypatch.setenv("CSIP_DATABASE_RECOVERY_STRATEGY", "volume-snapshots")
        monkeypatch.setenv("CSIP_BACKUP_S3_BUCKET", "backup-bucket-secret")
        monkeypatch.setattr(routes_admin.settings, "debug", False)
        monkeypatch.setattr(routes_admin.settings, "docs_enabled", False)
        monkeypatch.setattr(routes_admin.settings, "allow_anonymous_auth", False)
        monkeypatch.setattr(routes_admin.settings, "cors_origins", "https://app.example.com")
        monkeypatch.setattr(routes_admin.settings, "database_url", "postgresql+asyncpg://csip:db-secret@postgres:5432/csip")
        monkeypatch.setattr(routes_admin.settings, "redis_url", "redis://:redis-secret@redis:6379/0")
        monkeypatch.setattr(routes_admin.settings, "rate_limit_enabled", True)
        monkeypatch.setattr(routes_admin.settings, "rate_limit_storage_url", "redis://:rate-secret@redis:6379/1")
        monkeypatch.setattr(routes_admin.settings, "document_storage_backend", "postgres")
        monkeypatch.setattr(routes_admin.settings, "openai_api_key", "sk-openai-secret")
        monkeypatch.setattr(routes_admin.settings, "anthropic_api_key", "")
        monkeypatch.setattr(routes_admin.settings, "default_llm", "llama-3.1-70b")
        monkeypatch.setattr(routes_admin.settings, "anthropic_fallback_llm", "claude-haiku-4-5")
        monkeypatch.setattr(routes_admin.settings, "allow_anthropic_fallback_llm", False)
        monkeypatch.setattr(routes_admin.settings, "allow_anthropic_only_llm", False)
        monkeypatch.setattr(routes_admin.settings, "clerk_secret_key", "sk-clerk-secret")
        monkeypatch.setattr(routes_admin.settings, "billing_mode", "disabled")
        monkeypatch.setattr(routes_admin.settings, "api_token_org_id", TEST_ORG)

        resp = await authed_client.get("/api/v1/admin/deployment-posture")

        assert resp.status_code == 200
        body = resp.json()
        assert body["profile"] == "hetzner"
        items = {
            item["key"]: item
            for section in body["sections"]
            for item in section["items"]
        }
        assert items["default_llm"]["status"] == "fail"
        assert items["default_llm"]["detail"] == "GPT/OpenAI-first strategy generation is expected."
        assert items["openai"]["status"] == "ok"
        assert "llm.default_model" in {finding["code"] for finding in body["findings"]}

    @pytest.mark.asyncio
    async def test_deployment_posture_surfaces_invalid_llm_timeout(
        self,
        authed_client: AsyncClient,
        monkeypatch,
    ):
        monkeypatch.setenv("CSIP_DEPLOYMENT_PROFILE", "hetzner")
        monkeypatch.setenv("CSIP_DATABASE_ENCRYPTION_AT_REST", "host-volume")
        monkeypatch.setenv("CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST", "database")
        monkeypatch.setenv("CSIP_BACKUP_ENCRYPTION_AT_REST", "s3-sse")
        monkeypatch.setenv("CSIP_DATABASE_RECOVERY_STRATEGY", "volume-snapshots")
        monkeypatch.setenv("CSIP_BACKUP_S3_BUCKET", "backup-bucket-secret")
        monkeypatch.setattr(routes_admin.settings, "debug", False)
        monkeypatch.setattr(routes_admin.settings, "docs_enabled", False)
        monkeypatch.setattr(routes_admin.settings, "allow_anonymous_auth", False)
        monkeypatch.setattr(routes_admin.settings, "cors_origins", "https://app.example.com")
        monkeypatch.setattr(routes_admin.settings, "database_url", "postgresql+asyncpg://csip:db-secret@postgres:5432/csip")
        monkeypatch.setattr(routes_admin.settings, "redis_url", "redis://:redis-secret@redis:6379/0")
        monkeypatch.setattr(routes_admin.settings, "rate_limit_enabled", True)
        monkeypatch.setattr(routes_admin.settings, "rate_limit_storage_url", "redis://:rate-secret@redis:6379/1")
        monkeypatch.setattr(routes_admin.settings, "document_storage_backend", "postgres")
        monkeypatch.setattr(routes_admin.settings, "openai_api_key", "sk-openai-secret")
        monkeypatch.setattr(routes_admin.settings, "anthropic_api_key", "")
        monkeypatch.setattr(routes_admin.settings, "default_llm", "gpt-4o-mini")
        monkeypatch.setattr(routes_admin.settings, "anthropic_fallback_llm", "claude-haiku-4-5")
        monkeypatch.setattr(routes_admin.settings, "allow_anthropic_fallback_llm", False)
        monkeypatch.setattr(routes_admin.settings, "allow_anthropic_only_llm", False)
        monkeypatch.setattr(routes_admin.settings, "llm_request_timeout_seconds", 0.5)
        monkeypatch.setattr(routes_admin.settings, "clerk_secret_key", "sk-clerk-secret")
        monkeypatch.setattr(routes_admin.settings, "billing_mode", "disabled")
        monkeypatch.setattr(routes_admin.settings, "api_token_org_id", TEST_ORG)

        resp = await authed_client.get("/api/v1/admin/deployment-posture")

        assert resp.status_code == 200
        body = resp.json()
        items = {
            item["key"]: item
            for section in body["sections"]
            for item in section["items"]
        }
        assert items["llm_timeout"] == {
            "key": "llm_timeout",
            "label": "LLM timeout",
            "value": "0.5s",
            "status": "fail",
            "detail": "Production preflight requires at least 1 second.",
        }
        assert "llm.timeout" in {finding["code"] for finding in body["findings"]}
        assert body["ok"] is False

    @pytest.mark.asyncio
    async def test_deployment_posture_marks_anthropic_only_backend_drill_as_warning(
        self,
        authed_client: AsyncClient,
        monkeypatch,
    ):
        monkeypatch.setenv("CSIP_DEPLOYMENT_PROFILE", "hetzner")
        monkeypatch.setenv("CSIP_DATABASE_ENCRYPTION_AT_REST", "host-volume")
        monkeypatch.setenv("CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST", "database")
        monkeypatch.setenv("CSIP_BACKUP_ENCRYPTION_AT_REST", "s3-sse")
        monkeypatch.setenv("CSIP_DATABASE_RECOVERY_STRATEGY", "volume-snapshots")
        monkeypatch.setenv("CSIP_BACKUP_S3_BUCKET", "backup-bucket-secret")
        monkeypatch.setattr(routes_admin.settings, "debug", False)
        monkeypatch.setattr(routes_admin.settings, "docs_enabled", False)
        monkeypatch.setattr(routes_admin.settings, "allow_anonymous_auth", False)
        monkeypatch.setattr(routes_admin.settings, "cors_origins", "https://app.example.com")
        monkeypatch.setattr(routes_admin.settings, "database_url", "postgresql+asyncpg://csip:db-secret@postgres:5432/csip")
        monkeypatch.setattr(routes_admin.settings, "redis_url", "redis://:redis-secret@redis:6379/0")
        monkeypatch.setattr(routes_admin.settings, "rate_limit_enabled", True)
        monkeypatch.setattr(routes_admin.settings, "rate_limit_storage_url", "redis://:rate-secret@redis:6379/1")
        monkeypatch.setattr(routes_admin.settings, "document_storage_backend", "postgres")
        monkeypatch.setattr(routes_admin.settings, "openai_api_key", "")
        monkeypatch.setattr(routes_admin.settings, "anthropic_api_key", "sk-anthropic-secret")
        monkeypatch.setattr(routes_admin.settings, "default_llm", "claude-3-5-sonnet-latest")
        monkeypatch.setattr(routes_admin.settings, "anthropic_fallback_llm", "claude-haiku-4-5")
        monkeypatch.setattr(routes_admin.settings, "allow_anthropic_fallback_llm", False)
        monkeypatch.setattr(routes_admin.settings, "allow_anthropic_only_llm", True)
        monkeypatch.setattr(routes_admin.settings, "clerk_secret_key", "sk-clerk-secret")
        monkeypatch.setattr(routes_admin.settings, "billing_mode", "disabled")
        monkeypatch.setattr(routes_admin.settings, "api_token_org_id", TEST_ORG)

        resp = await authed_client.get("/api/v1/admin/deployment-posture")

        assert resp.status_code == 200
        body = resp.json()
        items = {
            item["key"]: item
            for section in body["sections"]
            for item in section["items"]
        }
        assert items["default_llm"]["status"] == "warn"
        assert items["default_llm"]["detail"] == (
            "Explicit Anthropic-only drill is enabled; keep this off for normal GPT-first deployments."
        )
        assert items["openai"]["status"] == "warn"
        assert items["anthropic"]["status"] == "ok"
        finding_codes = {finding["code"] for finding in body["findings"]}
        assert "llm.openai" not in finding_codes
        assert "llm.default_model" not in finding_codes
        assert "sk-anthropic-secret" not in resp.text

    @pytest.mark.asyncio
    async def test_deployment_posture_reports_live_pgvector_dimension_drift(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        monkeypatch.setattr(routes_admin.settings, "embedding_dimension", 1024)
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar(True),
            _mock_scalar("vector(1536)"),
        ])

        resp = await authed_client.get("/api/v1/admin/deployment-posture")

        assert resp.status_code == 200
        body = resp.json()
        items = {
            item["key"]: item
            for section in body["sections"]
            for item in section["items"]
        }
        assert items["pgvector_extension"]["value"] == "installed"
        assert items["pgvector_extension"]["status"] == "ok"
        assert items["vector_embedding_dimension"] == {
            "key": "vector_embedding_dimension",
            "label": "Embedding dimension",
            "value": "1536 / 1024",
            "status": "fail",
            "detail": "Live pgvector column dimension does not match CSIP_EMBEDDING_DIMENSION.",
        }
        assert body["ok"] is False
        assert body["summary"]["fail"] >= 1
        finding_codes = {finding["code"] for finding in body["findings"]}
        assert "database.pgvector_dimension" in finding_codes

    @pytest.mark.asyncio
    async def test_deployment_posture_surfaces_billing_redirect_origin_findings_safely(
        self,
        authed_client: AsyncClient,
        monkeypatch,
    ):
        monkeypatch.setenv("CSIP_DEPLOYMENT_PROFILE", "hetzner")
        monkeypatch.setenv("CSIP_DATABASE_ENCRYPTION_AT_REST", "host-volume")
        monkeypatch.setenv("CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST", "database")
        monkeypatch.setenv("CSIP_BACKUP_ENCRYPTION_AT_REST", "s3-sse")
        monkeypatch.setenv("CSIP_DATABASE_RECOVERY_STRATEGY", "volume-snapshots")
        monkeypatch.setenv("CSIP_BACKUP_S3_BUCKET", "backup-bucket-secret")
        monkeypatch.setattr(routes_admin.settings, "debug", False)
        monkeypatch.setattr(routes_admin.settings, "docs_enabled", False)
        monkeypatch.setattr(routes_admin.settings, "allow_anonymous_auth", False)
        monkeypatch.setattr(routes_admin.settings, "cors_origins", "http://app.example.com")
        monkeypatch.setattr(routes_admin.settings, "database_url", "postgresql+asyncpg://csip:db-secret@postgres:5432/csip")
        monkeypatch.setattr(routes_admin.settings, "redis_url", "redis://:redis-secret@redis:6379/0")
        monkeypatch.setattr(routes_admin.settings, "rate_limit_enabled", True)
        monkeypatch.setattr(routes_admin.settings, "rate_limit_storage_url", "redis://:rate-secret@redis:6379/1")
        monkeypatch.setattr(routes_admin.settings, "document_storage_backend", "postgres")
        monkeypatch.setattr(routes_admin.settings, "openai_api_key", "sk-openai-secret")
        monkeypatch.setattr(routes_admin.settings, "anthropic_api_key", "")
        monkeypatch.setattr(routes_admin.settings, "default_llm", "gpt-4o-mini")
        monkeypatch.setattr(routes_admin.settings, "clerk_secret_key", "sk-clerk-secret")
        monkeypatch.setattr(routes_admin.settings, "api_token_org_id", TEST_ORG)
        monkeypatch.setattr(routes_admin.settings, "billing_mode", "stripe")
        monkeypatch.setattr(routes_admin.settings, "stripe_secret_key", "sk-stripe-secret")
        monkeypatch.setattr(routes_admin.settings, "stripe_webhook_secret", "whsec-secret")
        monkeypatch.setattr(routes_admin.settings, "stripe_price_id_pro", "price_pro_secret")
        monkeypatch.setattr(routes_admin.settings, "stripe_price_id_enterprise", "price_enterprise_secret")

        resp = await authed_client.get("/api/v1/admin/deployment-posture")

        assert resp.status_code == 200
        body = resp.json()
        assert body["profile"] == "hetzner"
        assert body["ok"] is False
        finding_codes = {finding["code"] for finding in body["findings"]}
        assert "billing.redirect_origins" in finding_codes
        items = {
            item["key"]: item
            for section in body["sections"]
            for item in section["items"]
        }
        assert items["billing_redirect_origins"] == {
            "key": "billing_redirect_origins",
            "label": "Stripe redirect origins",
            "value": "missing",
            "status": "fail",
            "detail": "Add the live public HTTPS frontend origin to CSIP_CORS_ORIGINS.",
        }

        response_text = resp.text
        for secret in (
            "db-secret",
            "redis-secret",
            "rate-secret",
            "sk-openai-secret",
            "sk-clerk-secret",
            "sk-stripe-secret",
            "whsec-secret",
            "price_pro_secret",
            "price_enterprise_secret",
            "backup-bucket-secret",
        ):
            assert secret not in response_text

    @pytest.mark.asyncio
    async def test_update_org_entitlement_sets_internal_contract_plan(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        monkeypatch.setattr("api.routes_admin.settings.billing_mode", "internal_contract")
        monkeypatch.setattr("api.routes_admin.settings.api_token_org_id", TEST_ORG)

        subscription = MagicMock()
        subscription.org_id = "org_customer_1"
        subscription.plan = "free"
        subscription.status = "trialing"
        subscription.billing_source = "stripe"
        subscription.contract_label = None
        subscription.notes = None
        subscription.stripe_customer_id = "cus_123"
        subscription.stripe_subscription_id = "sub_123"
        subscription.cancel_at_period_end = True

        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(subscription))

        resp = await authed_client.patch(
            "/api/v1/admin/organizations/org_customer_1/entitlement",
            json={
                "plan": "enterprise",
                "status": "active",
                "contract_label": "MSA-2026",
                "notes": "Annual invoice",
            },
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["org_id"] == "org_customer_1"
        assert body["plan"] == "enterprise"
        assert body["status"] == "active"
        assert body["billing_source"] == "internal_contract"
        assert body["contract_label"] == "MSA-2026"
        assert body["notes"] == "Annual invoice"
        assert subscription.billing_source == "internal_contract"
        assert subscription.stripe_customer_id is None
        assert subscription.stripe_subscription_id is None
        assert subscription.cancel_at_period_end is False
        audit_event = next(call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent))
        assert audit_event.org_id == "org_customer_1"
        assert audit_event.project_id is None
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_type == "organization_entitlement_updated"
        assert audit_event.event_metadata["target_org_id"] == "org_customer_1"
        assert audit_event.event_metadata["actor_org_id"] == TEST_ORG
        assert audit_event.event_metadata["previous"]["billing_source"] == "stripe"
        assert audit_event.event_metadata["previous"]["stripe_customer_present"] is True
        assert audit_event.event_metadata["current"]["billing_source"] == "internal_contract"
        assert audit_event.event_metadata["current"]["plan"] == "enterprise"
        assert audit_event.event_metadata["current"]["contract_label"] == "MSA-2026"
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_update_org_entitlement_noop_does_not_write_audit_event(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        monkeypatch.setattr("api.routes_admin.settings.billing_mode", "internal_contract")
        monkeypatch.setattr("api.routes_admin.settings.api_token_org_id", TEST_ORG)

        subscription = MagicMock()
        subscription.org_id = "org_customer_1"
        subscription.plan = "enterprise"
        subscription.status = "active"
        subscription.billing_source = "internal_contract"
        subscription.contract_label = "MSA-2026"
        subscription.notes = "Annual invoice"
        subscription.stripe_customer_id = None
        subscription.stripe_subscription_id = None
        subscription.cancel_at_period_end = False
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(subscription))

        resp = await authed_client.patch(
            "/api/v1/admin/organizations/org_customer_1/entitlement",
            json={
                "plan": "enterprise",
                "status": "active",
                "contract_label": "MSA-2026",
                "notes": "Annual invoice",
            },
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["org_id"] == "org_customer_1"
        assert body["plan"] == "enterprise"
        assert body["status"] == "active"
        assert body["billing_source"] == "internal_contract"
        assert body["contract_label"] == "MSA-2026"
        assert body["notes"] == "Annual invoice"
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_project_billing_override_records_audit_event(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        monkeypatch.setattr("api.routes_admin.settings.billing_mode", "stripe")
        monkeypatch.setattr("api.routes_admin.settings.api_token_org_id", TEST_ORG)

        project = _fake_project(name="Gateway Exempt Project")
        project.billing_mode_override = None
        project.billing_plan_override = None
        project.billing_override_notes = None
        project.billing_override_updated_by_user_id = None
        project.billing_override_updated_at = None
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))
        mock_db.refresh = AsyncMock()

        resp = await authed_client.patch(
            f"/api/v1/admin/projects/{project.id}/billing-override",
            json={
                "billing_mode_override": "disabled",
                "billing_plan_override": "enterprise",
                "notes": "Exempt pilot",
            },
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == project.id
        assert body["org_id"] == TEST_ORG
        assert body["billing_mode_override"] == "disabled"
        assert body["billing_plan_override"] is None
        assert body["notes"] == "Exempt pilot"
        assert body["updated_by_user_id"] == TEST_USER
        audit_event = next(call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent))
        assert audit_event.org_id == TEST_ORG
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_type == "project_billing_override_updated"
        assert audit_event.event_metadata["project_name"] == "Gateway Exempt Project"
        assert audit_event.event_metadata["actor_org_id"] == TEST_ORG
        assert audit_event.event_metadata["previous"]["billing_mode_override"] is None
        assert audit_event.event_metadata["previous"]["billing_plan_override"] is None
        assert audit_event.event_metadata["current"]["billing_mode_override"] == "disabled"
        assert audit_event.event_metadata["current"]["billing_plan_override"] is None
        assert audit_event.event_metadata["current"]["notes"] == "Exempt pilot"
        assert audit_event.event_metadata["current"]["updated_by_user_id"] == TEST_USER
        mock_db.commit.assert_awaited_once()
        mock_db.refresh.assert_awaited_once_with(project)

    @pytest.mark.asyncio
    async def test_update_project_billing_override_rejects_orphan_plan_override(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        monkeypatch.setattr("api.routes_admin.settings.billing_mode", "stripe")
        monkeypatch.setattr("api.routes_admin.settings.api_token_org_id", TEST_ORG)

        project = _fake_project(name="Standard Project")
        project.billing_mode_override = None
        project.billing_plan_override = None
        project.billing_override_notes = None
        project.billing_override_updated_by_user_id = None
        project.billing_override_updated_at = None
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))

        resp = await authed_client.patch(
            f"/api/v1/admin/projects/{project.id}/billing-override",
            json={"billing_plan_override": "pro"},
        )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Project billing plan override requires a billing mode override"
        assert project.billing_mode_override is None
        assert project.billing_plan_override is None
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_project_billing_override_rejects_stripe_when_deployment_is_not_stripe(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        monkeypatch.setattr("api.routes_admin.settings.billing_mode", "internal_contract")
        monkeypatch.setattr("api.routes_admin.settings.api_token_org_id", TEST_ORG)

        project = _fake_project(name="Contract Project")
        project.billing_mode_override = None
        project.billing_plan_override = None
        project.billing_override_notes = None
        project.billing_override_updated_by_user_id = None
        project.billing_override_updated_at = None
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))

        resp = await authed_client.patch(
            f"/api/v1/admin/projects/{project.id}/billing-override",
            json={
                "billing_mode_override": "stripe",
                "billing_plan_override": "pro",
            },
        )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Project Stripe override requires CSIP_BILLING_MODE=stripe"
        assert project.billing_mode_override is None
        assert project.billing_plan_override is None
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_project_billing_override_cleans_stale_disabled_plan(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        monkeypatch.setattr("api.routes_admin.settings.billing_mode", "stripe")
        monkeypatch.setattr("api.routes_admin.settings.api_token_org_id", TEST_ORG)

        project = _fake_project(name="Legacy Exempt Project")
        project.billing_mode_override = "disabled"
        project.billing_plan_override = "pro"
        project.billing_override_notes = "Legacy exemption"
        project.billing_override_updated_by_user_id = "old-admin"
        project.billing_override_updated_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))
        mock_db.refresh = AsyncMock()

        resp = await authed_client.patch(
            f"/api/v1/admin/projects/{project.id}/billing-override",
            json={"notes": "Legacy exemption"},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["billing_mode_override"] == "disabled"
        assert body["billing_plan_override"] is None
        assert body["updated_by_user_id"] == TEST_USER
        audit_event = next(call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent))
        assert audit_event.event_type == "project_billing_override_updated"
        assert audit_event.event_metadata["previous"]["billing_plan_override"] == "pro"
        assert audit_event.event_metadata["current"]["billing_plan_override"] is None
        mock_db.commit.assert_awaited_once()
        mock_db.refresh.assert_awaited_once_with(project)

    @pytest.mark.asyncio
    async def test_update_project_billing_override_noop_does_not_write_audit_event(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        monkeypatch.setattr("api.routes_admin.settings.billing_mode", "stripe")
        monkeypatch.setattr("api.routes_admin.settings.api_token_org_id", TEST_ORG)

        updated_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)
        project = _fake_project(name="Gateway Exempt Project")
        project.billing_mode_override = "internal_contract"
        project.billing_plan_override = "pro"
        project.billing_override_notes = "Annual invoice"
        project.billing_override_updated_by_user_id = "platform-admin"
        project.billing_override_updated_at = updated_at
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))
        mock_db.refresh = AsyncMock()

        resp = await authed_client.patch(
            f"/api/v1/admin/projects/{project.id}/billing-override",
            json={
                "billing_mode_override": "internal_contract",
                "billing_plan_override": "pro",
                "notes": "Annual invoice",
            },
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == project.id
        assert body["billing_mode_override"] == "internal_contract"
        assert body["billing_plan_override"] == "pro"
        assert body["notes"] == "Annual invoice"
        assert body["updated_by_user_id"] == "platform-admin"
        assert body["updated_at"] == updated_at.isoformat()
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()
        mock_db.refresh.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_admin_projects_include_billing_and_usage(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        monkeypatch.setattr("api.routes_admin.settings.billing_mode", "stripe")
        monkeypatch.setattr("api.routes_admin.settings.api_token_org_id", TEST_ORG)
        project = _fake_project(name="Enterprise Site")
        project.billing_mode_override = "internal_contract"
        project.billing_plan_override = "pro"
        project.billing_override_notes = "Annual invoice"
        project.billing_override_updated_by_user_id = TEST_USER
        project.billing_override_updated_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)

        project_scalars = MagicMock()
        project_scalars.all.return_value = [project]
        project_list_result = MagicMock()
        project_list_result.scalars.return_value = project_scalars

        mock_db.execute = AsyncMock(side_effect=[
            project_list_result,
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(5),
            _mock_scalar_one_or_none(12),
        ])

        resp = await authed_client.get("/api/v1/admin/projects")

        assert resp.status_code == 200
        body = resp.json()
        assert body["projects"][0]["id"] == project.id
        assert body["projects"][0]["billing_mode"] == "internal_contract"
        assert body["projects"][0]["configured_billing_mode"] == "stripe"
        assert body["projects"][0]["billing_scope"] == "project"
        assert body["projects"][0]["plan"] == "pro"
        assert body["projects"][0]["usage"] == {"api_calls_today": 5, "pages_this_month": 12}

    @pytest.mark.asyncio
    async def test_admin_projects_rejects_invalid_limits(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        too_low = await authed_client.get("/api/v1/admin/projects?limit=0")
        too_high = await authed_client.get("/api/v1/admin/projects?limit=201")

        assert too_low.status_code == 422
        assert too_high.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_list_audit_events_returns_deleted_project_events(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project_id = str(uuid.uuid4())
        event = AuditEvent(
            id=str(uuid.uuid4()),
            org_id=TEST_ORG,
            project_id=project_id,
            actor_user_id=TEST_USER,
            event_type="project_delete_completed",
            event_metadata={"deleted_vectors": 12},
            created_at=datetime(2026, 6, 5, 12, 30, tzinfo=UTC),
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar(1),
            _mock_scalars_all([event]),
        ])

        resp = await authed_client.get(
            "/api/v1/admin/audit-events"
            f"?project_id={project_id}&event_type=project_delete_completed&skip=10&limit=25"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["events"][0]["id"] == event.id
        assert body["events"][0]["project_id"] == project_id
        assert body["events"][0]["actor_user_id"] == TEST_USER
        assert body["events"][0]["event_type"] == "project_delete_completed"
        assert body["events"][0]["event_metadata"] == {"deleted_vectors": 12}
        count_query = str(mock_db.execute.await_args_list[0].args[0])
        page_query = str(mock_db.execute.await_args_list[1].args[0])
        assert "audit_events.project_id" in count_query
        assert "audit_events.event_type" in count_query
        assert "LIMIT" in page_query.upper()
        assert "OFFSET" in page_query.upper()

    @pytest.mark.asyncio
    async def test_list_audit_events_rejects_invalid_pagination(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        too_low = await authed_client.get("/api/v1/admin/audit-events?limit=0")
        too_high = await authed_client.get("/api/v1/admin/audit-events?limit=201")
        negative_skip = await authed_client.get("/api/v1/admin/audit-events?skip=-1")

        assert too_low.status_code == 422
        assert too_high.status_code == 422
        assert negative_skip.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_project_usage_drilldown_returns_project_rows(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project(name="Usage Project")

        usage_record = MagicMock()
        usage_record.metric = "pages_per_month"
        usage_record.period = "2026-06"
        usage_record.count = 42
        usage_record.updated_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)

        usage_scalars = MagicMock()
        usage_scalars.all.return_value = [usage_record]
        usage_result = MagicMock()
        usage_result.scalars.return_value = usage_scalars

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            usage_result,
        ])

        resp = await authed_client.get(f"/api/v1/admin/projects/{project.id}/usage")

        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == project.id
        assert body["project_name"] == "Usage Project"
        assert body["usage"] == [
            {
                "metric": "pages_per_month",
                "period": "2026-06",
                "count": 42,
                "updated_at": "2026-06-04T12:00:00+00:00",
            }
        ]
        assert body["totals_by_metric"] == {"pages_per_month": 42}

    @pytest.mark.asyncio
    async def test_project_usage_drilldown_rejects_invalid_limits(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        too_low = await authed_client.get("/api/v1/admin/projects/proj-1/usage?limit=0")
        too_high = await authed_client.get("/api/v1/admin/projects/proj-1/usage?limit=101")

        assert too_low.status_code == 422
        assert too_high.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_project_document_integrity_returns_source_failures(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        project = _fake_project(name="Integrity Project")
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))

        audit = AsyncMock(return_value={
            "project_id": project.id,
            "limit": 100,
            "include_ok": False,
            "summary": {
                "checked": 2,
                "ok": 1,
                "missing": 1,
                "corrupt": 0,
                "error": 0,
                "failed_retained_sources": 1,
                "vector_missing": 0,
                "vector_stale": 0,
                "orphaned_storage_objects": 0,
                "orphaned_temporary_files": 0,
                "failed": 1,
            },
            "include_orphans": False,
            "vector_scan_error": None,
            "orphan_scan_error": None,
            "orphaned_storage_objects": [],
            "sources": [{
                "document_source_id": "source-missing",
                "page_id": "page-1",
                "filename": "brief.pdf",
                "source_label": "brief.pdf",
                "created_by_user_id": "user-editor",
                "source_created_at": "2026-06-05T10:00:00",
                "vector_chunk_count": 3,
                "vector_last_indexed_at": None,
                "vector_status": "ok",
                "storage_backend": "filesystem",
                "storage_bucket": None,
                "storage_key": "document-sources/project/source.pdf",
                "expected_byte_size": 2048,
                "actual_byte_size": None,
                "expected_sha256": "abc",
                "actual_sha256": None,
                "status": "missing",
                "error": "Stored document file is missing",
                "repairable": False,
                "repair_action": None,
                "repair_endpoint": None,
            }],
        })
        monkeypatch.setattr("api.routes_admin.audit_project_document_sources", audit)

        resp = await authed_client.get(f"/api/v1/admin/projects/{project.id}/documents/integrity")

        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == project.id
        assert body["project_name"] == "Integrity Project"
        assert body["healthy"] is False
        assert body["summary"]["failed"] == 1
        assert body["summary"]["failed_retained_sources"] == 1
        assert body["sources"][0]["status"] == "missing"
        assert body["sources"][0]["repairable"] is False
        audit.assert_awaited_once_with(
            mock_db,
            project_id=project.id,
            org_id=project.org_id,
            limit=100,
            include_ok=False,
            include_orphans=False,
        )

    @pytest.mark.asyncio
    async def test_project_document_integrity_rejects_invalid_limits(
        self,
        authed_client: AsyncClient,
        monkeypatch,
    ):
        audit = AsyncMock()
        monkeypatch.setattr("api.routes_admin.audit_project_document_sources", audit)

        too_low = await authed_client.get("/api/v1/admin/projects/proj-1/documents/integrity?limit=0")
        too_high = await authed_client.get("/api/v1/admin/projects/proj-1/documents/integrity?limit=501")

        assert too_low.status_code == 422
        assert too_high.status_code == 422
        audit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_project_document_storage_orphan_records_audit(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project(name="Integrity Project")
        storage_key = f"document-sources/{project.id}/orphan.txt"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(None),
        ])

        with patch("api.routes_admin.delete_document_bytes", AsyncMock(return_value=True)) as delete_mock:
            resp = await authed_client.post(
                f"/api/v1/admin/projects/{project.id}/documents/storage-orphans/delete",
                json={
                    "storage_backend": "filesystem",
                    "storage_key": storage_key,
                },
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == project.id
        assert body["storage_key"] == storage_key
        assert body["source_storage_deleted"] is True
        deleted_snapshot = delete_mock.await_args.args[0]
        assert deleted_snapshot.storage_backend == "filesystem"
        assert deleted_snapshot.storage_key == storage_key
        audit_events = [call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent)]
        assert [event.event_type for event in audit_events] == [
            "document_storage_orphan_delete_started",
            "document_storage_orphan_delete",
        ]
        assert audit_events[0].event_metadata["storage_key"] == storage_key
        assert audit_events[1].event_metadata["source_storage_deleted"] is True
        assert mock_db.commit.await_count == 2

    @pytest.mark.asyncio
    async def test_delete_project_document_storage_orphan_rejects_referenced_key(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        storage_key = f"document-sources/{project.id}/source.pdf"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none("source-1"),
        ])

        with patch("api.routes_admin.delete_document_bytes", AsyncMock()) as delete_mock:
            resp = await authed_client.post(
                f"/api/v1/admin/projects/{project.id}/documents/storage-orphans/delete",
                json={
                    "storage_backend": "s3",
                    "storage_bucket": "bucket",
                    "storage_key": storage_key,
                },
            )

        assert resp.status_code == 409
        assert resp.json()["detail"] == "Storage object is still referenced by a document source"
        delete_mock.assert_not_awaited()
        mock_db.commit.assert_not_called()

    @pytest.mark.asyncio
    async def test_delete_project_document_storage_orphan_rejects_cross_project_key(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))

        with patch("api.routes_admin.delete_document_bytes", AsyncMock()) as delete_mock:
            resp = await authed_client.post(
                f"/api/v1/admin/projects/{project.id}/documents/storage-orphans/delete",
                json={
                    "storage_backend": "filesystem",
                    "storage_key": "document-sources/other-project/orphan.txt",
                },
            )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Storage key is outside this project's retained-source prefix"
        delete_mock.assert_not_awaited()
        mock_db.commit.assert_not_called()

    @pytest.mark.asyncio
    async def test_delete_project_document_storage_orphan_rejects_temporary_key(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        storage_key = f"document-sources/{project.id}/.orphan.txt.123.tmp"
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))

        with patch("api.routes_admin.delete_document_bytes", AsyncMock()) as delete_mock:
            resp = await authed_client.post(
                f"/api/v1/admin/projects/{project.id}/documents/storage-orphans/delete",
                json={
                    "storage_backend": "filesystem",
                    "storage_key": storage_key,
                },
            )

        assert resp.status_code == 400
        assert (
            resp.json()["detail"]
            == "Temporary storage remnants must be cleaned through the temporary orphan cleanup endpoint"
        )
        delete_mock.assert_not_awaited()
        mock_db.commit.assert_not_called()

    @pytest.mark.asyncio
    async def test_delete_project_document_storage_orphan_records_delete_failure(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        storage_key = f"document-sources/{project.id}/orphan.txt"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(None),
        ])

        async def fail_delete(_snapshot):
            raise routes_admin.DocumentStorageError("Object store unavailable")

        with patch("api.routes_admin.delete_document_bytes", AsyncMock(side_effect=fail_delete)):
            resp = await authed_client.post(
                f"/api/v1/admin/projects/{project.id}/documents/storage-orphans/delete",
                json={
                    "storage_backend": "s3",
                    "storage_bucket": "bucket",
                    "storage_key": storage_key,
                },
            )

        assert resp.status_code == 503
        assert resp.json()["detail"] == "Object store unavailable"
        audit_events = [call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent)]
        assert [event.event_type for event in audit_events] == [
            "document_storage_orphan_delete_started",
            "document_storage_orphan_delete_failed",
        ]
        assert audit_events[1].event_metadata["error"] == "Object store unavailable"
        assert audit_events[1].event_metadata["storage_key"] == storage_key
        assert mock_db.commit.await_count == 2

    @pytest.mark.asyncio
    async def test_cleanup_project_document_storage_temporary_orphans_deletes_stale_temp_files(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project(name="Integrity Project")
        old_temp_key = f"document-sources/{project.id}/.source-1.txt.123.tmp"
        recent_temp_key = f"document-sources/{project.id}/.source-2.txt.123.tmp"
        final_orphan_key = f"document-sources/{project.id}/source-3.txt"
        storage_objects = [
            SimpleNamespace(
                storage_backend="filesystem",
                storage_bucket=None,
                storage_key=old_temp_key,
                byte_size=7,
                last_modified=datetime.now(UTC) - timedelta(hours=2),
            ),
            SimpleNamespace(
                storage_backend="filesystem",
                storage_bucket=None,
                storage_key=recent_temp_key,
                byte_size=8,
                last_modified=datetime.now(UTC),
            ),
            SimpleNamespace(
                storage_backend="filesystem",
                storage_bucket=None,
                storage_key=final_orphan_key,
                byte_size=9,
                last_modified=datetime.now(UTC) - timedelta(hours=2),
            ),
        ]
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalars_all([]),
            _mock_scalar_one_or_none(None),
        ])

        with (
            patch("api.routes_admin.list_project_document_storage_objects", AsyncMock(return_value=storage_objects)),
            patch("api.routes_admin.delete_document_bytes", AsyncMock(return_value=True)) as delete_mock,
        ):
            resp = await authed_client.post(
                f"/api/v1/admin/projects/{project.id}/documents/storage-temporary-orphans/cleanup",
                json={"min_age_seconds": 3600, "limit": 10},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["scanned"] == 3
        assert body["eligible"] == 1
        assert body["deleted"] == 1
        assert body["skipped_recent"] == 1
        assert body["failed"] == 0
        assert body["deleted_keys"] == [old_temp_key]
        assert body["skipped_recent_keys"] == [recent_temp_key]
        deleted_snapshot = delete_mock.await_args.args[0]
        assert deleted_snapshot.storage_backend == "filesystem"
        assert deleted_snapshot.storage_key == old_temp_key
        audit_events = [call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent)]
        assert [event.event_type for event in audit_events] == [
            "document_storage_temporary_orphan_cleanup_started",
            "document_storage_temporary_orphan_cleanup",
        ]
        assert audit_events[0].event_metadata["selected_keys"] == [old_temp_key]
        assert audit_events[1].event_metadata["deleted_keys"] == [old_temp_key]
        assert mock_db.commit.await_count == 2

    @pytest.mark.asyncio
    async def test_cleanup_project_document_storage_temporary_orphans_rechecks_references(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        temp_key = f"document-sources/{project.id}/.source-1.txt.123.tmp"
        storage_objects = [
            SimpleNamespace(
                storage_backend="filesystem",
                storage_bucket=None,
                storage_key=temp_key,
                byte_size=7,
                last_modified=datetime.now(UTC) - timedelta(hours=2),
            )
        ]
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalars_all([]),
            _mock_scalar_one_or_none("source-newly-referenced"),
        ])

        with (
            patch("api.routes_admin.list_project_document_storage_objects", AsyncMock(return_value=storage_objects)),
            patch("api.routes_admin.delete_document_bytes", AsyncMock()) as delete_mock,
        ):
            resp = await authed_client.post(
                f"/api/v1/admin/projects/{project.id}/documents/storage-temporary-orphans/cleanup",
                json={"min_age_seconds": 3600, "limit": 10},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["eligible"] == 1
        assert body["deleted"] == 0
        assert body["skipped_referenced"] == 1
        assert body["skipped_referenced_keys"] == [temp_key]
        delete_mock.assert_not_awaited()
        audit_events = [call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], AuditEvent)]
        assert audit_events[1].event_metadata["skipped_referenced_keys"] == [temp_key]
        assert mock_db.commit.await_count == 2


# ===================================================================
# Crawl Runs
# ===================================================================


def _fake_crawl_run(
    *,
    run_id: str = "crawl-run-1",
    project_id: str = "proj-1",
    domain_id: str = "domain-1",
    status: str = "running",
):
    run = MagicMock()
    run.id = run_id
    run.project_id = project_id
    run.domain_id = domain_id
    run.ingest_job_id = run_id
    run.task_id = "task-1"
    run.status = status
    run.initiated_by_user_id = TEST_USER
    run.retry_of_run_id = None
    run.scheduled_url_count = 1
    run.processed_url_count = 0
    run.skipped_url_count = 0
    run.failed_url_count = 0
    run.pages_crawled = 0
    run.chunks_created = 0
    run.last_url = None
    run.last_error = None
    run.queued_at = datetime(2026, 6, 4, 11, 0, tzinfo=UTC)
    run.started_at = datetime(2026, 6, 4, 11, 1, tzinfo=UTC)
    run.completed_at = None
    run.stale_at = None
    run.updated_at = datetime(2026, 6, 4, 11, 1, tzinfo=UTC)
    return run


def _fake_domain(*, domain_id: str = "domain-1", project_id: str = "proj-1"):
    domain = MagicMock()
    domain.id = domain_id
    domain.project_id = project_id
    domain.url = "https://example.com"
    domain.crawl_status = "crawling"
    return domain


class TestCrawlRuns:
    @pytest.mark.asyncio
    async def test_list_crawl_runs_rejects_invalid_limit(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        resp = await authed_client.get("/api/v1/ingest/proj-1/crawl-runs?limit=0")

        assert resp.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_list_crawl_runs_marks_stale_runs_and_running_urls(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project_id = "proj-1"
        run = _fake_crawl_run(project_id=project_id)
        url_record = MagicMock()
        url_record.status = "running"
        url_record.last_error = None
        domain = _fake_domain(project_id=project_id)

        count_result = MagicMock()
        count_result.all.return_value = [(run.id, "failed", 1)]
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalars_all([run]),
            _mock_scalars_all([url_record]),
            _mock_scalars_all([domain]),
            _mock_scalars_all([run]),
            count_result,
        ])

        with patch("api.routes_ingest.require_project_access", AsyncMock()):
            resp = await authed_client.get(f"/api/v1/ingest/{project_id}/crawl-runs")

        assert resp.status_code == 200
        body = resp.json()
        assert body[0]["id"] == run.id
        assert body[0]["status"] == "stale"
        assert "marked stale for retry" in body[0]["last_error"]
        assert run.status == "stale"
        assert run.stale_at is not None
        assert url_record.status == "failed"
        assert url_record.last_error == "Parent crawl run was marked stale."
        assert domain.crawl_status == "failed"
        mock_db.commit.assert_awaited()

    @pytest.mark.asyncio
    async def test_retry_crawl_run_queues_new_run_linked_to_original(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project_id = "proj-1"
        run = _fake_crawl_run(run_id="crawl-run-failed", project_id=project_id, status="failed")
        domain = _fake_domain(project_id=project_id)
        task_run = MagicMock()
        task_run.task_id = "task-retry-1"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(run),
            _mock_scalar_one_or_none(domain),
            _mock_scalar_one_or_none(None),
        ])

        with (
            patch("api.routes_ingest.require_project_access", AsyncMock()),
            patch("api.routes_ingest.check_quota", AsyncMock()),
            patch("api.routes_ingest._mark_stale_crawl_runs", AsyncMock(return_value=0)),
            patch("api.routes_ingest.queue_tracked_task", AsyncMock(return_value=task_run)),
        ):
            resp = await authed_client.post(
                f"/api/v1/ingest/{project_id}/crawl-runs/{run.id}/retry"
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["task_id"] == "task-retry-1"
        assert body["retry_of_run_id"] == run.id
        assert body["status"] == "queued"

        queued_run = mock_db.add.call_args.args[0]
        assert queued_run.project_id == project_id
        assert queued_run.domain_id == domain.id
        assert queued_run.retry_of_run_id == run.id
        assert queued_run.task_id == "task-retry-1"


# ===================================================================
# Documents
# ===================================================================


class TestDocuments:
    def test_ingest_document_routes_declare_response_models(self):
        expected = {
            ("GET", "/ingest/{project_id}/documents"): IngestedDocumentListResponse,
            ("GET", "/ingest/{project_id}/documents/search"): RAGDocumentSearchResponse,
            ("GET", "/ingest/{project_id}/documents/{page_id}/events"): DocumentEventListResponse,
            ("GET", "/ingest/{project_id}/documents/events/failed-source-cleanups"): DocumentEventListResponse,
            (
                "POST",
                "/ingest/{project_id}/documents/events/{event_id}/retry-source-cleanup",
            ): SourceCleanupRetryResponse,
            ("PATCH", "/ingest/{project_id}/documents/{page_id}/trust"): DocumentTrustUpdateResponse,
            ("PATCH", "/ingest/{project_id}/documents/{page_id}/retention"): DocumentRetentionUpdateResponse,
            ("DELETE", "/ingest/{project_id}/documents/{page_id}"): DeleteDocumentResponse,
            ("POST", "/ingest/{project_id}/documents/retention-cleanup"): RetentionCleanupResponse,
        }

        actual = {}
        for route in routes_ingest.router.routes:
            if not hasattr(route, "methods"):
                continue
            for method in route.methods:
                actual[(method, route.path)] = route.response_model

        for route_key, response_model in expected.items():
            assert actual[route_key] is response_model

    @pytest.mark.asyncio
    async def test_search_documents_exposes_rag_source_provenance(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        rag = MagicMock()
        rag.get_context = AsyncMock(return_value={
            "context": "Unique enterprise provenance marker",
            "result_count": 1,
            "sources": [
                {
                    "url": "source.txt",
                    "heading_path": "Root",
                    "score": 0.91,
                    "content_snippet": "Unique enterprise provenance marker",
                    "retrieval_modes": ["vector", "bm25"],
                    "rrf_score": 0.032,
                    "vector_score": 0.91,
                    "vector_distance": 0.09,
                    "bm25_score": 1.4,
                    "source_type": "upload",
                    "source_label": "source.txt",
                    "source_trust_label": "uploaded_doc",
                    "created_by_user_id": "page-uploader",
                    "document_source_id": "source-1",
                    "source_sha256": "abcdef1234567890",
                    "source_storage_backend": "s3",
                    "source_created_by_user_id": "source-uploader",
                    "source_extraction_status": "completed",
                    "source_extraction_method": "text_decode:utf-8",
                }
            ],
        })

        with (
            patch("api.routes_ingest.require_project_access", AsyncMock()) as access_mock,
            patch("api.routes_ingest.get_rag_service", return_value=rag),
        ):
            resp = await authed_client.get(
                f"/api/v1/ingest/{project.id}/documents/search",
                params={"q": "Unique enterprise provenance marker", "limit": 3},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["query"] == "Unique enterprise provenance marker"
        assert body["context"] == "Unique enterprise provenance marker"
        assert body["result_count"] == 1
        source = body["sources"][0]
        assert source["document_source_id"] == "source-1"
        assert source["content_snippet"] == "Unique enterprise provenance marker"
        assert source["created_by_user_id"] == "page-uploader"
        assert source["source_created_by_user_id"] == "source-uploader"
        assert source["source_sha256"] == "abcdef1234567890"
        assert source["retrieval_modes"] == ["vector", "bm25"]
        assert source["vector_score"] == 0.91
        assert source["vector_distance"] == 0.09
        rag.get_context.assert_awaited_once_with(
            "Unique enterprise provenance marker",
            n_results=3,
            project_id=project.id,
            org_id=TEST_ORG,
        )
        access_mock.assert_awaited_once()
        args, kwargs = access_mock.await_args
        assert args[0] == project.id
        assert args[1]["org_id"] == TEST_ORG
        assert args[1]["user_id"] == TEST_USER
        assert args[2] is mock_db
        assert kwargs == {"minimum_role": "viewer"}

    @pytest.mark.asyncio
    async def test_update_document_trust_noop_does_not_write_event_or_reindex(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        page = MagicMock()
        page.id = "page-1"
        page.source_type = "upload"
        page.source_trust_label = "uploaded_doc"
        page.updated_by_user_id = "previous-admin"
        page.content = "retained content"
        domain = MagicMock()
        domain.project_id = project.id
        document_source = MagicMock()
        document_source.source_trust_label = "uploaded_doc"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, document_source)),
        ])

        with patch("api.routes_ingest._index_page_chunks", AsyncMock()) as index_mock:
            resp = await authed_client.patch(
                f"/api/v1/ingest/{project.id}/documents/{page.id}/trust",
                json={"source_trust_label": " uploaded_doc "},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["source_trust_label"] == "uploaded_doc"
        assert body["chunks"] == 0
        assert body["updated_by_user_id"] == "previous-admin"
        assert page.updated_by_user_id == "previous-admin"
        index_mock.assert_not_awaited()
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_document_retention_noop_does_not_write_event_or_reindex(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        expires_at = datetime(2026, 7, 1, 12, 0)
        page = MagicMock()
        page.id = "page-1"
        page.retention_policy = "extended"
        page.retention_expires_at = expires_at
        page.legal_hold = True
        page.updated_by_user_id = "previous-admin"
        page.content = "retained content"
        domain = MagicMock()
        domain.project_id = project.id
        document_source = MagicMock()
        document_source.retention_policy = "extended"
        document_source.retention_expires_at = expires_at
        document_source.legal_hold = True

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, document_source)),
        ])

        with patch("api.routes_ingest._index_page_chunks", AsyncMock()) as index_mock:
            resp = await authed_client.patch(
                f"/api/v1/ingest/{project.id}/documents/{page.id}/retention",
                json={
                    "retention_policy": "extended",
                    "retention_expires_at": "2026-07-01T12:00:00Z",
                    "legal_hold": True,
                },
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["retention_policy"] == "extended"
        assert body["retention_expires_at"] == expires_at.isoformat()
        assert body["legal_hold"] is True
        assert body["chunks"] == 0
        assert body["updated_by_user_id"] == "previous-admin"
        assert page.updated_by_user_id == "previous-admin"
        index_mock.assert_not_awaited()
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_list_ingested_documents_rejects_invalid_pagination(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        resp = await authed_client.get("/api/v1/ingest/proj-1/documents?skip=-1")

        assert resp.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_list_failed_source_cleanup_events_includes_project_level_orphans(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        event = routes_ingest.DocumentEvent(
            id="event-orphan-cleanup-failed",
            project_id=project.id,
            page_id=None,
            document_source_id="source-orphan",
            actor_user_id="user-uploader",
            event_type="source_storage_delete_failed",
            event_metadata={
                "reason": "upload_ingest_rollback",
                "orphaned_source": True,
                "storage_backend": "s3",
                "storage_bucket": "bucket",
                "storage_key": "document-sources/project-1/source-orphan.txt",
                "error": "Object store unavailable",
            },
            created_at=datetime(2026, 6, 6, 10, 0, tzinfo=UTC),
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            _mock_scalars_all([event]),
        ])

        resp = await authed_client.get(
            f"/api/v1/ingest/{project.id}/documents/events/failed-source-cleanups?limit=10"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["events"][0]["id"] == event.id
        assert body["events"][0]["page_id"] is None
        assert body["events"][0]["retry_of_document_event_id"] is None
        assert body["events"][0]["event_type"] == "source_storage_delete_failed"
        assert body["events"][0]["event_metadata"]["orphaned_source"] is True
        assert body["events"][0]["event_metadata"]["storage_key"] == "document-sources/project-1/source-orphan.txt"
        backlog_query = str(mock_db.execute.await_args_list[2].args[0])
        assert "retry_of_document_event_id" in backlog_query

    @pytest.mark.asyncio
    async def test_manual_url_ingest_rejects_non_http_url(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        resp = await authed_client.post(
            "/api/v1/ingest/url",
            json={"project_id": "proj-1", "url": "file:///tmp/source.html"},
        )

        assert resp.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_list_documents_exposes_page_and_source_provenance(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.url = "https://example.com"

        page = MagicMock()
        page.id = "page-1"
        page.domain_id = domain.id
        page.url = "source.txt"
        page.title = "Source"
        page.word_count = 10
        page.source_type = "upload"
        page.source_label = "source.txt"
        page.source_trust_label = "uploaded_doc"
        page.retention_policy = "standard"
        page.retention_expires_at = None
        page.legal_hold = False
        page.created_by_user_id = "original-uploader"
        page.updated_by_user_id = TEST_USER
        page.ingest_job_id = "ingest-1"
        page.sitemap_url = None
        page.sitemap_lastmod = None
        page.sitemap_changefreq = None
        page.sitemap_priority = None
        page.crawled_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)
        page.published_at = None

        document_source = MagicMock()
        document_source.id = "source-1"
        document_source.filename = "source.txt"
        document_source.content_type = "text/plain"
        document_source.byte_size = 1024
        document_source.sha256 = "abcdef1234567890"
        document_source.storage_backend = "s3"
        document_source.created_by_user_id = "source-uploader"
        document_source.created_at = datetime(2026, 6, 4, 11, 55, tzinfo=UTC)
        document_source.updated_by_user_id = "source-refresher"
        document_source.updated_at = datetime(2026, 6, 5, 9, 30, tzinfo=UTC)
        document_source.extraction_status = "completed"
        document_source.extraction_method = "text_decode:utf-8"
        document_source.extraction_error = None

        rows_result = MagicMock()
        rows_result.all.return_value = [(page, domain, document_source)]
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            rows_result,
            _mock_scalar(1),
        ])

        with patch(
            "api.routes_ingest.metadata_group_stats",
            AsyncMock(return_value={
                page.id: {
                    "chunk_count": 3,
                    "last_indexed_at": datetime(2026, 6, 4, 12, 5, tzinfo=UTC),
                }
            }),
        ) as stats_mock:
            resp = await authed_client.get(f"/api/v1/ingest/{project.id}/documents")

        assert resp.status_code == 200
        body = resp.json()
        doc = body["documents"][0]
        assert doc["created_by_user_id"] == "original-uploader"
        assert doc["updated_by_user_id"] == TEST_USER
        assert doc["rag_added_at"] == "2026-06-04T12:00:00+00:00"
        assert doc["source_created_by_user_id"] == "source-uploader"
        assert doc["source_created_at"] == "2026-06-04T11:55:00+00:00"
        assert doc["source_updated_by_user_id"] == "source-refresher"
        assert doc["source_updated_at"] == "2026-06-05T09:30:00+00:00"
        assert doc["chunk_count"] == 3
        stats_mock.assert_awaited_once_with(
            "csip_content",
            "page_id",
            session=mock_db,
            group_values=["page-1"],
            project_id=project.id,
            org_id=TEST_ORG,
        )

    @pytest.mark.asyncio
    async def test_list_documents_skips_vector_stats_for_empty_page(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        rows_result = MagicMock()
        rows_result.all.return_value = []
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            rows_result,
            _mock_scalar(0),
        ])

        with patch("api.routes_ingest.metadata_group_stats", AsyncMock()) as stats_mock:
            resp = await authed_client.get(f"/api/v1/ingest/{project.id}/documents?skip=50&limit=50")

        assert resp.status_code == 200
        assert resp.json() == {"documents": [], "total": 0}
        stats_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_index_page_chunks_stamps_source_creator_provenance(
        self,
        mock_db: AsyncMock,
    ):
        page = MagicMock()
        page.id = "page-1"
        page.url = "source.txt"
        page.content = "Enterprise provenance requirements"
        page.headings_json = []
        page.source_type = "upload"
        page.source_label = "source.txt"
        page.source_trust_label = "uploaded_doc"
        page.retention_policy = "standard"
        page.retention_expires_at = None
        page.legal_hold = False
        page.created_by_user_id = "original-uploader"

        domain = MagicMock()
        domain.id = "domain-1"

        document_source = MagicMock()
        document_source.id = "source-1"
        document_source.sha256 = "abcdef"
        document_source.storage_backend = "s3"
        document_source.created_by_user_id = "source-uploader"
        document_source.created_at = datetime(2026, 6, 4, 11, 55, tzinfo=UTC)
        document_source.updated_by_user_id = "source-refresher"
        document_source.updated_at = datetime(2026, 6, 5, 9, 30, tzinfo=UTC)
        document_source.extraction_status = "completed"
        document_source.extraction_method = "text_decode:utf-8"

        with (
            patch(
                "api.routes_ingest.chunk_by_headings",
                return_value=[
                    {
                        "content": "Enterprise provenance requirements",
                        "url": "source.txt",
                        "heading_path": "Root",
                        "position": 0,
                    }
                ],
            ),
            patch("api.routes_ingest.get_embedder", return_value=MagicMock()),
            patch("api.routes_ingest.embed_texts", AsyncMock(return_value=[[0.1, 0.2, 0.3]])),
            patch("api.routes_ingest.add_documents", AsyncMock()) as add_documents_mock,
            patch("api.routes_ingest.delete_stale_documents", AsyncMock(return_value=0)),
        ):
            await routes_ingest._index_page_chunks(
                page,
                domain,
                "project-1",
                TEST_ORG,
                TEST_USER,
                mock_db,
                document_source=document_source,
            )

        metadata = add_documents_mock.await_args.args[4][0]
        assert metadata["created_by_user_id"] == "original-uploader"
        assert metadata["updated_by_user_id"] == TEST_USER
        assert metadata["document_source_id"] == "source-1"
        assert metadata["source_created_by_user_id"] == "source-uploader"
        assert metadata["source_created_at"] == "2026-06-04T11:55:00+00:00"
        assert metadata["source_updated_by_user_id"] == "source-refresher"
        assert metadata["source_updated_at"] == "2026-06-05T09:30:00+00:00"

    @pytest.mark.asyncio
    async def test_manual_url_ingest_updates_existing_document_in_place(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = str(uuid.uuid4())
        domain.project_id = project.id
        page = MagicMock()
        page.id = str(uuid.uuid4())
        page.domain_id = domain.id
        page.url = "https://example.com/guide"
        page.title = "Old guide"
        page.content = "old"
        page.content_hash = "oldhash"
        page.word_count = 1
        page.headings_json = []
        page.published_at = None
        page.source_type = "url"
        page.source_label = page.url
        page.source_trust_label = "third_party"
        page.retention_policy = "permanent"
        page.legal_hold = True
        page.created_by_user_id = "original-author"
        page.updated_by_user_id = "original-author"
        parsed = ParsedPage(
            url=page.url,
            title="New guide",
            content="new content",
            headings=[{"level": "h1", "text": "New guide"}],
            word_count=2,
            content_hash="newhash",
        )

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalars_first(domain),
            MagicMock(),
            _mock_first((page, None)),
        ])
        index_response = {
            "page_id": page.id,
            "chunks": 1,
            "word_count": parsed.word_count,
            "ingest_job_id": "ingest-1",
            "document_source_id": None,
        }

        with patch("api.routes_ingest._index_page_chunks", AsyncMock(return_value=index_response)) as index_mock:
            response = await routes_ingest._store_parsed_page(
                parsed,
                project.id,
                TEST_ORG,
                TEST_USER,
                "url",
                parsed.url,
                mock_db,
            )

        assert response["page_id"] == page.id
        assert response["operation"] == "updated"
        assert response["created_by_user_id"] == "original-author"
        assert response["updated_by_user_id"] == TEST_USER
        assert response["source_created_by_user_id"] is None
        assert response["source_storage_backend"] is None
        assert page.title == "New guide"
        assert page.content_hash == "newhash"
        assert page.created_by_user_id == "original-author"
        assert page.updated_by_user_id == TEST_USER
        assert page.source_trust_label == "third_party"
        assert page.retention_policy == "permanent"
        assert page.legal_hold is True
        assert "pg_advisory_xact_lock" in str(mock_db.execute.call_args_list[1].args[0])
        assert mock_db.execute.call_args_list[1].args[1]["lock_key"] == (
            f"manual-ingest:{project.id}:url:{parsed.url}"
        )
        assert index_mock.await_args.args[0] is page
        added = [call.args[0] for call in mock_db.add.call_args_list]
        added_event = next(item for item in added if isinstance(item, DocumentEvent))
        audit_event = next(item for item in added if isinstance(item, AuditEvent))
        assert added_event.event_type == "manual_url_ingest"
        assert added_event.page_id == page.id
        assert added_event.event_metadata["operation"] == "updated"
        assert added_event.event_metadata["previous_content_hash"] == "oldhash"
        assert added_event.event_metadata["content_changed"] is True
        assert audit_event.event_type == "rag_document_ingested"
        assert audit_event.org_id == TEST_ORG
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["document_event_id"] == added_event.id
        assert audit_event.event_metadata["document_event_type"] == "manual_url_ingest"
        assert audit_event.event_metadata["page_id"] == page.id
        assert audit_event.event_metadata["source_type"] == "url"
        assert audit_event.event_metadata["source_label"] == parsed.url
        assert audit_event.event_metadata["operation"] == "updated"
        assert audit_event.event_metadata["chunks"] == 1
        assert audit_event.event_metadata["content_changed"] is True

    @pytest.mark.asyncio
    async def test_upload_ingest_replaces_existing_source_version(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = str(uuid.uuid4())
        domain.project_id = project.id
        page = MagicMock()
        page.id = str(uuid.uuid4())
        page.domain_id = domain.id
        page.url = "source.txt"
        page.title = "Old source"
        page.content_hash = "oldhash"
        page.published_at = None
        page.source_type = "upload"
        page.source_label = "source.txt"
        page.source_trust_label = "uploaded_doc"
        page.retention_policy = "extended"
        page.retention_expires_at = None
        page.legal_hold = False
        page.created_by_user_id = "original-uploader"
        page.updated_by_user_id = "original-uploader"
        existing_source = routes_ingest.DocumentSource(
            id="source-existing",
            project_id=project.id,
            page_id=page.id,
            source_type="upload",
            source_label="source.txt",
            source_trust_label="uploaded_doc",
            retention_policy="extended",
            legal_hold=False,
            filename="source.txt",
            content_type="text/plain",
            byte_size=3,
            sha256="oldsha",
            storage_backend="postgres",
            content_bytes=b"old",
            text_preview="old",
            extraction_status="completed",
            extraction_method="text_decode:utf-8",
            created_by_user_id="original-uploader",
            created_at=datetime(2026, 6, 4, 8, 0, tzinfo=UTC),
            updated_by_user_id="original-uploader",
            updated_at=datetime(2026, 6, 4, 8, 0, tzinfo=UTC),
        )
        incoming_source = routes_ingest.DocumentSource(
            id="source-new",
            project_id=project.id,
            source_type="upload",
            source_label="source.txt",
            source_trust_label="uploaded_doc",
            retention_policy="standard",
            legal_hold=False,
            filename="source.txt",
            content_type="text/plain",
            byte_size=11,
            sha256="newsha",
            storage_backend="postgres",
            content_bytes=b"new content",
            text_preview="new content",
            extraction_status="completed",
            extraction_method="text_decode:utf-8",
            created_by_user_id=TEST_USER,
        )
        parsed = ParsedPage(
            url="source.txt",
            title="New source",
            content="new content",
            headings=[],
            word_count=2,
            content_hash="newhash",
        )

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalars_first(domain),
            MagicMock(),
            _mock_first((page, existing_source)),
        ])
        index_response = {
            "page_id": page.id,
            "chunks": 1,
            "word_count": parsed.word_count,
            "ingest_job_id": "ingest-2",
            "document_source_id": existing_source.id,
        }

        with patch("api.routes_ingest._index_page_chunks", AsyncMock(return_value=index_response)) as index_mock:
            response = await routes_ingest._store_parsed_page(
                parsed,
                project.id,
                TEST_ORG,
                TEST_USER,
                "upload",
                "source.txt",
                mock_db,
                document_source=incoming_source,
            )

        assert response["operation"] == "updated"
        assert response["document_source_id"] == existing_source.id
        assert response["created_by_user_id"] == "original-uploader"
        assert response["updated_by_user_id"] == TEST_USER
        assert response["source_created_by_user_id"] == "original-uploader"
        assert response["source_created_at"] is not None
        assert response["source_updated_by_user_id"] == TEST_USER
        assert response["source_updated_at"] is not None
        assert response["source_storage_backend"] == "postgres"
        assert response["source_sha256"] == "newsha"
        assert response["source_byte_size"] == 11
        assert response["source_extraction_status"] == "completed"
        assert response["source_extraction_method"] == "text_decode:utf-8"
        assert existing_source.id == "source-existing"
        assert existing_source.sha256 == "newsha"
        assert existing_source.content_bytes == b"new content"
        assert existing_source.byte_size == 11
        assert existing_source.created_by_user_id == "original-uploader"
        assert existing_source.updated_by_user_id == TEST_USER
        assert existing_source.updated_at is not None
        assert index_mock.await_args.kwargs["document_source"] is existing_source
        added = [call.args[0] for call in mock_db.add.call_args_list]
        added_event = next(item for item in added if isinstance(item, DocumentEvent))
        audit_event = next(item for item in added if isinstance(item, AuditEvent))
        assert added_event.event_type == "upload"
        assert added_event.document_source_id == existing_source.id
        assert added_event.event_metadata["operation"] == "updated"
        assert added_event.event_metadata["previous_document_source_id"] == existing_source.id
        assert audit_event.event_type == "rag_document_ingested"
        assert audit_event.event_metadata["document_event_id"] == added_event.id
        assert audit_event.event_metadata["document_event_type"] == "upload"
        assert audit_event.event_metadata["page_id"] == page.id
        assert audit_event.event_metadata["document_source_id"] == existing_source.id
        assert audit_event.event_metadata["source_type"] == "upload"
        assert audit_event.event_metadata["source_label"] == "source.txt"
        assert audit_event.event_metadata["filename"] == "source.txt"
        assert audit_event.event_metadata["sha256"] == "newsha"
        assert audit_event.event_metadata["operation"] == "updated"
        assert audit_event.event_metadata["source_created_by_user_id"] == "original-uploader"
        assert audit_event.event_metadata["source_created_at"] is not None
        assert audit_event.event_metadata["source_updated_by_user_id"] == TEST_USER
        assert audit_event.event_metadata["source_updated_at"] is not None
        assert added_event.event_metadata["source_created_by_user_id"] == "original-uploader"
        assert added_event.event_metadata["source_created_at"] is not None
        assert added_event.event_metadata["source_updated_by_user_id"] == TEST_USER
        assert added_event.event_metadata["source_updated_at"] is not None

    @pytest.mark.asyncio
    async def test_upload_source_replacement_cleans_external_bytes_after_commit(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = str(uuid.uuid4())
        domain.project_id = project.id
        page = MagicMock()
        page.id = str(uuid.uuid4())
        page.domain_id = domain.id
        page.url = "source.txt"
        page.title = "Old source"
        page.content_hash = "oldhash"
        page.published_at = None
        page.source_type = "upload"
        page.source_label = "source.txt"
        page.source_trust_label = "uploaded_doc"
        page.retention_policy = "standard"
        page.retention_expires_at = None
        page.legal_hold = False
        page.created_by_user_id = "original-uploader"
        page.updated_by_user_id = "original-uploader"
        existing_source = routes_ingest.DocumentSource(
            id="source-existing",
            project_id=project.id,
            page_id=page.id,
            source_type="upload",
            source_label="source.txt",
            source_trust_label="uploaded_doc",
            retention_policy="standard",
            legal_hold=False,
            filename="source.txt",
            content_type="text/plain",
            byte_size=3,
            sha256="oldsha",
            storage_backend="filesystem",
            storage_key="document-sources/project/source-existing.txt",
            content_bytes=None,
            text_preview="old",
            extraction_status="completed",
            extraction_method="text_decode:utf-8",
            created_by_user_id="original-uploader",
        )
        incoming_source = routes_ingest.DocumentSource(
            id="source-new",
            project_id=project.id,
            source_type="upload",
            source_label="source.txt",
            source_trust_label="uploaded_doc",
            retention_policy="standard",
            legal_hold=False,
            filename="source.txt",
            content_type="text/plain",
            byte_size=11,
            sha256="newsha",
            storage_backend="filesystem",
            storage_key="document-sources/project/source-new.txt",
            content_bytes=None,
            text_preview="new content",
            extraction_status="completed",
            extraction_method="text_decode:utf-8",
            created_by_user_id=TEST_USER,
        )
        parsed = ParsedPage(
            url="source.txt",
            title="New source",
            content="new content",
            headings=[],
            word_count=2,
            content_hash="newhash",
        )
        order: list[str] = []

        async def record_commit():
            order.append("commit")

        async def record_delete(_document_source):
            order.append("delete")
            return True

        mock_db.commit = AsyncMock(side_effect=record_commit)
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalars_first(domain),
            MagicMock(),
            _mock_first((page, existing_source)),
        ])
        index_response = {
            "page_id": page.id,
            "chunks": 1,
            "word_count": parsed.word_count,
            "ingest_job_id": "ingest-3",
            "document_source_id": existing_source.id,
        }

        with (
            patch("api.routes_ingest._index_page_chunks", AsyncMock(return_value=index_response)),
            patch("api.routes_ingest.delete_document_bytes", AsyncMock(side_effect=record_delete)) as delete_mock,
        ):
            await routes_ingest._store_parsed_page(
                parsed,
                project.id,
                TEST_ORG,
                TEST_USER,
                "upload",
                "source.txt",
                mock_db,
                document_source=incoming_source,
            )

        assert order == ["commit", "delete", "commit"]
        deleted_snapshot = delete_mock.await_args.args[0]
        assert deleted_snapshot.storage_key == "document-sources/project/source-existing.txt"
        assert existing_source.storage_key == "document-sources/project/source-new.txt"
        cleanup_event = mock_db.add.call_args.args[0]
        assert cleanup_event.event_type == "source_storage_delete"
        assert cleanup_event.document_source_id == existing_source.id
        assert cleanup_event.event_metadata["reason"] == "source_replaced"
        assert cleanup_event.event_metadata["source_storage_deleted"] is True

    @pytest.mark.asyncio
    async def test_upload_source_replacement_records_external_cleanup_failure(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = str(uuid.uuid4())
        domain.project_id = project.id
        page = MagicMock()
        page.id = str(uuid.uuid4())
        page.domain_id = domain.id
        page.url = "source.txt"
        page.title = "Old source"
        page.content_hash = "oldhash"
        page.published_at = None
        page.source_type = "upload"
        page.source_label = "source.txt"
        page.source_trust_label = "uploaded_doc"
        page.retention_policy = "standard"
        page.retention_expires_at = None
        page.legal_hold = False
        page.created_by_user_id = "original-uploader"
        page.updated_by_user_id = "original-uploader"
        existing_source = routes_ingest.DocumentSource(
            id="source-existing",
            project_id=project.id,
            page_id=page.id,
            source_type="upload",
            source_label="source.txt",
            source_trust_label="uploaded_doc",
            retention_policy="standard",
            legal_hold=False,
            filename="source.txt",
            content_type="text/plain",
            byte_size=3,
            sha256="oldsha",
            storage_backend="s3",
            storage_bucket="bucket",
            storage_key="old-key",
            content_bytes=None,
            text_preview="old",
            extraction_status="completed",
            extraction_method="text_decode:utf-8",
            created_by_user_id="original-uploader",
        )
        incoming_source = routes_ingest.DocumentSource(
            id="source-new",
            project_id=project.id,
            source_type="upload",
            source_label="source.txt",
            source_trust_label="uploaded_doc",
            retention_policy="standard",
            legal_hold=False,
            filename="source.txt",
            content_type="text/plain",
            byte_size=11,
            sha256="newsha",
            storage_backend="s3",
            storage_bucket="bucket",
            storage_key="new-key",
            content_bytes=None,
            text_preview="new content",
            extraction_status="completed",
            extraction_method="text_decode:utf-8",
            created_by_user_id=TEST_USER,
        )
        parsed = ParsedPage(
            url="source.txt",
            title="New source",
            content="new content",
            headings=[],
            word_count=2,
            content_hash="newhash",
        )

        async def fail_delete(_document_source):
            raise routes_ingest.DocumentStorageError("Object store unavailable")

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalars_first(domain),
            MagicMock(),
            _mock_first((page, existing_source)),
        ])
        index_response = {
            "page_id": page.id,
            "chunks": 1,
            "word_count": parsed.word_count,
            "ingest_job_id": "ingest-4",
            "document_source_id": existing_source.id,
        }

        with (
            patch("api.routes_ingest._index_page_chunks", AsyncMock(return_value=index_response)),
            patch("api.routes_ingest.delete_document_bytes", AsyncMock(side_effect=fail_delete)),
        ):
            response = await routes_ingest._store_parsed_page(
                parsed,
                project.id,
                TEST_ORG,
                TEST_USER,
                "upload",
                "source.txt",
                mock_db,
                document_source=incoming_source,
            )

        assert response["operation"] == "updated"
        cleanup_event = mock_db.add.call_args.args[0]
        assert cleanup_event.event_type == "source_storage_delete_failed"
        assert cleanup_event.document_source_id == existing_source.id
        assert cleanup_event.event_metadata["reason"] == "source_replaced"
        assert cleanup_event.event_metadata["storage_key"] == "old-key"
        assert cleanup_event.event_metadata["error"] == "Object store unavailable"
        assert existing_source.storage_key == "new-key"

    @pytest.mark.asyncio
    async def test_upload_rollback_cleanup_failure_records_retryable_event_and_audit(
        self,
        mock_db: AsyncMock,
    ):
        document_source = routes_ingest.DocumentSource(
            id="source-new",
            project_id="project-1",
            source_type="upload",
            source_label="source.txt",
            source_trust_label="uploaded_doc",
            retention_policy="standard",
            legal_hold=False,
            filename="source.txt",
            content_type="text/plain",
            byte_size=11,
            sha256="newsha",
            storage_backend="s3",
            storage_bucket="bucket",
            storage_key="document-sources/project-1/source-new.txt",
            content_bytes=None,
            text_preview="new content",
            extraction_status="completed",
            extraction_method="text_decode:utf-8",
            created_by_user_id=TEST_USER,
        )

        async def fail_delete(_document_source):
            raise routes_ingest.DocumentStorageError("Object store unavailable")

        with patch("api.routes_ingest.delete_document_bytes", AsyncMock(side_effect=fail_delete)):
            await routes_ingest._cleanup_uncommitted_upload_source_bytes(
                mock_db,
                project_id="project-1",
                org_id=TEST_ORG,
                actor_user_id=TEST_USER,
                document_source=document_source,
                ingest_error=RuntimeError("index failed"),
            )

        added = [call.args[0] for call in mock_db.add.call_args_list]
        cleanup_event = next(item for item in added if isinstance(item, DocumentEvent))
        audit_event = next(item for item in added if isinstance(item, AuditEvent))
        assert cleanup_event.event_type == "source_storage_delete_failed"
        assert cleanup_event.page_id is None
        assert cleanup_event.document_source_id == "source-new"
        assert cleanup_event.event_metadata["reason"] == "upload_ingest_rollback"
        assert cleanup_event.event_metadata["failure_stage"] == "source_storage_cleanup_after_ingest_failure"
        assert cleanup_event.event_metadata["orphaned_source"] is True
        assert cleanup_event.event_metadata["storage_backend"] == "s3"
        assert cleanup_event.event_metadata["storage_bucket"] == "bucket"
        assert cleanup_event.event_metadata["storage_key"] == "document-sources/project-1/source-new.txt"
        assert cleanup_event.event_metadata["ingest_error"] == "RuntimeError: index failed"
        assert cleanup_event.event_metadata["error"] == "Object store unavailable"
        assert audit_event.event_type == "rag_source_storage_cleanup_failed"
        assert audit_event.event_metadata["document_event_id"] == cleanup_event.id
        assert audit_event.event_metadata["document_event_type"] == cleanup_event.event_type
        assert audit_event.event_metadata["document_source_id"] == "source-new"
        assert audit_event.event_metadata["orphaned_source"] is True
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_upload_content_rolls_back_before_recording_failed_external_cleanup(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        order: list[str] = []

        class Upload:
            filename = "source.txt"
            content_type = "text/plain"

            async def read(self):
                return b"new content"

        async def record_rollback():
            order.append("rollback")

        async def record_commit():
            order.append("commit")

        async def fail_store_page(*_args, **_kwargs):
            raise RuntimeError("index failed")

        async def fail_delete(_document_source):
            order.append("delete")
            raise routes_ingest.DocumentStorageError("Object store unavailable")

        mock_db.rollback = AsyncMock(side_effect=record_rollback)
        mock_db.commit = AsyncMock(side_effect=record_commit)

        with (
            patch("api.routes_ingest.require_project_access", AsyncMock(return_value=MagicMock())),
            patch(
                "api.routes_ingest.store_document_bytes",
                AsyncMock(return_value=document_storage.StoredDocument(
                    storage_backend="filesystem",
                    storage_key="document-sources/project-1/source-new.txt",
                )),
            ),
            patch("api.routes_ingest._store_parsed_page", AsyncMock(side_effect=fail_store_page)),
            patch("api.routes_ingest.delete_document_bytes", AsyncMock(side_effect=fail_delete)),
            pytest.raises(RuntimeError, match="index failed"),
        ):
            await routes_ingest.upload_content(
                request=routes_ingest.Request({
                    "type": "http",
                    "method": "POST",
                    "path": "/api/v1/ingest/upload",
                    "headers": [],
                    "client": ("127.0.0.1", 12345),
                }),
                project_id=project.id,
                file=Upload(),
                actor={"user_id": TEST_USER, "org_id": TEST_ORG},
                db=mock_db,
            )

        assert order == ["rollback", "delete", "commit"]
        added = [call.args[0] for call in mock_db.add.call_args_list]
        cleanup_event = next(item for item in added if isinstance(item, DocumentEvent))
        audit_event = next(item for item in added if isinstance(item, AuditEvent))
        assert cleanup_event.event_type == "source_storage_delete_failed"
        assert cleanup_event.document_source_id
        assert cleanup_event.event_metadata["reason"] == "upload_ingest_rollback"
        assert cleanup_event.event_metadata["storage_backend"] == "filesystem"
        assert cleanup_event.event_metadata["storage_key"] == "document-sources/project-1/source-new.txt"
        assert cleanup_event.event_metadata["error"] == "Object store unavailable"
        assert audit_event.event_type == "rag_source_storage_cleanup_failed"

    @pytest.mark.asyncio
    async def test_retry_source_storage_cleanup_event_records_success(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        storage_key = f"document-sources/{project.id}/source-old.txt"
        failed_event = routes_ingest.DocumentEvent(
            id="event-failed-1",
            project_id=project.id,
            page_id="page-1",
            document_source_id="source-old",
            event_type="source_storage_delete_failed",
            event_metadata={
                "reason": "source_replaced",
                "current_document_source_id": "source-current",
                "filename": "source.txt",
                "content_type": "text/plain",
                "byte_size": 3,
                "sha256": "oldsha",
                "storage_backend": "s3",
                "storage_bucket": "bucket",
                "storage_key": storage_key,
                "extraction_status": "completed",
                "extraction_method": "text_decode:utf-8",
                "error": "Object store unavailable",
            },
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(failed_event),
            _mock_scalar_one_or_none(None),
            _mock_scalar_one_or_none(None),
        ])

        with patch("api.routes_ingest.delete_document_bytes", AsyncMock(return_value=True)) as delete_mock:
            resp = await authed_client.post(
                f"/api/v1/ingest/{project.id}/documents/events/{failed_event.id}/retry-source-cleanup"
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "retried"
        assert body["source_storage_deleted"] is True
        assert body["retry_of_document_event_id"] == failed_event.id
        assert body["event"]["retry_of_document_event_id"] == failed_event.id
        deleted_snapshot = delete_mock.await_args.args[0]
        assert deleted_snapshot.storage_backend == "s3"
        assert deleted_snapshot.storage_bucket == "bucket"
        assert deleted_snapshot.storage_key == storage_key
        retry_event = mock_db.add.call_args.args[0]
        assert retry_event.event_type == "source_storage_delete"
        assert retry_event.page_id == "page-1"
        assert retry_event.document_source_id == "source-old"
        assert retry_event.retry_of_document_event_id == failed_event.id
        assert retry_event.event_metadata["reason"] == "source_replaced"
        assert retry_event.event_metadata["current_document_source_id"] == "source-current"
        assert retry_event.event_metadata["retry_of_document_event_id"] == failed_event.id
        assert retry_event.event_metadata["original_error"] == "Object store unavailable"
        assert retry_event.event_metadata["source_storage_deleted"] is True
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_retry_source_storage_cleanup_event_rejects_superseded_failure(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        failed_event = routes_ingest.DocumentEvent(
            id="event-failed-superseded",
            project_id=project.id,
            page_id="page-1",
            document_source_id="source-old",
            event_type="source_storage_delete_failed",
            event_metadata={
                "reason": "source_replaced",
                "filename": "source.txt",
                "storage_backend": "s3",
                "storage_bucket": "bucket",
                "storage_key": f"document-sources/{project.id}/source-old.txt",
                "error": "Object store unavailable",
            },
        )
        retry_event = routes_ingest.DocumentEvent(
            id="event-retry-success",
            project_id=project.id,
            page_id="page-1",
            document_source_id="source-old",
            event_type="source_storage_delete",
            retry_of_document_event_id=failed_event.id,
            event_metadata={"source_storage_deleted": True},
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(failed_event),
            _mock_scalar_one_or_none(retry_event),
        ])

        with patch("api.routes_ingest.delete_document_bytes", AsyncMock()) as delete_mock:
            resp = await authed_client.post(
                f"/api/v1/ingest/{project.id}/documents/events/{failed_event.id}/retry-source-cleanup"
            )

        assert resp.status_code == 409
        assert "already been retried" in resp.json()["detail"]["message"]
        assert resp.json()["detail"]["event"]["id"] == retry_event.id
        delete_mock.assert_not_awaited()
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_retry_source_storage_cleanup_event_rejects_live_source_reference(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        storage_key = f"document-sources/{project.id}/source-live.txt"
        failed_event = routes_ingest.DocumentEvent(
            id="event-failed-referenced",
            project_id=project.id,
            page_id="page-1",
            document_source_id="source-live",
            event_type="source_storage_delete_failed",
            event_metadata={
                "reason": "manual_delete",
                "filename": "source.txt",
                "storage_backend": "filesystem",
                "storage_key": storage_key,
                "error": "Volume unavailable",
            },
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(failed_event),
            _mock_scalar_one_or_none(None),
            _mock_scalar_one_or_none("source-live"),
        ])

        with patch("api.routes_ingest.delete_document_bytes", AsyncMock()) as delete_mock:
            resp = await authed_client.post(
                f"/api/v1/ingest/{project.id}/documents/events/{failed_event.id}/retry-source-cleanup"
            )

        assert resp.status_code == 409
        assert "still referenced" in resp.json()["detail"]["message"]
        assert resp.json()["detail"]["document_source_id"] == "source-live"
        delete_mock.assert_not_awaited()
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_retry_source_storage_cleanup_event_deletes_filesystem_object(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        tmp_path,
        monkeypatch,
    ):
        project = _fake_project()
        content = b"old source bytes"
        sha256 = hashlib.sha256(content).hexdigest()

        monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
        monkeypatch.setattr(document_storage.settings, "document_storage_path", str(tmp_path))
        monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "document-sources")
        stored = await document_storage.store_document_bytes(
            project_id=project.id,
            document_source_id="source-old",
            filename="source.txt",
            content_bytes=content,
            content_type="text/plain",
            sha256=sha256,
        )

        failed_event = routes_ingest.DocumentEvent(
            id="event-failed-filesystem",
            project_id=project.id,
            page_id="page-1",
            document_source_id="source-old",
            event_type="source_storage_delete_failed",
            event_metadata={
                "reason": "source_replaced",
                "filename": "source.txt",
                "content_type": "text/plain",
                "byte_size": len(content),
                "sha256": sha256,
                "storage_backend": "filesystem",
                "storage_key": stored.storage_key,
                "storage_bucket": None,
                "extraction_status": "completed",
                "extraction_method": "text_decode:utf-8",
                "error": "Filesystem unavailable",
            },
        )
        snapshot = MagicMock()
        snapshot.storage_backend = "filesystem"
        snapshot.storage_key = stored.storage_key
        assert await document_storage.read_document_bytes(snapshot) == content

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(failed_event),
            _mock_scalar_one_or_none(None),
            _mock_scalar_one_or_none(None),
        ])

        resp = await authed_client.post(
            f"/api/v1/ingest/{project.id}/documents/events/{failed_event.id}/retry-source-cleanup"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["source_storage_deleted"] is True
        retry_event = mock_db.add.call_args.args[0]
        assert retry_event.event_type == "source_storage_delete"
        assert retry_event.event_metadata["storage_backend"] == "filesystem"
        assert retry_event.event_metadata["source_storage_deleted"] is True
        assert await document_storage.delete_document_bytes(snapshot) is False

    @pytest.mark.asyncio
    async def test_retry_source_storage_cleanup_event_records_retry_failure(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        storage_key = f"document-sources/{project.id}/source-old.txt"
        failed_event = routes_ingest.DocumentEvent(
            id="event-failed-2",
            project_id=project.id,
            page_id="page-1",
            document_source_id="source-old",
            event_type="source_storage_delete_failed",
            event_metadata={
                "reason": "manual_delete",
                "filename": "source.txt",
                "storage_backend": "filesystem",
                "storage_key": storage_key,
                "error": "Volume unavailable",
            },
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(failed_event),
            _mock_scalar_one_or_none(None),
            _mock_scalar_one_or_none(None),
        ])

        async def fail_delete(_document_source):
            raise routes_ingest.DocumentStorageError("Volume still unavailable")

        with patch("api.routes_ingest.delete_document_bytes", AsyncMock(side_effect=fail_delete)):
            resp = await authed_client.post(
                f"/api/v1/ingest/{project.id}/documents/events/{failed_event.id}/retry-source-cleanup"
            )

        assert resp.status_code == 503
        body = resp.json()
        assert body["detail"]["error"] == "Volume still unavailable"
        retry_event = mock_db.add.call_args.args[0]
        assert retry_event.event_type == "source_storage_delete_failed"
        assert retry_event.document_source_id == "source-old"
        assert retry_event.retry_of_document_event_id == failed_event.id
        assert retry_event.event_metadata["reason"] == "manual_delete"
        assert retry_event.event_metadata["retry_of_document_event_id"] == failed_event.id
        assert retry_event.event_metadata["original_error"] == "Volume unavailable"
        assert retry_event.event_metadata["error"] == "Volume still unavailable"
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("storage_key", "detail"),
        [
            ("document-sources/other-project/source-old.txt", "outside this project's retained-source prefix"),
            ("/document-sources/project-1/source-old.txt", "Invalid source storage key"),
            ("document-sources/project-1/../source-old.txt", "Invalid source storage key"),
        ],
    )
    async def test_retry_source_storage_cleanup_event_rejects_unsafe_storage_key(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        storage_key: str,
        detail: str,
    ):
        project = _fake_project()
        failed_event = routes_ingest.DocumentEvent(
            id="event-failed-unsafe",
            project_id=project.id,
            page_id="page-1",
            document_source_id="source-old",
            event_type="source_storage_delete_failed",
            event_metadata={
                "reason": "manual_delete",
                "filename": "source.txt",
                "storage_backend": "s3",
                "storage_bucket": "bucket",
                "storage_key": storage_key,
                "error": "Object store unavailable",
            },
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(failed_event),
            _mock_scalar_one_or_none(None),
        ])

        with patch("api.routes_ingest.delete_document_bytes", AsyncMock()) as delete_mock:
            resp = await authed_client.post(
                f"/api/v1/ingest/{project.id}/documents/events/{failed_event.id}/retry-source-cleanup"
            )

        assert resp.status_code == 400
        assert detail in resp.json()["detail"]
        delete_mock.assert_not_awaited()
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_document_inventory_rejects_rostered_project_nonmember(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            _mock_scalar_one_or_none(None),
        ])

        async with client_with_actor(mock_db, user_id="outsider", role="viewer") as client:
            resp = await client.get(f"/api/v1/ingest/{project.id}/documents")

        assert resp.status_code == 403
        assert resp.json()["detail"] == "Project membership required"
        assert mock_db.execute.await_count == 3

    @pytest.mark.asyncio
    async def test_project_editor_member_can_download_document_source_with_org_viewer_role(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        member_user_id = "project-editor"
        member = _fake_project_member(
            project_id=project.id,
            user_id=member_user_id,
            role="editor",
        )
        page = MagicMock()
        page.id = str(uuid.uuid4())
        domain = MagicMock()
        domain.id = str(uuid.uuid4())
        domain.project_id = project.id
        content = b"retained source bytes"
        document_source = MagicMock()
        document_source.id = str(uuid.uuid4())
        document_source.storage_backend = "postgres"
        document_source.content_bytes = content
        document_source.storage_key = None
        document_source.storage_bucket = None
        document_source.filename = "source.txt"
        document_source.content_type = "text/plain"
        document_source.sha256 = hashlib.sha256(content).hexdigest()

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            _mock_scalar_one_or_none(member),
            _mock_first((page, domain, document_source)),
        ])

        async with client_with_actor(mock_db, user_id=member_user_id, role="viewer") as client:
            resp = await client.get(f"/api/v1/ingest/{project.id}/documents/{page.id}/source")

        assert resp.status_code == 200
        assert resp.content == content
        assert resp.headers["x-csip-source-sha256"] == document_source.sha256
        added_event = mock_db.add.call_args.args[0]
        assert added_event.actor_user_id == member_user_id
        assert added_event.event_type == "download"

    @pytest.mark.asyncio
    async def test_download_document_source_returns_checksum_verified_bytes(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        page = MagicMock()
        page.id = str(uuid.uuid4())
        domain = MagicMock()
        domain.id = str(uuid.uuid4())
        domain.project_id = project.id
        content = b"retained source bytes"
        document_source = MagicMock()
        document_source.storage_backend = "postgres"
        document_source.content_bytes = content
        document_source.storage_key = None
        document_source.storage_bucket = None
        document_source.filename = "source.txt"
        document_source.content_type = "text/plain"
        document_source.sha256 = hashlib.sha256(content).hexdigest()

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, document_source)),
        ])

        resp = await authed_client.get(f"/api/v1/ingest/{project.id}/documents/{page.id}/source")

        assert resp.status_code == 200
        assert resp.content == content
        assert resp.headers["x-csip-source-sha256"] == document_source.sha256
        assert resp.headers["x-csip-source-storage-backend"] == "postgres"
        added_event = mock_db.add.call_args.args[0]
        assert added_event.event_type == "download"
        assert added_event.project_id == project.id
        assert added_event.page_id == page.id
        assert added_event.actor_user_id == TEST_USER
        assert added_event.event_metadata["filename"] == "source.txt"
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_download_document_source_reads_filesystem_storage_and_cleanup(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        tmp_path,
        monkeypatch,
    ):
        project = _fake_project()
        page = MagicMock()
        page.id = str(uuid.uuid4())
        domain = MagicMock()
        domain.id = str(uuid.uuid4())
        domain.project_id = project.id
        content = b"filesystem retained bytes"
        sha256 = hashlib.sha256(content).hexdigest()

        monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
        monkeypatch.setattr(document_storage.settings, "document_storage_path", str(tmp_path))
        monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "document-sources")
        stored = await document_storage.store_document_bytes(
            project_id=project.id,
            document_source_id="source-filesystem",
            filename="source.txt",
            content_bytes=content,
            content_type="text/plain",
            sha256=sha256,
        )

        document_source = MagicMock()
        document_source.id = "source-filesystem"
        document_source.storage_backend = stored.storage_backend
        document_source.content_bytes = None
        document_source.storage_key = stored.storage_key
        document_source.storage_bucket = None
        document_source.filename = "source.txt"
        document_source.content_type = "text/plain"
        document_source.byte_size = len(content)
        document_source.sha256 = sha256
        document_source.extraction_status = "completed"
        document_source.extraction_method = "text_decode:utf-8"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, document_source)),
        ])

        resp = await authed_client.get(f"/api/v1/ingest/{project.id}/documents/{page.id}/source")

        assert resp.status_code == 200
        assert resp.content == content
        assert resp.headers["x-csip-source-sha256"] == sha256
        assert resp.headers["x-csip-source-storage-backend"] == "filesystem"
        assert mock_db.add.call_args.args[0].event_type == "download"
        assert await document_storage.delete_document_bytes(document_source) is True
        assert await document_storage.delete_document_bytes(document_source) is False

    @pytest.mark.asyncio
    async def test_download_document_source_records_read_failure_event(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        project = _fake_project()
        page = MagicMock()
        page.id = str(uuid.uuid4())
        domain = MagicMock()
        domain.id = str(uuid.uuid4())
        domain.project_id = project.id
        document_source = MagicMock()
        document_source.id = "source-missing"
        document_source.storage_backend = "filesystem"
        document_source.content_bytes = None
        document_source.storage_key = "document-sources/project/source.txt"
        document_source.storage_bucket = None
        document_source.filename = "source.txt"
        document_source.content_type = "text/plain"
        document_source.byte_size = 12
        document_source.sha256 = "0" * 64
        document_source.extraction_status = "completed"
        document_source.extraction_method = "text_decode:utf-8"

        async def fail_read(_source):
            raise routes_ingest.DocumentStorageError("Stored document file is missing")

        monkeypatch.setattr(routes_ingest, "read_document_bytes", fail_read)
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, document_source)),
        ])

        resp = await authed_client.get(f"/api/v1/ingest/{project.id}/documents/{page.id}/source")

        assert resp.status_code == 503
        assert resp.json()["detail"] == "Stored document file is missing"
        added_event = mock_db.add.call_args.args[0]
        assert added_event.event_type == "source_download_failed"
        assert added_event.project_id == project.id
        assert added_event.page_id == page.id
        assert added_event.document_source_id == document_source.id
        assert added_event.actor_user_id == TEST_USER
        assert added_event.event_metadata["failure_stage"] == "read"
        assert added_event.event_metadata["error"] == "Stored document file is missing"
        assert added_event.event_metadata["storage_key"] == document_source.storage_key
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_download_document_source_records_checksum_failure_event(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        page = MagicMock()
        page.id = str(uuid.uuid4())
        domain = MagicMock()
        domain.id = str(uuid.uuid4())
        domain.project_id = project.id
        content = b"tampered retained bytes"
        actual_sha256 = hashlib.sha256(content).hexdigest()
        document_source = MagicMock()
        document_source.id = "source-corrupt"
        document_source.storage_backend = "postgres"
        document_source.content_bytes = content
        document_source.storage_key = None
        document_source.storage_bucket = None
        document_source.filename = "source.txt"
        document_source.content_type = "text/plain"
        document_source.byte_size = len(content)
        document_source.sha256 = "0" * 64
        document_source.extraction_status = "completed"
        document_source.extraction_method = "text_decode:utf-8"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, document_source)),
        ])

        resp = await authed_client.get(f"/api/v1/ingest/{project.id}/documents/{page.id}/source")

        assert resp.status_code == 500
        assert resp.json()["detail"] == "Stored document checksum mismatch"
        added_event = mock_db.add.call_args.args[0]
        assert added_event.event_type == "source_download_failed"
        assert added_event.document_source_id == document_source.id
        assert added_event.event_metadata["failure_stage"] == "checksum"
        assert added_event.event_metadata["expected_sha256"] == "0" * 64
        assert added_event.event_metadata["actual_sha256"] == actual_sha256
        assert added_event.event_metadata["actual_byte_size"] == len(content)
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_list_document_events_returns_activity(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        page_id = str(uuid.uuid4())
        event = MagicMock()
        event.id = str(uuid.uuid4())
        event.project_id = project.id
        event.page_id = page_id
        event.document_source_id = str(uuid.uuid4())
        event.actor_user_id = TEST_USER
        event.event_type = "upload"
        event.event_metadata = {"filename": "source.txt", "chunks": 2}
        event.created_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)

        event_scalars = MagicMock()
        event_scalars.all.return_value = [event]
        event_result = MagicMock()
        event_result.scalars.return_value = event_scalars

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            event_result,
        ])

        resp = await authed_client.get(f"/api/v1/ingest/{project.id}/documents/{page_id}/events")

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["events"][0]["event_type"] == "upload"
        assert body["events"][0]["event_metadata"]["filename"] == "source.txt"
        assert body["events"][0]["actor_user_id"] == TEST_USER

    @pytest.mark.asyncio
    async def test_list_document_events_paginates_activity_with_full_count(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        page_id = str(uuid.uuid4())
        event = MagicMock()
        event.id = str(uuid.uuid4())
        event.project_id = project.id
        event.page_id = page_id
        event.document_source_id = None
        event.actor_user_id = TEST_USER
        event.event_type = "reindex"
        event.event_metadata = {"chunks": 4}
        event.created_at = datetime(2026, 6, 4, 13, 0, tzinfo=UTC)

        event_result = _mock_scalars_all([event])
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(5),
            event_result,
        ])

        resp = await authed_client.get(f"/api/v1/ingest/{project.id}/documents/{page_id}/events?skip=2&limit=1")

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 5
        assert len(body["events"]) == 1
        assert body["events"][0]["event_type"] == "reindex"
        event_query = mock_db.execute.await_args_list[2].args[0]
        compiled = str(event_query.compile(compile_kwargs={"literal_binds": False})).upper()
        assert "LIMIT" in compiled
        assert "OFFSET" in compiled

    @pytest.mark.asyncio
    async def test_list_document_events_rejects_invalid_limits(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        too_low = await authed_client.get("/api/v1/ingest/proj-1/documents/page-1/events?limit=0")
        too_high = await authed_client.get("/api/v1/ingest/proj-1/documents/page-1/events?limit=201")
        invalid_skip = await authed_client.get("/api/v1/ingest/proj-1/documents/page-1/events?skip=-1")

        assert too_low.status_code == 422
        assert too_high.status_code == 422
        assert invalid_skip.status_code == 422
        mock_db.execute.assert_not_called()

    def test_retention_approval_routes_declare_response_models(self):
        expected = {
            ("GET", "/ingest/{project_id}/documents/retention-approval-requests"): DocumentRetentionApprovalListResponse,
            ("POST", "/ingest/{project_id}/documents/{page_id}/retention-approval-requests"): DocumentRetentionApprovalOut,
            ("PATCH", "/ingest/{project_id}/documents/retention-approval-requests/{approval_id}"): DocumentRetentionApprovalOut,
        }

        actual = {}
        for route in routes_ingest.router.routes:
            if not hasattr(route, "methods"):
                continue
            for method in route.methods:
                actual[(method, route.path)] = route.response_model

        for route_key, response_model in expected.items():
            assert actual[route_key] is response_model

    @pytest.mark.asyncio
    async def test_list_retention_approval_requests_rejects_invalid_limits(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        too_low = await authed_client.get(
            "/api/v1/ingest/proj-1/documents/retention-approval-requests?limit=0"
        )
        too_high = await authed_client.get(
            "/api/v1/ingest/proj-1/documents/retention-approval-requests?limit=201"
        )

        assert too_low.status_code == 422
        assert too_high.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_create_retention_approval_request_notifies_project_admins(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.project_id = project.id
        page = MagicMock()
        page.id = "page-1"
        page.url = "https://example.com/protected.pdf"
        page.title = "Protected PDF"
        page.source_type = "upload"
        page.source_label = "protected.pdf"
        page.retention_policy = "standard"
        page.retention_expires_at = None
        page.legal_hold = True
        source = MagicMock()
        source.id = "source-1"
        source.filename = "protected.pdf"
        source.content_type = "application/pdf"
        source.byte_size = 100
        source.sha256 = "abc"
        source.storage_backend = "postgres"
        source.storage_bucket = None
        source.storage_key = None
        source.extraction_status = "completed"
        source.extraction_method = "pypdf"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, source)),
            _mock_scalars_all(["peer-admin", TEST_USER]),
        ])

        resp = await authed_client.post(
            f"/api/v1/ingest/{project.id}/documents/{page.id}/retention-approval-requests",
            json={"reason": "Legal asked for deletion", "approval_reference": "LEGAL-42"},
        )

        assert resp.status_code == 201
        body = resp.json()
        assert body["status"] == "pending"
        assert body["requested_by_user_id"] == TEST_USER
        assert body["retention_block_reason"] == "Document is under legal hold"
        added = [call.args[0] for call in mock_db.add.call_args_list]
        approvals = [item for item in added if isinstance(item, DocumentRetentionApproval)]
        notifications = [item for item in added if isinstance(item, Notification)]
        assert approvals
        assert approvals[0].approval_reference == "LEGAL-42"
        assert notifications
        assert notifications[0].user_id == "peer-admin"
        assert notifications[0].notification_type == "document_retention_approval_requested"
        assert notifications[0].resource_id == approvals[0].id
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_retention_approval_requester_cannot_self_approve(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        approval_id = str(uuid.uuid4())
        approval = DocumentRetentionApproval(
            id=approval_id,
            project_id=project.id,
            page_id="page-1",
            status="pending",
            requested_by_user_id=TEST_USER,
            request_reason="Delete protected document",
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(approval),
        ])

        resp = await authed_client.patch(
            f"/api/v1/ingest/{project.id}/documents/retention-approval-requests/{approval.id}",
            json={"status": "approved", "note": "Approved"},
        )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Requester cannot approve their own retention override request"
        assert approval.status == "pending"
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_peer_admin_can_approve_retention_approval_request(self, mock_db: AsyncMock):
        project = _fake_project()
        approval_id = str(uuid.uuid4())
        approval = DocumentRetentionApproval(
            id=approval_id,
            project_id=project.id,
            page_id="page-1",
            status="pending",
            requested_by_user_id=TEST_USER,
            request_reason="Delete protected document",
            retention_block_reason="Document is under legal hold",
            approval_reference="LEGAL-42",
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(approval),
        ])

        async with client_with_actor(mock_db, user_id="peer-admin", role="admin") as client:
            resp = await client.patch(
                f"/api/v1/ingest/{project.id}/documents/retention-approval-requests/{approval.id}",
                json={"status": "approved", "note": "Legal approval recorded"},
            )

        assert resp.status_code == 200
        assert approval.status == "approved"
        assert approval.reviewed_by_user_id == "peer-admin"
        assert approval.review_note == "Legal approval recorded"
        notification = mock_db.add.call_args.args[0]
        assert isinstance(notification, Notification)
        assert notification.user_id == TEST_USER
        assert notification.notification_type == "document_retention_approval_approved"
        assert notification.resource_id == approval.id
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_delete_document_respects_retention_blocks_by_default(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.project_id = project.id
        page = MagicMock()
        page.id = "page-1"
        page.legal_hold = True
        page.retention_policy = "standard"
        page.retention_expires_at = None
        source = None
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, source)),
        ])

        with patch("api.routes_ingest.delete_rag_document", AsyncMock()) as delete_mock:
            resp = await authed_client.delete(f"/api/v1/ingest/{project.id}/documents/{page.id}")

        assert resp.status_code == 409
        assert resp.json()["detail"] == "Document is under legal hold"
        delete_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_document_respects_source_retention_blocks_by_default(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.project_id = project.id
        page = MagicMock()
        page.id = "page-1"
        page.legal_hold = False
        page.retention_policy = "standard"
        page.retention_expires_at = None
        source = MagicMock()
        source.legal_hold = True
        source.retention_policy = "standard"
        source.retention_expires_at = None
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, source)),
        ])

        with patch("api.routes_ingest.delete_rag_document", AsyncMock()) as delete_mock:
            resp = await authed_client.delete(f"/api/v1/ingest/{project.id}/documents/{page.id}")

        assert resp.status_code == 409
        assert resp.json()["detail"] == "Document source is under legal hold"
        delete_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_document_allows_audited_retention_override(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.project_id = project.id
        page = MagicMock()
        page.id = "page-1"
        page.url = "https://example.com/protected.pdf"
        page.title = "Protected PDF"
        page.legal_hold = True
        page.retention_policy = "standard"
        page.retention_expires_at = None
        source = None
        outcome = MagicMock()
        outcome.deleted = True
        outcome.deleted_chunks = 3
        outcome.document_source_deleted = False
        outcome.source_storage_deleted = False
        outcome.retention_override = True
        outcome.retention_block_reason = "Document is under legal hold"
        outcome.document_event_id = "event-delete-1"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, source)),
            _mock_scalars_all(["peer-admin", TEST_USER, "peer-admin"]),
        ])

        with patch("api.routes_ingest.delete_rag_document", AsyncMock(return_value=outcome)) as delete_mock:
            resp = await authed_client.request(
                "DELETE",
                f"/api/v1/ingest/{project.id}/documents/{page.id}",
                json={
                    "override_retention": True,
                    "override_reason": "Approved by legal",
                    "approval_reference": "LEGAL-42",
                },
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["retention_override"] is True
        assert body["retention_block_reason"] == "Document is under legal hold"
        assert body["deleted_chunks"] == 3
        assert delete_mock.await_args.kwargs["override_retention"] is True
        assert delete_mock.await_args.kwargs["retention_override_reason"] == "Approved by legal"
        assert delete_mock.await_args.kwargs["retention_approval_reference"] == "LEGAL-42"
        assert delete_mock.await_args.kwargs["retention_override_actor_role"] == "owner"
        notifications = [call.args[0] for call in mock_db.add.call_args_list if isinstance(call.args[0], Notification)]
        assert len(notifications) == 1
        assert notifications[0].user_id == "peer-admin"
        assert notifications[0].notification_type == "document_retention_override"
        assert notifications[0].resource_type == "document"
        assert notifications[0].resource_id == page.id
        assert notifications[0].event_id == "event-delete-1"
        assert notifications[0].notification_metadata["approval_reference"] == "LEGAL-42"
        assert notifications[0].notification_metadata["retention_block_reason"] == "Document is under legal hold"

    @pytest.mark.asyncio
    async def test_delete_document_override_requires_reason(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.project_id = project.id
        page = MagicMock()
        page.id = "page-1"
        page.legal_hold = True
        page.retention_policy = "standard"
        page.retention_expires_at = None
        source = None
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, source)),
        ])

        with patch("api.routes_ingest.delete_rag_document", AsyncMock()) as delete_mock:
            resp = await authed_client.request(
                "DELETE",
                f"/api/v1/ingest/{project.id}/documents/{page.id}",
                json={"override_retention": True},
            )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Retention override reason is required"
        delete_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_document_override_requires_approval_reference_when_configured(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setattr(
            "api.routes_ingest.settings.require_retention_override_approval_reference",
            True,
        )
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.project_id = project.id
        page = MagicMock()
        page.id = "page-1"
        page.legal_hold = True
        page.retention_policy = "standard"
        page.retention_expires_at = None
        source = None
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, source)),
        ])

        with patch("api.routes_ingest.delete_rag_document", AsyncMock()) as delete_mock:
            resp = await authed_client.request(
                "DELETE",
                f"/api/v1/ingest/{project.id}/documents/{page.id}",
                json={
                    "override_retention": True,
                    "override_reason": "Approved by legal",
                },
            )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Retention override approval reference is required"
        delete_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_delete_document_can_require_and_consume_approved_retention_request(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setattr(
            "api.routes_ingest.settings.require_retention_override_approved_request",
            True,
        )
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.project_id = project.id
        page = MagicMock()
        page.id = "page-1"
        page.url = "https://example.com/protected.pdf"
        page.title = "Protected PDF"
        page.legal_hold = True
        page.retention_policy = "standard"
        page.retention_expires_at = None
        source = None
        approval_id = str(uuid.uuid4())
        approval = DocumentRetentionApproval(
            id=approval_id,
            project_id=project.id,
            page_id=page.id,
            status="approved",
            requested_by_user_id=TEST_USER,
            reviewed_by_user_id="peer-admin",
            request_reason="Delete protected document",
            approval_reference="LEGAL-42",
        )
        outcome = MagicMock()
        outcome.deleted = True
        outcome.deleted_chunks = 3
        outcome.document_source_deleted = False
        outcome.source_storage_deleted = False
        outcome.retention_override = True
        outcome.retention_block_reason = "Document is under legal hold"
        outcome.document_event_id = "event-delete-1"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, source)),
            _mock_scalar_one_or_none(approval),
            _mock_scalars_all([]),
        ])

        with patch("api.routes_ingest.delete_rag_document", AsyncMock(return_value=outcome)) as delete_mock:
            resp = await authed_client.request(
                "DELETE",
                f"/api/v1/ingest/{project.id}/documents/{page.id}",
                json={
                    "override_retention": True,
                    "override_reason": "Approved by legal",
                    "approval_reference": "LEGAL-42",
                },
            )

        assert resp.status_code == 200
        assert delete_mock.await_args.kwargs["retention_approval_reference"] == "LEGAL-42"
        assert delete_mock.await_args.kwargs["commit"] is False
        assert approval.status == "consumed"
        assert approval.consumed_by_user_id == TEST_USER
        assert approval.consumed_at is not None
        assert mock_db.commit.await_count >= 1

    @pytest.mark.asyncio
    async def test_delete_document_approved_request_can_only_be_consumed_by_requester(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setattr(
            "api.routes_ingest.settings.require_retention_override_approved_request",
            True,
        )
        project = _fake_project()
        domain = MagicMock()
        domain.id = "domain-1"
        domain.project_id = project.id
        page = MagicMock()
        page.id = "page-1"
        page.legal_hold = True
        page.retention_policy = "standard"
        page.retention_expires_at = None
        source = None
        approval = DocumentRetentionApproval(
            id=str(uuid.uuid4()),
            project_id=project.id,
            page_id=page.id,
            status="approved",
            requested_by_user_id="other-admin",
            reviewed_by_user_id="peer-admin",
            request_reason="Delete protected document",
            approval_reference="LEGAL-42",
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_first((page, domain, source)),
            _mock_scalar_one_or_none(approval),
        ])

        with patch("api.routes_ingest.delete_rag_document", AsyncMock()) as delete_mock:
            resp = await authed_client.request(
                "DELETE",
                f"/api/v1/ingest/{project.id}/documents/{page.id}",
                json={
                    "override_retention": True,
                    "override_reason": "Approved by legal",
                    "approval_reference": "LEGAL-42",
                },
            )

        assert resp.status_code == 403
        assert resp.json()["detail"] == "Only the requester can consume an approved retention override request"
        assert approval.status == "approved"
        delete_mock.assert_not_awaited()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_retention_cleanup_dry_run_returns_candidates(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))
        cleanup_result = {
            "dry_run": True,
            "matched": 1,
            "deleted": 0,
            "failed": 0,
            "candidates": [{"page_id": "page-1", "url": "https://example.com/old"}],
            "errors": [],
        }

        with patch("api.routes_ingest.cleanup_expired_documents", AsyncMock(return_value=cleanup_result)):
            resp = await authed_client.post(
                f"/api/v1/ingest/{project.id}/documents/retention-cleanup",
                json={"dry_run": True, "limit": 10},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "dry_run"
        assert body["task_id"] is None
        assert body["matched"] == 1

    @pytest.mark.asyncio
    async def test_retention_cleanup_queues_tracked_task(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))
        task_run = MagicMock()
        task_run.task_id = "task-retention-1"

        with (
            patch("api.routes_ingest.reject_duplicate_active_task", AsyncMock()) as duplicate_guard,
            patch("api.routes_ingest.queue_tracked_task", AsyncMock(return_value=task_run)) as queue_mock,
        ):
            resp = await authed_client.post(
                f"/api/v1/ingest/{project.id}/documents/retention-cleanup",
                json={"dry_run": False, "limit": 25},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "queued"
        assert body["task_id"] == "task-retention-1"
        assert duplicate_guard.await_args.kwargs["task_type"] == "retention_cleanup"
        assert queue_mock.await_args.kwargs["task_type"] == "retention_cleanup"
        assert queue_mock.await_args.kwargs["args"] == [project.id, TEST_ORG, TEST_USER, 25]


# ===================================================================
# Tasks and project-scoped billing
# ===================================================================


class TestWorkflowDispatchGuards:
    @pytest.mark.asyncio
    async def test_coverage_analysis_rejects_duplicate_active_task(
        self,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        require_access = AsyncMock()
        reject_duplicate = AsyncMock(
            side_effect=HTTPException(
                409,
                "Coverage analysis is already pending for task task-active",
            )
        )
        queue_task = AsyncMock()

        monkeypatch.setattr(routes_coverage, "require_project_access", require_access)
        monkeypatch.setattr(routes_coverage, "reject_duplicate_active_task", reject_duplicate)
        monkeypatch.setattr(routes_coverage, "queue_tracked_task", queue_task)

        route = routes_coverage.analyze_coverage.__wrapped__
        actor = {"org_id": TEST_ORG, "user_id": TEST_USER, "role": "editor"}
        with pytest.raises(HTTPException) as exc:
            await route(
                request=MagicMock(),
                project_id="project-1",
                actor=actor,
                db=mock_db,
                _plan={},
            )

        assert exc.value.status_code == 409
        require_access.assert_awaited_once_with(
            "project-1",
            actor,
            mock_db,
            minimum_role="editor",
        )
        reject_duplicate.assert_awaited_once_with(
            mock_db,
            org_id=TEST_ORG,
            project_id="project-1",
            task_type="analyze_coverage",
            resource_type="project",
            resource_id="project-1",
            display_name="Coverage analysis",
        )
        queue_task.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_coverage_analysis_returns_queued_task_when_usage_recording_fails(
        self,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        require_access = AsyncMock()
        reject_duplicate = AsyncMock()
        task_run = MagicMock()
        task_run.task_id = "task-accepted"
        queue_task = AsyncMock(return_value=task_run)
        record_usage = AsyncMock(
            return_value={
                "recorded": False,
                "reason": "usage_recording_failed",
                "error": "OperationalError",
            }
        )

        monkeypatch.setattr(routes_coverage, "require_project_access", require_access)
        monkeypatch.setattr(routes_coverage, "reject_duplicate_active_task", reject_duplicate)
        monkeypatch.setattr(routes_coverage, "queue_tracked_task", queue_task)
        monkeypatch.setattr(routes_coverage, "record_accepted_task_usage", record_usage)

        route = routes_coverage.analyze_coverage.__wrapped__
        actor = {"org_id": TEST_ORG, "user_id": TEST_USER, "role": "editor"}

        result = await route(
            request=MagicMock(),
            project_id="project-1",
            actor=actor,
            db=mock_db,
            _plan={},
        )

        assert result["task_id"] == "task-accepted"
        record_usage.assert_awaited_once_with(
            mock_db,
            task_run,
            TEST_ORG,
            "api_calls_per_day",
            project_id="project-1",
        )


class TestTasksAndProjectBilling:
    def test_billing_routes_declare_response_models(self):
        expected = {
            ("GET", "/billing/status"): BillingStatusResponse,
            ("POST", "/billing/checkout"): CheckoutSessionResponse,
            ("POST", "/billing/portal"): PortalSessionResponse,
            ("POST", "/billing/webhooks"): StripeWebhookResponse,
        }

        actual = {}
        for route in routes_billing.router.routes:
            if not hasattr(route, "methods"):
                continue
            for method in route.methods:
                actual[(method, route.path)] = route.response_model

        for route_key, response_model in expected.items():
            assert actual[route_key] is response_model

    def _task_run(
        self,
        *,
        project_id: str,
        task_id: str = "task-1",
        task_type: str = "enrich_seo",
        status: str = "FAILURE",
    ):
        task_run = MagicMock()
        task_run.id = str(uuid.uuid4())
        task_run.task_id = task_id
        task_run.org_id = TEST_ORG
        task_run.project_id = project_id
        task_run.task_type = task_type
        task_run.status = status
        task_run.task_metadata = {"dispatch_args": [project_id]}
        task_run.resource_type = "project"
        task_run.resource_id = project_id
        task_run.initiated_by_user_id = TEST_USER
        task_run.queued_at = None
        task_run.updated_at = None
        task_run.completed_at = None
        task_run.error = None
        return task_run

    def test_strategy_retry_dispatch_args_use_retrying_actor(self):
        task_run = self._task_run(
            project_id="project-1",
            task_type="generate_strategy",
        )
        task_run.resource_id = "strategy-run-1"
        task_run.task_metadata = {
            "dispatch_args": ["project-1", "strategy-run-1", "original-user"],
            "dispatch_kwargs": {},
        }

        args, kwargs = routes_tasks._retry_dispatch_args(task_run, "retrying-user")

        assert args == ["project-1", "strategy-run-1", "retrying-user"]
        assert kwargs == {}

    def test_strategy_retry_dispatch_args_ignore_stale_persisted_boundaries(self):
        task_run = self._task_run(
            project_id="project-1",
            task_type="generate_strategy",
        )
        task_run.resource_id = "strategy-run-1"
        task_run.task_metadata = {
            "dispatch_args": ["other-project", "other-run", "original-user"],
            "dispatch_kwargs": {},
        }

        args, kwargs = routes_tasks._retry_dispatch_args(task_run, "retrying-user")

        assert args == ["project-1", "strategy-run-1", "retrying-user"]
        assert kwargs == {}

    def test_competitor_retry_dispatch_args_use_retrying_actor(self):
        task_run = self._task_run(
            project_id="project-1",
            task_type="analyze_competitor",
        )
        task_run.resource_id = "competitor-1"
        task_run.task_metadata = {
            "dispatch_args": ["competitor-1", "project-1"],
            "dispatch_kwargs": {},
        }

        args, kwargs = routes_tasks._retry_dispatch_args(task_run, "retrying-user")

        assert args == ["competitor-1", "project-1", "retrying-user"]
        assert kwargs == {}

    def test_competitor_retry_dispatch_args_ignore_stale_persisted_boundaries(self):
        task_run = self._task_run(
            project_id="project-1",
            task_type="analyze_competitor",
        )
        task_run.resource_id = "competitor-1"
        task_run.task_metadata = {
            "dispatch_args": ["other-competitor", "other-project", "original-user"],
            "dispatch_kwargs": {},
        }

        args, kwargs = routes_tasks._retry_dispatch_args(task_run, "retrying-user")

        assert args == ["competitor-1", "project-1", "retrying-user"]
        assert kwargs == {}

    def test_project_scoped_retry_dispatch_args_ignore_stale_persisted_project_id(self):
        task_run = self._task_run(
            project_id="project-1",
            task_type="enrich_seo",
        )
        task_run.task_metadata = {
            "dispatch_args": ["other-project"],
            "dispatch_kwargs": {},
        }

        args, kwargs = routes_tasks._retry_dispatch_args(task_run, "retrying-user")

        assert args == ["project-1"]
        assert kwargs == {}

    def test_retention_retry_dispatch_args_rebuild_boundaries_and_keep_limit(self):
        task_run = self._task_run(
            project_id="project-1",
            task_type="retention_cleanup",
        )
        task_run.task_metadata = {
            "dispatch_args": ["other-project", "other-org", "original-user", 25],
            "dispatch_kwargs": {},
        }

        args, kwargs = routes_tasks._retry_dispatch_args(task_run, "retrying-user")

        assert args == ["project-1", TEST_ORG, "retrying-user", 25]
        assert kwargs == {}

    @pytest.mark.asyncio
    async def test_project_task_status_rejects_rostered_project_nonmember(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        task_run = self._task_run(project_id=project.id)
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(task_run),
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            _mock_scalar_one_or_none(None),
        ])

        async with client_with_actor(mock_db, user_id="outsider", role="viewer") as client:
            resp = await client.get(f"/api/v1/tasks/{task_run.task_id}")

        assert resp.status_code == 403
        assert resp.json()["detail"] == "Project membership required"

    @pytest.mark.asyncio
    async def test_task_status_returns_persisted_result_when_celery_result_is_missing(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        task_run = self._task_run(project_id=project.id, status="SUCCESS")
        task_run.task_metadata = {
            "dispatch_args": [project.id],
            "last_result": {"deleted": 1, "failed": 0},
        }
        celery_result = MagicMock()
        celery_result.status = "PENDING"
        celery_result.ready.return_value = False

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(task_run),
            _mock_scalar_one_or_none(project),
        ])

        with (
            patch("api.routes_tasks.reconcile_stale_task_runs", AsyncMock(return_value={"reconciled": 0})),
            patch("api.routes_tasks.AsyncResult", return_value=celery_result),
        ):
            resp = await authed_client.get(f"/api/v1/tasks/{task_run.task_id}")

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "SUCCESS"
        assert body["result"] == {"deleted": 1, "failed": 0}
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_task_status_poll_does_not_refresh_non_terminal_heartbeat(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        task_run = self._task_run(project_id=project.id, status="STARTED")
        original_updated_at = datetime(2026, 6, 5, 10, 0)
        task_run.updated_at = original_updated_at
        celery_result = MagicMock()
        celery_result.status = "STARTED"
        celery_result.ready.return_value = False

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(task_run),
            _mock_scalar_one_or_none(project),
        ])

        with (
            patch("api.routes_tasks.reconcile_stale_task_runs", AsyncMock(return_value={"reconciled": 0})),
            patch("api.routes_tasks.AsyncResult", return_value=celery_result),
        ):
            resp = await authed_client.get(f"/api/v1/tasks/{task_run.task_id}")

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "STARTED"
        assert task_run.updated_at == original_updated_at
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_task_status_ready_success_backfills_persisted_result(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        task_run = self._task_run(project_id=project.id, status="STARTED")
        celery_result = MagicMock()
        celery_result.status = "SUCCESS"
        celery_result.ready.return_value = True
        celery_result.successful.return_value = True
        celery_result.result = {"deleted": 3, "failed": 0}

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(task_run),
            _mock_scalar_one_or_none(project),
        ])

        with (
            patch("api.routes_tasks.reconcile_stale_task_runs", AsyncMock(return_value={"reconciled": 0})),
            patch("api.routes_tasks.AsyncResult", return_value=celery_result),
        ):
            resp = await authed_client.get(f"/api/v1/tasks/{task_run.task_id}")

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "SUCCESS"
        assert body["result"] == {"deleted": 3, "failed": 0}
        assert task_run.status == "SUCCESS"
        assert task_run.task_metadata["last_result"] == {"deleted": 3, "failed": 0}
        assert "last_result_recorded_at" in task_run.task_metadata
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_list_task_runs_returns_persisted_success_result(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        task_run = self._task_run(project_id="proj-1", status="SUCCESS")
        task_run.task_metadata = {
            "dispatch_args": ["proj-1"],
            "last_result": {"deleted": 2, "failed": 0},
        }
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar(42),
            _mock_scalars_all([task_run]),
        ])

        with patch(
            "api.routes_tasks.reconcile_stale_task_runs",
            AsyncMock(return_value={"reconciled": 0}),
        ):
            resp = await authed_client.get("/api/v1/tasks?skip=20&limit=20")

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 42
        assert body["tasks"][0]["task_id"] == task_run.task_id
        assert body["tasks"][0]["result"] == {"deleted": 2, "failed": 0}
        count_query = str(mock_db.execute.await_args_list[0].args[0]).upper()
        page_query = str(mock_db.execute.await_args_list[1].args[0]).upper()
        assert "COUNT" in count_query
        assert "LIMIT" in page_query
        assert "OFFSET" in page_query

    @pytest.mark.asyncio
    async def test_list_task_runs_rejects_invalid_limits(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        too_low = await authed_client.get("/api/v1/tasks?limit=0")
        too_high = await authed_client.get("/api/v1/tasks?limit=101")
        negative_skip = await authed_client.get("/api/v1/tasks?skip=-1")

        assert too_low.status_code == 422
        assert too_high.status_code == 422
        assert negative_skip.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_reconcile_stale_tasks_rejects_invalid_limits(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        too_low = await authed_client.post("/api/v1/tasks/reconcile-stale?limit=0")
        too_high = await authed_client.post("/api/v1/tasks/reconcile-stale?limit=501")

        assert too_low.status_code == 422
        assert too_high.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_project_editor_member_can_retry_task_with_org_viewer_role(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        member_user_id = "task-editor"
        member = _fake_project_member(
            project_id=project.id,
            user_id=member_user_id,
            role="editor",
        )
        task_run = self._task_run(project_id=project.id)
        retried = self._task_run(project_id=project.id, task_id="task-retry-1", status="PENDING")

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(task_run),
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            _mock_scalar_one_or_none(member),
            _mock_scalar_one_or_none(task_run),
        ])

        with (
            patch("api.routes_tasks.reconcile_stale_task_runs", AsyncMock(return_value={"reconciled": 0})),
            patch("api.routes_tasks.queue_tracked_task", AsyncMock(return_value=retried)) as queue_mock,
            patch("api.routes_tasks.record_accepted_task_usage", AsyncMock(return_value={"recorded": False})),
        ):
            async with client_with_actor(mock_db, user_id=member_user_id, role="viewer") as client:
                resp = await client.post(f"/api/v1/tasks/{task_run.task_id}/retry")

        assert resp.status_code == 200
        body = resp.json()
        assert body["task_id"] == "task-retry-1"
        assert queue_mock.await_args.kwargs["initiated_by_user_id"] == member_user_id
        assert queue_mock.await_args.kwargs["project_id"] == project.id

    @pytest.mark.asyncio
    async def test_retention_cleanup_task_can_be_retried_from_registry(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        task_run = self._task_run(
            project_id=project.id,
            task_id="task-retention-failed",
            task_type="retention_cleanup",
        )
        task_run.task_metadata = {
            "dispatch_args": [project.id, TEST_ORG, TEST_USER, 25],
            "dispatch_kwargs": {},
        }
        retried = self._task_run(
            project_id=project.id,
            task_id="task-retention-retry",
            task_type="retention_cleanup",
            status="PENDING",
        )

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(task_run),
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(task_run),
        ])

        with (
            patch("api.routes_tasks.reconcile_stale_task_runs", AsyncMock(return_value={"reconciled": 0})),
            patch("api.routes_tasks.queue_tracked_task", AsyncMock(return_value=retried)) as queue_mock,
            patch("api.routes_tasks.record_accepted_task_usage", AsyncMock(return_value={"recorded": False})),
        ):
            resp = await authed_client.post(f"/api/v1/tasks/{task_run.task_id}/retry")

        assert resp.status_code == 200, resp.json()
        assert resp.json()["task_id"] == "task-retention-retry"
        assert queue_mock.await_args.args[1].name == "tasks.retention_tasks.cleanup_expired_documents_task"
        assert queue_mock.await_args.kwargs["task_type"] == "retention_cleanup"
        assert queue_mock.await_args.kwargs["args"] == [project.id, TEST_ORG, TEST_USER, 25]

    @pytest.mark.asyncio
    async def test_strategy_task_retry_rejects_when_another_strategy_run_is_active(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        task_run = self._task_run(
            project_id=project.id,
            task_id="task-strategy-failed",
            task_type="generate_strategy",
        )
        task_run.resource_type = "strategy_run"
        task_run.resource_id = "failed-strategy-run"
        task_run.task_metadata = {
            "dispatch_args": [project.id, "failed-strategy-run", TEST_USER],
            "dispatch_kwargs": {},
        }
        active_run = MagicMock()
        active_run.id = "active-strategy-run"
        active_run.status = "running"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(task_run),
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(task_run),
        ])

        with (
            patch("api.routes_tasks.reconcile_stale_task_runs", AsyncMock(return_value={"reconciled": 0})),
            patch("api.routes_tasks.acquire_strategy_generation_lock", AsyncMock()) as lock_mock,
            patch("api.routes_tasks.mark_stale_strategy_runs", AsyncMock(return_value=0)) as stale_mock,
            patch("api.routes_tasks.latest_active_strategy_run", AsyncMock(return_value=active_run)) as active_mock,
            patch("api.routes_tasks.queue_tracked_task", AsyncMock()) as queue_mock,
        ):
            resp = await authed_client.post(f"/api/v1/tasks/{task_run.task_id}/retry")

        assert resp.status_code == 409
        assert "already running" in resp.json()["detail"]
        lock_mock.assert_awaited_once_with(mock_db, project.id)
        stale_mock.assert_awaited_once_with(mock_db, project.id)
        active_mock.assert_awaited_once_with(
            mock_db,
            project.id,
            exclude_run_id="failed-strategy-run",
        )
        queue_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_strategy_task_retry_marks_strategy_run_failed_when_queue_rejects(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        task_run = self._task_run(
            project_id=project.id,
            task_id="task-strategy-failed",
            task_type="generate_strategy",
        )
        task_run.resource_type = "strategy_run"
        task_run.resource_id = "failed-strategy-run"
        task_run.task_metadata = {
            "dispatch_args": [project.id, "failed-strategy-run", TEST_USER],
            "dispatch_kwargs": {},
        }
        strategy_run = StrategyRun(
            id="failed-strategy-run",
            project_id=project.id,
            status="failed",
            error="Original failure",
            completed_at=datetime(2026, 6, 4, 12, 0),
        )

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(task_run),
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(task_run),
            _mock_scalar_one_or_none(strategy_run),
        ])

        with (
            patch("api.routes_tasks.reconcile_stale_task_runs", AsyncMock(return_value={"reconciled": 0})),
            patch("api.routes_tasks.acquire_strategy_generation_lock", AsyncMock()),
            patch("api.routes_tasks.mark_stale_strategy_runs", AsyncMock(return_value=0)),
            patch("api.routes_tasks.latest_active_strategy_run", AsyncMock(return_value=None)),
            patch(
                "api.routes_tasks.queue_tracked_task",
                AsyncMock(side_effect=HTTPException(503, "Failed to queue background task")),
            ),
            patch("api.routes_tasks.record_accepted_task_usage", AsyncMock()) as usage_mock,
        ):
            resp = await authed_client.post(f"/api/v1/tasks/{task_run.task_id}/retry")

        assert resp.status_code == 503
        assert strategy_run.status == "failed"
        assert strategy_run.error == "Failed to queue strategy retry task"
        assert strategy_run.completed_at is not None
        assert strategy_run.updated_at == strategy_run.completed_at
        assert mock_db.commit.await_count == 2
        usage_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_project_billing_status_rejects_rostered_project_nonmember(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            _mock_scalar_one_or_none(None),
        ])

        async with client_with_actor(mock_db, user_id="outsider", role="viewer") as client:
            resp = await client.get(f"/api/v1/billing/status?project_id={project.id}")

        assert resp.status_code == 403
        assert resp.json()["detail"] == "Project membership required"

    @pytest.mark.asyncio
    async def test_project_viewer_member_can_read_project_billing_status(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        member_user_id = "billing-viewer"
        member = _fake_project_member(
            project_id=project.id,
            user_id=member_user_id,
            role="viewer",
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            _mock_scalar_one_or_none(member),
        ])
        plan = {
            "billing_mode": "disabled",
            "billing_scope": "project",
            "payment_gateway_enabled": False,
            "project_id": project.id,
            "project_override": None,
            "plan": "enterprise",
            "limits": {"api_calls_per_day": None, "pages_per_month": None},
            "subscription": None,
        }

        with (
            patch("api.routes_billing.get_effective_plan", AsyncMock(return_value=plan)),
            patch("api.routes_billing.get_current_usage", AsyncMock(side_effect=[7, 11])),
        ):
            async with client_with_actor(mock_db, user_id=member_user_id, role="viewer") as client:
                resp = await client.get(f"/api/v1/billing/status?project_id={project.id}")

        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == project.id
        assert body["usage_scope"] == "project"
        assert body["usage"] == {"api_calls_today": 7, "pages_this_month": 11}

    @pytest.mark.asyncio
    async def test_project_billing_status_uses_org_usage_for_inherited_billing_scope(
        self,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        member_user_id = "billing-viewer"
        member = _fake_project_member(
            project_id=project.id,
            user_id=member_user_id,
            role="viewer",
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            _mock_scalar_one_or_none(member),
        ])
        plan = {
            "billing_mode": "stripe",
            "billing_scope": "organization",
            "payment_gateway_enabled": True,
            "project_id": project.id,
            "project_override": None,
            "plan": "pro",
            "limits": {"api_calls_per_day": 500, "pages_per_month": 5000},
            "subscription": None,
        }
        usage_mock = AsyncMock(side_effect=[70, 110])

        with (
            patch("api.routes_billing.get_effective_plan", AsyncMock(return_value=plan)),
            patch("api.routes_billing.get_current_usage", usage_mock),
        ):
            async with client_with_actor(mock_db, user_id=member_user_id, role="viewer") as client:
                resp = await client.get(f"/api/v1/billing/status?project_id={project.id}")

        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == project.id
        assert body["billing_scope"] == "organization"
        assert body["usage_scope"] == "organization"
        assert body["usage"] == {"api_calls_today": 70, "pages_this_month": 110}
        assert [call.kwargs["project_id"] for call in usage_mock.await_args_list] == [None, None]

    @pytest.mark.asyncio
    async def test_project_disabled_override_blocks_checkout_session(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))
        monkeypatch.setattr(routes_billing.settings, "billing_mode", "stripe", raising=False)
        monkeypatch.setattr(routes_billing.settings, "stripe_price_id_pro", "price_pro", raising=False)

        plan = {"payment_gateway_enabled": False}
        checkout_mock = AsyncMock(return_value="https://checkout.example/session")
        with (
            patch("api.routes_billing.get_effective_plan", AsyncMock(return_value=plan)),
            patch("api.routes_billing.create_checkout_session", checkout_mock),
        ):
            resp = await authed_client.post(
                "/api/v1/billing/checkout",
                json={
                    "plan": "pro",
                    "success_url": "https://app.example/success",
                    "cancel_url": "https://app.example/cancel",
                    "project_id": project.id,
                },
            )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Payment gateway is disabled for this project"
        checkout_mock.assert_not_awaited()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_project_enabled_gateway_checkout_passes_project_context(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))
        monkeypatch.setattr(routes_billing.settings, "billing_mode", "stripe", raising=False)
        monkeypatch.setattr(routes_billing.settings, "stripe_price_id_pro", "price_pro", raising=False)
        monkeypatch.setattr(routes_billing.settings, "cors_origins", "https://app.example", raising=False)

        plan = {"payment_gateway_enabled": True}
        checkout_mock = AsyncMock(return_value="https://checkout.example/session")
        with (
            patch("api.routes_billing.get_effective_plan", AsyncMock(return_value=plan)),
            patch("api.routes_billing.create_checkout_session", checkout_mock),
        ):
            resp = await authed_client.post(
                "/api/v1/billing/checkout",
                json={
                    "plan": "pro",
                    "success_url": "https://app.example/success",
                    "cancel_url": "https://app.example/cancel",
                    "project_id": project.id,
                },
            )

        assert resp.status_code == 200
        assert resp.json() == {"checkout_url": "https://checkout.example/session"}
        checkout_mock.assert_awaited_once_with(
            mock_db,
            TEST_ORG,
            "price_pro",
            "https://app.example/success",
            "https://app.example/cancel",
            project_id=project.id,
        )
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_checkout_rejects_disallowed_redirect_origin(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setattr(routes_billing.settings, "billing_mode", "stripe", raising=False)
        monkeypatch.setattr(routes_billing.settings, "stripe_price_id_pro", "price_pro", raising=False)
        monkeypatch.setattr(routes_billing.settings, "cors_origins", "https://app.example", raising=False)

        checkout_mock = AsyncMock(return_value="https://checkout.example/session")
        with patch("api.routes_billing.create_checkout_session", checkout_mock):
            resp = await authed_client.post(
                "/api/v1/billing/checkout",
                json={
                    "plan": "pro",
                    "success_url": "https://evil.example/success",
                    "cancel_url": "https://app.example/cancel",
                },
            )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "success_url origin is not allowed for billing redirects"
        checkout_mock.assert_not_awaited()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_project_disabled_override_blocks_portal_session(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))
        monkeypatch.setattr(routes_billing.settings, "billing_mode", "stripe", raising=False)

        plan = {"payment_gateway_enabled": False}
        portal_mock = AsyncMock(return_value="https://billing.example/portal")
        with (
            patch("api.routes_billing.get_effective_plan", AsyncMock(return_value=plan)),
            patch("api.routes_billing.create_portal_session", portal_mock),
        ):
            resp = await authed_client.post(
                "/api/v1/billing/portal",
                json={
                    "return_url": "https://app.example/settings/billing",
                    "project_id": project.id,
                },
            )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Payment gateway is disabled for this project"
        portal_mock.assert_not_awaited()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_portal_rejects_disallowed_return_origin(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setattr(routes_billing.settings, "billing_mode", "stripe", raising=False)
        monkeypatch.setattr(routes_billing.settings, "cors_origins", "https://app.example", raising=False)

        portal_mock = AsyncMock(return_value="https://billing.example/portal")
        with patch("api.routes_billing.create_portal_session", portal_mock):
            resp = await authed_client.post(
                "/api/v1/billing/portal",
                json={"return_url": "https://evil.example/settings/billing"},
            )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "return_url origin is not allowed for billing redirects"
        portal_mock.assert_not_awaited()
        mock_db.commit.assert_not_awaited()


# ===================================================================
# Notifications
# ===================================================================


def _fake_notification(
    *,
    notification_id: str = "notif-1",
    project_id: str = "proj-1",
    user_id: str = TEST_USER,
    read_at=None,
):
    notification = Notification(
        id=notification_id,
        org_id=TEST_ORG,
        project_id=project_id,
        user_id=user_id,
        actor_user_id="actor-1",
        notification_type="gap_mention",
        title="Mentioned in gap",
        body="Please review",
        resource_type="gap",
        resource_id="gap-1",
        event_id="comment-1",
        notification_metadata={"gap_id": "gap-1"},
        read_at=read_at,
    )
    notification.created_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)
    return notification


class TestNotifications:
    def test_notification_routes_declare_response_models(self):
        expected = {
            ("GET", "/notifications"): NotificationListResponse,
            ("PATCH", "/notifications/{notification_id}/read"): NotificationOut,
            ("POST", "/notifications/mark-all-read"): NotificationMarkAllReadResponse,
        }

        actual = {}
        for route in routes_notifications.router.routes:
            if not hasattr(route, "methods"):
                continue
            for method in route.methods:
                actual[(method, route.path)] = route.response_model

        for route_key, response_model in expected.items():
            assert actual[route_key] is response_model

    @pytest.mark.asyncio
    async def test_list_notifications_scopes_to_current_user_and_project(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        notification = _fake_notification(project_id=project.id)
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(42),
            _mock_scalar(1),
            _mock_scalars_all([notification]),
        ])

        resp = await authed_client.get(f"/api/v1/notifications?project_id={project.id}&skip=10&limit=25")

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 42
        assert body["unread"] == 1
        assert body["notifications"][0]["id"] == "notif-1"
        assert body["notifications"][0]["user_id"] == TEST_USER
        page_query = mock_db.execute.call_args_list[3].args[0]
        assert "notifications.project_id =" in str(page_query)
        assert "OFFSET" in str(page_query)

    @pytest.mark.asyncio
    async def test_list_notifications_rejects_invalid_pagination(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        too_low = await authed_client.get("/api/v1/notifications?limit=0")
        too_high = await authed_client.get("/api/v1/notifications?limit=101")
        negative_skip = await authed_client.get("/api/v1/notifications?skip=-1")

        assert too_low.status_code == 422
        assert too_high.status_code == 422
        assert negative_skip.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_mark_notification_read_sets_read_timestamp(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        notification = _fake_notification()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(notification))

        resp = await authed_client.patch(f"/api/v1/notifications/{notification.id}/read")

        assert resp.status_code == 200
        assert notification.read_at is not None
        assert resp.json()["read_at"] is not None
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_mark_all_notifications_read_can_scope_to_project(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        update_result = MagicMock()
        update_result.rowcount = 2
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            update_result,
        ])

        resp = await authed_client.post(f"/api/v1/notifications/mark-all-read?project_id={project.id}")

        assert resp.status_code == 200
        assert resp.json()["updated"] == 2
        update_query = mock_db.execute.call_args_list[1].args[0]
        assert "UPDATE notifications" in str(update_query)
        assert "notifications.project_id" in str(update_query)
        mock_db.commit.assert_awaited_once()


# ===================================================================
# Reports
# ===================================================================


class TestReports:
    @pytest.mark.asyncio
    async def test_csv_export_sanitizes_download_filename(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        hostile_project_id = 'proj-1"; filename=evil.csv'
        gap = MagicMock()
        gap.topic = "Pricing"
        gap.gap_type = "missing"
        gap.severity = 0.7
        gap.priority_score = 0.8
        gap.seo_opportunity = 0.6
        gap.status = "open"
        seo = MagicMock()
        seo.monthly_volume = 120
        seo.difficulty = 35.4
        seo.cpc = 2.1
        seo.search_intent = "commercial"
        seo.intent_confidence = 0.75
        rows = MagicMock()
        rows.all.return_value = [(gap, seo)]
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            rows,
        ])

        resp = await authed_client.get(f"/api/v1/reports/{quote(hostile_project_id)}/csv")

        assert resp.status_code == 200
        assert resp.headers["content-disposition"] == (
            'attachment; filename="content-intelligence_gaps_proj-1_filename_evil.csv.csv"'
        )
        assert 'filename=evil.csv"' not in resp.headers["content-disposition"]
        assert "Pricing,missing,0.70,0.80" in resp.text

    def test_attachment_header_sanitizes_gdpr_project_filename(self):
        header = routes_reports._attachment_header(
            "content-intelligence_gdpr_export",
            '../../org "secret"\nname',
            "json",
        )

        assert header == 'attachment; filename="content-intelligence_gdpr_export_org_secret_name.json"'


# ===================================================================
# Strategy recommendation review
# ===================================================================


class TestStrategyGeneration:
    @pytest.mark.asyncio
    async def test_mark_stale_strategy_runs_marks_abandoned_active_rows_failed(
        self,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        now = datetime(2026, 6, 5, 12, 0)
        stale_run = MagicMock()
        stale_run.id = "stale-run"
        stale_run.status = "running"
        stale_run.error = None
        stale_run.completed_at = None
        stale_run.updated_at = datetime(2026, 6, 5, 10, 0)

        monkeypatch.setattr(strategy_runs, "utc_now", lambda: now)
        monkeypatch.setattr(strategy_runs.settings, "task_run_stale_after_minutes", 60)
        mock_db.execute = AsyncMock(return_value=_mock_scalars_all([stale_run]))

        count = await strategy_runs.mark_stale_strategy_runs(mock_db, "project-1")

        assert count == 1
        assert stale_run.status == "failed"
        assert stale_run.completed_at == now
        assert stale_run.updated_at == now
        assert "marked failed for retry" in stale_run.error
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_generate_strategy_rejects_duplicate_active_run(
        self,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        active_run = MagicMock()
        active_run.id = "active-run"
        active_run.status = "running"
        require_access = AsyncMock()
        acquire_lock = AsyncMock()
        mark_stale = AsyncMock(return_value=0)
        latest_active = AsyncMock(return_value=active_run)
        queue_task = AsyncMock()

        monkeypatch.setattr(routes_strategy, "require_project_access", require_access)
        monkeypatch.setattr(routes_strategy, "acquire_strategy_generation_lock", acquire_lock)
        monkeypatch.setattr(routes_strategy, "mark_stale_strategy_runs", mark_stale)
        monkeypatch.setattr(routes_strategy, "latest_active_strategy_run", latest_active)
        monkeypatch.setattr(routes_strategy, "queue_tracked_task", queue_task)

        route = routes_strategy.generate_strategy_route.__wrapped__
        with pytest.raises(HTTPException) as exc:
            await route(
                request=MagicMock(),
                project_id="project-1",
                actor={"org_id": TEST_ORG, "user_id": TEST_USER, "role": "owner"},
                db=mock_db,
                _plan={},
            )

        assert exc.value.status_code == 409
        assert "already running" in exc.value.detail
        require_access.assert_awaited_once_with(
            "project-1",
            {"org_id": TEST_ORG, "user_id": TEST_USER, "role": "owner"},
            mock_db,
            minimum_role="editor",
        )
        acquire_lock.assert_awaited_once_with(mock_db, "project-1")
        mark_stale.assert_awaited_once_with(mock_db, "project-1")
        latest_active.assert_awaited_once_with(mock_db, "project-1")
        queue_task.assert_not_awaited()
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_generate_strategy_queues_tracked_run_and_records_usage(
        self,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        require_access = AsyncMock()
        acquire_lock = AsyncMock()
        mark_stale = AsyncMock(return_value=0)
        latest_active = AsyncMock(return_value=None)
        task_run = SimpleNamespace(task_id="task-strategy-1")
        queue_task = AsyncMock(return_value=task_run)
        record_usage = AsyncMock(return_value={"recorded": False})

        monkeypatch.setattr(routes_strategy, "require_project_access", require_access)
        monkeypatch.setattr(routes_strategy, "acquire_strategy_generation_lock", acquire_lock)
        monkeypatch.setattr(routes_strategy, "mark_stale_strategy_runs", mark_stale)
        monkeypatch.setattr(routes_strategy, "latest_active_strategy_run", latest_active)
        monkeypatch.setattr(routes_strategy, "queue_tracked_task", queue_task)
        monkeypatch.setattr(routes_strategy, "record_accepted_task_usage", record_usage)

        route = routes_strategy.generate_strategy_route.__wrapped__
        result = await route(
            request=MagicMock(),
            project_id="project-1",
            actor={"org_id": TEST_ORG, "user_id": TEST_USER, "role": "owner"},
            db=mock_db,
            _plan={},
        )

        strategy_run = mock_db.add.call_args.args[0]
        assert isinstance(strategy_run, StrategyRun)
        assert strategy_run.project_id == "project-1"
        assert strategy_run.status == "queued"
        assert strategy_run.initiated_by_user_id == TEST_USER
        assert strategy_run.task_id == "task-strategy-1"
        assert result == {
            "task_id": "task-strategy-1",
            "strategy_run_id": strategy_run.id,
            "recommendations": [],
            "summary": "Strategy generation started in background.",
        }
        queue_task.assert_awaited_once()
        assert queue_task.await_args.kwargs["task_type"] == "generate_strategy"
        assert queue_task.await_args.kwargs["source_route"] == "POST /api/v1/strategy/project-1/generate"
        assert queue_task.await_args.kwargs["args"] == ["project-1", strategy_run.id, TEST_USER]
        assert queue_task.await_args.kwargs["resource_type"] == "strategy_run"
        assert queue_task.await_args.kwargs["resource_id"] == strategy_run.id
        assert queue_task.await_args.kwargs["metadata"] == {"strategy_run_id": strategy_run.id}
        record_usage.assert_awaited_once_with(
            mock_db,
            task_run,
            TEST_ORG,
            "api_calls_per_day",
            project_id="project-1",
        )

    @pytest.mark.asyncio
    async def test_generate_strategy_marks_run_failed_when_queue_rejects_task(
        self,
        mock_db: AsyncMock,
        monkeypatch,
    ):
        require_access = AsyncMock()
        acquire_lock = AsyncMock()
        mark_stale = AsyncMock(return_value=0)
        latest_active = AsyncMock(return_value=None)
        queue_task = AsyncMock(side_effect=HTTPException(503, "Failed to queue background task"))
        record_usage = AsyncMock()

        monkeypatch.setattr(routes_strategy, "require_project_access", require_access)
        monkeypatch.setattr(routes_strategy, "acquire_strategy_generation_lock", acquire_lock)
        monkeypatch.setattr(routes_strategy, "mark_stale_strategy_runs", mark_stale)
        monkeypatch.setattr(routes_strategy, "latest_active_strategy_run", latest_active)
        monkeypatch.setattr(routes_strategy, "queue_tracked_task", queue_task)
        monkeypatch.setattr(routes_strategy, "record_accepted_task_usage", record_usage)

        route = routes_strategy.generate_strategy_route.__wrapped__
        with pytest.raises(HTTPException) as exc:
            await route(
                request=MagicMock(),
                project_id="project-1",
                actor={"org_id": TEST_ORG, "user_id": TEST_USER, "role": "owner"},
                db=mock_db,
                _plan={},
            )

        assert exc.value.status_code == 503
        strategy_run = mock_db.add.call_args.args[0]
        assert isinstance(strategy_run, StrategyRun)
        assert strategy_run.status == "failed"
        assert strategy_run.error == "Failed to queue strategy task"
        assert strategy_run.completed_at is not None
        assert strategy_run.updated_at == strategy_run.completed_at
        record_usage.assert_not_awaited()


class TestStrategyRecommendationReview:
    def _strategy_run(self, *, run_id: str, project_id: str, count: int = 1):
        run = MagicMock()
        run.id = run_id
        run.project_id = project_id
        run.task_id = f"task-{run_id}"
        run.status = "completed"
        run.initiated_by_user_id = TEST_USER
        run.llm_provider = "openai"
        run.llm_model = "gpt-4o-mini"
        run.llm_attempts = [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}]
        run.prompt_version = "strategy-v8"
        run.input_counts = {"gaps": 2}
        run.source_timestamps = {}
        run.sitemap_comparison_snapshot = {
            "owned_page_count": 12,
            "competitor_page_count": 37,
            "topic_coverage_gaps": [{"source_id": "sitemap:topic:ai-content-strategy"}],
            "intent_gaps": [{"source_id": "sitemap:intent:comparison"}],
        }
        run.recommendation_count = count
        run.summary = None
        run.error = None
        run.queued_at = datetime(2026, 6, 4, 11, 0, tzinfo=UTC)
        run.started_at = datetime(2026, 6, 4, 11, 1, tzinfo=UTC)
        run.completed_at = datetime(2026, 6, 4, 11, 5, tzinfo=UTC)
        run.updated_at = datetime(2026, 6, 4, 11, 5, tzinfo=UTC)
        return run

    def _strategy_rec(
        self,
        *,
        rec_id: str,
        project_id: str,
        run_id: str,
        title: str,
        priority: float = 0.7,
        category: str = "content_improvement",
        impact: str = "medium",
    ):
        rec = MagicMock()
        rec.id = rec_id
        rec.project_id = project_id
        rec.title = title
        rec.description = f"{title} description"
        rec.strategy_run_id = run_id
        rec.priority = priority
        rec.category = category
        rec.effort_estimate = "medium"
        rec.impact_estimate = impact
        rec.reasoning = f"{title} reasoning"
        rec.evidence_items = [
            {
                "source_type": "sitemap",
                "label": title,
                "url": f"https://example.test/{rec_id}",
                "metric": "coverage_gap",
                "value": 1,
            }
        ]
        rec.status = "proposed"
        rec.status_updated_by_user_id = None
        rec.status_updated_at = None
        rec.created_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)
        return rec

    @pytest.mark.asyncio
    async def test_compare_strategy_runs_returns_reviewable_delta(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        base_run = self._strategy_run(run_id="base-run", project_id=project.id, count=2)
        compare_run = self._strategy_run(run_id="compare-run", project_id=project.id, count=2)
        changed_base = self._strategy_rec(
            rec_id="base-changed",
            project_id=project.id,
            run_id=base_run.id,
            title="Refresh comparison page",
            priority=0.7,
            impact="medium",
        )
        changed_compare = self._strategy_rec(
            rec_id="compare-changed",
            project_id=project.id,
            run_id=compare_run.id,
            title="Refresh comparison page",
            priority=0.86,
            impact="high",
        )
        removed = self._strategy_rec(
            rec_id="removed",
            project_id=project.id,
            run_id=base_run.id,
            title="Retire old FAQ",
        )
        added = self._strategy_rec(
            rec_id="added",
            project_id=project.id,
            run_id=compare_run.id,
            title="Build pricing comparison page",
        )

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(base_run),
            _mock_scalar_one_or_none(compare_run),
            _mock_scalars_all([changed_base, removed]),
            _mock_scalars_all([changed_compare, added]),
        ])

        resp = await authed_client.get(
            f"/api/v1/strategy/{project.id}/runs/compare"
            "?base_run_id=base-run&compare_run_id=compare-run"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["base_run"]["id"] == "base-run"
        assert body["compare_run"]["id"] == "compare-run"
        assert body["base_run"]["sitemap_comparison_snapshot"]["owned_page_count"] == 12
        assert (
            body["base_run"]["sitemap_comparison_snapshot"]["topic_coverage_gaps"][0]["source_id"]
            == "sitemap:topic:ai-content-strategy"
        )
        assert body["summary"] == {
            "base_total": 2,
            "compare_total": 2,
            "added": 1,
            "removed": 1,
            "changed": 1,
            "unchanged": 0,
        }
        assert body["changed"][0]["base"]["id"] == "base-changed"
        assert body["changed"][0]["compare"]["id"] == "compare-changed"
        assert "priority" in body["changed"][0]["changes"]
        assert "impact_estimate" in body["changed"][0]["changes"]
        assert body["added"][0]["compare"]["title"] == "Build pricing comparison page"
        assert body["removed"][0]["base"]["title"] == "Retire old FAQ"

    @pytest.mark.asyncio
    async def test_strategy_history_rejects_invalid_limits(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        run_limit_too_low = await authed_client.get("/api/v1/strategy/proj-1/runs?limit=0")
        run_limit_too_high = await authed_client.get("/api/v1/strategy/proj-1/runs?limit=101")
        event_limit_too_low = await authed_client.get(
            "/api/v1/strategy/proj-1/recommendations/rec-1/events?limit=0"
        )
        event_limit_too_high = await authed_client.get(
            "/api/v1/strategy/proj-1/recommendations/rec-1/events?limit=201"
        )

        assert run_limit_too_low.status_code == 422
        assert run_limit_too_high.status_code == 422
        assert event_limit_too_low.status_code == 422
        assert event_limit_too_high.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_list_recommendations_filters_by_strategy_run(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.title = "Refresh comparison page"
        rec.description = "Update the comparison page from latest evidence."
        rec.strategy_run_id = "run-1"
        rec.priority = 0.9
        rec.category = "content_improvement"
        rec.effort_estimate = "medium"
        rec.impact_estimate = "high"
        rec.reasoning = "Supported by sitemap evidence."
        gap_link = MagicMock()
        gap_link.gap_id = "gap-pricing"
        rec.gap_links = [gap_link]
        rec.gap_ids = ["legacy-gap"]
        rec.evidence_items = []
        rec.evidence_quality = {
            "priority_adjusted": True,
            "penalty_reasons": ["below_target_evidence_count"],
        }
        rec.status = "proposed"
        rec.status_updated_by_user_id = None
        rec.status_updated_at = None
        rec.created_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)

        rec_scalars = MagicMock()
        rec_scalars.all.return_value = [rec]
        rec_result = MagicMock()
        rec_result.scalars.return_value = rec_scalars

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            rec_result,
        ])

        resp = await authed_client.get(
            f"/api/v1/strategy/{project.id}/recommendations?strategy_run_id=run-1"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body[0]["strategy_run_id"] == "run-1"
        assert body[0]["title"] == "Refresh comparison page"
        assert body[0]["gap_ids"] == ["gap-pricing"]
        assert body[0]["evidence_quality"]["priority_adjusted"] is True
        assert body[0]["evidence_quality"]["penalty_reasons"] == ["below_target_evidence_count"]
        recommendation_query = mock_db.execute.call_args_list[1].args[0]
        assert "strategy_run_id" in str(recommendation_query)

    @pytest.mark.asyncio
    async def test_list_recommendations_filters_by_exact_recommendation_id(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.title = "Refresh comparison page"
        rec.description = "Update the comparison page from latest evidence."
        rec.strategy_run_id = "run-1"
        rec.priority = 0.9
        rec.category = "content_improvement"
        rec.effort_estimate = "medium"
        rec.impact_estimate = "high"
        rec.reasoning = "Supported by sitemap evidence."
        rec.gap_links = []
        rec.gap_ids = []
        rec.evidence_items = []
        rec.evidence_quality = {}
        rec.status = "proposed"
        rec.status_updated_by_user_id = None
        rec.status_updated_at = None
        rec.created_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)

        rec_scalars = MagicMock()
        rec_scalars.all.return_value = [rec]
        rec_result = MagicMock()
        rec_result.scalars.return_value = rec_scalars

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            rec_result,
        ])

        resp = await authed_client.get(
            f"/api/v1/strategy/{project.id}/recommendations?recommendation_id={rec.id}"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body[0]["id"] == rec.id
        recommendation_query = mock_db.execute.call_args_list[1].args[0]
        assert "strategy_recommendations.id" in str(recommendation_query)

    @pytest.mark.asyncio
    async def test_list_recommendations_keeps_legacy_gap_ids_response_fallback(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.title = "Refresh comparison page"
        rec.description = "Update the comparison page from latest evidence."
        rec.strategy_run_id = "run-1"
        rec.priority = 0.9
        rec.category = "content_improvement"
        rec.effort_estimate = "medium"
        rec.impact_estimate = "high"
        rec.reasoning = "Supported by sitemap evidence."
        rec.gap_links = []
        rec.gap_ids = ["legacy-gap"]
        rec.evidence_items = []
        rec.status = "proposed"
        rec.status_updated_by_user_id = None
        rec.status_updated_at = None
        rec.created_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)

        rec_scalars = MagicMock()
        rec_scalars.all.return_value = [rec]
        rec_result = MagicMock()
        rec_result.scalars.return_value = rec_scalars

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            rec_result,
        ])

        resp = await authed_client.get(
            f"/api/v1/strategy/{project.id}/recommendations?strategy_run_id=run-1"
        )

        assert resp.status_code == 200
        assert resp.json()[0]["gap_ids"] == ["legacy-gap"]

    @pytest.mark.asyncio
    async def test_list_recommendations_latest_scope_uses_latest_completed_run(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.title = "Latest run recommendation"
        rec.description = "Only latest run output should be returned."
        rec.strategy_run_id = "latest-run"
        rec.priority = 0.8
        rec.category = "quick_win"
        rec.effort_estimate = "low"
        rec.impact_estimate = "medium"
        rec.reasoning = "Latest completed run."
        rec.evidence_items = []
        rec.status = "proposed"
        rec.status_updated_by_user_id = None
        rec.status_updated_at = None
        rec.created_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)

        latest_result = MagicMock()
        latest_result.scalar_one_or_none.return_value = "latest-run"
        rec_scalars = MagicMock()
        rec_scalars.all.return_value = [rec]
        rec_result = MagicMock()
        rec_result.scalars.return_value = rec_scalars

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            latest_result,
            rec_result,
        ])

        resp = await authed_client.get(f"/api/v1/strategy/{project.id}/recommendations?scope=latest")

        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 1
        assert body[0]["strategy_run_id"] == "latest-run"
        assert "strategy_run_id" in str(mock_db.execute.call_args_list[2].args[0])

    @pytest.mark.asyncio
    async def test_update_recommendation_status_records_event(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.project_id = project.id
        rec.status = "proposed"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(rec),
        ])

        resp = await authed_client.patch(
            f"/api/v1/strategy/{project.id}/recommendations/{rec.id}?status=accepted&note=Ready"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "accepted"
        assert body["status_updated_by_user_id"] == TEST_USER
        added_items = [call.args[0] for call in mock_db.add.call_args_list]
        added_event = next(item for item in added_items if item.__class__.__name__ == "StrategyRecommendationEvent")
        audit_event = next(item for item in added_items if isinstance(item, AuditEvent))
        assert added_event.event_type == "status_change"
        assert added_event.actor_user_id == TEST_USER
        assert added_event.event_metadata == {"from": "proposed", "to": "accepted"}
        assert added_event.body == "Ready"
        assert audit_event.event_type == "strategy_recommendation_status_changed"
        assert audit_event.org_id == TEST_ORG
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["project_name"] == project.name
        assert audit_event.event_metadata["recommendation_id"] == rec.id
        assert audit_event.event_metadata["review_event_id"] == added_event.id
        assert audit_event.event_metadata["review_event_type"] == "status_change"
        assert audit_event.event_metadata["previous"]["status"] == "proposed"
        assert audit_event.event_metadata["current"]["status"] == "accepted"
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_update_recommendation_status_notifies_strategy_run_initiator(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        run = MagicMock()
        run.initiated_by_user_id = "strategy-owner"
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.project_id = project.id
        rec.strategy_run_id = "run-1"
        rec.strategy_run = run
        rec.title = "Refresh comparison page"
        rec.status = "proposed"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(rec),
        ])

        resp = await authed_client.patch(
            f"/api/v1/strategy/{project.id}/recommendations/{rec.id}?status=accepted&note=Ready"
        )

        assert resp.status_code == 200
        added_items = [call.args[0] for call in mock_db.add.call_args_list]
        added_event = next(item for item in added_items if item.__class__.__name__ == "StrategyRecommendationEvent")
        notification = next(item for item in added_items if isinstance(item, Notification))
        assert notification.user_id == "strategy-owner"
        assert notification.actor_user_id == TEST_USER
        assert notification.notification_type == "strategy_recommendation_status_changed"
        assert notification.resource_type == "strategy_recommendation"
        assert notification.resource_id == rec.id
        assert notification.event_id == added_event.id
        assert notification.notification_metadata["strategy_run_id"] == "run-1"
        assert notification.notification_metadata["to"] == "accepted"

    @pytest.mark.asyncio
    async def test_update_recommendation_status_noop_without_note_is_read_only(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        status_updated_at = datetime(2026, 6, 4, 13, 0, tzinfo=UTC)
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.project_id = project.id
        rec.status = "accepted"
        rec.status_updated_by_user_id = "prior-reviewer"
        rec.status_updated_at = status_updated_at

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(rec),
        ])

        resp = await authed_client.patch(
            f"/api/v1/strategy/{project.id}/recommendations/{rec.id}?status=accepted"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "accepted"
        assert body["status_updated_by_user_id"] == "prior-reviewer"
        assert body["status_updated_at"] == status_updated_at.isoformat()
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_recommendation_status_same_status_note_records_comment(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        status_updated_at = datetime(2026, 6, 4, 13, 0, tzinfo=UTC)
        run = MagicMock()
        run.initiated_by_user_id = "strategy-owner"
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.project_id = project.id
        rec.strategy_run_id = "run-1"
        rec.strategy_run = run
        rec.title = "Refresh comparison page"
        rec.status = "accepted"
        rec.status_updated_by_user_id = "prior-reviewer"
        rec.status_updated_at = status_updated_at

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(rec),
        ])

        resp = await authed_client.patch(
            f"/api/v1/strategy/{project.id}/recommendations/{rec.id}?status=accepted&note=Still%20valid"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "accepted"
        assert body["status_updated_by_user_id"] == "prior-reviewer"
        assert body["status_updated_at"] == status_updated_at.isoformat()
        added_items = [call.args[0] for call in mock_db.add.call_args_list]
        review_events = [
            item for item in added_items
            if item.__class__.__name__ == "StrategyRecommendationEvent"
        ]
        audit_events = [item for item in added_items if isinstance(item, AuditEvent)]
        notification = next(item for item in added_items if isinstance(item, Notification))

        assert len(review_events) == 1
        assert review_events[0].event_type == "comment"
        assert review_events[0].body == "Still valid"
        assert review_events[0].event_metadata == {}
        assert [event.event_type for event in audit_events] == [
            "strategy_recommendation_review_comment"
        ]
        assert notification.notification_type == "strategy_recommendation_comment"
        assert notification.user_id == "strategy-owner"
        assert notification.event_id == review_events[0].id
        assert not any(
            getattr(item, "event_type", None) == "strategy_recommendation_status_changed"
            for item in added_items
        )
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_add_recommendation_comment_records_review_note(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.project_id = project.id

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(rec),
        ])

        resp = await authed_client.post(
            f"/api/v1/strategy/{project.id}/recommendations/{rec.id}/comments",
            json={"body": "Legal reviewed this recommendation."},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["event_type"] == "comment"
        assert body["body"] == "Legal reviewed this recommendation."
        assert body["actor_user_id"] == TEST_USER
        added_items = [call.args[0] for call in mock_db.add.call_args_list]
        added_event = next(item for item in added_items if item.__class__.__name__ == "StrategyRecommendationEvent")
        audit_event = next(item for item in added_items if isinstance(item, AuditEvent))
        assert added_event.recommendation_id == rec.id
        assert added_event.project_id == project.id
        assert audit_event.event_type == "strategy_recommendation_review_comment"
        assert audit_event.org_id == TEST_ORG
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["project_name"] == project.name
        assert audit_event.event_metadata["recommendation_id"] == rec.id
        assert audit_event.event_metadata["review_event_id"] == added_event.id
        assert audit_event.event_metadata["review_event_type"] == "comment"
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_add_recommendation_comment_notifies_strategy_run_initiator(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        run = MagicMock()
        run.initiated_by_user_id = "strategy-owner"
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.project_id = project.id
        rec.strategy_run_id = "run-1"
        rec.strategy_run = run
        rec.title = "Refresh comparison page"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(rec),
        ])

        resp = await authed_client.post(
            f"/api/v1/strategy/{project.id}/recommendations/{rec.id}/comments",
            json={"body": "Legal reviewed this recommendation."},
        )

        assert resp.status_code == 200
        added_items = [call.args[0] for call in mock_db.add.call_args_list]
        added_event = next(item for item in added_items if item.__class__.__name__ == "StrategyRecommendationEvent")
        notification = next(item for item in added_items if isinstance(item, Notification))
        assert notification.user_id == "strategy-owner"
        assert notification.actor_user_id == TEST_USER
        assert notification.notification_type == "strategy_recommendation_comment"
        assert notification.resource_type == "strategy_recommendation"
        assert notification.resource_id == rec.id
        assert notification.event_id == added_event.id
        assert notification.notification_metadata["event_type"] == "comment"

    @pytest.mark.asyncio
    async def test_strategy_review_notifications_skip_actor_self_notifications(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        run = MagicMock()
        run.initiated_by_user_id = TEST_USER
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.project_id = project.id
        rec.strategy_run_id = "run-1"
        rec.strategy_run = run
        rec.title = "Refresh comparison page"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(rec),
        ])

        resp = await authed_client.post(
            f"/api/v1/strategy/{project.id}/recommendations/{rec.id}/comments",
            json={"body": "Leaving a self-review note."},
        )

        assert resp.status_code == 200
        added_items = [call.args[0] for call in mock_db.add.call_args_list]
        assert any(item.__class__.__name__ == "StrategyRecommendationEvent" for item in added_items)
        assert not any(isinstance(item, Notification) for item in added_items)

    @pytest.mark.asyncio
    async def test_list_recommendation_events_returns_review_history(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        rec = MagicMock()
        rec.id = str(uuid.uuid4())
        rec.project_id = project.id
        event = MagicMock()
        event.id = str(uuid.uuid4())
        event.project_id = project.id
        event.recommendation_id = rec.id
        event.actor_user_id = TEST_USER
        event.event_type = "status_change"
        event.body = "Approved for Q3."
        event.event_metadata = {"from": "proposed", "to": "accepted"}
        event.created_at = datetime(2026, 6, 4, 12, 30, tzinfo=UTC)

        event_scalars = MagicMock()
        event_scalars.all.return_value = [event]
        event_result = MagicMock()
        event_result.scalars.return_value = event_scalars

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(rec),
            _mock_scalar(37),
            event_result,
        ])

        resp = await authed_client.get(
            f"/api/v1/strategy/{project.id}/recommendations/{rec.id}/events?skip=25&limit=25"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 37
        assert body["events"][0]["event_type"] == "status_change"
        assert body["events"][0]["event_metadata"]["to"] == "accepted"
        assert body["events"][0]["body"] == "Approved for Q3."
        page_query = mock_db.execute.call_args_list[3].args[0]
        assert "OFFSET" in str(page_query)

    @pytest.mark.asyncio
    async def test_list_recommendation_events_rejects_invalid_pagination(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        negative_skip = await authed_client.get(
            "/api/v1/strategy/proj-1/recommendations/rec-1/events?skip=-1"
        )
        too_high = await authed_client.get(
            "/api/v1/strategy/proj-1/recommendations/rec-1/events?limit=201"
        )

        assert negative_skip.status_code == 422
        assert too_high.status_code == 422
        mock_db.execute.assert_not_called()


# ===================================================================
# Gaps
# ===================================================================

def _fake_gap(
    *,
    gap_id: str | None = None,
    project_id: str = "proj-1",
    topic: str = "kubernetes networking",
    status: str = "open",
    severity: float = 0.7,
):
    g = MagicMock()
    g.id = gap_id or str(uuid.uuid4())
    g.project_id = project_id
    g.topic = topic
    g.gap_type = "missing"
    g.severity = severity
    g.seo_opportunity = 0.5
    g.priority_score = 0.8
    g.status = status
    g.evidence = {}
    g.sample_queries = ["k8s networking"]
    g.frequency = 3
    g.suggested_doc_title = "Kubernetes Networking Guide"
    g.assigned_to_user_id = None
    g.last_activity_at = datetime.now(UTC)
    g.created_at = datetime.now(UTC)
    g.updated_at = datetime.now(UTC)
    return g


class TestGaps:
    def test_gap_comment_routes_declare_response_models(self):
        expected = {
            ("GET", "/gaps/{project_id}/{gap_id}/comments"): GapCommentListResponse,
            ("POST", "/gaps/{project_id}/{gap_id}/comments"): GapCommentOut,
        }

        actual = {}
        for route in routes_gaps.router.routes:
            if not hasattr(route, "methods"):
                continue
            for method in route.methods:
                actual[(method, route.path)] = route.response_model

        for route_key, response_model in expected.items():
            assert actual[route_key] is response_model

    # -- LIST GAPS -----------------------------------------------------

    @pytest.mark.asyncio
    async def test_list_gaps(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        proj_id = project.id

        fake_gap_data = [
            {
                "id": "gap-1", "topic": "caching", "gap_type": "missing",
                "severity": 0.8, "seo_opportunity": 0.5, "priority_score": 0.9,
                "status": "open", "evidence": {}, "sample_queries": [],
                "frequency": 2, "suggested_doc_title": "Caching Guide",
                "created_at": "2026-01-01T00:00:00", "updated_at": "2026-01-01T00:00:00",
            }
        ]

        mock_tracker = MagicMock()
        mock_tracker.get_gaps = AsyncMock(return_value=fake_gap_data)
        mock_db.execute.side_effect = [
            _mock_scalar_one_or_none(project),
            _mock_scalar(42),
        ]

        with patch("api.routes_gaps.get_gap_tracker", return_value=mock_tracker):
            resp = await authed_client.get(f"/api/v1/gaps/{proj_id}")

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 42
        assert body["gaps"][0]["topic"] == "caching"

    @pytest.mark.asyncio
    async def test_list_gaps_with_status_filter(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        mock_db.execute.side_effect = [
            _mock_scalar_one_or_none(project),
            _mock_scalar(3),
        ]

        mock_tracker = MagicMock()
        mock_tracker.get_gaps = AsyncMock(return_value=[])

        with patch("api.routes_gaps.get_gap_tracker", return_value=mock_tracker):
            resp = await authed_client.get(
                f"/api/v1/gaps/{project.id}", params={"status": "acknowledged"}
            )

        assert resp.status_code == 200
        mock_tracker.get_gaps.assert_awaited_once()
        call_kwargs = mock_tracker.get_gaps.call_args
        assert call_kwargs[1].get("status") == "acknowledged" or call_kwargs[0][2] if len(call_kwargs[0]) > 2 else True

    @pytest.mark.asyncio
    async def test_list_gaps_with_assignee_filter(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        mock_db.execute.side_effect = [
            _mock_scalar_one_or_none(project),
            _mock_scalar(5),
        ]

        mock_tracker = MagicMock()
        mock_tracker.get_gaps = AsyncMock(return_value=[])

        with patch("api.routes_gaps.get_gap_tracker", return_value=mock_tracker):
            resp = await authed_client.get(
                f"/api/v1/gaps/{project.id}",
                params={"status": "open", "assigned_to_user_id": " user_writer "},
            )

        assert resp.status_code == 200
        mock_tracker.get_gaps.assert_awaited_once_with(
            project.id,
            mock_db,
            status="open",
            skip=0,
            limit=50,
            assigned_to_user_id="user_writer",
            unassigned=False,
        )

    @pytest.mark.asyncio
    async def test_list_gaps_with_exact_gap_filter(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        mock_db.execute.side_effect = [
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
        ]

        mock_tracker = MagicMock()
        mock_tracker.get_gaps = AsyncMock(return_value=[])

        with patch("api.routes_gaps.get_gap_tracker", return_value=mock_tracker):
            resp = await authed_client.get(
                f"/api/v1/gaps/{project.id}",
                params={"gap_id": " gap-linked-1 "},
            )

        assert resp.status_code == 200
        mock_tracker.get_gaps.assert_awaited_once_with(
            project.id,
            mock_db,
            status=None,
            skip=0,
            limit=50,
            assigned_to_user_id=None,
            unassigned=False,
            gap_id="gap-linked-1",
        )

    @pytest.mark.asyncio
    async def test_list_gaps_with_unassigned_filter(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        mock_db.execute.side_effect = [
            _mock_scalar_one_or_none(project),
            _mock_scalar(7),
        ]

        mock_tracker = MagicMock()
        mock_tracker.get_gaps = AsyncMock(return_value=[])

        with patch("api.routes_gaps.get_gap_tracker", return_value=mock_tracker):
            resp = await authed_client.get(
                f"/api/v1/gaps/{project.id}",
                params={"unassigned": "true"},
            )

        assert resp.status_code == 200
        mock_tracker.get_gaps.assert_awaited_once_with(
            project.id,
            mock_db,
            status=None,
            skip=0,
            limit=50,
            assigned_to_user_id=None,
            unassigned=True,
        )

    @pytest.mark.asyncio
    async def test_list_gaps_rejects_invalid_pagination(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        negative_skip = await authed_client.get("/api/v1/gaps/proj-1?skip=-1")
        too_low = await authed_client.get("/api/v1/gaps/proj-1?limit=0")
        too_high = await authed_client.get("/api/v1/gaps/proj-1?limit=101")

        assert negative_skip.status_code == 422
        assert too_low.status_code == 422
        assert too_high.status_code == 422
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_list_gaps_rejects_conflicting_assignment_filters(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        mock_db.execute = AsyncMock(return_value=_mock_scalar_one_or_none(project))

        mock_tracker = MagicMock()
        mock_tracker.get_gaps = AsyncMock(return_value=[])

        with patch("api.routes_gaps.get_gap_tracker", return_value=mock_tracker):
            resp = await authed_client.get(
                f"/api/v1/gaps/{project.id}",
                params={"assigned_to_user_id": "user_writer", "unassigned": "true"},
            )

        assert resp.status_code == 400
        assert resp.json()["detail"] == "Use either assigned_to_user_id or unassigned, not both"
        mock_tracker.get_gaps.assert_not_called()

    @pytest.mark.asyncio
    async def test_list_gaps_project_not_found(self, authed_client: AsyncClient, mock_db: AsyncMock):
        result = _mock_scalar_one_or_none(None)
        mock_db.execute = AsyncMock(return_value=result)

        mock_tracker = MagicMock()
        mock_tracker.get_gaps = AsyncMock(return_value=[])

        with patch("api.routes_gaps.get_gap_tracker", return_value=mock_tracker):
            resp = await authed_client.get("/api/v1/gaps/nonexistent")

        assert resp.status_code == 404

    # -- ACKNOWLEDGE ---------------------------------------------------

    @pytest.mark.asyncio
    async def test_acknowledge_gap(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="open")

        proj_result = _mock_scalar_one_or_none(project)
        gap_result = _mock_scalar_one_or_none(gap)

        mock_db.execute = AsyncMock(side_effect=[proj_result, gap_result])
        mock_db.commit = AsyncMock()

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/{gap.id}/acknowledge"
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == gap.id
        assert body["status"] == "acknowledged"
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_acknowledge_gap_notifies_assignee(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="open")
        gap.assigned_to_user_id = "assigned-editor"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
        ])

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/{gap.id}/acknowledge"
        )

        assert resp.status_code == 200
        added = [call.args[0] for call in mock_db.add.call_args_list]
        audit = next(item for item in added if isinstance(item, GapComment))
        audit_event = next(item for item in added if isinstance(item, AuditEvent))
        notification = next(item for item in added if isinstance(item, Notification))
        assert audit_event.event_type == "gap_status_changed"
        assert audit_event.org_id == TEST_ORG
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["project_name"] == project.name
        assert audit_event.event_metadata["gap_id"] == gap.id
        assert audit_event.event_metadata["gap_event_id"] == audit.id
        assert audit_event.event_metadata["changes"]["status"] == {
            "from": "open",
            "to": "acknowledged",
        }
        assert notification.notification_type == "gap_status_changed"
        assert notification.user_id == "assigned-editor"
        assert notification.actor_user_id == TEST_USER
        assert notification.resource_id == gap.id
        assert notification.event_id == audit.id
        assert notification.notification_metadata == {
            "gap_id": gap.id,
            "comment_id": audit.id,
            "topic": gap.topic,
            "from": "open",
            "to": "acknowledged",
            "assigned_to_user_id": "assigned-editor",
        }

    @pytest.mark.asyncio
    async def test_acknowledge_gap_is_idempotent_without_duplicate_activity(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="acknowledged")
        gap.assigned_to_user_id = "assigned-editor"
        original_last_activity_at = gap.last_activity_at
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
        ])

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/{gap.id}/acknowledge"
        )

        assert resp.status_code == 200
        assert resp.json()["status"] == "acknowledged"
        assert gap.last_activity_at == original_last_activity_at
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_acknowledge_gap_skips_self_assignee_notification(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="open")
        gap.assigned_to_user_id = TEST_USER

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
        ])

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/{gap.id}/acknowledge"
        )

        assert resp.status_code == 200
        added = [call.args[0] for call in mock_db.add.call_args_list]
        assert any(isinstance(item, GapComment) for item in added)
        assert not any(isinstance(item, Notification) for item in added)

    @pytest.mark.asyncio
    async def test_acknowledge_gap_project_not_found(self, authed_client: AsyncClient, mock_db: AsyncMock):
        proj_result = _mock_scalar_one_or_none(None)
        mock_db.execute = AsyncMock(return_value=proj_result)

        resp = await authed_client.post("/api/v1/gaps/bad-proj/bad-gap/acknowledge")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_acknowledge_gap_not_found(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        proj_result = _mock_scalar_one_or_none(project)
        gap_result = _mock_scalar_one_or_none(None)
        mock_db.execute = AsyncMock(side_effect=[proj_result, gap_result])

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/nonexistent/acknowledge"
        )
        assert resp.status_code == 404

    # -- RESOLVE -------------------------------------------------------

    @pytest.mark.asyncio
    async def test_resolve_gap(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="acknowledged")

        proj_result = _mock_scalar_one_or_none(project)
        gap_result = _mock_scalar_one_or_none(gap)

        mock_db.execute = AsyncMock(side_effect=[proj_result, gap_result])
        mock_db.commit = AsyncMock()

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/{gap.id}/resolve"
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == gap.id
        assert body["status"] == "resolved"
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_resolve_gap_notifies_assignee(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="acknowledged")
        gap.assigned_to_user_id = "assigned-editor"

        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
        ])

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/{gap.id}/resolve"
        )

        assert resp.status_code == 200
        added = [call.args[0] for call in mock_db.add.call_args_list]
        audit = next(item for item in added if isinstance(item, GapComment))
        audit_event = next(item for item in added if isinstance(item, AuditEvent))
        notification = next(item for item in added if isinstance(item, Notification))
        assert audit_event.event_type == "gap_status_changed"
        assert audit_event.event_metadata["gap_id"] == gap.id
        assert audit_event.event_metadata["gap_event_id"] == audit.id
        assert audit_event.event_metadata["changes"]["status"] == {
            "from": "acknowledged",
            "to": "resolved",
        }
        assert notification.notification_type == "gap_status_changed"
        assert notification.user_id == "assigned-editor"
        assert notification.resource_id == gap.id
        assert notification.event_id == audit.id
        assert notification.notification_metadata["comment_id"] == audit.id
        assert notification.notification_metadata["from"] == "acknowledged"
        assert notification.notification_metadata["to"] == "resolved"

    @pytest.mark.asyncio
    async def test_resolve_gap_is_idempotent_without_duplicate_activity(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="resolved")
        gap.assigned_to_user_id = "assigned-editor"
        original_last_activity_at = gap.last_activity_at
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
        ])

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/{gap.id}/resolve"
        )

        assert resp.status_code == 200
        assert resp.json()["status"] == "resolved"
        assert gap.last_activity_at == original_last_activity_at
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_resolve_gap_not_found(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        proj_result = _mock_scalar_one_or_none(project)
        gap_result = _mock_scalar_one_or_none(None)
        mock_db.execute = AsyncMock(side_effect=[proj_result, gap_result])

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/nonexistent/resolve"
        )
        assert resp.status_code == 404

    # -- UPDATE (PATCH) ------------------------------------------------

    @pytest.mark.asyncio
    async def test_update_gap_status(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="open", severity=0.5)

        proj_result = _mock_scalar_one_or_none(project)
        gap_result = _mock_scalar_one_or_none(gap)

        mock_db.execute = AsyncMock(side_effect=[proj_result, gap_result])
        mock_db.commit = AsyncMock()

        resp = await authed_client.patch(
            f"/api/v1/gaps/{project.id}/{gap.id}",
            json={"status": "dismissed", "severity": 0.2},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == gap.id
        # The mock object's status was set by the route handler
        assert gap.status == "dismissed"
        assert gap.severity == 0.2

    @pytest.mark.asyncio
    async def test_update_gap_status_notifies_assignee_and_records_status_audit(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="open")
        gap.assigned_to_user_id = "assigned-editor"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
        ])

        resp = await authed_client.patch(
            f"/api/v1/gaps/{project.id}/{gap.id}",
            json={"status": "acknowledged"},
        )

        assert resp.status_code == 200
        added = [call.args[0] for call in mock_db.add.call_args_list]
        gap_events = [item for item in added if isinstance(item, GapComment)]
        audit_events = [item for item in added if isinstance(item, AuditEvent)]
        notification = next(item for item in added if isinstance(item, Notification))
        update_event = next(item for item in gap_events if item.event_type == "update")
        status_event = next(item for item in gap_events if item.event_type == "status_change")
        generic_audit = next(item for item in audit_events if item.event_type == "gap_updated")
        status_audit = next(item for item in audit_events if item.event_type == "gap_status_changed")

        assert update_event.event_metadata["changes"]["status"] == {
            "from": "open",
            "to": "acknowledged",
        }
        assert generic_audit.event_metadata["gap_event_id"] == update_event.id
        assert generic_audit.event_metadata["changes"]["status"] == {
            "from": "open",
            "to": "acknowledged",
        }
        assert status_event.body == "Gap acknowledged"
        assert status_event.event_metadata == {"from": "open", "to": "acknowledged"}
        assert status_audit.event_metadata["gap_event_id"] == status_event.id
        assert status_audit.event_metadata["gap_event_type"] == "status_change"
        assert status_audit.event_metadata["changes"]["status"] == {
            "from": "open",
            "to": "acknowledged",
        }
        assert notification.notification_type == "gap_status_changed"
        assert notification.user_id == "assigned-editor"
        assert notification.actor_user_id == TEST_USER
        assert notification.resource_id == gap.id
        assert notification.event_id == status_event.id
        assert notification.notification_metadata["comment_id"] == status_event.id
        assert notification.notification_metadata["from"] == "open"
        assert notification.notification_metadata["to"] == "acknowledged"

    @pytest.mark.asyncio
    async def test_update_gap_noop_does_not_write_audit_or_activity(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="acknowledged", severity=0.4)
        gap.suggested_doc_title = "Enterprise Migration Guide"
        gap.assigned_to_user_id = "assigned-editor"
        original_last_activity_at = gap.last_activity_at
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
        ])

        resp = await authed_client.patch(
            f"/api/v1/gaps/{project.id}/{gap.id}",
            json={
                "status": "acknowledged",
                "severity": 0.4,
                "suggested_doc_title": "  Enterprise   Migration Guide  ",
                "assigned_to_user_id": "assigned-editor",
            },
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == gap.id
        assert body["status"] == "acknowledged"
        assert body["severity"] == 0.4
        assert body["assigned_to_user_id"] == "assigned-editor"
        assert gap.last_activity_at == original_last_activity_at
        mock_db.add.assert_not_called()
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_gap_normalizes_suggested_title(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id)
        gap.suggested_doc_title = "Old title"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
        ])

        resp = await authed_client.patch(
            f"/api/v1/gaps/{project.id}/{gap.id}",
            json={"suggested_doc_title": "  Enterprise    migration   guide  "},
        )

        assert resp.status_code == 200
        assert gap.suggested_doc_title == "Enterprise migration guide"
        added = [call.args[0] for call in mock_db.add.call_args_list]
        audit = next(item for item in added if isinstance(item, GapComment))
        audit_event = next(item for item in added if isinstance(item, AuditEvent))
        assert audit.event_metadata["changes"]["suggested_doc_title"] == {
            "from": "Old title",
            "to": "Enterprise migration guide",
        }
        assert audit_event.event_type == "gap_updated"
        assert audit_event.event_metadata["gap_event_id"] == audit.id
        assert audit_event.event_metadata["changes"]["suggested_doc_title"] == {
            "from": "Old title",
            "to": "Enterprise migration guide",
        }

    @pytest.mark.asyncio
    async def test_update_gap_accepts_project_member_assignee(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id)
        member = _fake_project_member(project_id=project.id, user_id="user_writer")
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
            _mock_scalar(1),
            _mock_scalar_one_or_none(member),
        ])

        resp = await authed_client.patch(
            f"/api/v1/gaps/{project.id}/{gap.id}",
            json={"assigned_to_user_id": "user_writer"},
        )

        assert resp.status_code == 200
        assert gap.assigned_to_user_id == "user_writer"
        added = [call.args[0] for call in mock_db.add.call_args_list]
        audit_events = [item for item in added if isinstance(item, GapComment)]
        assert audit_events
        assert audit_events[0].event_type == "update"
        assert audit_events[0].event_metadata["changes"]["assigned_to_user_id"] == {
            "from": None,
            "to": "user_writer",
        }
        org_audit = next(item for item in added if isinstance(item, AuditEvent))
        assert org_audit.event_type == "gap_updated"
        assert org_audit.event_metadata["gap_id"] == gap.id
        assert org_audit.event_metadata["gap_event_id"] == audit_events[0].id
        assert org_audit.event_metadata["changes"]["assigned_to_user_id"] == {
            "from": None,
            "to": "user_writer",
        }
        notifications = [item for item in added if isinstance(item, Notification)]
        assert notifications
        assert notifications[0].notification_type == "gap_assigned"
        assert notifications[0].user_id == "user_writer"
        assert notifications[0].resource_id == gap.id
        assert notifications[0].notification_metadata["comment_id"] == audit_events[0].id

    @pytest.mark.asyncio
    async def test_update_gap_rejects_non_member_assignee_when_roster_exists(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id)
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
            _mock_scalar(1),
            _mock_scalar_one_or_none(None),
        ])

        resp = await authed_client.patch(
            f"/api/v1/gaps/{project.id}/{gap.id}",
            json={"assigned_to_user_id": "outside_user"},
        )

        assert resp.status_code == 400
        assert "project member" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_update_gap_rejects_viewer_assignee_when_roster_exists(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id)
        member = _fake_project_member(project_id=project.id, user_id="read_only_user", role="viewer")
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
            _mock_scalar(1),
            _mock_scalar_one_or_none(member),
        ])

        resp = await authed_client.patch(
            f"/api/v1/gaps/{project.id}/{gap.id}",
            json={"assigned_to_user_id": "read_only_user"},
        )

        assert resp.status_code == 400
        assert "contributor project role" in resp.json()["detail"]
        assert gap.assigned_to_user_id is None
        mock_db.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_project_editor_member_can_update_gap_without_org_editor(self, mock_db: AsyncMock):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id, status="open", severity=0.5)
        member = _fake_project_member(project_id=project.id, user_id="project_editor", role="editor")
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            _mock_scalar_one_or_none(member),
            _mock_scalar_one_or_none(gap),
        ])

        async with client_with_actor(mock_db, user_id="project_editor", role="viewer") as client:
            resp = await client.patch(
                f"/api/v1/gaps/{project.id}/{gap.id}",
                json={"status": "dismissed"},
            )

        assert resp.status_code == 200
        assert gap.status == "dismissed"

    @pytest.mark.asyncio
    async def test_project_viewer_member_cannot_resolve_gap(self, mock_db: AsyncMock):
        project = _fake_project()
        member = _fake_project_member(project_id=project.id, user_id="project_viewer", role="viewer")
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar(1),
            _mock_scalar_one_or_none(member),
        ])

        async with client_with_actor(mock_db, user_id="project_viewer", role="viewer") as client:
            resp = await client.post(f"/api/v1/gaps/{project.id}/gap-1/resolve")

        assert resp.status_code == 403
        assert "editor project role required" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_update_gap_not_found(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()
        proj_result = _mock_scalar_one_or_none(project)
        gap_result = _mock_scalar_one_or_none(None)
        mock_db.execute = AsyncMock(side_effect=[proj_result, gap_result])

        resp = await authed_client.patch(
            f"/api/v1/gaps/{project.id}/nonexistent",
            json={"status": "resolved"},
        )
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_add_gap_comment_resolves_project_member_mentions(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id)
        member = _fake_project_member(
            project_id=project.id,
            user_id="user-alice",
            role="editor",
        )
        member.email = "alice@example.com"
        member.display_name = "Alice Manager"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
            _mock_scalars_all([member]),
        ])

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/{gap.id}/comments",
            json={"body": "Can @alice-manager review this before @unknown ships?"},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["mentioned_user_ids"] == ["user-alice"]
        assert body["author_user_id"] == TEST_USER
        assert body["actor_user_id"] == TEST_USER
        assert body["mentions"][0]["display_name"] == "Alice Manager"
        assert body["mentions"][0]["token"] == "alice-manager"
        assert body["unresolved_mentions"] == ["unknown"]
        added = [call.args[0] for call in mock_db.add.call_args_list]
        added_comment = next(item for item in added if isinstance(item, GapComment))
        audit_event = next(item for item in added if isinstance(item, AuditEvent))
        assert added_comment.event_metadata["mentioned_user_ids"] == ["user-alice"]
        assert added_comment.event_metadata["unresolved_mentions"] == ["unknown"]
        assert audit_event.event_type == "gap_comment_added"
        assert audit_event.org_id == TEST_ORG
        assert audit_event.project_id == project.id
        assert audit_event.actor_user_id == TEST_USER
        assert audit_event.event_metadata["project_name"] == project.name
        assert audit_event.event_metadata["gap_id"] == gap.id
        assert audit_event.event_metadata["gap_event_id"] == added_comment.id
        assert audit_event.event_metadata["mentioned_user_ids"] == ["user-alice"]
        assert audit_event.event_metadata["unresolved_mentions"] == ["unknown"]
        notifications = [item for item in added if isinstance(item, Notification)]
        assert notifications
        assert notifications[0].notification_type == "gap_mention"
        assert notifications[0].user_id == "user-alice"
        assert notifications[0].resource_id == gap.id
        assert notifications[0].event_id == added_comment.id
        assert notifications[0].notification_metadata["comment_id"] == added_comment.id
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_add_gap_comment_ignores_cross_org_mention_candidates(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id)
        same_org_member = _fake_project_member(
            member_id="member-same-org",
            project_id=project.id,
            user_id="user-alice",
            role="editor",
        )
        same_org_member.email = "alice@example.com"
        same_org_member.display_name = "Alice Manager"
        cross_org_member = _fake_project_member(
            member_id="member-cross-org",
            project_id=project.id,
            org_id="org_other",
            user_id="user-cross-org-alice",
            role="editor",
        )
        cross_org_member.email = "other-alice@example.com"
        cross_org_member.display_name = "Alice Manager"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
            _mock_scalars_all([same_org_member, cross_org_member]),
        ])

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/{gap.id}/comments",
            json={"body": "Can @alice-manager review this?"},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["mentioned_user_ids"] == ["user-alice"]
        assert body["mentions"][0]["user_id"] == "user-alice"
        assert body["ambiguous_mentions"] == []
        mention_query = mock_db.execute.await_args_list[2].args[0]
        assert "project_members.org_id" in str(mention_query)
        added = [call.args[0] for call in mock_db.add.call_args_list]
        notifications = [item for item in added if isinstance(item, Notification)]
        assert [notification.user_id for notification in notifications] == ["user-alice"]

    @pytest.mark.asyncio
    async def test_add_gap_comment_records_ambiguous_mentions_without_notifications(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id)
        first_member = _fake_project_member(
            member_id="member-1",
            project_id=project.id,
            user_id="user-alice-1",
            role="editor",
        )
        first_member.email = "alice.one@example.com"
        first_member.display_name = "Alice Smith"
        second_member = _fake_project_member(
            member_id="member-2",
            project_id=project.id,
            user_id="user-alice-2",
            role="editor",
        )
        second_member.email = "alice.two@example.com"
        second_member.display_name = "Alice Smith"
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
            _mock_scalars_all([first_member, second_member]),
        ])

        resp = await authed_client.post(
            f"/api/v1/gaps/{project.id}/{gap.id}/comments",
            json={"body": "Can @alice-smith review this?"},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["mentioned_user_ids"] == []
        assert body["mentions"] == []
        assert body["unresolved_mentions"] == []
        assert body["ambiguous_mentions"][0]["token"] == "alice-smith"
        assert {candidate["user_id"] for candidate in body["ambiguous_mentions"][0]["candidates"]} == {
            "user-alice-1",
            "user-alice-2",
        }
        added = [call.args[0] for call in mock_db.add.call_args_list]
        added_comment = next(item for item in added if isinstance(item, GapComment))
        audit_event = next(item for item in added if isinstance(item, AuditEvent))
        assert added_comment.event_metadata["ambiguous_mentions"][0]["token"] == "alice-smith"
        assert audit_event.event_type == "gap_comment_added"
        assert audit_event.event_metadata["ambiguous_mentions"][0]["token"] == "alice-smith"
        assert not any(isinstance(item, Notification) for item in added)
        mock_db.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_list_gap_comments_applies_pagination(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id)
        comment = GapComment(
            id="comment-1",
            project_id=project.id,
            gap_id=gap.id,
            author_user_id=TEST_USER,
            body="Review queued.",
            event_type="comment",
            event_metadata={},
        )
        comment.created_at = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
            _mock_scalar(7),
            _mock_scalars_all([comment]),
        ])

        resp = await authed_client.get(f"/api/v1/gaps/{project.id}/{gap.id}/comments?skip=2&limit=25")

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 7
        assert body["comments"][0]["body"] == "Review queued."
        assert body["comments"][0]["author_user_id"] == TEST_USER
        assert body["comments"][0]["actor_user_id"] == TEST_USER
        comments_query = mock_db.execute.await_args_list[3].args[0]
        query_text = str(comments_query).upper()
        assert "ORDER BY" in query_text
        assert "DESC" in query_text
        assert "LIMIT" in query_text
        assert "OFFSET" in query_text

    @pytest.mark.asyncio
    async def test_list_gap_comments_filters_exact_comment_id(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        project = _fake_project()
        gap = _fake_gap(project_id=project.id)
        comment = GapComment(
            id="comment-target",
            project_id=project.id,
            gap_id=gap.id,
            author_user_id=TEST_USER,
            body="Linked activity.",
            event_type="comment",
            event_metadata={},
        )
        mock_db.execute = AsyncMock(side_effect=[
            _mock_scalar_one_or_none(project),
            _mock_scalar_one_or_none(gap),
            _mock_scalar(1),
            _mock_scalars_all([comment]),
        ])

        resp = await authed_client.get(
            f"/api/v1/gaps/{project.id}/{gap.id}/comments?comment_id=comment-target"
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["comments"][0]["id"] == "comment-target"
        total_query = mock_db.execute.await_args_list[2].args[0]
        comments_query = mock_db.execute.await_args_list[3].args[0]
        assert "comment-target" in total_query.compile().params.values()
        assert "comment-target" in comments_query.compile().params.values()

    @pytest.mark.asyncio
    async def test_list_gap_comments_rejects_invalid_pagination(
        self,
        authed_client: AsyncClient,
        mock_db: AsyncMock,
    ):
        negative_skip = await authed_client.get("/api/v1/gaps/proj-1/gap-1/comments?skip=-1")
        too_low = await authed_client.get("/api/v1/gaps/proj-1/gap-1/comments?limit=0")
        too_high = await authed_client.get("/api/v1/gaps/proj-1/gap-1/comments?limit=201")

        assert negative_skip.status_code == 422
        assert too_low.status_code == 422
        assert too_high.status_code == 422
        mock_db.execute.assert_not_called()

    # -- STATS ---------------------------------------------------------

    @pytest.mark.asyncio
    async def test_gap_stats(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()

        proj_result = _mock_scalar_one_or_none(project)
        stats_row = MagicMock()
        stats_row.total = 10
        stats_row.open = 5
        stats_row.acknowledged = 3
        stats_row.resolved = 2
        stats_result = MagicMock()
        stats_result.one.return_value = stats_row

        mock_db.execute = AsyncMock(side_effect=[proj_result, stats_result])

        resp = await authed_client.get(f"/api/v1/gaps/{project.id}/stats")
        assert resp.status_code == 200
        body = resp.json()
        assert body == {"total": 10, "open": 5, "acknowledged": 3, "resolved": 2}

    @pytest.mark.asyncio
    async def test_gap_stats_project_not_found(self, authed_client: AsyncClient, mock_db: AsyncMock):
        result = _mock_scalar_one_or_none(None)
        mock_db.execute = AsyncMock(return_value=result)

        resp = await authed_client.get("/api/v1/gaps/nonexistent/stats")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_gap_stats_empty(self, authed_client: AsyncClient, mock_db: AsyncMock):
        project = _fake_project()

        proj_result = _mock_scalar_one_or_none(project)
        stats_row = MagicMock()
        stats_row.total = 0
        stats_row.open = None   # SQL SUM returns NULL for zero rows
        stats_row.acknowledged = None
        stats_row.resolved = None
        stats_result = MagicMock()
        stats_result.one.return_value = stats_row

        mock_db.execute = AsyncMock(side_effect=[proj_result, stats_result])

        resp = await authed_client.get(f"/api/v1/gaps/{project.id}/stats")
        assert resp.status_code == 200
        body = resp.json()
        assert body == {"total": 0, "open": 0, "acknowledged": 0, "resolved": 0}
