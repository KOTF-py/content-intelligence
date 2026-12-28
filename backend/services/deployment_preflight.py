"""Deployment profile preflight checks.

These checks are intentionally environment-only. They do not connect to
PostgreSQL, Redis, object storage, or third-party APIs; runtime reachability is
covered by /health/ready and the production smoke-test scripts.
"""

from __future__ import annotations

import math
import re
import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from ipaddress import ip_address
from urllib.parse import urlparse

BACKEND_PROFILES = {"hetzner", "managed-backend"}
PROFILES = {"local", "hetzner", "managed-backend", "vercel-frontend"}
MIN_BACKEND_PYTHON = (3, 11)
DATABASE_ENCRYPTION_AT_REST = {
    "cloud-volume",
    "host-disk",
    "host-volume",
    "luks",
    "managed-provider",
    "provider-managed",
    "zfs-native",
}
HOST_VOLUME_ENCRYPTION_AT_REST = {
    "cloud-volume",
    "host-disk",
    "host-volume",
    "luks",
    "zfs-native",
}
MANAGED_ENCRYPTION_AT_REST = {"managed-provider", "provider-managed"}
OBJECT_STORAGE_ENCRYPTION_AT_REST = {
    "bucket-sse",
    "customer-managed-key",
    "managed-provider",
    "provider-managed",
    "s3-sse",
}
POSTGRES_DOCUMENT_ENCRYPTION_AT_REST = {"database"} | DATABASE_ENCRYPTION_AT_REST
BACKUP_ENCRYPTION_AT_REST = HOST_VOLUME_ENCRYPTION_AT_REST | OBJECT_STORAGE_ENCRYPTION_AT_REST
DATABASE_RECOVERY_STRATEGIES = {
    "managed-pitr",
    "pitr",
    "provider-snapshots",
    "scheduled-backups",
    "volume-snapshots",
    "wal-archiving",
}
FILESYSTEM_DOCUMENT_DURABILITY = {
    "cloud-volume",
    "docker-volume",
    "host-bind-mount",
    "kubernetes-persistent-volume",
    "network-volume",
}
DOCUMENT_STORAGE_RECOVERY_STRATEGIES = {
    "postgres": {
        "database-backup",
        "database-pitr",
        "database-provider-snapshots",
        "database-recovery",
    },
    "filesystem": {
        "paired-document-archive",
    },
    "s3": {
        "bucket-replication",
        "bucket-versioning",
        "object-lock",
        "provider-managed-recovery",
        "provider-snapshots",
    },
}
MANAGED_DATABASE_RECOVERY_STRATEGIES = {
    "managed-pitr",
    "pitr",
    "provider-snapshots",
    "wal-archiving",
}
EPHEMERAL_FILESYSTEM_PREFIXES = (
    "/dev/shm",
    "/run",
    "/tmp",
    "/var/tmp",
)
DOCKER_DURATION_SECONDS = {
    "ns": 0.000000001,
    "us": 0.000001,
    "µs": 0.000001,
    "ms": 0.001,
    "s": 1,
    "m": 60,
    "h": 60 * 60,
}
DOCKER_DURATION_PART_RE = re.compile(r"(\d+(?:\.\d+)?)(ns|us|µs|ms|s|m|h)")
DOCUMENT_STORAGE_PREFIX_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.=-]{0,127}$")
VERCEL_BACKEND_RUNTIME_ENV = {
    "CSIP_BACKUP_INTERVAL_SECONDS",
    "CSIP_BACKUP_ENCRYPTION_AT_REST",
    "CSIP_BACKUP_RETAIN_DAYS",
    "CSIP_BACKUP_S3_BUCKET",
    "CSIP_BACKUP_S3_ENDPOINT",
    "CSIP_BILLING_MODE",
    "CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM",
    "CSIP_ALLOW_ANTHROPIC_ONLY_LLM",
    "CSIP_ANTHROPIC_FALLBACK_LLM",
    "CSIP_ANONYMOUS_ROLE",
    "CSIP_API_TOKEN_ROLE",
    "CSIP_CRAWL_ALLOWED_PORTS",
    "CSIP_CRAWL_DELAY_SECONDS",
    "CSIP_CRAWL_RUN_STALE_AFTER_MINUTES",
    "CSIP_DATABASE_ENCRYPTION_AT_REST",
    "CSIP_DATABASE_RECOVERY_STRATEGY",
    "CSIP_DATABASE_URL",
    "CSIP_DB_ECHO",
    "CSIP_DB_MAX_OVERFLOW",
    "CSIP_DB_POOL_RECYCLE",
    "CSIP_DB_POOL_SIZE",
    "CSIP_DB_POOL_TIMEOUT",
    "CSIP_DOCUMENT_STORAGE_BACKEND",
    "CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST",
    "CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY",
    "CSIP_DOCUMENT_STORAGE_PATH",
    "CSIP_DOCUMENT_STORAGE_S3_BUCKET",
    "CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL",
    "CSIP_DOCUMENT_STORAGE_S3_PREFIX",
    "CSIP_DOCUMENT_STORAGE_S3_REGION",
    "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY",
    "CSIP_DEFAULT_AUTH_ROLE",
    "CSIP_DEFAULT_LLM",
    "CSIP_EMBEDDING_BATCH_SIZE",
    "CSIP_EMBEDDING_DIMENSION",
    "CSIP_EMBEDDING_MODEL",
    "CSIP_LLM_REQUEST_TIMEOUT_SECONDS",
    "CSIP_INTERNAL_CONTRACT_DEFAULT_PLAN",
    "CSIP_LOG_FORMAT",
    "CSIP_LOG_LEVEL",
    "CSIP_COVERAGE_MISSING_THRESHOLD",
    "CSIP_COVERAGE_SEARCH_RESULTS",
    "CSIP_COVERAGE_SHALLOW_THRESHOLD",
    "CSIP_COVERAGE_STALE_FRESHNESS_THRESHOLD",
    "CSIP_MAX_UPLOAD_BYTES",
    "CSIP_MAX_COMPETITOR_CONTENT_CHARS",
    "CSIP_MAX_CRAWL_CONTENT_CHARS",
    "CSIP_MAX_PAGES_PER_CRAWL",
    "CSIP_MAX_ROBOTS_TXT_BYTES",
    "CSIP_MAX_SITEMAP_BYTES",
    "CSIP_MAX_SITEMAP_FETCHES_PER_CRAWL",
    "CSIP_MAX_SITEMAP_INDEX_CHILDREN",
    "CSIP_ONTOLOGY_MAX_CHILDREN_PER_NODE",
    "CSIP_ONTOLOGY_MAX_DEPTH",
    "CSIP_ONTOLOGY_MAX_NODES",
    "CSIP_PDF_OCR_DPI",
    "CSIP_PDF_OCR_ENABLED",
    "CSIP_PDF_OCR_LANGUAGE",
    "CSIP_PDF_OCR_MAX_PAGES",
    "CSIP_RAG_BM25_CACHE_MAX_ENTRIES",
    "CSIP_RAG_BM25_CACHE_TTL_SECONDS",
    "CSIP_RAG_CHUNK_MAX_CHARS",
    "CSIP_RAG_CHUNK_OVERLAP_CHARS",
    "CSIP_RAG_CONTEXT_FALLBACK_RESULTS",
    "CSIP_RAG_CONTEXT_MIN_RELEVANCE",
    "CSIP_RAG_QUERY_MAX_SUBQUERIES",
    "CSIP_RAG_RRF_K",
    "CSIP_RAG_SEARCH_OVERSAMPLE_FACTOR",
    "CSIP_RATE_LIMIT_ENABLED",
    "CSIP_RATE_LIMIT_KEY_PREFIX",
    "CSIP_RATE_LIMIT_STORAGE_URL",
    "CSIP_REDIS_URL",
    "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVAL_REFERENCE",
    "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVED_REQUEST",
    "CSIP_RESTORE_BACKUP_FILE",
    "CSIP_RESTORE_DOCUMENT_BACKUP_FILE",
    "CSIP_RESTORE_KEEP_DB",
    "CSIP_RESTORE_REQUIRE_CHECKSUM",
    "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP",
    "CSIP_RESTORE_VALIDATE_DB",
    "CSIP_SEO_SERP_INTENT_LIMIT",
    "CSIP_STRIPE_PRICE_ID_ENTERPRISE",
    "CSIP_STRIPE_PRICE_ID_PRO",
    "CSIP_STRIPE_PUBLISHABLE_KEY",
    "CSIP_TASK_RUN_HEARTBEAT_SECONDS",
    "CSIP_TASK_RUN_STALE_AFTER_MINUTES",
    "CSIP_CELERY_VISIBILITY_TIMEOUT_SECONDS",
    "CSIP_CELERY_WORKER_STOP_GRACE_PERIOD",
}
VERCEL_BACKEND_SECRET_ENV = {
    "CSIP_ANTHROPIC_API_KEY",
    "CSIP_API_TOKEN",
    "CSIP_CLERK_SECRET_KEY",
    "CSIP_DATAFORSEO_LOGIN",
    "CSIP_DATAFORSEO_PASSWORD",
    "CSIP_DB_PASSWORD",
    "CSIP_DOCUMENT_STORAGE_S3_ACCESS_KEY_ID",
    "CSIP_DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY",
    "CSIP_OPENAI_API_KEY",
    "CSIP_REDIS_PASSWORD",
    "CSIP_SEMRUSH_API_KEY",
    "CSIP_STRIPE_SECRET_KEY",
    "CSIP_STRIPE_WEBHOOK_SECRET",
}
VERCEL_BACKEND_STANDARD_RUNTIME_ENV = {
    "BACKUP_S3_BUCKET",
    "BACKUP_S3_ENDPOINT",
    "BILLING_MODE",
    "DATABASE_ENCRYPTION_AT_REST",
    "DATABASE_RECOVERY_STRATEGY",
    "DATABASE_URL",
    "DOCUMENT_STORAGE_BACKEND",
    "DOCUMENT_STORAGE_PATH",
    "DOCUMENT_STORAGE_RECOVERY_STRATEGY",
    "DOCUMENT_STORAGE_S3_BUCKET",
    "DOCUMENT_STORAGE_S3_ENDPOINT_URL",
    "DOCUMENT_STORAGE_S3_PREFIX",
    "DOCUMENT_STORAGE_S3_REGION",
    "EMBEDDING_DIMENSION",
    "EMBEDDING_MODEL",
    "POSTGRES_PRISMA_URL",
    "POSTGRES_URL",
    "POSTGRES_URL_NON_POOLING",
    "RAG_CONTEXT_MIN_RELEVANCE",
    "RATE_LIMIT_STORAGE_URL",
    "REDIS_URL",
    "S3_BUCKET",
    "S3_ENDPOINT",
    "S3_ENDPOINT_URL",
    "S3_REGION",
    "STRIPE_PRICE_ID_ENTERPRISE",
    "STRIPE_PRICE_ID_PRO",
    "STRIPE_PUBLISHABLE_KEY",
    "UPSTASH_REDIS_REST_URL",
}
VERCEL_BACKEND_STANDARD_SECRET_ENV = {
    "ANTHROPIC_API_KEY",
    "API_TOKEN",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "BACKUP_S3_ACCESS_KEY_ID",
    "BACKUP_S3_SECRET_ACCESS_KEY",
    "CLERK_SECRET_KEY",
    "DATAFORSEO_LOGIN",
    "DATAFORSEO_PASSWORD",
    "DATABASE_URL",
    "DOCUMENT_STORAGE_S3_ACCESS_KEY_ID",
    "DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY",
    "OPENAI_API_KEY",
    "POSTGRES_PASSWORD",
    "POSTGRES_PRISMA_URL",
    "POSTGRES_URL",
    "POSTGRES_URL_NON_POOLING",
    "REDIS_PASSWORD",
    "REDIS_URL",
    "S3_ACCESS_KEY_ID",
    "S3_SECRET_ACCESS_KEY",
    "SEMRUSH_API_KEY",
    "STRIPE_SECRET_KEY",
    "STRIPE_WEBHOOK_SECRET",
    "UPSTASH_REDIS_REST_TOKEN",
}
VERCEL_FRONTEND_ALLOWED_CSIP_ENV = {"CSIP_SERVER_API_ORIGIN"}
VERCEL_SECRET_NAME_HINTS = (
    "ACCESS_KEY",
    "API_KEY",
    "DATABASE_URL",
    "LOGIN",
    "PASSWORD",
    "REDIS_URL",
    "SECRET",
    "TOKEN",
    "WEBHOOK",
)


@dataclass(frozen=True)
class PreflightFinding:
    level: str
    code: str
    message: str
    detail: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _value(env: Mapping[str, str], name: str, default: str = "") -> str:
    value = env.get(name)
    return default if value is None else str(value).strip()


def _truthy(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _choice(value: str) -> str:
    return value.strip().lower().replace("_", "-")


def _model_name(env: Mapping[str, str], name: str, default: str = "") -> str:
    return _value(env, name, default).strip()


def _is_claude_model(model: str) -> bool:
    return model.strip().lower().startswith("claude")


def _is_openai_generation_model(model: str) -> bool:
    normalized = model.strip().lower()
    return (
        normalized.startswith(("gpt-", "chatgpt-")) or re.fullmatch(r"o\d(?:[-\w.]*)?", normalized) is not None
    )


def _host(url: str) -> str:
    try:
        return urlparse(url).hostname or ""
    except ValueError:
        return ""


def _is_local_host(host: str) -> bool:
    normalized = host.strip("[]").lower()
    if normalized in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        address = ip_address(normalized)
    except ValueError:
        return False
    return address.is_loopback or address.is_link_local or address.is_private


def _cors_origins(env: Mapping[str, str]) -> list[str]:
    return [item.strip() for item in _value(env, "CSIP_CORS_ORIGINS").split(",") if item.strip()]


def _public_https_origins(origins: list[str]) -> list[str]:
    safe_origins = []
    for origin in origins:
        try:
            parsed = urlparse(origin)
        except ValueError:
            continue
        host = parsed.hostname or ""
        if (
            parsed.scheme == "https"
            and parsed.netloc
            and not parsed.username
            and not parsed.password
            and not _is_local_host(host)
        ):
            safe_origins.append(origin)
    return safe_origins


def _public_https_origin_error(value: str) -> str | None:
    try:
        parsed = urlparse(value)
    except ValueError:
        return "invalid URL"
    host = parsed.hostname or ""
    if parsed.scheme != "https" or not parsed.netloc:
        return "must be an HTTPS URL"
    if parsed.username or parsed.password:
        return "must not include credentials"
    if _is_local_host(host):
        return "must not point to localhost, private, or link-local network hosts"
    if (parsed.path or "") not in {"", "/"} or parsed.params or parsed.query or parsed.fragment:
        return "must be an origin only, without path, query, or fragment"
    return None


def _is_ephemeral_filesystem_path(path: str) -> bool:
    normalized = "/" + path.strip().lstrip("/")
    normalized = normalized.rstrip("/") or "/"
    return any(
        normalized == prefix or normalized.startswith(f"{prefix}/")
        for prefix in EPHEMERAL_FILESYSTEM_PREFIXES
    )


def _document_storage_prefix_error(prefix: str) -> str | None:
    if not prefix:
        return "CSIP_DOCUMENT_STORAGE_S3_PREFIX cannot be empty"
    if len(prefix) > 512:
        return "CSIP_DOCUMENT_STORAGE_S3_PREFIX cannot exceed 512 characters"
    if prefix.startswith("/") or prefix.endswith("/") or "\\" in prefix or "//" in prefix:
        return "must be a relative storage namespace without leading, trailing, or repeated slashes"
    segments = prefix.split("/")
    if any(segment in {"", ".", ".."} or not DOCUMENT_STORAGE_PREFIX_SEGMENT_RE.fullmatch(segment) for segment in segments):
        return "segments must start with a letter or number and contain only letters, numbers, '.', '_', '=', or '-'"
    return None


def _finding(level: str, code: str, message: str, detail: str | None = None) -> PreflightFinding:
    return PreflightFinding(level=level, code=code, message=message, detail=detail)


def _python_version_tuple(python_version: tuple[int, ...] | None) -> tuple[int, int, int]:
    version = python_version or sys.version_info[:3]
    return (
        int(version[0]) if len(version) > 0 else 0,
        int(version[1]) if len(version) > 1 else 0,
        int(version[2]) if len(version) > 2 else 0,
    )


def _check_python_runtime(findings: list[PreflightFinding], python_version: tuple[int, ...] | None) -> None:
    current = _python_version_tuple(python_version)
    if current >= MIN_BACKEND_PYTHON:
        return
    required = ".".join(str(part) for part in MIN_BACKEND_PYTHON)
    actual = ".".join(str(part) for part in current)
    findings.append(
        _finding(
            "fail",
            "runtime.python_version",
            f"Content Intelligence backend requires Python {required}+",
            f"current interpreter is Python {actual}; use the Docker image or a Python {required}+ virtualenv",
        )
    )


def _int_setting(
    env: Mapping[str, str],
    findings: list[PreflightFinding],
    name: str,
    default: int,
    *,
    minimum: int,
    code: str = "database.pool_invalid",
) -> int | None:
    raw = _value(env, name, str(default))
    try:
        value = int(raw)
    except ValueError:
        findings.append(_finding("fail", code, f"{name} must be an integer", raw))
        return None
    if value < minimum:
        findings.append(_finding("fail", code, f"{name} must be at least {minimum}", raw))
        return None
    return value


def _float_setting(
    env: Mapping[str, str],
    findings: list[PreflightFinding],
    name: str,
    default: float,
    *,
    minimum: float,
    code: str,
) -> float | None:
    raw = _value(env, name, str(default))
    try:
        value = float(raw)
    except ValueError:
        findings.append(_finding("fail", code, f"{name} must be a number", raw))
        return None
    if value < minimum:
        findings.append(_finding("fail", code, f"{name} must be at least {minimum}", raw))
        return None
    return value


def _docker_duration_seconds(
    env: Mapping[str, str],
    findings: list[PreflightFinding],
    name: str,
    default: str,
    *,
    minimum_seconds: float,
    code: str,
) -> float | None:
    raw = _value(env, name, default).strip()
    if not raw:
        findings.append(_finding("fail", code, f"{name} must be a Docker duration", raw))
        return None

    try:
        seconds = float(raw)
    except ValueError:
        total = 0.0
        offset = 0
        for match in DOCKER_DURATION_PART_RE.finditer(raw):
            if match.start() != offset:
                findings.append(_finding("fail", code, f"{name} must be a Docker duration", raw))
                return None
            total += float(match.group(1)) * DOCKER_DURATION_SECONDS[match.group(2)]
            offset = match.end()
        if offset != len(raw) or total <= 0:
            findings.append(_finding("fail", code, f"{name} must be a Docker duration", raw))
            return None
        seconds = total

    if not math.isfinite(seconds) or seconds < minimum_seconds:
        findings.append(
            _finding(
                "fail",
                code,
                f"{name} must be at least {minimum_seconds:g} second(s)",
                raw,
            )
        )
        return None
    return seconds


def _check_auth(env: Mapping[str, str], findings: list[PreflightFinding], *, production: bool) -> None:
    clerk_secret = _value(env, "CSIP_CLERK_SECRET_KEY")
    api_token = _value(env, "CSIP_API_TOKEN")
    allow_anonymous = _truthy(_value(env, "CSIP_ALLOW_ANONYMOUS_AUTH", "false"))

    if production and allow_anonymous:
        findings.append(_finding("fail", "auth.anonymous", "Anonymous auth must be disabled outside local development"))
    if production and not clerk_secret and not api_token:
        findings.append(_finding("fail", "auth.missing", "Configure Clerk or a scoped API token for backend auth"))
    if production and api_token and not _value(env, "CSIP_API_TOKEN_ORG_ID"):
        findings.append(_finding("fail", "auth.api_token_org", "CSIP_API_TOKEN_ORG_ID is required for production API-token auth"))


def _check_cors(env: Mapping[str, str], findings: list[PreflightFinding], *, production: bool) -> None:
    origins = _cors_origins(env)
    if not origins:
        findings.append(_finding("fail" if production else "warn", "cors.missing", "CSIP_CORS_ORIGINS is empty"))
        return
    if "*" in origins:
        findings.append(_finding("fail", "cors.wildcard", "CORS wildcard is not allowed with credentialed requests"))
    if production:
        local = [
            origin
            for origin in origins
            if "localhost" in origin or "127.0.0.1" in origin or _is_local_host(_host(origin))
        ]
        if local:
            findings.append(_finding("fail", "cors.localhost", "Production CORS origins include localhost", ", ".join(local)))


def _check_llm(
    env: Mapping[str, str],
    findings: list[PreflightFinding],
    *,
    allow_anthropic_only: bool,
    require_gpt_first: bool = False,
) -> None:
    openai_key = _value(env, "CSIP_OPENAI_API_KEY")
    anthropic_key = _value(env, "CSIP_ANTHROPIC_API_KEY")
    default_llm = _model_name(env, "CSIP_DEFAULT_LLM", "gpt-4o-mini")
    anthropic_fallback_llm = _model_name(env, "CSIP_ANTHROPIC_FALLBACK_LLM", "claude-haiku-4-5")
    allow_anthropic_fallback = _truthy(_value(env, "CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM", "false"))
    requested_anthropic_only = allow_anthropic_only or _truthy(_value(env, "CSIP_ALLOW_ANTHROPIC_ONLY_LLM", "false"))
    if require_gpt_first and requested_anthropic_only:
        findings.append(
            _finding(
                "fail",
                "llm.gpt_first",
                "Anthropic-only LLM drills are not allowed for the GPT-first core launch proof",
                "Remove --allow-anthropic-only and set CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false.",
            )
        )
    allow_anthropic_only = requested_anthropic_only and not require_gpt_first
    _float_setting(
        env,
        findings,
        "CSIP_LLM_REQUEST_TIMEOUT_SECONDS",
        90.0,
        minimum=1.0,
        code="llm.timeout",
    )
    if not openai_key and not allow_anthropic_only:
        findings.append(_finding("fail", "llm.openai", "CSIP_OPENAI_API_KEY is required for the GPT-first production path"))
    if not openai_key and not anthropic_key:
        findings.append(_finding("fail", "llm.missing", "At least one LLM API key must be configured"))
    if not default_llm:
        findings.append(_finding("fail", "llm.default_model", "CSIP_DEFAULT_LLM cannot be empty"))
    elif not _is_openai_generation_model(default_llm):
        if allow_anthropic_only and _is_claude_model(default_llm):
            pass
        else:
            findings.append(
                _finding(
                    "fail",
                    "llm.default_model",
                    "CSIP_DEFAULT_LLM must be an OpenAI/GPT generation model",
                    default_llm,
                )
            )
    if anthropic_key and allow_anthropic_fallback and not _is_claude_model(anthropic_fallback_llm):
        findings.append(
            _finding(
                "fail",
                "llm.anthropic_fallback_model",
                "CSIP_ANTHROPIC_FALLBACK_LLM must be a Claude model when Anthropic fallback is enabled",
                anthropic_fallback_llm or "empty",
            )
        )
    if anthropic_key and not allow_anthropic_fallback and not allow_anthropic_only:
        findings.append(
            _finding(
                "warn",
                "llm.anthropic_fallback_disabled",
                "CSIP_ANTHROPIC_API_KEY is configured but Anthropic fallback is disabled",
                "Set CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM=true only for an explicit fallback drill.",
            )
        )


def _check_embeddings(env: Mapping[str, str], findings: list[PreflightFinding], *, production: bool) -> None:
    openai_key = _value(env, "CSIP_OPENAI_API_KEY")
    model = _value(env, "CSIP_EMBEDDING_MODEL", "BAAI/bge-m3")
    raw_dimension = _value(env, "CSIP_EMBEDDING_DIMENSION", "1024")
    raw_batch_size = _value(env, "CSIP_EMBEDDING_BATCH_SIZE", "64")

    if production and model == "hash":
        findings.append(_finding("fail", "embedding.hash_model", "Hash embeddings are for local tests only, not production RAG"))
    if model.startswith("text-embedding") and not openai_key:
        findings.append(_finding("fail", "embedding.openai_key", "OpenAI text embedding models require CSIP_OPENAI_API_KEY"))
    if production and model != "hash" and not model.startswith("text-embedding"):
        findings.append(
            _finding(
                "warn",
                "embedding.local_transformer_model",
                "Local transformer embeddings require an explicit production image-size and model-cache decision",
                "Use CSIP_EMBEDDING_MODEL=text-embedding-3-small with CSIP_EMBEDDING_DIMENSION=1024 for the GPT/OpenAI-first managed path, or prebuild/cache the local transformer model intentionally.",
            )
        )

    try:
        dimension = int(raw_dimension)
    except ValueError:
        findings.append(_finding("fail", "embedding.dimension", "CSIP_EMBEDDING_DIMENSION must be an integer", raw_dimension))
    else:
        if dimension <= 0:
            findings.append(_finding("fail", "embedding.dimension", "CSIP_EMBEDDING_DIMENSION must be greater than zero", raw_dimension))
        elif dimension != 1024:
            findings.append(
                _finding(
                    "fail",
                    "embedding.dimension",
                    "CSIP_EMBEDDING_DIMENSION must match the current pgvector vector(1024) column",
                    raw_dimension,
                )
            )

    try:
        batch_size = int(raw_batch_size)
    except ValueError:
        findings.append(_finding("fail", "embedding.batch_size", "CSIP_EMBEDDING_BATCH_SIZE must be an integer", raw_batch_size))
    else:
        if batch_size <= 0:
            findings.append(_finding("fail", "embedding.batch_size", "CSIP_EMBEDDING_BATCH_SIZE must be greater than zero", raw_batch_size))


def _check_rag_and_coverage_tuning(env: Mapping[str, str], findings: list[PreflightFinding]) -> None:
    _int_setting(env, findings, "CSIP_RAG_BM25_CACHE_TTL_SECONDS", 300, minimum=1, code="rag.tuning_invalid")
    _int_setting(env, findings, "CSIP_RAG_BM25_CACHE_MAX_ENTRIES", 32, minimum=1, code="rag.tuning_invalid")
    chunk_max = _int_setting(env, findings, "CSIP_RAG_CHUNK_MAX_CHARS", 1500, minimum=1, code="rag.tuning_invalid")
    chunk_overlap = _int_setting(env, findings, "CSIP_RAG_CHUNK_OVERLAP_CHARS", 100, minimum=0, code="rag.tuning_invalid")
    if chunk_max is not None and chunk_overlap is not None and chunk_overlap >= chunk_max:
        findings.append(
            _finding(
                "fail",
                "rag.chunk_overlap",
                "CSIP_RAG_CHUNK_OVERLAP_CHARS must be smaller than CSIP_RAG_CHUNK_MAX_CHARS",
                f"overlap={chunk_overlap}, max_chars={chunk_max}",
            )
        )

    _int_setting(env, findings, "CSIP_RAG_SEARCH_OVERSAMPLE_FACTOR", 2, minimum=1, code="rag.tuning_invalid")
    relevance = _float_setting(env, findings, "CSIP_RAG_CONTEXT_MIN_RELEVANCE", 0.3, minimum=0.0, code="rag.relevance")
    if relevance is not None and relevance > 1:
        findings.append(
            _finding(
                "fail",
                "rag.relevance",
                "CSIP_RAG_CONTEXT_MIN_RELEVANCE must be between 0 and 1",
                str(relevance),
            )
        )
    _int_setting(env, findings, "CSIP_RAG_CONTEXT_FALLBACK_RESULTS", 3, minimum=1, code="rag.tuning_invalid")
    _int_setting(env, findings, "CSIP_RAG_QUERY_MAX_SUBQUERIES", 5, minimum=1, code="rag.tuning_invalid")
    _int_setting(env, findings, "CSIP_RAG_RRF_K", 60, minimum=1, code="rag.tuning_invalid")
    _int_setting(env, findings, "CSIP_COVERAGE_SEARCH_RESULTS", 10, minimum=1, code="coverage.tuning_invalid")

    coverage_values: dict[str, float] = {}
    for name, default in {
        "CSIP_COVERAGE_MISSING_THRESHOLD": 0.2,
        "CSIP_COVERAGE_SHALLOW_THRESHOLD": 0.5,
        "CSIP_COVERAGE_STALE_FRESHNESS_THRESHOLD": 0.3,
    }.items():
        value = _float_setting(
            env,
            findings,
            name,
            default,
            minimum=0.0,
            code="coverage.threshold_invalid",
        )
        if value is None:
            continue
        coverage_values[name] = value
        if value > 1:
            findings.append(
                _finding(
                    "fail",
                    "coverage.threshold_invalid",
                    f"{name} must be between 0 and 1",
                    str(value),
                )
            )

    missing_threshold = coverage_values.get("CSIP_COVERAGE_MISSING_THRESHOLD")
    shallow_threshold = coverage_values.get("CSIP_COVERAGE_SHALLOW_THRESHOLD")
    if (
        missing_threshold is not None
        and shallow_threshold is not None
        and missing_threshold >= shallow_threshold
    ):
        findings.append(
            _finding(
                "fail",
                "coverage.threshold_order",
                "CSIP_COVERAGE_MISSING_THRESHOLD must be smaller than CSIP_COVERAGE_SHALLOW_THRESHOLD",
                f"missing={missing_threshold}, shallow={shallow_threshold}",
            )
        )


def _check_crawl_limits(env: Mapping[str, str], findings: list[PreflightFinding]) -> None:
    for name, default in {
        "CSIP_MAX_PAGES_PER_CRAWL": 500,
        "CSIP_CRAWL_RUN_STALE_AFTER_MINUTES": 60,
        "CSIP_MAX_CRAWL_CONTENT_CHARS": 100_000,
        "CSIP_MAX_COMPETITOR_CONTENT_CHARS": 100_000,
        "CSIP_MAX_SITEMAP_BYTES": 10 * 1024 * 1024,
        "CSIP_MAX_ROBOTS_TXT_BYTES": 512 * 1024,
        "CSIP_MAX_SITEMAP_INDEX_CHILDREN": 1000,
        "CSIP_MAX_SITEMAP_FETCHES_PER_CRAWL": 1000,
    }.items():
        _int_setting(env, findings, name, default, minimum=1, code="crawler.limit_invalid")
    _float_setting(
        env,
        findings,
        "CSIP_CRAWL_DELAY_SECONDS",
        1.0,
        minimum=0,
        code="crawler.limit_invalid",
    )

    raw_ports = _value(env, "CSIP_CRAWL_ALLOWED_PORTS", "80,443")
    ports = [port.strip() for port in raw_ports.split(",") if port.strip()]
    if not ports:
        findings.append(_finding("fail", "crawler.ports", "CSIP_CRAWL_ALLOWED_PORTS must include at least one port"))
        return
    for raw_port in ports:
        try:
            port = int(raw_port)
        except ValueError:
            findings.append(_finding("fail", "crawler.ports", "CSIP_CRAWL_ALLOWED_PORTS must contain integer ports", raw_port))
            continue
        if port < 1 or port > 65535:
            findings.append(_finding("fail", "crawler.ports", "CSIP_CRAWL_ALLOWED_PORTS ports must be between 1 and 65535", raw_port))


def _check_runtime_limits(env: Mapping[str, str], findings: list[PreflightFinding]) -> None:
    _int_setting(env, findings, "CSIP_MAX_UPLOAD_BYTES", 10 * 1024 * 1024, minimum=1, code="runtime.limit_invalid")

    task_stale_minutes = _int_setting(
        env,
        findings,
        "CSIP_TASK_RUN_STALE_AFTER_MINUTES",
        60,
        minimum=1,
        code="task.resilience_invalid",
    )
    heartbeat_seconds = _int_setting(
        env,
        findings,
        "CSIP_TASK_RUN_HEARTBEAT_SECONDS",
        30,
        minimum=1,
        code="task.resilience_invalid",
    )
    visibility_seconds = _int_setting(
        env,
        findings,
        "CSIP_CELERY_VISIBILITY_TIMEOUT_SECONDS",
        6 * 60 * 60,
        minimum=1,
        code="task.resilience_invalid",
    )
    stop_grace_seconds = _docker_duration_seconds(
        env,
        findings,
        "CSIP_CELERY_WORKER_STOP_GRACE_PERIOD",
        "10m",
        minimum_seconds=1,
        code="task.resilience_invalid",
    )
    if task_stale_minutes is not None and heartbeat_seconds is not None:
        stale_seconds = task_stale_minutes * 60
        if heartbeat_seconds >= stale_seconds:
            findings.append(
                _finding(
                    "fail",
                    "task.heartbeat_window",
                    "CSIP_TASK_RUN_HEARTBEAT_SECONDS must be smaller than the stale task window",
                    f"heartbeat={heartbeat_seconds}s, stale_window={stale_seconds}s",
                )
            )
    if task_stale_minutes is not None and visibility_seconds is not None:
        stale_seconds = task_stale_minutes * 60
        if visibility_seconds < stale_seconds:
            findings.append(
                _finding(
                    "fail",
                    "task.visibility_timeout",
                    "CSIP_CELERY_VISIBILITY_TIMEOUT_SECONDS must be at least the stale task window",
                    f"visibility_timeout={visibility_seconds}s, stale_window={stale_seconds}s",
                )
            )
    if heartbeat_seconds is not None and stop_grace_seconds is not None and (stop_grace_seconds < heartbeat_seconds):
        findings.append(
            _finding(
                "fail",
                "task.stop_grace_period",
                "CSIP_CELERY_WORKER_STOP_GRACE_PERIOD must be at least the heartbeat interval",
                f"stop_grace={stop_grace_seconds:g}s, heartbeat={heartbeat_seconds}s",
            )
        )

    _int_setting(env, findings, "CSIP_PDF_OCR_MAX_PAGES", 25, minimum=1, code="ingest.pdf_ocr_invalid")
    ocr_dpi = _int_setting(env, findings, "CSIP_PDF_OCR_DPI", 200, minimum=100, code="ingest.pdf_ocr_invalid")
    if ocr_dpi is not None and ocr_dpi > 400:
        findings.append(_finding("fail", "ingest.pdf_ocr_invalid", "CSIP_PDF_OCR_DPI must be between 100 and 400", str(ocr_dpi)))
    if not _value(env, "CSIP_PDF_OCR_LANGUAGE", "eng").strip():
        findings.append(_finding("fail", "ingest.pdf_ocr_language", "CSIP_PDF_OCR_LANGUAGE cannot be empty"))

    _int_setting(env, findings, "CSIP_ONTOLOGY_MAX_DEPTH", 5, minimum=1, code="ontology.limit_invalid")
    _int_setting(env, findings, "CSIP_ONTOLOGY_MAX_NODES", 500, minimum=1, code="ontology.limit_invalid")
    _int_setting(env, findings, "CSIP_ONTOLOGY_MAX_CHILDREN_PER_NODE", 50, minimum=1, code="ontology.limit_invalid")
    _int_setting(env, findings, "CSIP_SEO_SERP_INTENT_LIMIT", 20, minimum=0, code="seo.intent_limit_invalid")


def _check_database(env: Mapping[str, str], findings: list[PreflightFinding], *, profile: str) -> None:
    database_url = _value(env, "CSIP_DATABASE_URL")
    if not database_url:
        findings.append(_finding("fail", "database.missing", "CSIP_DATABASE_URL is required"))
        return
    if not database_url.startswith("postgresql+asyncpg://"):
        findings.append(_finding("fail", "database.driver", "Use the async PostgreSQL URL form: postgresql+asyncpg://..."))
    if "sqlite" in database_url.lower():
        findings.append(_finding("fail", "database.sqlite", "SQLite is not supported for Content Intelligence enterprise deployments"))
    if profile != "local" and ("csip:csip@" in database_url or "csip_dev_only" in database_url):
        findings.append(_finding("fail", "database.dev_credentials", "Database URL appears to use development credentials"))
    if profile != "local" and _truthy(_value(env, "CSIP_DB_ECHO", "false")):
        findings.append(_finding("fail", "database.echo", "CSIP_DB_ECHO must stay disabled for production profiles"))

    host = _host(database_url)
    if profile == "managed-backend" and host in {"postgres", "localhost", "127.0.0.1"}:
        findings.append(
            _finding(
                "fail",
                "database.managed_host",
                "Managed backend profile must use an external PostgreSQL host",
                host or "missing host",
            )
        )

    pool_size = _int_setting(env, findings, "CSIP_DB_POOL_SIZE", 10, minimum=1)
    max_overflow = _int_setting(env, findings, "CSIP_DB_MAX_OVERFLOW", 20, minimum=0)
    _int_setting(env, findings, "CSIP_DB_POOL_TIMEOUT", 30, minimum=1)
    _int_setting(env, findings, "CSIP_DB_POOL_RECYCLE", 3600, minimum=1)
    if pool_size is None or max_overflow is None:
        return

    total_app_connections = pool_size + max_overflow
    if profile == "managed-backend" and total_app_connections > 20:
        findings.append(
            _finding(
                "warn",
                "database.pool_managed_size",
                "Managed PostgreSQL plans often have low connection limits; tune CSIP_DB_POOL_SIZE and CSIP_DB_MAX_OVERFLOW",
                f"configured app-side pool capacity: {total_app_connections}",
            )
        )


def _check_redis(env: Mapping[str, str], findings: list[PreflightFinding], *, production: bool, profile: str) -> None:
    redis_url = _value(env, "CSIP_REDIS_URL")
    if not redis_url:
        findings.append(_finding("fail" if production else "warn", "redis.missing", "CSIP_REDIS_URL is required for background workers"))
        return
    if not (redis_url.startswith(("redis://", "rediss://"))):
        findings.append(_finding("fail", "redis.scheme", "Redis URL must use redis:// or rediss://"))
    parsed = urlparse(redis_url)
    password_in_url = bool(parsed.password)
    if production and not password_in_url and not _value(env, "CSIP_REDIS_PASSWORD"):
        findings.append(_finding("fail", "redis.password", "Production Redis should require a password"))
    if profile == "managed-backend" and (parsed.hostname or "") in {"redis", "localhost", "127.0.0.1"}:
        findings.append(_finding("fail", "redis.managed_host", "Managed backend profile must use an external Redis host"))


def _check_rate_limiting(env: Mapping[str, str], findings: list[PreflightFinding], *, production: bool, profile: str) -> None:
    enabled = _truthy(_value(env, "CSIP_RATE_LIMIT_ENABLED", "true"))
    storage_url = _value(env, "CSIP_RATE_LIMIT_STORAGE_URL")

    if production and not enabled:
        findings.append(_finding("fail", "rate_limit.disabled", "CSIP_RATE_LIMIT_ENABLED must stay enabled for production backends"))
    if not enabled:
        return

    if production and not storage_url:
        findings.append(
            _finding(
                "fail",
                "rate_limit.storage",
                "Production rate limits need shared storage such as Redis via CSIP_RATE_LIMIT_STORAGE_URL",
            )
        )
        return
    if storage_url and not (
        storage_url.startswith(("redis://", "rediss://", "memcached://", "mongodb://"))
    ):
        findings.append(_finding("fail", "rate_limit.storage_scheme", "Unsupported CSIP_RATE_LIMIT_STORAGE_URL scheme"))
    if profile == "managed-backend" and _host(storage_url) in {"redis", "localhost", "127.0.0.1"}:
        findings.append(_finding("fail", "rate_limit.managed_host", "Managed backend profile must use external shared rate-limit storage"))


def _check_document_storage(env: Mapping[str, str], findings: list[PreflightFinding], *, profile: str) -> None:
    backend = _value(env, "CSIP_DOCUMENT_STORAGE_BACKEND", "postgres")
    production = profile != "local"
    if backend not in {"postgres", "filesystem", "s3"}:
        findings.append(_finding("fail", "storage.backend", "Unsupported CSIP_DOCUMENT_STORAGE_BACKEND", backend))
        return
    prefix_error = _document_storage_prefix_error(_value(env, "CSIP_DOCUMENT_STORAGE_S3_PREFIX", "document-sources"))
    if prefix_error:
        findings.append(
            _finding(
                "fail",
                "storage.prefix",
                "CSIP_DOCUMENT_STORAGE_S3_PREFIX must be a safe relative retained-source namespace",
                prefix_error,
            )
        )
    if backend == "postgres":
        findings.append(_finding("warn", "storage.postgres", "PostgreSQL source-byte storage is simplest but increases database backup size"))
    if backend == "filesystem":
        path = _value(env, "CSIP_DOCUMENT_STORAGE_PATH")
        if not path:
            findings.append(_finding("fail", "storage.filesystem_path", "Filesystem document storage requires CSIP_DOCUMENT_STORAGE_PATH"))
        elif production and not path.startswith("/"):
            findings.append(
                _finding(
                    "fail",
                    "storage.filesystem_absolute",
                    "Production filesystem retained-source storage must use an absolute mounted path",
                    path,
                )
            )
        elif production and _is_ephemeral_filesystem_path(path):
            findings.append(
                _finding(
                    "fail",
                    "storage.filesystem_ephemeral",
                    "Production filesystem retained-source storage cannot live on a temporary runtime filesystem",
                    path,
                )
            )
        if production:
            durability = _choice(_value(env, "CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY"))
            if not durability:
                findings.append(
                    _finding(
                        "fail",
                        "storage.filesystem_durability",
                        "Production filesystem retained-source storage must declare its durable backing medium",
                        "Set CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY to: "
                        + ", ".join(sorted(FILESYSTEM_DOCUMENT_DURABILITY)),
                    )
                )
            elif durability not in FILESYSTEM_DOCUMENT_DURABILITY:
                findings.append(
                    _finding(
                        "fail",
                        "storage.filesystem_durability",
                        "Unsupported CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY",
                        f"{durability}; allowed: {', '.join(sorted(FILESYSTEM_DOCUMENT_DURABILITY))}",
                    )
                )
        if profile == "managed-backend":
            findings.append(_finding("fail", "storage.filesystem_managed", "Managed backend profile should use S3-compatible retained-source storage"))
    if backend == "s3":
        required = [
            "CSIP_DOCUMENT_STORAGE_S3_BUCKET",
            "CSIP_DOCUMENT_STORAGE_S3_ACCESS_KEY_ID",
            "CSIP_DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY",
        ]
        missing = [name for name in required if not _value(env, name)]
        if missing:
            findings.append(_finding("fail", "storage.s3_missing", "S3 document storage is missing required settings", ", ".join(missing)))
        endpoint = _value(env, "CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL")
        if endpoint and production:
            endpoint_error = _public_https_origin_error(endpoint)
            if endpoint_error:
                findings.append(
                    _finding(
                        "fail",
                        "storage.s3_endpoint",
                        "Production S3 retained-source storage endpoint must be a public HTTPS origin",
                        f"CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL {endpoint_error}",
                    )
                )
        elif profile == "hetzner":
            findings.append(
                _finding(
                    "fail",
                    "storage.s3_endpoint",
                    "Hetzner S3-compatible retained-source storage requires CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL",
                )
            )


def _check_document_storage_recovery_strategy(
    env: Mapping[str, str],
    findings: list[PreflightFinding],
    *,
    production: bool,
) -> None:
    if not production:
        return
    backend = _value(env, "CSIP_DOCUMENT_STORAGE_BACKEND", "postgres")
    allowed = DOCUMENT_STORAGE_RECOVERY_STRATEGIES.get(backend)
    if allowed is None:
        return

    strategy = _choice(_value(env, "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY"))
    if not strategy:
        if backend == "postgres":
            return
        findings.append(
            _finding(
                "fail",
                "storage.document_recovery_strategy",
                "External retained-source storage must declare CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY",
                f"allowed for {backend}: {', '.join(sorted(allowed))}",
            )
        )
        return
    if strategy not in allowed:
        findings.append(
            _finding(
                "fail",
                "storage.document_recovery_strategy",
                "Unsupported CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY for retained-source storage backend",
                f"{strategy}; allowed for {backend}: {', '.join(sorted(allowed))}",
            )
        )


def _check_encryption_choice(
    findings: list[PreflightFinding],
    *,
    name: str,
    value: str,
    allowed: set[str],
    code: str,
    message: str,
) -> str:
    normalized = _choice(value)
    if not normalized or normalized in {"0", "false", "none", "off", "no"}:
        findings.append(_finding("fail", code, message, f"{name} is empty"))
        return normalized
    if normalized not in allowed:
        findings.append(
            _finding(
                "fail",
                code,
                message,
                f"{name}={value}; allowed: {', '.join(sorted(allowed))}",
            )
        )
    return normalized


def _check_encryption_at_rest(env: Mapping[str, str], findings: list[PreflightFinding], *, profile: str) -> None:
    database_encryption = _check_encryption_choice(
        findings,
        name="CSIP_DATABASE_ENCRYPTION_AT_REST",
        value=_value(env, "CSIP_DATABASE_ENCRYPTION_AT_REST"),
        allowed=DATABASE_ENCRYPTION_AT_REST,
        code="storage.encryption_database",
        message="Production PostgreSQL/pgvector storage must declare encryption at rest",
    )
    if profile == "managed-backend" and database_encryption and database_encryption not in MANAGED_ENCRYPTION_AT_REST:
        findings.append(
            _finding(
                "fail",
                "storage.encryption_database",
                "Managed backend profile should use provider-managed PostgreSQL encryption at rest",
                f"CSIP_DATABASE_ENCRYPTION_AT_REST={database_encryption}",
            )
        )

    backend = _value(env, "CSIP_DOCUMENT_STORAGE_BACKEND", "postgres")
    if backend == "postgres":
        document_allowed = POSTGRES_DOCUMENT_ENCRYPTION_AT_REST
        document_message = "PostgreSQL retained-source storage must explicitly inherit database encryption at rest"
    elif backend == "filesystem":
        document_allowed = HOST_VOLUME_ENCRYPTION_AT_REST
        document_message = "Filesystem retained-source storage must declare encrypted host or cloud-volume storage"
    elif backend == "s3":
        document_allowed = OBJECT_STORAGE_ENCRYPTION_AT_REST
        document_message = "S3 retained-source storage must declare server-side or provider-managed encryption"
    else:
        document_allowed = POSTGRES_DOCUMENT_ENCRYPTION_AT_REST | HOST_VOLUME_ENCRYPTION_AT_REST | OBJECT_STORAGE_ENCRYPTION_AT_REST
        document_message = "Retained-source storage must declare encryption at rest"

    _check_encryption_choice(
        findings,
        name="CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST",
        value=_value(env, "CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST"),
        allowed=document_allowed,
        code="storage.encryption_documents",
        message=document_message,
    )
    _check_encryption_choice(
        findings,
        name="CSIP_BACKUP_ENCRYPTION_AT_REST",
        value=_value(env, "CSIP_BACKUP_ENCRYPTION_AT_REST"),
        allowed=BACKUP_ENCRYPTION_AT_REST,
        code="storage.encryption_backups",
        message="Backup storage must declare encryption at rest because dumps contain PostgreSQL and pgvector data",
    )


def _check_billing(env: Mapping[str, str], findings: list[PreflightFinding], *, production: bool) -> None:
    mode = _value(env, "CSIP_BILLING_MODE", "disabled")
    if mode not in {"disabled", "internal_contract", "stripe"}:
        findings.append(_finding("fail", "billing.mode", "Unsupported CSIP_BILLING_MODE", mode))
        return
    if mode == "internal_contract" and not _value(env, "CSIP_API_TOKEN_ORG_ID"):
        findings.append(_finding("fail", "billing.internal_operator", "CSIP_API_TOKEN_ORG_ID identifies the platform operator org for internal billing"))
    if mode == "stripe":
        redirect_origins = _public_https_origins(_cors_origins(env))
        if production and not redirect_origins:
            findings.append(
                _finding(
                    "fail",
                    "billing.redirect_origins",
                    "Stripe billing needs at least one public HTTPS frontend origin in CSIP_CORS_ORIGINS for checkout and portal redirects",
                )
            )
        required = [
            "CSIP_STRIPE_SECRET_KEY",
            "CSIP_STRIPE_WEBHOOK_SECRET",
            "CSIP_STRIPE_PRICE_ID_PRO",
            "CSIP_STRIPE_PRICE_ID_ENTERPRISE",
        ]
        missing = [name for name in required if not _value(env, name)]
        if missing:
            findings.append(_finding("fail", "billing.stripe_missing", "Stripe billing mode is missing required settings", ", ".join(missing)))


def _check_backup(env: Mapping[str, str], findings: list[PreflightFinding], *, production: bool) -> None:
    if not production:
        return
    if _value(env, "CSIP_RESTORE_REQUIRE_CHECKSUM", "1").lower() in {"0", "false", "no", "off"}:
        findings.append(_finding("fail", "backup.restore_checksum", "Restore validation should require backup checksum sidecars"))
    if (
        _value(env, "CSIP_DOCUMENT_STORAGE_BACKEND", "postgres") == "filesystem"
        and _value(env, "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP", "0").lower() in {"0", "false", "no", "off"}
    ):
        findings.append(
            _finding(
                "fail",
                "backup.document_archive_required",
                "Filesystem retained-source storage must require paired document-source archives during restore validation",
            )
        )
    if not _value(env, "CSIP_BACKUP_S3_BUCKET"):
        findings.append(_finding("warn", "backup.remote", "No remote backup bucket configured; rely on provider snapshots only if explicitly tested"))


def _check_database_recovery_strategy(
    env: Mapping[str, str],
    findings: list[PreflightFinding],
    *,
    profile: str,
) -> None:
    strategy = _choice(_value(env, "CSIP_DATABASE_RECOVERY_STRATEGY"))
    if not strategy:
        findings.append(
            _finding(
                "fail",
                "database.recovery_strategy",
                "Production PostgreSQL/pgvector deployments must declare CSIP_DATABASE_RECOVERY_STRATEGY",
                "allowed: " + ", ".join(sorted(DATABASE_RECOVERY_STRATEGIES)),
            )
        )
        return
    if strategy not in DATABASE_RECOVERY_STRATEGIES:
        findings.append(
            _finding(
                "fail",
                "database.recovery_strategy",
                "Unsupported CSIP_DATABASE_RECOVERY_STRATEGY",
                f"{strategy}; allowed: {', '.join(sorted(DATABASE_RECOVERY_STRATEGIES))}",
            )
        )
        return
    if profile == "managed-backend" and strategy not in MANAGED_DATABASE_RECOVERY_STRATEGIES:
        findings.append(
            _finding(
                "fail",
                "database.recovery_strategy",
                "Managed backend PostgreSQL should use provider snapshots, WAL archiving, or PITR",
                f"CSIP_DATABASE_RECOVERY_STRATEGY={strategy}",
            )
        )


def _check_retention_override_governance(
    env: Mapping[str, str],
    findings: list[PreflightFinding],
    *,
    production: bool,
) -> None:
    if not production:
        return
    approved_request_required = _truthy(_value(env, "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVED_REQUEST", "false"))
    approval_reference_required = _truthy(_value(env, "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVAL_REFERENCE", "false"))
    if approved_request_required:
        return
    if approval_reference_required:
        findings.append(
            _finding(
                "warn",
                "retention.approval_request",
                "Protected-document deletes require an approval reference but not a peer-approved request queue",
            )
        )
        return
    findings.append(
        _finding(
            "warn",
            "retention.approval_request",
            "Regulated deployments should set CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVED_REQUEST=true",
        )
    )


def _check_backend_profile(
    env: Mapping[str, str],
    findings: list[PreflightFinding],
    *,
    profile: str,
    allow_anthropic_only: bool,
    require_gpt_first: bool = False,
) -> None:
    debug = _truthy(_value(env, "CSIP_DEBUG", "false"))
    docs_enabled = _truthy(_value(env, "CSIP_DOCS_ENABLED", "false"))
    if debug:
        findings.append(_finding("fail", "runtime.debug", "CSIP_DEBUG must be false for production backend profiles"))
    if docs_enabled:
        findings.append(_finding("fail", "runtime.docs", "CSIP_DOCS_ENABLED should be false for production backends"))
    _check_auth(env, findings, production=True)
    _check_cors(env, findings, production=True)
    _check_llm(
        env,
        findings,
        allow_anthropic_only=allow_anthropic_only,
        require_gpt_first=require_gpt_first,
    )
    _check_embeddings(env, findings, production=True)
    _check_rag_and_coverage_tuning(env, findings)
    _check_crawl_limits(env, findings)
    _check_runtime_limits(env, findings)
    _check_database(env, findings, profile=profile)
    _check_redis(env, findings, production=True, profile=profile)
    _check_rate_limiting(env, findings, production=True, profile=profile)
    _check_document_storage(env, findings, profile=profile)
    _check_encryption_at_rest(env, findings, profile=profile)
    _check_database_recovery_strategy(env, findings, profile=profile)
    _check_document_storage_recovery_strategy(env, findings, production=True)
    _check_retention_override_governance(env, findings, production=True)
    _check_billing(env, findings, production=True)
    _check_backup(env, findings, production=True)


def _check_vercel_frontend(env: Mapping[str, str], findings: list[PreflightFinding]) -> None:
    server_origin = _value(env, "CSIP_SERVER_API_ORIGIN")
    browser_origin = _value(env, "NEXT_PUBLIC_API_URL")
    clerk_publishable = _value(env, "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY")
    clerk_bypass = _truthy(_value(env, "CSIP_BYPASS_CLERK_MIDDLEWARE", "false"))
    if clerk_bypass:
        findings.append(
            _finding(
                "fail",
                "vercel.clerk_bypass",
                "CSIP_BYPASS_CLERK_MIDDLEWARE is local-only and must not be enabled for production frontend deployments",
            )
        )
    if not server_origin and not browser_origin:
        findings.append(_finding("fail", "vercel.api_origin", "Vercel frontend profile needs CSIP_SERVER_API_ORIGIN or NEXT_PUBLIC_API_URL"))
    else:
        for name, origin in {
            "CSIP_SERVER_API_ORIGIN": server_origin,
            "NEXT_PUBLIC_API_URL": browser_origin,
        }.items():
            if not origin:
                continue
            origin_error = _public_https_origin_error(origin)
            if origin_error:
                findings.append(
                    _finding(
                        "fail",
                        "vercel.api_origin_https",
                        "Vercel frontend must point at the public HTTPS Content Intelligence backend",
                        f"{name} {origin_error}",
                    )
                )
    if not clerk_publishable:
        findings.append(_finding("fail", "vercel.clerk_publishable", "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY is required for production frontend auth"))

    disallowed_csip_env = sorted(
        name
        for name, value in env.items()
        if name.startswith("CSIP_")
        and name not in VERCEL_FRONTEND_ALLOWED_CSIP_ENV
        and str(value).strip()
    )
    backend_secret_env = sorted(
        {
            name
            for name in disallowed_csip_env
            if name in VERCEL_BACKEND_SECRET_ENV or any(hint in name for hint in VERCEL_SECRET_NAME_HINTS)
        }
        | {name for name in VERCEL_BACKEND_SECRET_ENV if _value(env, name)}
        | {name for name in VERCEL_BACKEND_STANDARD_SECRET_ENV if _value(env, name)}
    )
    backend_runtime_env = sorted(name for name in disallowed_csip_env if name not in backend_secret_env)

    # Keep the explicit backend variable list as documentation-by-code and make
    # accidental future omissions fail closed through the deny-by-default scan.
    backend_runtime_env = sorted(
        set(backend_runtime_env)
        | {name for name in VERCEL_BACKEND_RUNTIME_ENV if _value(env, name)}
        | {name for name in VERCEL_BACKEND_STANDARD_RUNTIME_ENV if _value(env, name)}
    )
    if backend_runtime_env:
        findings.append(
            _finding(
                "fail",
                "vercel.backend_env",
                "Vercel frontend environments must not include backend runtime or data-service settings",
                ", ".join(backend_runtime_env),
            )
        )
    if backend_secret_env:
        findings.append(
            _finding(
                "fail",
                "vercel.backend_secret",
                "Vercel frontend environments must not include backend-only secrets",
                ", ".join(backend_secret_env),
            )
        )


def run_deployment_preflight(
    env: Mapping[str, str],
    *,
    profile: str,
    allow_anthropic_only: bool = False,
    require_gpt_first: bool = False,
    python_version: tuple[int, ...] | None = None,
) -> dict:
    if profile not in PROFILES:
        raise ValueError(f"Unsupported deployment profile: {profile}")

    findings: list[PreflightFinding] = []
    if profile == "local":
        _check_python_runtime(findings, python_version)
        _check_auth(env, findings, production=False)
        _check_cors(env, findings, production=False)
        _check_embeddings(env, findings, production=False)
        _check_rag_and_coverage_tuning(env, findings)
        _check_crawl_limits(env, findings)
        _check_runtime_limits(env, findings)
        _check_database(env, findings, profile=profile)
        _check_redis(env, findings, production=False, profile=profile)
        _check_document_storage(env, findings, profile=profile)
        _check_billing(env, findings, production=False)
    elif profile in BACKEND_PROFILES:
        _check_python_runtime(findings, python_version)
        _check_backend_profile(
            env,
            findings,
            profile=profile,
            allow_anthropic_only=allow_anthropic_only,
            require_gpt_first=require_gpt_first,
        )
    elif profile == "vercel-frontend":
        _check_vercel_frontend(env, findings)

    summary = {
        "fail": sum(1 for item in findings if item.level == "fail"),
        "warn": sum(1 for item in findings if item.level == "warn"),
        "pass": sum(1 for item in findings if item.level == "pass"),
    }
    return {
        "profile": profile,
        "ok": summary["fail"] == 0,
        "summary": summary,
        "findings": [item.to_dict() for item in findings],
    }
