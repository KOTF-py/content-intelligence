"""Content Intelligence application configuration via pydantic-settings."""

import re
from ipaddress import ip_address
from typing import Literal
from urllib.parse import unquote, urlparse

from pydantic import model_validator
from pydantic_settings import BaseSettings

_DEVELOPMENT_DB_PASSWORDS = {"csip", "csip_dev_only"}
_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
_FILESYSTEM_DOCUMENT_DURABILITY = {
    "cloud-volume",
    "docker-volume",
    "host-bind-mount",
    "kubernetes-persistent-volume",
    "network-volume",
}
_DOCUMENT_STORAGE_RECOVERY_STRATEGIES = {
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
_EPHEMERAL_FILESYSTEM_PREFIXES = (
    "/dev/shm",
    "/run",
    "/tmp",
    "/var/tmp",
)
_DOCUMENT_STORAGE_PREFIX_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.=-]{0,127}$")


def _database_url_uses_development_credentials(database_url: str) -> bool:
    try:
        parsed = urlparse(database_url)
    except ValueError:
        return False

    username = unquote(parsed.username or "")
    password = unquote(parsed.password or "")
    return username == "csip" and password in _DEVELOPMENT_DB_PASSWORDS


def _is_claude_model(model: str) -> bool:
    return model.strip().lower().startswith("claude")


def _is_openai_generation_model(model: str) -> bool:
    normalized = model.strip().lower()
    return (
        normalized.startswith(("gpt-", "chatgpt-")) or re.fullmatch(r"o\d(?:[-\w.]*)?", normalized) is not None
    )


def _choice(value: str | None) -> str:
    return (value or "").strip().lower().replace("_", "-")


def _normalize_document_storage_prefix(prefix: str | None) -> str:
    raw_prefix = (prefix or "").strip()
    if not raw_prefix:
        raise ValueError("CSIP_DOCUMENT_STORAGE_S3_PREFIX cannot be empty")
    if len(raw_prefix) > 512:
        raise ValueError("CSIP_DOCUMENT_STORAGE_S3_PREFIX cannot exceed 512 characters")
    if raw_prefix.startswith("/") or raw_prefix.endswith("/") or "\\" in raw_prefix or "//" in raw_prefix:
        raise ValueError(
            "CSIP_DOCUMENT_STORAGE_S3_PREFIX must be a relative storage namespace without leading, trailing, or repeated slashes"
        )
    segments = raw_prefix.split("/")
    if any(segment in {"", ".", ".."} or not _DOCUMENT_STORAGE_PREFIX_SEGMENT_RE.fullmatch(segment) for segment in segments):
        raise ValueError(
            "CSIP_DOCUMENT_STORAGE_S3_PREFIX segments must start with a letter or number and contain only letters, numbers, '.', '_', '=', or '-'"
        )
    return "/".join(segments)


def _is_ephemeral_filesystem_path(path: str) -> bool:
    normalized = "/" + path.strip().lstrip("/")
    normalized = normalized.rstrip("/") or "/"
    return any(
        normalized == prefix or normalized.startswith(f"{prefix}/")
        for prefix in _EPHEMERAL_FILESYSTEM_PREFIXES
    )


def _is_local_host(host: str) -> bool:
    normalized = host.strip("[]").lower()
    if normalized in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        address = ip_address(normalized)
    except ValueError:
        return False
    return address.is_loopback or address.is_link_local or address.is_private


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


class Settings(BaseSettings):
    app_name: str = "Content Intelligence"
    debug: bool = False
    docs_enabled: bool = False
    allow_anonymous_auth: bool = False
    cors_origins: str = "http://localhost:3000,http://localhost:3001"

    # Postgres
    database_url: str = "postgresql+asyncpg://csip:csip_dev_only@postgres:5432/csip"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: int = 30
    db_pool_recycle: int = 3600
    db_echo: bool = False

    # Redis
    redis_url: str = "redis://redis:6379/0"

    # Vector search (Postgres pgvector)
    embedding_model: str = "BAAI/bge-m3"
    embedding_dimension: int = 1024
    embedding_batch_size: int = 64
    rag_bm25_cache_ttl_seconds: int = 300
    rag_bm25_cache_max_entries: int = 32
    rag_chunk_max_chars: int = 1500
    rag_chunk_overlap_chars: int = 100
    rag_search_oversample_factor: int = 2
    rag_context_min_relevance: float = 0.3
    rag_context_fallback_results: int = 3
    rag_query_max_subqueries: int = 5
    rag_rrf_k: int = 60
    coverage_search_results: int = 10
    coverage_min_vector_score: float = 0.52
    coverage_missing_threshold: float = 0.2
    coverage_shallow_threshold: float = 0.5
    coverage_stale_freshness_threshold: float = 0.3

    # Durable source document storage
    max_upload_bytes: int = 10 * 1024 * 1024
    document_storage_backend: Literal["postgres", "filesystem", "s3"] = "postgres"
    document_storage_path: str = "data/document_sources"
    document_storage_filesystem_durability: str | None = None
    document_storage_s3_bucket: str | None = None
    document_storage_s3_prefix: str = "document-sources"
    document_storage_s3_endpoint_url: str | None = None
    document_storage_s3_region: str = "us-east-1"
    document_storage_s3_access_key_id: str | None = None
    document_storage_s3_secret_access_key: str | None = None
    document_storage_recovery_strategy: str | None = None
    pdf_ocr_enabled: bool = False
    pdf_ocr_language: str = "eng"
    pdf_ocr_max_pages: int = 25
    pdf_ocr_dpi: int = 200
    require_retention_override_approval_reference: bool = False
    require_retention_override_approved_request: bool = False

    # LLM
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    ollama_host: Literal["127.0.0.1", "host.docker.internal", "ollama"] = "127.0.0.1"
    default_llm: str = "gpt-4o-mini"
    anthropic_fallback_llm: str = "claude-haiku-4-5"
    allow_anthropic_fallback_llm: bool = False
    allow_anthropic_only_llm: bool = False
    llm_request_timeout_seconds: float = 90.0
    ontology_max_depth: int = 5
    ontology_max_nodes: int = 500
    ontology_max_children_per_node: int = 50

    # SEO APIs
    dataforseo_login: str | None = None
    dataforseo_password: str | None = None
    semrush_api_key: str | None = None
    seo_serp_intent_limit: int = 20

    # Auth
    local_auth: bool = False
    worker_only: bool = False
    setup_digest: str = ""
    public_origin: str = ""
    connector_key: str | None = None
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str | None = None
    wordpress_origins: str = ""
    connector_scheduler: bool = True
    clerk_secret_key: str | None = None
    clerk_publishable_key: str | None = None
    clerk_authorized_parties: str = ""
    clerk_audience: str = ""  # CSIP_CLERK_AUDIENCE — reject JWTs not issued for this audience
    api_token: str | None = None
    api_token_org_id: str | None = None
    api_token_user_id: str = "api"
    api_token_role: str = "owner"
    default_auth_role: str = "editor"
    anonymous_role: str = "owner"

    # Crawl
    max_pages_per_crawl: int = 500
    crawl_delay_seconds: float = 1.0
    crawl_run_stale_after_minutes: int = 60
    max_crawl_content_chars: int = 100_000
    max_competitor_content_chars: int = 100_000
    crawl_allowed_ports: str = "80,443"
    max_sitemap_bytes: int = 10 * 1024 * 1024
    max_robots_txt_bytes: int = 512 * 1024
    max_sitemap_index_children: int = 1000
    max_sitemap_fetches_per_crawl: int = 1000
    user_agent: str = "CSIP-Crawler/1.0"

    # Background task resilience
    task_run_stale_after_minutes: int = 60
    task_run_heartbeat_seconds: int = 30
    celery_visibility_timeout_seconds: int = 6 * 60 * 60

    # API abuse protection
    rate_limit_enabled: bool = True
    rate_limit_storage_url: str | None = None
    rate_limit_key_prefix: str = "csip"

    # Monitoring
    sentry_dsn: str | None = None
    log_format: Literal["json", "text"] = "json"
    log_level: str | None = None

    # Billing
    billing_mode: Literal["disabled", "stripe", "internal_contract"] = "disabled"
    internal_contract_default_plan: str = "enterprise"
    stripe_secret_key: str | None = None
    stripe_publishable_key: str | None = None
    stripe_webhook_secret: str | None = None
    stripe_price_id_pro: str | None = None
    stripe_price_id_enterprise: str | None = None

    model_config = {"env_prefix": "CSIP_", "env_file": ".env", "extra": "ignore", "hide_input_in_errors": True}

    @model_validator(mode="after")
    def _require_llm_key_in_production(self):
        if self.local_auth:
            if self.allow_anonymous_auth or self.clerk_secret_key or self.api_token:
                raise ValueError("Built-in accounts cannot share an installation with other sign-in modes")
            origin = urlparse(self.public_origin)
            if (not origin.hostname or origin.username or origin.password or origin.path
                    or origin.query or origin.fragment or origin.scheme not in ("http", "https")
                    or (origin.scheme == "http" and origin.hostname not in ("127.0.0.1", "localhost"))):
                raise ValueError("Set CSIP_PUBLIC_ORIGIN to an HTTPS origin or HTTP loopback")
            if not self.worker_only and (not self.connector_key or len(self.setup_digest) != 64):
                raise ValueError("Run the installer to configure the connector key and setup digest")
        if not self.local_auth and not self.debug and not self.openai_api_key and not self.anthropic_api_key:
            raise ValueError(
                "At least one LLM API key (CSIP_OPENAI_API_KEY or "
                "CSIP_ANTHROPIC_API_KEY) must be set when debug mode is off."
            )
        if not self.local_auth and not self.debug and not self.openai_api_key and not self.allow_anthropic_only_llm:
            raise ValueError(
                "CSIP_OPENAI_API_KEY is required for the GPT-first production path; "
                "set CSIP_ALLOW_ANTHROPIC_ONLY_LLM=true only for explicit Anthropic-only drills."
            )
        if not self.default_llm.strip():
            raise ValueError("CSIP_DEFAULT_LLM cannot be empty")
        if (
            not self.debug
            and not _is_openai_generation_model(self.default_llm)
            and not (self.allow_anthropic_only_llm and _is_claude_model(self.default_llm))
        ):
            raise ValueError(
                "CSIP_DEFAULT_LLM must be an OpenAI/GPT generation model when CSIP_DEBUG is false"
            )
        if (
            self.anthropic_api_key
            and self.allow_anthropic_fallback_llm
            and not _is_claude_model(self.anthropic_fallback_llm)
        ):
            raise ValueError(
                "CSIP_ANTHROPIC_FALLBACK_LLM must be a Claude model when "
                "CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM is enabled"
            )
        if self.llm_request_timeout_seconds <= 0:
            raise ValueError("CSIP_LLM_REQUEST_TIMEOUT_SECONDS must be greater than zero")
        if self.embedding_model.startswith("text-embedding") and not self.openai_api_key:
            raise ValueError(
                "CSIP_OPENAI_API_KEY is required when CSIP_EMBEDDING_MODEL uses "
                "OpenAI text embeddings."
            )
        if not self.debug and _database_url_uses_development_credentials(self.database_url):
            raise ValueError(
                "CSIP_DATABASE_URL cannot use development database credentials when "
                "CSIP_DEBUG is false."
            )
        if not self.debug and self.db_echo:
            raise ValueError("CSIP_DB_ECHO cannot be enabled when CSIP_DEBUG is false")
        if not self.debug and self.docs_enabled:
            raise ValueError("CSIP_DOCS_ENABLED cannot be enabled when CSIP_DEBUG is false")
        if self.billing_mode == "stripe":
            missing = [
                name for name, value in {
                    "CSIP_STRIPE_SECRET_KEY": self.stripe_secret_key,
                    "CSIP_STRIPE_WEBHOOK_SECRET": self.stripe_webhook_secret,
                    "CSIP_STRIPE_PRICE_ID_PRO": self.stripe_price_id_pro,
                    "CSIP_STRIPE_PRICE_ID_ENTERPRISE": self.stripe_price_id_enterprise,
                }.items()
                if not value
            ]
            if missing:
                raise ValueError(
                    "Stripe billing mode requires: " + ", ".join(missing)
                )
        if self.max_upload_bytes <= 0:
            raise ValueError("CSIP_MAX_UPLOAD_BYTES must be greater than zero")
        if self.db_pool_size <= 0:
            raise ValueError("CSIP_DB_POOL_SIZE must be greater than zero")
        if self.db_max_overflow < 0:
            raise ValueError("CSIP_DB_MAX_OVERFLOW cannot be negative")
        if self.db_pool_timeout <= 0:
            raise ValueError("CSIP_DB_POOL_TIMEOUT must be greater than zero")
        if self.db_pool_recycle <= 0:
            raise ValueError("CSIP_DB_POOL_RECYCLE must be greater than zero")
        if self.rag_bm25_cache_ttl_seconds <= 0:
            raise ValueError("CSIP_RAG_BM25_CACHE_TTL_SECONDS must be greater than zero")
        if self.rag_bm25_cache_max_entries <= 0:
            raise ValueError("CSIP_RAG_BM25_CACHE_MAX_ENTRIES must be greater than zero")
        if self.rag_chunk_max_chars <= 0:
            raise ValueError("CSIP_RAG_CHUNK_MAX_CHARS must be greater than zero")
        if self.rag_chunk_overlap_chars < 0:
            raise ValueError("CSIP_RAG_CHUNK_OVERLAP_CHARS cannot be negative")
        if self.rag_chunk_overlap_chars >= self.rag_chunk_max_chars:
            raise ValueError("CSIP_RAG_CHUNK_OVERLAP_CHARS must be smaller than CSIP_RAG_CHUNK_MAX_CHARS")
        if self.rag_search_oversample_factor <= 0:
            raise ValueError("CSIP_RAG_SEARCH_OVERSAMPLE_FACTOR must be greater than zero")
        if self.rag_context_min_relevance < 0 or self.rag_context_min_relevance > 1:
            raise ValueError("CSIP_RAG_CONTEXT_MIN_RELEVANCE must be between 0 and 1")
        if self.rag_context_fallback_results <= 0:
            raise ValueError("CSIP_RAG_CONTEXT_FALLBACK_RESULTS must be greater than zero")
        if self.rag_query_max_subqueries <= 0:
            raise ValueError("CSIP_RAG_QUERY_MAX_SUBQUERIES must be greater than zero")
        if self.rag_rrf_k <= 0:
            raise ValueError("CSIP_RAG_RRF_K must be greater than zero")
        if self.coverage_search_results <= 0:
            raise ValueError("CSIP_COVERAGE_SEARCH_RESULTS must be greater than zero")
        for name, value in {
            "CSIP_COVERAGE_MIN_VECTOR_SCORE": self.coverage_min_vector_score,
            "CSIP_COVERAGE_MISSING_THRESHOLD": self.coverage_missing_threshold,
            "CSIP_COVERAGE_SHALLOW_THRESHOLD": self.coverage_shallow_threshold,
            "CSIP_COVERAGE_STALE_FRESHNESS_THRESHOLD": self.coverage_stale_freshness_threshold,
        }.items():
            if value < 0 or value > 1:
                raise ValueError(f"{name} must be between 0 and 1")
        if self.coverage_missing_threshold >= self.coverage_shallow_threshold:
            raise ValueError("CSIP_COVERAGE_MISSING_THRESHOLD must be smaller than CSIP_COVERAGE_SHALLOW_THRESHOLD")
        if self.embedding_batch_size <= 0:
            raise ValueError("CSIP_EMBEDDING_BATCH_SIZE must be greater than zero")
        self.document_storage_s3_prefix = _normalize_document_storage_prefix(self.document_storage_s3_prefix)
        if self.document_storage_backend == "filesystem" and not self.document_storage_path:
            raise ValueError("CSIP_DOCUMENT_STORAGE_PATH is required for filesystem document storage")
        if self.document_storage_backend == "filesystem" and not self.debug:
            if not self.document_storage_path.startswith("/"):
                raise ValueError(
                    "CSIP_DOCUMENT_STORAGE_PATH must be an absolute mounted path when CSIP_DEBUG is false"
                )
            if _is_ephemeral_filesystem_path(self.document_storage_path):
                raise ValueError(
                    "CSIP_DOCUMENT_STORAGE_PATH cannot use a temporary runtime filesystem when CSIP_DEBUG is false"
                )
            durability = _choice(self.document_storage_filesystem_durability)
            if not durability:
                raise ValueError(
                    "CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY is required for production filesystem document storage"
                )
            if durability not in _FILESYSTEM_DOCUMENT_DURABILITY:
                raise ValueError(
                    "CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY must be one of: "
                    + ", ".join(sorted(_FILESYSTEM_DOCUMENT_DURABILITY))
                )
        if self.document_storage_backend == "s3" and not self.document_storage_s3_bucket:
            raise ValueError("CSIP_DOCUMENT_STORAGE_S3_BUCKET is required for s3 document storage")
        if self.document_storage_backend == "s3" and not self.debug and self.document_storage_s3_endpoint_url:
            endpoint_error = _public_https_origin_error(self.document_storage_s3_endpoint_url)
            if endpoint_error:
                raise ValueError(
                    "CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL must be a public HTTPS origin "
                    f"when CSIP_DEBUG is false: {endpoint_error}"
                )
        document_recovery_strategy = _choice(self.document_storage_recovery_strategy)
        if not self.debug and self.document_storage_backend in {"filesystem", "s3"} and not document_recovery_strategy:
            raise ValueError(
                "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY is required for production "
                f"{self.document_storage_backend} document storage"
            )
        if document_recovery_strategy:
            allowed_recovery_strategies = _DOCUMENT_STORAGE_RECOVERY_STRATEGIES[self.document_storage_backend]
            if document_recovery_strategy not in allowed_recovery_strategies:
                raise ValueError(
                    "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY must be one of: "
                    + ", ".join(sorted(allowed_recovery_strategies))
                )
        if any(origin == "*" for origin in self.cors_origin_list):
            raise ValueError("CSIP_CORS_ORIGINS cannot include '*' when credentials are enabled")
        if self.pdf_ocr_max_pages <= 0:
            raise ValueError("CSIP_PDF_OCR_MAX_PAGES must be greater than zero")
        if self.pdf_ocr_dpi < 100 or self.pdf_ocr_dpi > 400:
            raise ValueError("CSIP_PDF_OCR_DPI must be between 100 and 400")
        if not self.pdf_ocr_language.strip():
            raise ValueError("CSIP_PDF_OCR_LANGUAGE cannot be empty")
        if self.seo_serp_intent_limit < 0:
            raise ValueError("CSIP_SEO_SERP_INTENT_LIMIT cannot be negative")
        if self.log_level and self.log_level.upper() not in _LOG_LEVELS:
            raise ValueError("CSIP_LOG_LEVEL must be one of DEBUG, INFO, WARNING, ERROR, CRITICAL")
        if self.max_pages_per_crawl <= 0:
            raise ValueError("CSIP_MAX_PAGES_PER_CRAWL must be greater than zero")
        if self.crawl_delay_seconds < 0:
            raise ValueError("CSIP_CRAWL_DELAY_SECONDS cannot be negative")
        if self.crawl_run_stale_after_minutes <= 0:
            raise ValueError("CSIP_CRAWL_RUN_STALE_AFTER_MINUTES must be greater than zero")
        if self.max_crawl_content_chars <= 0:
            raise ValueError("CSIP_MAX_CRAWL_CONTENT_CHARS must be greater than zero")
        if self.max_competitor_content_chars <= 0:
            raise ValueError("CSIP_MAX_COMPETITOR_CONTENT_CHARS must be greater than zero")
        if not self.crawl_allowed_port_set:
            raise ValueError("CSIP_CRAWL_ALLOWED_PORTS must include at least one port")
        if self.max_sitemap_bytes <= 0:
            raise ValueError("CSIP_MAX_SITEMAP_BYTES must be greater than zero")
        if self.max_robots_txt_bytes <= 0:
            raise ValueError("CSIP_MAX_ROBOTS_TXT_BYTES must be greater than zero")
        if self.max_sitemap_index_children <= 0:
            raise ValueError("CSIP_MAX_SITEMAP_INDEX_CHILDREN must be greater than zero")
        if self.max_sitemap_fetches_per_crawl <= 0:
            raise ValueError("CSIP_MAX_SITEMAP_FETCHES_PER_CRAWL must be greater than zero")
        if self.task_run_stale_after_minutes <= 0:
            raise ValueError("CSIP_TASK_RUN_STALE_AFTER_MINUTES must be greater than zero")
        if self.task_run_heartbeat_seconds <= 0:
            raise ValueError("CSIP_TASK_RUN_HEARTBEAT_SECONDS must be greater than zero")
        if self.celery_visibility_timeout_seconds <= 0:
            raise ValueError("CSIP_CELERY_VISIBILITY_TIMEOUT_SECONDS must be greater than zero")
        if self.ontology_max_depth <= 0:
            raise ValueError("CSIP_ONTOLOGY_MAX_DEPTH must be greater than zero")
        if self.ontology_max_nodes <= 0:
            raise ValueError("CSIP_ONTOLOGY_MAX_NODES must be greater than zero")
        if self.ontology_max_children_per_node <= 0:
            raise ValueError("CSIP_ONTOLOGY_MAX_CHILDREN_PER_NODE must be greater than zero")
        if not self.rate_limit_key_prefix.strip():
            raise ValueError("CSIP_RATE_LIMIT_KEY_PREFIX cannot be empty")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def clerk_authorized_parties_list(self) -> list[str]:
        return [party.strip() for party in self.clerk_authorized_parties.split(",") if party.strip()]

    @property
    def crawl_allowed_port_set(self) -> set[int]:
        ports: set[int] = set()
        for raw_port in self.crawl_allowed_ports.split(","):
            value = raw_port.strip()
            if not value:
                continue
            try:
                port = int(value)
            except ValueError as exc:
                raise ValueError("CSIP_CRAWL_ALLOWED_PORTS must contain comma-separated integer ports") from exc
            if port < 1 or port > 65535:
                raise ValueError("CSIP_CRAWL_ALLOWED_PORTS ports must be between 1 and 65535")
            ports.add(port)
        return ports

    @property
    def billing_enabled(self) -> bool:
        return self.billing_mode == "stripe"

    @property
    def quota_enforced(self) -> bool:
        return self.billing_mode in {"stripe", "internal_contract"}


settings = Settings()
