"""Content Intelligence API by Scabera."""

import asyncio
import inspect
import logging
import re
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from alembic.script import ScriptDirectory
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text

from cache.redis_client import close_redis, get_redis
from config import settings

if settings.worker_only:
    raise RuntimeError("The worker configuration cannot run the API.")

from rate_limit import limiter, rate_limit_storage_health
from storage.document_storage import verify_document_storage_ready
from storage.postgres import engine, get_alembic_config, init_db
from utils.logging_config import configure_logging

configure_logging(debug=settings.debug, log_format=settings.log_format, log_level=settings.log_level)
logger = logging.getLogger(__name__)

SAFE_BROWSER_METHODS = {"GET", "HEAD", "OPTIONS"}


def _normalize_origin(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _same_origin(request: Request) -> str | None:
    return _normalize_origin(f"{request.url.scheme}://{request.url.netloc}")


def _request_browser_origin(request: Request) -> str | None:
    origin = _normalize_origin(request.headers.get("origin"))
    if origin:
        return origin
    referer = request.headers.get("referer") or request.headers.get("referrer")
    return _normalize_origin(referer)


def _allowed_browser_origins(request: Request) -> set[str]:
    allowed = {_normalize_origin(origin) for origin in settings.cors_origin_list}
    allowed.add(_same_origin(request))
    return {origin for origin in allowed if origin}


def _csrf_origin_allowed(request: Request) -> bool:
    if request.method.upper() in SAFE_BROWSER_METHODS:
        return True
    origin = _request_browser_origin(request)
    if not origin:
        return True
    return origin in _allowed_browser_origins(request)

# --- Sentry error monitoring (no-op when CSIP_SENTRY_DSN is unset) ---
if settings.sentry_dsn:
    import sentry_sdk
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        data_collection={"stack_frame_variables": False, "http_bodies": [], "user_info": False},
        max_request_body_size="never",
        traces_sample_rate=0.1,
        environment="production" if not settings.debug else "development",
    )
    logger.info("Sentry initialized.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting %s. Initializing database.", settings.app_name)
    await init_db()
    logger.info("Database ready.")
    from services.marketing_sync import run_scheduler
    from storage.postgres import AsyncSessionLocal

    job = None
    if settings.connector_key:
        job = asyncio.create_task(run_scheduler(AsyncSessionLocal))
    try:
        yield
    finally:
        if job:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
    logger.info("Stopping %s.", settings.app_name)
    await close_redis()


app = FastAPI(
    title=f"{settings.app_name} API",
    description="Content Intelligence by Scabera. Review search performance, site content and editorial priorities.",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url="/redoc" if settings.docs_enabled else None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
    expose_headers=[
        "Content-Disposition",
        "X-CSIP-Source-SHA256",
        "X-CSIP-Source-Storage-Backend",
    ],
)


@app.middleware("http")
async def csrf_origin_guard(request: Request, call_next):
    if settings.local_auth and request.method.upper() not in SAFE_BROWSER_METHODS and (
        request.headers.get("origin") != settings.public_origin
    ):
        return JSONResponse({"detail": "Use the configured workspace address"}, status_code=403)
    if not _csrf_origin_allowed(request):
        return JSONResponse({"detail": "Cross-site request origin rejected"}, status_code=403)
    return await call_next(request)

# --- Rate limiting (slowapi) ---
# limiter is defined in rate_limit.py and imported above to avoid circular imports.
# Apply per-route limits with:
#   from rate_limit import limiter
#   @router.post("/expensive-endpoint")
#   @limiter.limit("5/minute")
#   async def expensive_endpoint(request: Request, ...):
# Note: route functions must accept `request: Request` as a parameter.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# --- Mount routers ---
from api.routes_admin import router as admin_router
from api.routes_billing import router as billing_router
from api.routes_competitors import router as competitors_router
from api.routes_coverage import router as coverage_router
from api.routes_gaps import router as gaps_router
from api.routes_ingest import router as ingest_router
from api.routes_local import router as local_router
from api.routes_marketing import router as marketing_router
from api.routes_notifications import router as notifications_router
from api.routes_ontology import router as ontology_router
from api.routes_projects import router as projects_router
from api.routes_reports import router as reports_router
from api.routes_seo import router as seo_router
from api.routes_strategy import router as strategy_router
from api.routes_tasks import router as tasks_router

app.include_router(projects_router, prefix="/api/v1")
app.include_router(ingest_router, prefix="/api/v1")
app.include_router(gaps_router, prefix="/api/v1")
app.include_router(ontology_router, prefix="/api/v1")
app.include_router(coverage_router, prefix="/api/v1")
if settings.local_auth:
    app.include_router(local_router, prefix="/api/v1")
app.include_router(marketing_router, prefix="/api/v1")
app.include_router(seo_router, prefix="/api/v1")
app.include_router(competitors_router, prefix="/api/v1")
app.include_router(strategy_router, prefix="/api/v1")
app.include_router(reports_router, prefix="/api/v1")
app.include_router(billing_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
app.include_router(tasks_router, prefix="/api/v1")
app.include_router(notifications_router, prefix="/api/v1")


if settings.allow_anonymous_auth:
    if not settings.debug:
        logger.critical(
            "CSIP_ALLOW_ANONYMOUS_AUTH is enabled but CSIP_DEBUG is false. "
            "Refusing to start with anonymous auth in production mode."
        )
        settings.allow_anonymous_auth = False
    elif settings.clerk_secret_key:
        logger.critical(
            "CSIP_ALLOW_ANONYMOUS_AUTH is enabled but Clerk is configured. "
            "This is dangerous — disabling anonymous auth."
        )
        settings.allow_anonymous_auth = False
    else:
        logger.warning("Anonymous authentication is enabled (debug mode only).")


@app.get("/health")
async def health():
    db_ok = False
    try:
        async with engine.connect() as conn:
            result = await conn.execute(text("SELECT 1"))
            db_ok = await _result_scalar(result) == 1
    except Exception:  # noqa: BLE001  Health probes must report unavailable services
        logger.warning("Health check: database connectivity failed")

    status = "ok" if db_ok else "degraded"
    return {"status": status, "service": "csip", "database": "connected" if db_ok else "unreachable"}


def _health_check(ok: bool, status: str, *, critical: bool = True, detail: str | None = None, value=None) -> dict:
    payload = {"ok": ok, "status": status, "critical": critical}
    if detail:
        payload["detail"] = detail
    if value is not None:
        payload["value"] = value
    return payload


def _parse_pgvector_dimension(column_type: str | None) -> int | None:
    if not column_type:
        return None
    match = re.fullmatch(r"vector\((\d+)\)", column_type.strip())
    return int(match.group(1)) if match else None


async def _maybe_await(value):
    if inspect.isawaitable(value):
        return await value
    return value


async def _result_scalar(result):
    return await _maybe_await(result.scalar())


async def _result_rows(result):
    return await _maybe_await(result.all())


async def _redis_ready() -> dict:
    try:
        await asyncio.wait_for(get_redis().ping(), timeout=1.5)
        return _health_check(True, "connected")
    except Exception as exc:  # noqa: BLE001  Health probes must report unavailable services
        return _health_check(False, "unreachable", detail=type(exc).__name__)


async def _document_storage_ready() -> dict:
    try:
        details = await verify_document_storage_ready()
        return _health_check(True, "ready", value=details)
    except Exception as exc:  # noqa: BLE001  Health probes must report unavailable services
        return _health_check(
            False,
            "unavailable",
            detail=str(exc) or type(exc).__name__,
            value={"backend": settings.document_storage_backend},
        )


async def _rate_limit_ready() -> dict:
    result = await asyncio.to_thread(rate_limit_storage_health)
    return _health_check(
        bool(result.get("ready")),
        str(result.get("status") or "unknown"),
        critical=bool(result.get("critical", True)),
        detail=result.get("detail"),
        value=result.get("value"),
    )


async def _vector_embedding_dimension_ready(conn) -> dict:
    result = await conn.execute(
        text("""
            SELECT format_type(a.atttypid, a.atttypmod)
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relname = 'vector_chunks'
              AND a.attname = 'embedding'
              AND NOT a.attisdropped
        """)
    )
    column_type = await _result_scalar(result)
    expected_dimension = settings.embedding_dimension
    actual_dimension = _parse_pgvector_dimension(str(column_type) if column_type else None)
    value = {
        "current": actual_dimension,
        "expected": expected_dimension,
        "column_type": column_type,
    }
    if actual_dimension == expected_dimension:
        return _health_check(True, "matches", value=value)
    if actual_dimension is None:
        return _health_check(
            False,
            "missing",
            detail="vector_chunks.embedding is missing or is not a constrained pgvector column",
            value=value,
        )
    return _health_check(
        False,
        "mismatch",
        detail=(
            f"vector_chunks.embedding is vector({actual_dimension}) but "
            f"CSIP_EMBEDDING_DIMENSION={expected_dimension}"
        ),
        value=value,
    )


async def _database_readiness_checks() -> dict:
    checks: dict[str, dict] = {}
    try:
        async with engine.connect() as conn:
            database_result = await conn.execute(text("SELECT 1"))
            if await _result_scalar(database_result) != 1:
                raise RuntimeError("database probe returned an unexpected value")
            checks["database"] = _health_check(True, "connected")

            vector_result = await conn.execute(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )
            pgvector_ok = bool(await _result_scalar(vector_result))
            checks["pgvector"] = _health_check(
                pgvector_ok,
                "installed" if pgvector_ok else "missing",
                detail=None if pgvector_ok else "PostgreSQL vector extension is not installed",
            )

            table_checks = {
                "projects_table": "public.projects",
                "domains_table": "public.domains",
                "pages_table": "public.pages",
                "vector_chunks_table": "public.vector_chunks",
                "content_gaps_table": "public.content_gaps",
                "seo_data_table": "public.seo_data",
                "topic_nodes_table": "public.topic_nodes",
                "competitor_domains_table": "public.competitor_domains",
                "competitor_pages_table": "public.competitor_pages",
                "project_members_table": "public.project_members",
                "gap_comments_table": "public.gap_comments",
                "subscriptions_table": "public.subscriptions",
                "usage_records_table": "public.usage_records",
                "task_runs_table": "public.task_runs",
                "document_sources_table": "public.document_sources",
                "document_events_table": "public.document_events",
                "document_retention_approvals_table": "public.document_retention_approvals",
                "crawl_runs_table": "public.crawl_runs",
                "crawl_run_urls_table": "public.crawl_run_urls",
                "strategy_runs_table": "public.strategy_runs",
                "strategy_recommendations_table": "public.strategy_recommendations",
                "strategy_recommendation_gap_links_table": "public.strategy_recommendation_gap_links",
                "notifications_table": "public.notifications",
                "strategy_review_events_table": "public.strategy_recommendation_events",
                "audit_events_table": "public.audit_events",
            }
            for check_name, table_name in table_checks.items():
                table_result = await conn.execute(
                    text("SELECT to_regclass(:table_name) IS NOT NULL"),
                    {"table_name": table_name},
                )
                table_ok = bool(await _result_scalar(table_result))
                checks[check_name] = _health_check(
                    table_ok,
                    "present" if table_ok else "missing",
                    detail=None if table_ok else f"{table_name} is not present",
                )

            column_checks = {
                "project_billing_override_columns": (
                    "projects",
                    {
                        "billing_mode_override",
                        "billing_plan_override",
                        "billing_override_notes",
                        "billing_override_updated_by_user_id",
                        "billing_override_updated_at",
                    },
                ),
                "usage_records_project_scope_columns": (
                    "usage_records",
                    {"project_id"},
                ),
                "page_sitemap_provenance_columns": (
                    "pages",
                    {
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
                    },
                ),
                "domain_crawl_policy_columns": (
                    "domains",
                    {
                        "sitemap_url",
                        "crawl_delay_seconds",
                        "crawl_robots_policy",
                        "crawl_max_concurrency",
                    },
                ),
                "project_member_columns": (
                    "project_members",
                    {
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
                    },
                ),
                "competitor_sitemap_provenance_columns": (
                    "competitor_pages",
                    {
                        "sitemap_url",
                        "sitemap_lastmod",
                        "sitemap_changefreq",
                        "sitemap_priority",
                        "created_by_user_id",
                        "updated_by_user_id",
                    },
                ),
                "competitor_domain_sitemap_columns": (
                    "competitor_domains",
                    {
                        "sitemap_url",
                    },
                ),
                "document_source_provenance_columns": (
                    "document_sources",
                    {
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
                    },
                ),
                "document_event_audit_columns": (
                    "document_events",
                    {
                        "project_id",
                        "page_id",
                        "document_source_id",
                        "retry_of_document_event_id",
                        "actor_user_id",
                        "event_type",
                        "event_metadata",
                        "created_at",
                    },
                ),
                "document_retention_approval_columns": (
                    "document_retention_approvals",
                    {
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
                    },
                ),
                "gap_collaboration_columns": (
                    "content_gaps",
                    {
                        "assigned_to_user_id",
                        "last_activity_at",
                    },
                ),
                "gap_comment_metadata_columns": (
                    "gap_comments",
                    {
                        "project_id",
                        "author_user_id",
                        "body",
                        "event_type",
                        "event_metadata",
                        "created_at",
                    },
                ),
                "seo_intent_columns": (
                    "seo_data",
                    {
                        "serp_features",
                        "related_keywords",
                        "search_intent",
                        "intent_confidence",
                        "intent_signals",
                    },
                ),
                "task_registry_columns": (
                    "task_runs",
                    {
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
                    },
                ),
                "notification_columns": (
                    "notifications",
                    {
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
                    },
                ),
                "audit_event_columns": (
                    "audit_events",
                    {
                        "org_id",
                        "project_id",
                        "actor_user_id",
                        "event_type",
                        "event_metadata",
                        "created_at",
                    },
                ),
                "crawl_run_columns": (
                    "crawl_runs",
                    {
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
                    },
                ),
                "crawl_run_url_columns": (
                    "crawl_run_urls",
                    {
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
                    },
                ),
                "strategy_review_event_columns": (
                    "strategy_recommendation_events",
                    {
                        "project_id",
                        "recommendation_id",
                        "actor_user_id",
                        "event_type",
                        "body",
                        "event_metadata",
                        "created_at",
                    },
                ),
                "strategy_run_audit_columns": (
                    "strategy_runs",
                    {
                        "initiated_by_user_id",
                        "llm_provider",
                        "llm_model",
                        "prompt_version",
                        "input_counts",
                        "source_timestamps",
                        "llm_attempts",
                        "sitemap_comparison_snapshot",
                        "recommendation_count",
                    },
                ),
                "strategy_recommendation_evidence_columns": (
                    "strategy_recommendations",
                    {
                        "strategy_run_id",
                        "evidence_items",
                        "evidence_quality",
                        "reasoning",
                        "status_updated_by_user_id",
                        "status_updated_at",
                    },
                ),
                "strategy_gap_link_columns": (
                    "strategy_recommendation_gap_links",
                    {
                        "project_id",
                        "recommendation_id",
                        "gap_id",
                    },
                ),
            }
            for check_name, (table_name, expected_columns) in column_checks.items():
                column_result = await conn.execute(
                    text("""
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = :table_name
                    """),
                    {"table_name": table_name},
                )
                present_columns = {row[0] for row in await _result_rows(column_result)}
                missing_columns = sorted(expected_columns - present_columns)
                checks[check_name] = _health_check(
                    not missing_columns,
                    "present" if not missing_columns else "missing",
                    detail=(
                        None
                        if not missing_columns
                        else f"public.{table_name} is missing columns: {', '.join(missing_columns)}"
                    ),
                    value={
                        "table": f"public.{table_name}",
                        "columns": sorted(expected_columns),
                        "missing": missing_columns,
                    },
                )

            constraint_checks = {
                "project_member_unique_constraint": "uq_project_members_project_user",
                "crawl_run_url_unique_constraint": "uq_crawl_run_urls_run_url",
                "strategy_gap_link_unique_constraint": "uq_strategy_rec_gap_link",
            }
            for check_name, constraint_name in constraint_checks.items():
                constraint_result = await conn.execute(
                    text("""
                        SELECT EXISTS (
                            SELECT 1
                            FROM pg_constraint c
                            JOIN pg_namespace n ON n.oid = c.connamespace
                            WHERE n.nspname = 'public'
                              AND c.conname = :constraint_name
                        )
                    """),
                    {"constraint_name": constraint_name},
                )
                constraint_ok = bool(await _result_scalar(constraint_result))
                checks[check_name] = _health_check(
                    constraint_ok,
                    "present" if constraint_ok else "missing",
                    detail=None if constraint_ok else f"public constraint {constraint_name} is not present",
                    value={"constraint": constraint_name},
                )

            index_checks = {
                "document_source_unique_page_index": (
                    "ix_document_sources_page_id",
                    {"create unique index", "page_id"},
                ),
                "task_active_resource_unique_index": (
                    "uq_task_runs_active_resource",
                    {
                        "create unique index",
                        "org_id",
                        "project_id",
                        "task_type",
                        "resource_type",
                        "resource_id",
                        "where",
                        "pending",
                        "started",
                        "retry",
                        "project_id is not null",
                        "resource_type is not null",
                        "resource_id is not null",
                    },
                ),
                "usage_org_metric_unique_index": (
                    "uq_usage_org_metric_period",
                    {"create unique index", "org_id", "metric", "period", "where", "project_id is null"},
                ),
                "usage_org_project_metric_unique_index": (
                    "uq_usage_org_project_metric_period",
                    {"create unique index", "org_id", "project_id", "metric", "period", "where", "project_id is not null"},
                ),
                "notification_user_unread_created_index": (
                    "ix_notifications_user_unread_created",
                    {"create index", "user_id", "read_at", "created_at"},
                ),
                "audit_org_created_index": (
                    "ix_audit_events_org_created_at",
                    {"create index", "org_id", "created_at"},
                ),
            }
            for check_name, (index_name, expected_fragments) in index_checks.items():
                index_result = await conn.execute(
                    text("""
                        SELECT indexdef
                        FROM pg_indexes
                        WHERE schemaname = 'public'
                          AND indexname = :index_name
                    """),
                    {"index_name": index_name},
                )
                indexdef = await _result_scalar(index_result)
                normalized_indexdef = str(indexdef or "").replace('"', "").lower()
                missing_fragments = sorted(
                    fragment for fragment in expected_fragments if fragment not in normalized_indexdef
                )
                index_ok = bool(indexdef) and not missing_fragments
                checks[check_name] = _health_check(
                    index_ok,
                    "present" if index_ok else "missing",
                    detail=(
                        None
                        if index_ok
                        else f"public index {index_name} is missing or does not match expected definition"
                    ),
                    value={
                        "index": index_name,
                        "missing_fragments": missing_fragments,
                    },
                )

            checks["vector_embedding_dimension"] = await _vector_embedding_dimension_ready(conn)

            alembic_table = await conn.execute(
                text("SELECT to_regclass('public.alembic_version') IS NOT NULL")
            )
            if bool(await _result_scalar(alembic_table)):
                current_result = await conn.execute(text("SELECT version_num FROM alembic_version"))
                current_versions = sorted(row[0] for row in await _result_rows(current_result))
            else:
                current_versions = []

            expected_heads = sorted(ScriptDirectory.from_config(get_alembic_config()).get_heads())
            migration_ok = bool(current_versions) and set(current_versions) == set(expected_heads)
            checks["migrations"] = _health_check(
                migration_ok,
                "at_head" if migration_ok else "out_of_sync",
                detail=None if migration_ok else "Alembic version does not match repository head",
                value={"current": current_versions, "expected": expected_heads},
            )
    except Exception as exc:  # noqa: BLE001  Health probes must report unavailable services
        checks["database"] = _health_check(False, "unreachable", detail=type(exc).__name__)

    return checks


@app.get("/health/ready")
async def readiness():
    checks = await _database_readiness_checks()
    checks["document_storage"] = await _document_storage_ready()
    checks["redis"] = await _redis_ready()
    checks["rate_limit"] = await _rate_limit_ready()
    critical_checks = [check for check in checks.values() if check.get("critical", True)]
    ok = bool(critical_checks) and all(check["ok"] for check in critical_checks)
    payload = {
        "status": "ok" if ok else "unready",
        "service": "csip",
        "checks": checks,
    }
    return JSONResponse(status_code=200 if ok else 503, content=payload)
