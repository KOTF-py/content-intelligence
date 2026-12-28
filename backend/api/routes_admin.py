"""Admin routes — platform operator dashboard."""

import inspect
import logging
import os
import re
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import require_role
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
    AdminStorageTemporaryCleanupResponse,
)
from billing.deps import get_effective_plan
from billing.usage import get_current_usage
from config import settings
from models.audit import AuditEvent
from models.billing import Subscription, UsageRecord
from models.domain import DocumentSource, Project
from services.audit_events import record_org_audit_event
from services.deployment_preflight import BACKEND_PROFILES, run_deployment_preflight
from services.document_integrity import audit_project_document_sources
from services.generation import active_choice
from storage.document_storage import (
    DocumentStorageError,
    build_project_storage_prefix,
    delete_document_bytes,
    list_project_document_storage_objects,
)
from storage.postgres import get_db
from utils.time import utc_now

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])
_UNSET = object()


class EntitlementUpdateRequest(BaseModel):
    plan: Literal["free", "pro", "enterprise"]
    status: Literal["active", "trialing", "canceled", "past_due"] = "active"
    contract_label: str | None = None
    notes: str | None = None


class ProjectBillingOverrideRequest(BaseModel):
    billing_mode_override: Literal["disabled", "internal_contract", "stripe"] | None = None
    billing_plan_override: Literal["free", "pro", "enterprise"] | None = None
    notes: str | None = None


class StorageOrphanDeleteRequest(BaseModel):
    storage_backend: Literal["filesystem", "s3"]
    storage_key: str = Field(..., min_length=1, max_length=1024)
    storage_bucket: str | None = Field(default=None, max_length=255)


class StorageTemporaryCleanupRequest(BaseModel):
    min_age_seconds: int = Field(default=3600, ge=60, le=604800)
    limit: int = Field(default=50, ge=1, le=200)


def _audit_event_response(event: AuditEvent) -> dict:
    return {
        "id": event.id,
        "org_id": event.org_id,
        "project_id": event.project_id,
        "actor_user_id": event.actor_user_id,
        "event_type": event.event_type,
        "event_metadata": event.event_metadata or {},
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }


def _subscription_billing_snapshot(subscription: Subscription | None) -> dict | None:
    if subscription is None:
        return None
    return {
        "billing_source": subscription.billing_source,
        "plan": subscription.plan,
        "status": subscription.status,
        "contract_label": subscription.contract_label,
        "notes": subscription.notes,
        "stripe_customer_present": bool(subscription.stripe_customer_id),
        "stripe_subscription_present": bool(subscription.stripe_subscription_id),
        "cancel_at_period_end": bool(subscription.cancel_at_period_end),
    }


def _subscription_entitlement_values(subscription: Subscription | None) -> dict | None:
    if subscription is None:
        return None
    return {
        "billing_source": subscription.billing_source,
        "plan": subscription.plan,
        "status": subscription.status,
        "contract_label": subscription.contract_label,
        "notes": subscription.notes,
        "stripe_customer_id": subscription.stripe_customer_id,
        "stripe_subscription_id": subscription.stripe_subscription_id,
        "cancel_at_period_end": bool(subscription.cancel_at_period_end),
    }


def _requested_entitlement_values(body: EntitlementUpdateRequest) -> dict:
    return {
        "billing_source": "internal_contract",
        "plan": body.plan,
        "status": body.status,
        "contract_label": body.contract_label,
        "notes": body.notes,
        "stripe_customer_id": None,
        "stripe_subscription_id": None,
        "cancel_at_period_end": False,
    }


def _organization_entitlement_response(org_id: str, subscription: Subscription) -> dict:
    return {
        "org_id": org_id,
        "plan": subscription.plan,
        "status": subscription.status,
        "billing_source": subscription.billing_source,
        "contract_label": subscription.contract_label,
        "notes": subscription.notes,
    }


def _project_billing_override_snapshot(project: Project) -> dict:
    return {
        "billing_mode_override": project.billing_mode_override,
        "billing_plan_override": project.billing_plan_override,
        "notes": project.billing_override_notes,
        "updated_by_user_id": project.billing_override_updated_by_user_id,
        "updated_at": project.billing_override_updated_at,
    }


def _project_billing_override_values(
    project: Project,
    *,
    billing_mode_override: object = _UNSET,
    billing_plan_override: object = _UNSET,
    notes: object = _UNSET,
) -> dict:
    return {
        "billing_mode_override": (
            project.billing_mode_override
            if billing_mode_override is _UNSET
            else billing_mode_override
        ),
        "billing_plan_override": (
            project.billing_plan_override
            if billing_plan_override is _UNSET
            else billing_plan_override
        ),
        "notes": project.billing_override_notes if notes is _UNSET else notes,
    }


def _project_billing_override_response(project: Project) -> dict:
    return {
        "project_id": project.id,
        "org_id": project.org_id,
        "billing_mode_override": project.billing_mode_override,
        "billing_plan_override": project.billing_plan_override,
        "notes": project.billing_override_notes,
        "updated_by_user_id": project.billing_override_updated_by_user_id,
        "updated_at": (
            project.billing_override_updated_at.isoformat()
            if project.billing_override_updated_at
            else None
        ),
    }


def _validate_project_storage_orphan(project_id: str, body: StorageOrphanDeleteRequest) -> str:
    storage_key = body.storage_key.strip()
    if not storage_key:
        raise HTTPException(400, "Storage key is required")
    if "\x00" in storage_key or storage_key.startswith("/") or ".." in storage_key.split("/"):
        raise HTTPException(400, "Invalid storage key")

    expected_prefix = build_project_storage_prefix(project_id).rstrip("/")
    if not storage_key.startswith(f"{expected_prefix}/"):
        raise HTTPException(400, "Storage key is outside this project's retained-source prefix")
    return storage_key


def _is_temporary_storage_key(storage_key: str) -> bool:
    filename = storage_key.rsplit("/", 1)[-1]
    return filename.startswith(".") and filename.endswith(".tmp")


def _as_naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)

# Admin access is granted to the org matching CSIP_API_TOKEN_ORG_ID (platform operator)
# or when billing is disabled (self-hosted, single-tenant)


def _require_admin(org_id: str):
    if settings.billing_mode not in {"stripe", "internal_contract"}:
        return
    if not settings.api_token_org_id:
        raise HTTPException(403, "Admin access requires CSIP_API_TOKEN_ORG_ID")
    if org_id != settings.api_token_org_id:
        raise HTTPException(403, "Admin access denied")


def _bool_env(value: bool) -> str:
    return "true" if value else "false"


def _presence(value: str | None) -> str:
    return "configured" if value else ""


def _secret_presence(value: str | None) -> str:
    return "configured" if value else ""


def _is_openai_generation_model(model: str) -> bool:
    normalized = model.strip().lower()
    return (
        normalized.startswith(("gpt-", "chatgpt-")) or re.fullmatch(r"o\d(?:[-\w.]*)?", normalized) is not None
    )


def _safe_hostname(raw_url: str) -> str:
    try:
        return urlparse(raw_url).hostname or ""
    except ValueError:
        return ""


def _host_class(raw_url: str) -> str:
    host = _safe_hostname(raw_url)
    if not host:
        return "unknown"
    if host in {"postgres", "redis", "db"}:
        return "compose service"
    if host in {"localhost", "127.0.0.1", "::1"}:
        return "loopback"
    return "external"


def _parse_pgvector_dimension(column_type: str | None) -> int | None:
    if not column_type:
        return None
    match = re.fullmatch(r"vector\((\d+)\)", column_type.strip())
    return int(match.group(1)) if match else None


async def _scalar(result):
    value = result.scalar()
    if inspect.isawaitable(value):
        return await value
    return value


def _runtime_finding(level: str, code: str, message: str, detail: str | None = None) -> dict:
    return {
        "level": level,
        "code": code,
        "message": message,
        "detail": detail,
    }


async def _live_pgvector_posture(db: AsyncSession) -> tuple[list[dict], list[dict]]:
    """Return sanitized live pgvector posture items and runtime findings."""
    try:
        extension_result = await db.execute(
            text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
        )
        extension_value = await _scalar(extension_result)
        if not isinstance(extension_value, bool):
            raise TypeError("pgvector extension probe returned an unexpected value")

        column_result = await db.execute(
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
        column_type = await _scalar(column_result)
    except Exception as exc:  # noqa: BLE001  Report a failed database probe
        return [
            _item(
                "pgvector_runtime",
                "Live pgvector",
                "not checked",
                "warn",
                "Runtime pgvector probe failed; check /health/ready for the full readiness report.",
            )
        ], [
            _runtime_finding(
                "warn",
                "database.pgvector_runtime_unchecked",
                "Could not verify live pgvector posture from the admin endpoint",
                type(exc).__name__,
            )
        ]

    findings: list[dict] = []
    items = [
        _item(
            "pgvector_extension",
            "pgvector extension",
            "installed" if extension_value else "missing",
            "ok" if extension_value else "fail",
            None if extension_value else "Install/enable the PostgreSQL vector extension before indexing RAG content.",
        )
    ]
    if not extension_value:
        findings.append(
            _runtime_finding(
                "fail",
                "database.pgvector_extension",
                "PostgreSQL vector extension is not installed",
            )
        )

    column_text = str(column_type) if column_type else None
    actual_dimension = _parse_pgvector_dimension(column_text)
    expected_dimension = settings.embedding_dimension
    if actual_dimension == expected_dimension:
        items.append(
            _item(
                "vector_embedding_dimension",
                "Embedding dimension",
                f"{actual_dimension} / {expected_dimension}",
                "ok",
                "Live pgvector column matches CSIP_EMBEDDING_DIMENSION.",
            )
        )
    elif actual_dimension is None:
        items.append(
            _item(
                "vector_embedding_dimension",
                "Embedding dimension",
                f"unknown / {expected_dimension}",
                "fail",
                "vector_chunks.embedding is missing or not a constrained pgvector column.",
            )
        )
        findings.append(
            _runtime_finding(
                "fail",
                "database.pgvector_dimension",
                "vector_chunks.embedding is missing or not a constrained pgvector column",
                column_text,
            )
        )
    else:
        items.append(
            _item(
                "vector_embedding_dimension",
                "Embedding dimension",
                f"{actual_dimension} / {expected_dimension}",
                "fail",
                "Live pgvector column dimension does not match CSIP_EMBEDDING_DIMENSION.",
            )
        )
        findings.append(
            _runtime_finding(
                "fail",
                "database.pgvector_dimension",
                "Live pgvector embedding dimension does not match CSIP_EMBEDDING_DIMENSION",
                f"vector_chunks.embedding={column_text}; CSIP_EMBEDDING_DIMENSION={expected_dimension}",
            )
        )

    return items, findings


def _with_runtime_findings(preflight: dict, runtime_findings: list[dict]) -> dict:
    if not runtime_findings:
        return preflight
    findings = [*preflight["findings"], *runtime_findings]
    summary = {
        "fail": sum(1 for item in findings if item["level"] == "fail"),
        "warn": sum(1 for item in findings if item["level"] == "warn"),
        "pass": sum(1 for item in findings if item["level"] == "pass"),
    }
    return {
        **preflight,
        "ok": summary["fail"] == 0,
        "summary": summary,
        "findings": findings,
    }


def _infer_backend_profile() -> str:
    explicit_profile = os.environ.get("CSIP_DEPLOYMENT_PROFILE", "").strip()
    if explicit_profile in BACKEND_PROFILES:
        return explicit_profile
    if settings.debug or settings.local_auth:
        return "local"
    if _host_class(settings.database_url) in {"compose service", "loopback"}:
        return "hetzner"
    return "managed-backend"


def _runtime_preflight_env() -> dict[str, str]:
    """Build a non-secret environment snapshot for deployment preflight."""
    return {
        "CSIP_DEBUG": _bool_env(settings.debug),
        "CSIP_DOCS_ENABLED": _bool_env(settings.docs_enabled),
        "CSIP_ALLOW_ANONYMOUS_AUTH": _bool_env(settings.allow_anonymous_auth),
        "CSIP_CORS_ORIGINS": settings.cors_origins,
        "CSIP_DATABASE_URL": settings.database_url,
        "CSIP_DB_POOL_SIZE": str(settings.db_pool_size),
        "CSIP_DB_MAX_OVERFLOW": str(settings.db_max_overflow),
        "CSIP_DB_POOL_TIMEOUT": str(settings.db_pool_timeout),
        "CSIP_DB_POOL_RECYCLE": str(settings.db_pool_recycle),
        "CSIP_DB_ECHO": _bool_env(settings.db_echo),
        "CSIP_REDIS_URL": settings.redis_url,
        "CSIP_REDIS_PASSWORD": _secret_presence(os.environ.get("CSIP_REDIS_PASSWORD")),
        "CSIP_RATE_LIMIT_ENABLED": _bool_env(settings.rate_limit_enabled),
        "CSIP_RATE_LIMIT_STORAGE_URL": settings.rate_limit_storage_url or "",
        "CSIP_DOCUMENT_STORAGE_BACKEND": settings.document_storage_backend,
        "CSIP_DOCUMENT_STORAGE_PATH": settings.document_storage_path,
        "CSIP_DOCUMENT_STORAGE_S3_BUCKET": _presence(settings.document_storage_s3_bucket),
        "CSIP_DOCUMENT_STORAGE_S3_PREFIX": settings.document_storage_s3_prefix,
        "CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL": settings.document_storage_s3_endpoint_url or "",
        "CSIP_DOCUMENT_STORAGE_S3_REGION": settings.document_storage_s3_region,
        "CSIP_DOCUMENT_STORAGE_S3_ACCESS_KEY_ID": _secret_presence(settings.document_storage_s3_access_key_id),
        "CSIP_DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY": _secret_presence(settings.document_storage_s3_secret_access_key),
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": os.environ.get("CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY", ""),
        "CSIP_OPENAI_API_KEY": _secret_presence(settings.openai_api_key),
        "CSIP_ANTHROPIC_API_KEY": _secret_presence(settings.anthropic_api_key),
        "CSIP_DEFAULT_LLM": settings.default_llm,
        "CSIP_ANTHROPIC_FALLBACK_LLM": settings.anthropic_fallback_llm,
        "CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM": _bool_env(settings.allow_anthropic_fallback_llm),
        "CSIP_ALLOW_ANTHROPIC_ONLY_LLM": _bool_env(settings.allow_anthropic_only_llm),
        "CSIP_LLM_REQUEST_TIMEOUT_SECONDS": str(settings.llm_request_timeout_seconds),
        "CSIP_CLERK_SECRET_KEY": _secret_presence(settings.clerk_secret_key),
        "CSIP_API_TOKEN": _secret_presence(settings.api_token),
        "CSIP_API_TOKEN_ORG_ID": settings.api_token_org_id or "",
        "CSIP_BILLING_MODE": settings.billing_mode,
        "CSIP_STRIPE_SECRET_KEY": _secret_presence(settings.stripe_secret_key),
        "CSIP_STRIPE_WEBHOOK_SECRET": _secret_presence(settings.stripe_webhook_secret),
        "CSIP_STRIPE_PRICE_ID_PRO": _presence(settings.stripe_price_id_pro),
        "CSIP_STRIPE_PRICE_ID_ENTERPRISE": _presence(settings.stripe_price_id_enterprise),
        "CSIP_DATABASE_ENCRYPTION_AT_REST": os.environ.get("CSIP_DATABASE_ENCRYPTION_AT_REST", ""),
        "CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST": os.environ.get("CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST", ""),
        "CSIP_BACKUP_ENCRYPTION_AT_REST": os.environ.get("CSIP_BACKUP_ENCRYPTION_AT_REST", ""),
        "CSIP_DATABASE_RECOVERY_STRATEGY": os.environ.get("CSIP_DATABASE_RECOVERY_STRATEGY", ""),
        "CSIP_BACKUP_S3_BUCKET": _presence(os.environ.get("CSIP_BACKUP_S3_BUCKET")),
        "CSIP_RESTORE_REQUIRE_CHECKSUM": os.environ.get("CSIP_RESTORE_REQUIRE_CHECKSUM", "1"),
        "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVAL_REFERENCE": _bool_env(
            settings.require_retention_override_approval_reference
        ),
        "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVED_REQUEST": _bool_env(
            settings.require_retention_override_approved_request
        ),
    }


def _item(
    key: str,
    label: str,
    value: str,
    status: str,
    detail: str | None = None,
) -> dict[str, str | None]:
    return {
        "key": key,
        "label": label,
        "value": value,
        "status": status,
        "detail": detail,
    }


def _configured_item(
    key: str,
    label: str,
    configured: bool,
    *,
    missing_status: str = "warn",
    detail: str | None = None,
) -> dict[str, str | None]:
    return _item(
        key,
        label,
        "configured" if configured else "not configured",
        "ok" if configured else missing_status,
        detail,
    )


def _auth_mode() -> tuple[str, str]:
    if settings.local_auth:
        return "built-in accounts", "ok"
    if settings.allow_anonymous_auth:
        return "anonymous", "warn"
    if settings.clerk_secret_key:
        return "Clerk", "ok"
    if settings.api_token:
        return "scoped API token", "ok"
    return "not configured", "warn"


def _billing_redirect_origin_item(
    profile: str,
    finding_codes: set[str],
) -> dict[str, str | None]:
    if not settings.billing_enabled:
        return _item(
            "billing_redirect_origins",
            "Stripe redirect origins",
            "not required",
            "ok",
            "Only required when Stripe billing mode is enabled.",
        )
    if profile == "local":
        return _item(
            "billing_redirect_origins",
            "Stripe redirect origins",
            "local allowed",
            "info",
            "Production Stripe deployments require a public HTTPS frontend origin.",
        )
    if "billing.redirect_origins" in finding_codes:
        return _item(
            "billing_redirect_origins",
            "Stripe redirect origins",
            "missing",
            "fail",
            "Add the live public HTTPS frontend origin to CSIP_CORS_ORIGINS.",
        )
    return _item(
        "billing_redirect_origins",
        "Stripe redirect origins",
        "configured",
        "ok",
        "Checkout and portal redirects are restricted to configured frontend origins.",
    )


def _deployment_posture_sections(
    profile: str,
    findings: list[dict] | None = None,
    *,
    live_pgvector_items: list[dict] | None = None,
) -> list[dict]:
    auth_value, auth_status = _auth_mode()
    production_profile = profile != "local"
    finding_codes = {str(item.get("code")) for item in (findings or [])}
    restore_checksum_required = os.environ.get("CSIP_RESTORE_REQUIRE_CHECKSUM", "1").lower() not in {
        "0",
        "false",
        "no",
        "off",
    }
    database_encryption = os.environ.get("CSIP_DATABASE_ENCRYPTION_AT_REST", "").strip()
    document_encryption = os.environ.get("CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST", "").strip()
    backup_encryption = os.environ.get("CSIP_BACKUP_ENCRYPTION_AT_REST", "").strip()
    database_recovery_strategy = os.environ.get("CSIP_DATABASE_RECOVERY_STRATEGY", "").strip()
    document_recovery_strategy = os.environ.get("CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY", "").strip()
    document_recovery_required = settings.document_storage_backend in {"filesystem", "s3"}
    document_recovery_value = document_recovery_strategy or (
        "not declared" if document_recovery_required else "database recovery"
    )
    document_recovery_status = (
        "fail"
        if "storage.document_recovery_strategy" in finding_codes
        else "ok"
        if document_recovery_strategy or not document_recovery_required
        else "fail"
        if production_profile
        else "info"
    )
    openai_primary = _is_openai_generation_model(settings.default_llm)
    anthropic_only_drill = bool(settings.allow_anthropic_only_llm)
    anthropic_fallback_enabled = bool(settings.allow_anthropic_fallback_llm)
    primary_model_status = (
        "ok"
        if openai_primary
        else "fail"
        if production_profile and not anthropic_only_drill
        else "warn"
    )
    primary_model_detail = None
    if not openai_primary:
        primary_model_detail = (
            "Explicit Anthropic-only drill is enabled; keep this off for normal GPT-first deployments."
            if anthropic_only_drill
            else "GPT/OpenAI-first strategy generation is expected."
        )
    llm_timeout = settings.llm_request_timeout_seconds
    llm_timeout_status = "ok" if llm_timeout >= 1 else "fail" if production_profile else "warn"
    llm_timeout_detail = None
    if llm_timeout < 1:
        llm_timeout_detail = "Production preflight requires at least 1 second."
    rate_limit_storage = (
        "disabled"
        if not settings.rate_limit_enabled
        else "shared"
        if settings.rate_limit_storage_url
        else "process-local"
    )

    return [
        {
            "key": "runtime",
            "label": "Runtime",
            "items": [
                _item("profile", "Profile", profile, "info"),
                _item(
                    "debug",
                    "Debug",
                    "enabled" if settings.debug else "disabled",
                    "info" if profile == "local" and settings.debug else "fail" if production_profile and settings.debug else "ok",
                ),
                _item(
                    "docs",
                    "API docs",
                    "enabled" if settings.docs_enabled else "disabled",
                    "fail" if production_profile and settings.docs_enabled else "ok",
                ),
                _item("auth", "Auth", auth_value, "fail" if production_profile and auth_status != "ok" else auth_status),
            ],
        },
        {
            "key": "data",
            "label": "Data Durability",
            "items": [
                _item("vectors", "Vector store", "PostgreSQL pgvector", "ok"),
                *(live_pgvector_items or []),
                _item("database_host", "Database host", _host_class(settings.database_url), "ok"),
                _item(
                    "database_pool",
                    "Database pool",
                    f"{settings.db_pool_size + settings.db_max_overflow} app-side connections",
                    "warn" if profile == "managed-backend" and settings.db_pool_size + settings.db_max_overflow > 20 else "ok",
                ),
                _item("retained_sources", "Retained sources", settings.document_storage_backend, "ok"),
                _item(
                    "database_recovery_strategy",
                    "Database recovery",
                    database_recovery_strategy or "not declared",
                    "ok" if database_recovery_strategy else "fail" if production_profile else "info",
                    "Declare snapshots, WAL archiving, or PITR for PostgreSQL and pgvector recovery.",
                ),
                _item(
                    "document_recovery_strategy",
                    "Document recovery",
                    document_recovery_value,
                    document_recovery_status,
                    "Declare the retained-source restore boundary for filesystem or S3 storage.",
                ),
                _configured_item(
                    "remote_backup",
                    "Remote backup",
                    bool(os.environ.get("CSIP_BACKUP_S3_BUCKET")),
                    missing_status="warn",
                ),
                _item(
                    "restore_checksum",
                    "Restore checksum",
                    "required" if restore_checksum_required else "bypassed",
                    "ok" if restore_checksum_required else "fail",
                ),
            ],
        },
        {
            "key": "ai",
            "label": "AI Providers",
            "items": [
                _item(
                    "default_llm",
                    "Primary model",
                    settings.default_llm,
                    primary_model_status,
                    primary_model_detail,
                ),
                _configured_item(
                    "openai",
                    "OpenAI",
                    bool(settings.openai_api_key),
                    missing_status="fail" if production_profile and not anthropic_only_drill else "warn",
                ),
                _item(
                    "anthropic_fallback",
                    "Anthropic fallback",
                    "enabled" if anthropic_fallback_enabled else "disabled",
                    "warn" if anthropic_fallback_enabled and production_profile else "info",
                    "Explicit non-GPT fallback is enabled; keep disabled for normal GPT-first deployments."
                    if anthropic_fallback_enabled
                    else None,
                ),
                _item(
                    "llm_timeout",
                    "LLM timeout",
                    f"{llm_timeout:g}s",
                    llm_timeout_status,
                    llm_timeout_detail,
                ),
                _configured_item("anthropic", "Anthropic key", bool(settings.anthropic_api_key), missing_status="info"),
            ],
        },
        {
            "key": "security",
            "label": "Security And Resilience",
            "items": [
                _item("redis", "Redis", "configured" if settings.redis_url else "not configured", "ok" if settings.redis_url else "warn"),
                _item(
                    "rate_limit",
                    "Rate limit storage",
                    rate_limit_storage,
                    "ok" if rate_limit_storage == "shared" or not production_profile else "fail",
                ),
                _item(
                    "database_encryption",
                    "Database encryption",
                    database_encryption or "not declared",
                    "ok" if database_encryption else "fail" if production_profile else "info",
                ),
                _item(
                    "document_encryption",
                    "Document encryption",
                    document_encryption or "not declared",
                    "ok" if document_encryption else "fail" if production_profile else "info",
                ),
                _item(
                    "backup_encryption",
                    "Backup encryption",
                    backup_encryption or "not declared",
                    "ok" if backup_encryption else "fail" if production_profile else "info",
                ),
                _item(
                    "retention_override_approval",
                    "Retention override approval",
                    "approved request required"
                    if settings.require_retention_override_approved_request
                    else "reference required"
                    if settings.require_retention_override_approval_reference
                    else "optional",
                    "ok"
                    if settings.require_retention_override_approved_request
                    else "warn"
                    if production_profile
                    else "info",
                    "Regulated deployments can require peer-approved retention override requests.",
                ),
            ],
        },
        {
            "key": "billing",
            "label": "Billing",
            "items": [
                _item("mode", "Mode", settings.billing_mode.replace("_", " "), "ok"),
                _item(
                    "payment_gateway",
                    "Payment gateway",
                    "enabled" if settings.billing_enabled else "disabled",
                    "ok",
                    "Stripe is only active when billing mode is stripe.",
                ),
                _billing_redirect_origin_item(profile, finding_codes),
                _item("quota_enforcement", "Quota enforcement", "enabled" if settings.quota_enforced else "disabled", "ok"),
            ],
        },
    ]


@router.get("/deployment-posture", response_model=AdminDeploymentPostureResponse)
async def deployment_posture(
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Sanitized deployment and durability posture for platform operators."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    profile = _infer_backend_profile()
    live_pgvector_items, runtime_findings = await _live_pgvector_posture(db)
    preflight = run_deployment_preflight(_runtime_preflight_env(), profile=profile)
    preflight = _with_runtime_findings(preflight, runtime_findings)
    sections = _deployment_posture_sections(
        profile, preflight["findings"], live_pgvector_items=live_pgvector_items
    )
    if settings.local_auth:
        choice = await active_choice(db)
        if choice != "cloud":
            ai = next(section for section in sections if section["key"] == "ai")
            ai["items"] = [
                _item("default_llm", "Generation", "Off" if choice == "off" else f"Ollama · {choice[7:]}", "info"),
                _item("cloud", "Cloud generation", "Disabled", "info"),
            ]
    return {
        "profile": profile,
        "ok": preflight["ok"],
        "summary": preflight["summary"],
        "sections": sections,
        "findings": preflight["findings"],
    }


@router.get("/overview", response_model=AdminOverviewResponse)
async def admin_overview(
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Platform-wide statistics for operators."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    total_orgs = (await db.execute(
        select(func.count(func.distinct(Project.org_id)))
    )).scalar() or 0

    total_projects = (await db.execute(select(func.count()).select_from(Project))).scalar() or 0

    plan_breakdown = {}
    if settings.quota_enforced:
        result = await db.execute(
            select(Subscription.plan, func.count()).group_by(Subscription.plan)
        )
        plan_breakdown = {row[0]: row[1] for row in result.all()}

    return {
        "total_organizations": total_orgs,
        "total_projects": total_projects,
        "plan_breakdown": plan_breakdown,
    }


@router.get("/organizations", response_model=AdminOrganizationsResponse)
async def list_organizations(
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """List all organizations with project counts and plan info."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    result = await db.execute(
        select(
            Project.org_id,
            func.count(Project.id).label("project_count"),
            func.min(Project.created_at).label("first_project"),
        )
        .group_by(Project.org_id)
        .order_by(func.count(Project.id).desc())
    )
    orgs = []
    for row in result.all():
        sub = None
        if settings.quota_enforced:
            sub_r = await db.execute(
                select(Subscription).where(Subscription.org_id == row.org_id)
            )
            sub_obj = sub_r.scalar_one_or_none()
            if sub_obj:
                sub = {
                    "plan": sub_obj.plan,
                    "status": sub_obj.status,
                    "billing_source": sub_obj.billing_source,
                    "contract_label": sub_obj.contract_label,
                    "notes": sub_obj.notes,
                }

        orgs.append({
            "org_id": row.org_id,
            "project_count": row.project_count,
            "first_project": row.first_project.isoformat() if row.first_project else None,
            "subscription": sub,
        })

    return {"organizations": orgs, "can_edit_entitlements": settings.billing_mode == "internal_contract"}


@router.get("/projects", response_model=AdminProjectsResponse)
async def list_admin_projects(
    org_id_filter: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """List projects with effective billing state and project-scoped usage."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    query = select(Project).order_by(Project.created_at.desc()).limit(limit)
    if org_id_filter:
        query = query.where(Project.org_id == org_id_filter)
    result = await db.execute(query)

    projects = []
    for project in result.scalars().all():
        plan = await get_effective_plan(db, project.org_id, project_id=project.id)
        projects.append({
            "id": project.id,
            "name": project.name,
            "org_id": project.org_id,
            "created_at": project.created_at.isoformat() if project.created_at else None,
            "billing_mode": plan["billing_mode"],
            "configured_billing_mode": settings.billing_mode,
            "billing_scope": plan["billing_scope"],
            "payment_gateway_enabled": plan["payment_gateway_enabled"],
            "plan": plan["plan"],
            "billing_mode_override": project.billing_mode_override,
            "billing_plan_override": project.billing_plan_override,
            "billing_override_notes": project.billing_override_notes,
            "billing_override_updated_by_user_id": project.billing_override_updated_by_user_id,
            "billing_override_updated_at": (
                project.billing_override_updated_at.isoformat()
                if project.billing_override_updated_at
                else None
            ),
            "usage": {
                "api_calls_today": await get_current_usage(
                    db,
                    project.org_id,
                    "api_calls_per_day",
                    project_id=project.id,
                ),
                "pages_this_month": await get_current_usage(
                    db,
                    project.org_id,
                    "pages_per_month",
                    project_id=project.id,
                ),
            },
        })

    return {"projects": projects}


@router.get("/audit-events", response_model=AdminAuditEventListResponse)
async def list_audit_events(
    org_id_filter: str | None = None,
    project_id: str | None = None,
    event_type: str | None = None,
    actor_user_id: str | None = None,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """List durable organization audit events, including deleted project events."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    filters = []
    if org_id_filter:
        filters.append(AuditEvent.org_id == org_id_filter)
    if project_id:
        filters.append(AuditEvent.project_id == project_id)
    if event_type:
        filters.append(AuditEvent.event_type == event_type)
    if actor_user_id:
        filters.append(AuditEvent.actor_user_id == actor_user_id)

    total_query = select(func.count()).select_from(AuditEvent)
    page_query = select(AuditEvent).order_by(AuditEvent.created_at.desc().nullslast())
    if filters:
        total_query = total_query.where(*filters)
        page_query = page_query.where(*filters)

    total_result = await db.execute(total_query)
    total = int(total_result.scalar() or 0)
    result = await db.execute(page_query.offset(skip).limit(limit))
    return {
        "events": [_audit_event_response(event) for event in result.scalars().all()],
        "total": total,
    }


@router.get("/projects/{project_id}/usage", response_model=AdminProjectUsageResponse)
async def project_usage_detail(
    project_id: str,
    limit: int = Query(24, ge=1, le=100),
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Project-scoped usage rows for platform operator drill-downs."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    project_result = await db.execute(select(Project).where(Project.id == project_id))
    project = project_result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")

    usage_result = await db.execute(
        select(UsageRecord)
        .where(
            UsageRecord.org_id == project.org_id,
            UsageRecord.project_id == project.id,
        )
        .order_by(UsageRecord.period.desc(), UsageRecord.metric.asc())
        .limit(limit)
    )
    records = usage_result.scalars().all()

    totals_by_metric = {}
    rows = []
    for record in records:
        totals_by_metric[record.metric] = totals_by_metric.get(record.metric, 0) + record.count
        rows.append({
            "metric": record.metric,
            "period": record.period,
            "count": record.count,
            "updated_at": record.updated_at.isoformat() if record.updated_at else None,
        })

    return {
        "project_id": project.id,
        "project_name": project.name,
        "org_id": project.org_id,
        "limit": limit,
        "usage": rows,
        "totals_by_metric": totals_by_metric,
    }


@router.get(
    "/projects/{project_id}/documents/integrity",
    response_model=AdminProjectDocumentIntegrityResponse,
)
async def project_document_source_integrity(
    project_id: str,
    limit: int = Query(100, ge=1, le=500),
    include_ok: bool = False,
    include_orphans: bool = False,
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Verify retained RAG source bytes for one project."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    project_result = await db.execute(select(Project).where(Project.id == project_id))
    project = project_result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")

    report = await audit_project_document_sources(
        db,
        project_id=project.id,
        org_id=project.org_id,
        limit=limit,
        include_ok=include_ok,
        include_orphans=include_orphans,
    )
    return {
        **report,
        "project_name": project.name,
        "org_id": project.org_id,
        "healthy": report["summary"]["failed"] == 0,
    }


@router.post(
    "/projects/{project_id}/documents/storage-orphans/delete",
    response_model=AdminStorageOrphanDeleteResponse,
)
async def delete_project_document_storage_orphan(
    project_id: str,
    body: StorageOrphanDeleteRequest,
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Delete one unreferenced external retained-source object for a project."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    project_result = await db.execute(select(Project).where(Project.id == project_id))
    project = project_result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")

    storage_key = _validate_project_storage_orphan(project.id, body)
    if _is_temporary_storage_key(storage_key):
        raise HTTPException(
            400,
            "Temporary storage remnants must be cleaned through the temporary orphan cleanup endpoint",
        )

    referenced_result = await db.execute(
        select(DocumentSource.id)
        .where(DocumentSource.storage_key == storage_key)
        .limit(1)
    )
    referenced_source_id = referenced_result.scalar_one_or_none()
    if referenced_source_id:
        raise HTTPException(409, "Storage object is still referenced by a document source")

    metadata = {
        "project_name": project.name,
        "storage_backend": body.storage_backend,
        "storage_bucket": body.storage_bucket,
        "storage_key": storage_key,
        "reason": "document_storage_orphan_cleanup",
    }
    started_event = record_org_audit_event(
        db,
        org_id=project.org_id,
        project_id=project.id,
        actor_user_id=actor["user_id"],
        event_type="document_storage_orphan_delete_started",
        metadata=metadata,
    )
    await db.commit()

    snapshot = SimpleNamespace(
        storage_backend=body.storage_backend,
        storage_bucket=body.storage_bucket,
        storage_key=storage_key,
    )
    try:
        source_storage_deleted = await delete_document_bytes(snapshot)
    except DocumentStorageError as exc:
        record_org_audit_event(
            db,
            org_id=project.org_id,
            project_id=project.id,
            actor_user_id=actor["user_id"],
            event_type="document_storage_orphan_delete_failed",
            metadata={
                **metadata,
                "started_event_id": started_event.id,
                "error": str(exc),
            },
        )
        await db.commit()
        raise HTTPException(503, str(exc)) from exc

    cleanup_event = record_org_audit_event(
        db,
        org_id=project.org_id,
        project_id=project.id,
        actor_user_id=actor["user_id"],
        event_type="document_storage_orphan_delete",
        metadata={
            **metadata,
            "started_event_id": started_event.id,
            "source_storage_deleted": source_storage_deleted,
        },
    )
    await db.commit()
    return {
        "project_id": project.id,
        "org_id": project.org_id,
        "storage_backend": body.storage_backend,
        "storage_bucket": body.storage_bucket,
        "storage_key": storage_key,
        "source_storage_deleted": source_storage_deleted,
        "audit_event_id": cleanup_event.id,
    }


@router.post(
    "/projects/{project_id}/documents/storage-temporary-orphans/cleanup",
    response_model=AdminStorageTemporaryCleanupResponse,
)
async def cleanup_project_document_storage_temporary_orphans(
    project_id: str,
    body: StorageTemporaryCleanupRequest,
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Delete stale unreferenced temporary retained-source files for a project."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    project_result = await db.execute(select(Project).where(Project.id == project_id))
    project = project_result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")

    referenced_result = await db.execute(
        select(DocumentSource.storage_key).where(
            DocumentSource.project_id == project.id,
            DocumentSource.storage_backend != "postgres",
            DocumentSource.storage_key.is_not(None),
        )
    )
    referenced_keys = {
        storage_key
        for storage_key in referenced_result.scalars().all()
        if storage_key
    }

    try:
        storage_objects = await list_project_document_storage_objects(project.id)
    except DocumentStorageError as exc:
        raise HTTPException(503, str(exc)) from exc

    cutoff = utc_now() - timedelta(seconds=body.min_age_seconds)
    skipped_recent_keys: list[str] = []
    skipped_referenced_keys: list[str] = []
    eligible_objects = []
    for item in storage_objects:
        storage_key = item.storage_key
        if not _is_temporary_storage_key(storage_key):
            continue
        if storage_key in referenced_keys:
            skipped_referenced_keys.append(storage_key)
            continue
        last_modified = _as_naive_utc(item.last_modified)
        if last_modified is None or last_modified > cutoff:
            skipped_recent_keys.append(storage_key)
            continue
        eligible_objects.append(item)

    selected_objects = eligible_objects[:body.limit]
    metadata = {
        "project_name": project.name,
        "storage_backend": settings.document_storage_backend,
        "reason": "document_storage_temporary_orphan_cleanup",
        "min_age_seconds": body.min_age_seconds,
        "limit": body.limit,
        "scanned": len(storage_objects),
        "eligible": len(eligible_objects),
        "selected": len(selected_objects),
        "skipped_recent": len(skipped_recent_keys),
        "skipped_referenced": len(skipped_referenced_keys),
        "selected_keys": [item.storage_key for item in selected_objects],
    }
    started_event = record_org_audit_event(
        db,
        org_id=project.org_id,
        project_id=project.id,
        actor_user_id=actor["user_id"],
        event_type="document_storage_temporary_orphan_cleanup_started",
        metadata=metadata,
    )
    await db.commit()

    deleted_keys: list[str] = []
    already_missing_keys: list[str] = []
    errors: list[dict] = []
    for item in selected_objects:
        recheck_result = await db.execute(
            select(DocumentSource.id)
            .where(DocumentSource.storage_key == item.storage_key)
            .limit(1)
        )
        if recheck_result.scalar_one_or_none():
            skipped_referenced_keys.append(item.storage_key)
            continue

        snapshot = SimpleNamespace(
            storage_backend=item.storage_backend,
            storage_bucket=item.storage_bucket,
            storage_key=item.storage_key,
        )
        try:
            source_storage_deleted = await delete_document_bytes(snapshot)
        except DocumentStorageError as exc:
            errors.append({"storage_key": item.storage_key, "error": str(exc)})
            continue
        if source_storage_deleted:
            deleted_keys.append(item.storage_key)
        else:
            already_missing_keys.append(item.storage_key)

    cleanup_event = record_org_audit_event(
        db,
        org_id=project.org_id,
        project_id=project.id,
        actor_user_id=actor["user_id"],
        event_type="document_storage_temporary_orphan_cleanup",
        metadata={
            **metadata,
            "started_event_id": started_event.id,
            "deleted": len(deleted_keys),
            "already_missing": len(already_missing_keys),
            "failed": len(errors),
            "skipped_referenced": len(skipped_referenced_keys),
            "deleted_keys": deleted_keys,
            "already_missing_keys": already_missing_keys,
            "skipped_referenced_keys": skipped_referenced_keys,
            "errors": errors,
        },
    )
    await db.commit()
    return {
        "project_id": project.id,
        "org_id": project.org_id,
        "storage_backend": settings.document_storage_backend,
        "min_age_seconds": body.min_age_seconds,
        "limit": body.limit,
        "scanned": len(storage_objects),
        "eligible": len(eligible_objects),
        "deleted": len(deleted_keys),
        "already_missing": len(already_missing_keys),
        "skipped_recent": len(skipped_recent_keys),
        "skipped_referenced": len(skipped_referenced_keys),
        "failed": len(errors),
        "deleted_keys": deleted_keys,
        "already_missing_keys": already_missing_keys,
        "skipped_recent_keys": skipped_recent_keys,
        "skipped_referenced_keys": skipped_referenced_keys,
        "errors": errors,
        "audit_event_id": cleanup_event.id,
    }


@router.patch(
    "/organizations/{target_org_id}/entitlement",
    response_model=AdminOrganizationEntitlementResponse,
)
async def update_org_entitlement(
    target_org_id: str,
    body: EntitlementUpdateRequest,
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Set an internal-contract entitlement for an organization without Stripe."""
    org_id = actor["org_id"]
    _require_admin(org_id)
    if settings.billing_mode != "internal_contract":
        raise HTTPException(400, "Internal contract billing mode is not enabled")

    result = await db.execute(select(Subscription).where(Subscription.org_id == target_org_id))
    subscription = result.scalar_one_or_none()
    previous = _subscription_billing_snapshot(subscription)
    requested = _requested_entitlement_values(body)
    if _subscription_entitlement_values(subscription) == requested:
        return _organization_entitlement_response(target_org_id, subscription)

    if not subscription:
        subscription = Subscription(org_id=target_org_id, billing_source="internal_contract")
        db.add(subscription)

    subscription.billing_source = requested["billing_source"]
    subscription.plan = requested["plan"]
    subscription.status = requested["status"]
    subscription.contract_label = requested["contract_label"]
    subscription.notes = requested["notes"]
    subscription.stripe_customer_id = requested["stripe_customer_id"]
    subscription.stripe_subscription_id = requested["stripe_subscription_id"]
    subscription.cancel_at_period_end = requested["cancel_at_period_end"]
    subscription.updated_at = utc_now()
    record_org_audit_event(
        db,
        org_id=target_org_id,
        actor_user_id=actor["user_id"],
        event_type="organization_entitlement_updated",
        metadata={
            "target_org_id": target_org_id,
            "actor_org_id": org_id,
            "previous": previous,
            "current": _subscription_billing_snapshot(subscription),
        },
    )
    await db.commit()

    return _organization_entitlement_response(target_org_id, subscription)


@router.patch(
    "/projects/{project_id}/billing-override",
    response_model=AdminProjectBillingOverrideResponse,
)
async def update_project_billing_override(
    project_id: str,
    body: ProjectBillingOverrideRequest,
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Set or clear a project-level billing override."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")

    previous = _project_billing_override_snapshot(project)
    current_values = _project_billing_override_values(project)
    next_mode = project.billing_mode_override
    next_plan = project.billing_plan_override
    next_notes = project.billing_override_notes
    if "billing_mode_override" in body.model_fields_set:
        next_mode = body.billing_mode_override
        if body.billing_mode_override is None:
            next_plan = None
    if "billing_plan_override" in body.model_fields_set:
        next_plan = body.billing_plan_override
    if "notes" in body.model_fields_set:
        next_notes = body.notes

    if next_mode == "disabled":
        next_plan = None
    elif next_mode is None and next_plan is not None:
        raise HTTPException(400, "Project billing plan override requires a billing mode override")
    elif next_mode == "stripe" and settings.billing_mode != "stripe":
        raise HTTPException(400, "Project Stripe override requires CSIP_BILLING_MODE=stripe")

    next_values = _project_billing_override_values(
        project,
        billing_mode_override=next_mode,
        billing_plan_override=next_plan,
        notes=next_notes,
    )
    if current_values == next_values:
        return _project_billing_override_response(project)

    project.billing_mode_override = next_mode
    project.billing_plan_override = next_plan
    project.billing_override_notes = next_notes
    project.billing_override_updated_by_user_id = actor["user_id"]
    project.billing_override_updated_at = utc_now()
    record_org_audit_event(
        db,
        org_id=project.org_id,
        project_id=project.id,
        actor_user_id=actor["user_id"],
        event_type="project_billing_override_updated",
        metadata={
            "project_name": project.name,
            "actor_org_id": org_id,
            "previous": previous,
            "current": _project_billing_override_snapshot(project),
        },
    )
    await db.commit()
    await db.refresh(project)

    return _project_billing_override_response(project)


@router.get("/usage", response_model=AdminPlatformUsageResponse)
async def platform_usage(
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Aggregated usage across all orgs for current period."""
    org_id = actor["org_id"]
    _require_admin(org_id)

    current_month = date.today().strftime("%Y-%m")
    current_day = date.today().isoformat()

    result = await db.execute(
        select(
            UsageRecord.metric,
            func.sum(UsageRecord.count).label("total"),
        )
        .where(UsageRecord.period.in_([current_month, current_day]))
        .group_by(UsageRecord.metric)
    )

    usage = {row.metric: row.total for row in result.all()}
    return {
        "period_month": current_month,
        "period_day": current_day,
        "metrics": usage,
    }
