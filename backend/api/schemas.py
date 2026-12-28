"""Pydantic response models for all CSIP API routes."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ── Projects ──────────────────────────────────────────────────────────

class DomainOut(BaseModel):
    id: str
    url: str
    sitemap_url: str | None = None
    crawl_delay_seconds: float | None = None
    crawl_robots_policy: str = "respect"
    crawl_max_concurrency: int = 1
    page_count: int | None = None
    last_crawl: datetime | None = None
    crawl_status: str | None = None


# ── Ingest ────────────────────────────────────────────────────────────

class CrawlStatsResponse(BaseModel):
    """Response from crawl_domain — shape varies, use permissive fields."""
    model_config = ConfigDict(extra="allow")

    pages_crawled: int | None = None
    pages_skipped: int | None = None
    errors: int | None = None
    crawl_run_id: str | None = None
    ingest_job_id: str | None = None


class CrawlRunOut(BaseModel):
    id: str
    domain_id: str
    ingest_job_id: str
    task_id: str | None = None
    status: str
    initiated_by_user_id: str | None = None
    retry_of_run_id: str | None = None
    scheduled_url_count: int = 0
    processed_url_count: int = 0
    pending_url_count: int = 0
    running_url_count: int = 0
    skipped_url_count: int = 0
    failed_url_count: int = 0
    pages_crawled: int = 0
    chunks_created: int = 0
    last_url: str | None = None
    last_error: str | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    stale_at: datetime | None = None
    updated_at: datetime | None = None


class IngestResponse(BaseModel):
    page_id: str
    chunks: int
    word_count: int
    ingest_job_id: str | None = None
    document_source_id: str | None = None
    operation: str | None = None
    stale_chunks_deleted: int = 0
    rag_added_at: str | None = None
    created_by_user_id: str | None = None
    updated_by_user_id: str | None = None
    source_created_by_user_id: str | None = None
    source_created_at: str | None = None
    source_updated_by_user_id: str | None = None
    source_updated_at: str | None = None
    source_storage_backend: str | None = None
    source_sha256: str | None = None
    source_byte_size: int | None = None
    source_extraction_status: str | None = None
    source_extraction_method: str | None = None


class IngestedDocumentOut(BaseModel):
    page_id: str
    domain_id: str
    domain_url: str
    url: str
    title: str | None = None
    word_count: int | None = None
    source_type: str
    source_label: str | None = None
    source_trust_label: str
    retention_policy: str
    retention_expires_at: str | None = None
    legal_hold: bool = False
    created_by_user_id: str | None = None
    updated_by_user_id: str | None = None
    rag_added_at: str | None = None
    ingest_job_id: str | None = None
    document_source_id: str | None = None
    source_filename: str | None = None
    source_content_type: str | None = None
    source_byte_size: int | None = None
    source_sha256: str | None = None
    source_storage_backend: str | None = None
    source_created_by_user_id: str | None = None
    source_created_at: str | None = None
    source_updated_by_user_id: str | None = None
    source_updated_at: str | None = None
    source_extraction_status: str | None = None
    source_extraction_method: str | None = None
    source_extraction_error: str | None = None
    chunk_count: int = 0
    last_indexed_at: str | None = None
    sitemap_url: str | None = None
    sitemap_lastmod: str | None = None
    sitemap_changefreq: str | None = None
    sitemap_priority: float | None = None
    crawled_at: str | None = None
    published_at: str | None = None


class IngestedDocumentListResponse(BaseModel):
    documents: list[IngestedDocumentOut]
    total: int


class RAGDocumentSearchSourceOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: str = ""
    heading_path: str = ""
    score: float = 0
    content_snippet: str | None = None
    retrieval_modes: list[str] = Field(default_factory=list)
    rrf_score: float | None = None
    vector_score: float | None = None
    vector_distance: float | None = None
    bm25_score: float | None = None
    page_id: str | None = None
    source_type: str | None = None
    source_label: str | None = None
    source_trust_label: str | None = None
    created_by_user_id: str | None = None
    updated_by_user_id: str | None = None
    ingest_job_id: str | None = None
    document_source_id: str | None = None
    source_sha256: str | None = None
    source_storage_backend: str | None = None
    source_created_by_user_id: str | None = None
    source_created_at: str | None = None
    source_updated_by_user_id: str | None = None
    source_updated_at: str | None = None
    source_extraction_status: str | None = None
    source_extraction_method: str | None = None


class RAGDocumentSearchResponse(BaseModel):
    query: str
    context: str
    sources: list[RAGDocumentSearchSourceOut]
    result_count: int


class DocumentEventOut(BaseModel):
    id: str
    project_id: str
    page_id: str | None = None
    document_source_id: str | None = None
    retry_of_document_event_id: str | None = None
    actor_user_id: str | None = None
    event_type: str
    event_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None


class DocumentEventListResponse(BaseModel):
    events: list[DocumentEventOut]
    total: int


class SourceCleanupRetryResponse(BaseModel):
    status: str
    source_storage_deleted: bool
    retry_of_document_event_id: str
    event: DocumentEventOut


class DocumentTrustUpdateResponse(BaseModel):
    page_id: str
    source_trust_label: str
    chunks: int
    updated_by_user_id: str | None = None


class DocumentRetentionUpdateResponse(BaseModel):
    page_id: str
    retention_policy: str
    retention_expires_at: str | None = None
    legal_hold: bool
    chunks: int
    updated_by_user_id: str | None = None


class DeleteDocumentResponse(BaseModel):
    page_id: str
    deleted: bool
    deleted_chunks: int
    document_source_deleted: bool
    source_storage_deleted: bool
    retention_override: bool
    retention_block_reason: str | None = None
    deleted_by_user_id: str | None = None


class RetentionCleanupCandidateOut(BaseModel):
    page_id: str
    project_id: str | None = None
    domain_id: str | None = None
    url: str | None = None
    title: str | None = None
    source_type: str | None = None
    retention_policy: str | None = None
    retention_expires_at: str | None = None
    document_source_id: str | None = None
    storage_backend: str | None = None


class RetentionCleanupErrorOut(BaseModel):
    page_id: str
    error: str


class RetentionCleanupResponse(BaseModel):
    status: str
    task_id: str | None = None
    dry_run: bool
    matched: int | None = None
    deleted: int | None = None
    failed: int | None = None
    limit: int | None = None
    candidates: list[RetentionCleanupCandidateOut] = Field(default_factory=list)
    errors: list[RetentionCleanupErrorOut] = Field(default_factory=list)


class DocumentRetentionApprovalOut(BaseModel):
    id: str
    project_id: str
    page_id: str | None = None
    document_source_id: str | None = None
    status: str
    requested_by_user_id: str
    reviewed_by_user_id: str | None = None
    consumed_by_user_id: str | None = None
    request_reason: str
    review_note: str | None = None
    approval_reference: str | None = None
    retention_block_reason: str | None = None
    document_title: str | None = None
    document_url: str | None = None
    request_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    reviewed_at: datetime | None = None
    consumed_at: datetime | None = None


class DocumentRetentionApprovalListResponse(BaseModel):
    approvals: list[DocumentRetentionApprovalOut]
    total: int


# ── Background Tasks ────────────────────────────────────────────────────

class TaskRunOut(BaseModel):
    task_id: str
    status: str
    result: Any | None = None
    task_type: str
    project_id: str | None = None
    resource_type: str | None = None
    resource_id: str | None = None
    initiated_by_user_id: str | None = None
    queued_at: str | None = None
    updated_at: str | None = None
    completed_at: str | None = None
    error: str | None = None


class TaskRunListResponse(BaseModel):
    tasks: list[TaskRunOut]
    total: int


class TaskReconcileResponse(BaseModel):
    status: str
    reconciled: int
    task_ids: list[str] = Field(default_factory=list)
    stale_after_minutes: int
    include_pending: bool


# ── Billing ─────────────────────────────────────────────────────────────

class BillingLimitsOut(BaseModel):
    max_projects: int | None = None
    pages_per_month: int | None = None
    api_calls_per_day: int | None = None


class BillingUsageOut(BaseModel):
    api_calls_today: int
    pages_this_month: int


class BillingSubscriptionOut(BaseModel):
    status: str
    billing_source: str
    contract_label: str | None = None
    current_period_end: str | None = None
    cancel_at_period_end: bool = False


class ProjectBillingOverrideOut(BaseModel):
    billing_mode_override: str | None = None
    billing_plan_override: str | None = None
    notes: str | None = None
    updated_by_user_id: str | None = None
    updated_at: str | None = None


class BillingStatusResponse(BaseModel):
    billing_enabled: bool
    billing_mode: str
    configured_billing_mode: str
    billing_scope: str
    usage_scope: str
    payment_gateway_enabled: bool
    project_id: str | None = None
    project_override: ProjectBillingOverrideOut | None = None
    plan: str
    limits: BillingLimitsOut
    usage: BillingUsageOut
    subscription: BillingSubscriptionOut | None = None


class CheckoutSessionResponse(BaseModel):
    checkout_url: str


class PortalSessionResponse(BaseModel):
    portal_url: str


class StripeWebhookResponse(BaseModel):
    received: bool


# ── Notifications ────────────────────────────────────────────────────────

class NotificationOut(BaseModel):
    id: str
    org_id: str
    project_id: str
    user_id: str
    actor_user_id: str | None = None
    notification_type: str
    title: str
    body: str | None = None
    resource_type: str
    resource_id: str
    event_id: str | None = None
    notification_metadata: dict[str, Any] = Field(default_factory=dict)
    read_at: datetime | None = None
    created_at: datetime | None = None


class NotificationListResponse(BaseModel):
    notifications: list[NotificationOut]
    total: int
    unread: int


class NotificationMarkAllReadResponse(BaseModel):
    updated: int


# ── Admin ───────────────────────────────────────────────────────────────

class AdminOverviewResponse(BaseModel):
    total_organizations: int
    total_projects: int
    plan_breakdown: dict[str, int] = Field(default_factory=dict)


class AdminDeploymentFindingOut(BaseModel):
    level: str
    code: str
    message: str
    detail: str | None = None


class AdminDeploymentPostureItemOut(BaseModel):
    key: str
    label: str
    value: str
    status: str
    detail: str | None = None


class AdminDeploymentPostureSectionOut(BaseModel):
    key: str
    label: str
    items: list[AdminDeploymentPostureItemOut]


class AdminDeploymentPostureResponse(BaseModel):
    profile: str
    ok: bool
    summary: dict[str, int] = Field(default_factory=dict)
    sections: list[AdminDeploymentPostureSectionOut]
    findings: list[AdminDeploymentFindingOut]


class AdminSubscriptionOut(BaseModel):
    plan: str
    status: str
    billing_source: str
    contract_label: str | None = None
    notes: str | None = None


class AdminOrganizationOut(BaseModel):
    org_id: str
    project_count: int
    first_project: str | None = None
    subscription: AdminSubscriptionOut | None = None


class AdminOrganizationsResponse(BaseModel):
    can_edit_entitlements: bool = False
    organizations: list[AdminOrganizationOut]


class AdminProjectUsageSummary(BaseModel):
    api_calls_today: int
    pages_this_month: int


class AdminProjectOut(BaseModel):
    id: str
    name: str
    org_id: str
    created_at: str | None = None
    billing_mode: str
    configured_billing_mode: str
    billing_scope: str
    payment_gateway_enabled: bool
    plan: str
    billing_mode_override: str | None = None
    billing_plan_override: str | None = None
    billing_override_notes: str | None = None
    billing_override_updated_by_user_id: str | None = None
    billing_override_updated_at: str | None = None
    usage: AdminProjectUsageSummary


class AdminProjectsResponse(BaseModel):
    projects: list[AdminProjectOut]


class AdminUsageRecordOut(BaseModel):
    metric: str
    period: str
    count: int
    updated_at: str | None = None


class AdminProjectUsageResponse(BaseModel):
    project_id: str
    project_name: str
    org_id: str
    limit: int
    usage: list[AdminUsageRecordOut]
    totals_by_metric: dict[str, int] = Field(default_factory=dict)


class DocumentIntegritySummaryOut(BaseModel):
    checked: int
    ok: int
    missing: int
    corrupt: int
    error: int
    failed: int
    failed_retained_sources: int = 0
    vector_missing: int = 0
    vector_stale: int = 0
    orphaned_storage_objects: int = 0
    orphaned_temporary_files: int = 0
    failed_source_cleanup_events: int = 0


class DocumentIntegritySourceOut(BaseModel):
    document_source_id: str
    page_id: str | None = None
    filename: str | None = None
    source_label: str | None = None
    created_by_user_id: str | None = None
    source_created_at: datetime | None = None
    updated_by_user_id: str | None = None
    source_updated_at: datetime | None = None
    vector_chunk_count: int = 0
    vector_last_indexed_at: datetime | None = None
    vector_status: str = "not_checked"
    storage_backend: str
    storage_bucket: str | None = None
    storage_key: str | None = None
    expected_byte_size: int
    actual_byte_size: int | None = None
    expected_sha256: str
    actual_sha256: str | None = None
    status: str
    error: str | None = None
    repairable: bool = False
    repair_action: str | None = None
    repair_endpoint: str | None = None


class DocumentStorageOrphanOut(BaseModel):
    storage_backend: str
    storage_key: str
    storage_bucket: str | None = None
    byte_size: int | None = None
    last_modified: datetime | None = None
    status: str


class AdminProjectDocumentIntegrityResponse(BaseModel):
    project_id: str
    project_name: str
    org_id: str
    limit: int
    include_ok: bool
    include_orphans: bool = False
    healthy: bool
    summary: DocumentIntegritySummaryOut
    vector_scan_error: str | None = None
    orphan_scan_error: str | None = None
    sources_truncated: bool = False
    orphaned_storage_objects_truncated: bool = False
    orphaned_storage_objects: list[DocumentStorageOrphanOut] = Field(default_factory=list)
    sources: list[DocumentIntegritySourceOut]


class AdminStorageOrphanDeleteResponse(BaseModel):
    project_id: str
    org_id: str
    storage_backend: str
    storage_key: str
    storage_bucket: str | None = None
    source_storage_deleted: bool
    audit_event_id: str | None = None


class AdminStorageTemporaryCleanupErrorOut(BaseModel):
    storage_key: str
    error: str


class AdminStorageTemporaryCleanupResponse(BaseModel):
    project_id: str
    org_id: str
    storage_backend: str
    min_age_seconds: int
    limit: int
    scanned: int
    eligible: int
    deleted: int
    already_missing: int = 0
    skipped_recent: int = 0
    skipped_referenced: int = 0
    failed: int = 0
    deleted_keys: list[str] = Field(default_factory=list)
    already_missing_keys: list[str] = Field(default_factory=list)
    skipped_recent_keys: list[str] = Field(default_factory=list)
    skipped_referenced_keys: list[str] = Field(default_factory=list)
    errors: list[AdminStorageTemporaryCleanupErrorOut] = Field(default_factory=list)
    audit_event_id: str | None = None


class AdminAuditEventOut(BaseModel):
    id: str
    org_id: str
    project_id: str | None = None
    actor_user_id: str | None = None
    event_type: str
    event_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class AdminAuditEventListResponse(BaseModel):
    events: list[AdminAuditEventOut]
    total: int


class AdminOrganizationEntitlementResponse(BaseModel):
    org_id: str
    plan: str
    status: str
    billing_source: str
    contract_label: str | None = None
    notes: str | None = None


class AdminProjectBillingOverrideResponse(BaseModel):
    project_id: str
    org_id: str
    billing_mode_override: str | None = None
    billing_plan_override: str | None = None
    notes: str | None = None
    updated_by_user_id: str | None = None
    updated_at: str | None = None


class AdminPlatformUsageResponse(BaseModel):
    period_month: str
    period_day: str
    metrics: dict[str, int] = Field(default_factory=dict)


# ── Gaps ──────────────────────────────────────────────────────────────

class GapListResponse(BaseModel):
    gaps: list[dict]
    total: int


class GapActionResponse(BaseModel):
    id: str
    status: str
    severity: float | None = None
    assigned_to_user_id: str | None = None


class GapMentionOut(BaseModel):
    token: str
    user_id: str
    email: str | None = None
    display_name: str | None = None
    role: str


class GapAmbiguousMentionCandidateOut(BaseModel):
    user_id: str
    email: str | None = None
    display_name: str | None = None
    role: str


class GapAmbiguousMentionOut(BaseModel):
    token: str
    candidates: list[GapAmbiguousMentionCandidateOut] = Field(default_factory=list)


class GapCommentOut(BaseModel):
    id: str
    gap_id: str
    author_user_id: str
    actor_user_id: str
    body: str
    event_type: str
    event_metadata: dict[str, Any] = Field(default_factory=dict)
    mentioned_user_ids: list[str] = Field(default_factory=list)
    mentions: list[GapMentionOut] = Field(default_factory=list)
    unresolved_mentions: list[str] = Field(default_factory=list)
    ambiguous_mentions: list[GapAmbiguousMentionOut] = Field(default_factory=list)
    created_at: str | None = None


class GapCommentListResponse(BaseModel):
    comments: list[GapCommentOut]
    total: int


class GapStatsResponse(BaseModel):
    total: int
    open: int
    acknowledged: int
    resolved: int


# ── Competitors ───────────────────────────────────────────────────────

class CompetitorOut(BaseModel):
    id: str
    url: str
    name: str
    sitemap_url: str | None = None


class CompetitorListItem(BaseModel):
    id: str
    url: str
    name: str
    sitemap_url: str | None = None
    page_count: int | None = None
    last_analyzed: str | None = None


class CompetitorAnalysisResponse(BaseModel):
    """Result of analyze_competitor — shape varies."""
    model_config = ConfigDict(extra="allow")


class ComparisonSummaryResponse(BaseModel):
    """Result of get_comparison_summary — shape varies."""
    model_config = ConfigDict(extra="allow")


# ── Ontology ──────────────────────────────────────────────────────────

class OntologyGenerateResponse(BaseModel):
    task_id: str | None = None
    topics_created: int
    topics: list[dict]


class OntologyTreeResponse(BaseModel):
    tree: list[dict]
    total_nodes: int


class TopicAddResponse(BaseModel):
    id: str
    name: str
    depth: int


# ── Strategy ──────────────────────────────────────────────────────────

RECOMMENDATION_COMMENT_MAX_LENGTH = 4000

class StrategyGenerateResponse(BaseModel):
    """Result of generate_strategy — shape varies."""
    model_config = ConfigDict(extra="allow")

    task_id: str | None = None
    strategy_run_id: str | None = None
    recommendations: list[dict] | None = None
    summary: str | None = None


class StrategyRunOut(BaseModel):
    id: str
    task_id: str | None = None
    status: str
    initiated_by_user_id: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    prompt_version: str
    input_counts: dict[str, Any] = Field(default_factory=dict)
    source_timestamps: dict[str, Any] = Field(default_factory=dict)
    llm_attempts: list[dict[str, Any]] = Field(default_factory=list)
    sitemap_comparison_snapshot: dict[str, Any] = Field(default_factory=dict)
    recommendation_count: int = 0
    summary: str | None = None
    error: str | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime | None = None


class RecommendationOut(BaseModel):
    id: str
    strategy_run_id: str | None = None
    title: str
    description: str | None = None
    priority: float | None = None
    category: str | None = None
    effort_estimate: str | None = None
    impact_estimate: str | None = None
    reasoning: str | None = None
    gap_ids: list[str] = Field(default_factory=list)
    evidence_items: list[dict[str, Any]] = Field(default_factory=list)
    evidence_quality: dict[str, Any] = Field(default_factory=dict)
    status: str | None = None
    status_updated_by_user_id: str | None = None
    status_updated_at: str | None = None
    created_at: str | None = None


class StrategyRunComparisonItem(BaseModel):
    key: str
    match_score: float | None = None
    priority_delta: float | None = None
    changes: list[str] = Field(default_factory=list)
    base: RecommendationOut | None = None
    compare: RecommendationOut | None = None


class StrategyRunComparisonOut(BaseModel):
    base_run: StrategyRunOut
    compare_run: StrategyRunOut
    summary: dict[str, int]
    added: list[StrategyRunComparisonItem] = Field(default_factory=list)
    removed: list[StrategyRunComparisonItem] = Field(default_factory=list)
    changed: list[StrategyRunComparisonItem] = Field(default_factory=list)
    unchanged: list[StrategyRunComparisonItem] = Field(default_factory=list)


class RecommendationStatusResponse(BaseModel):
    id: str
    status: str
    status_updated_by_user_id: str | None = None
    status_updated_at: str | None = None


class RecommendationCommentCreate(BaseModel):
    body: str = Field(..., min_length=1)

    @field_validator("body")
    @classmethod
    def normalize_body(cls, value: str) -> str:
        body = value.strip()
        if not body:
            raise ValueError("Comment body cannot be empty")
        if len(body) > RECOMMENDATION_COMMENT_MAX_LENGTH:
            raise ValueError(
                f"Comment body must be {RECOMMENDATION_COMMENT_MAX_LENGTH} characters or fewer"
            )
        if any(ord(char) < 32 and char not in "\n\r\t" for char in body):
            raise ValueError("Comment body cannot contain control characters")
        return body


class RecommendationEventOut(BaseModel):
    id: str
    project_id: str
    recommendation_id: str
    actor_user_id: str | None = None
    event_type: str
    body: str = ""
    event_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None


class RecommendationEventListResponse(BaseModel):
    events: list[RecommendationEventOut]
    total: int


# ── Reports ───────────────────────────────────────────────────────────

class ReportSummary(BaseModel):
    total_gaps: int
    open_gaps: int
    topics_analyzed: int
    recommendations: int


class ReportProject(BaseModel):
    id: str
    name: str


class ReportPriority(BaseModel):
    topic: str
    gap_type: str | None = None
    severity: float | None = None
    priority_score: float | None = None
    seo_opportunity: float | None = None


class ReportRecommendation(BaseModel):
    title: str
    description: str | None = None
    priority: float | None = None
    category: str | None = None
    effort: str | None = None
    impact: str | None = None
    evidence_items: list[dict[str, Any]] = Field(default_factory=list)
    evidence_quality: dict[str, Any] = Field(default_factory=dict)


class ReportCoverageItem(BaseModel):
    topic: str
    score: float | None = None
    depth: int | None = None


class ReportBody(BaseModel):
    project: ReportProject
    generated_at: str
    summary: ReportSummary
    top_priorities: list[ReportPriority]
    recommendations: list[ReportRecommendation]
    coverage_overview: list[ReportCoverageItem]


class FullReportResponse(BaseModel):
    report: ReportBody


# ── Coverage ──────────────────────────────────────────────────────────

class CoverageAnalyzeResponse(BaseModel):
    task_id: str | None = None
    topics_analyzed: int
    results: list[dict]


class HeatmapItem(BaseModel):
    scored: bool = False
    id: str
    name: str
    depth: int
    parent_id: str | None = None
    coverage_score: float | None = None
    content_count: int | None = None


class CoverageHeatmapResponse(BaseModel):
    data: list[HeatmapItem]
    total_topics: int


# ── SEO ───────────────────────────────────────────────────────────────

class SEOEnrichResponse(BaseModel):
    """Result of enrich_gaps_with_seo — shape varies."""
    model_config = ConfigDict(extra="allow")


class SEOOpportunityItem(BaseModel):
    enriched: bool = False
    gap_id: str
    topic: str
    gap_type: str | None = None
    severity: float | None = None
    seo_opportunity: float | None = None
    priority_score: float | None = None
    status: str | None = None
    keyword: str | None = None
    monthly_volume: int | None = 0
    difficulty: float | None = None
    cpc: float | None = 0
    serp_features: list[str] | None = Field(default_factory=list)
    related_keywords: list[str] | None = Field(default_factory=list)
    search_intent: str | None = None
    intent_confidence: float | None = 0
    intent_signals: dict[str, Any] | None = Field(default_factory=dict)


class SEOOpportunitiesResponse(BaseModel):
    opportunities: list[SEOOpportunityItem]


class KeywordLookupResponse(BaseModel):
    results: list[dict]


class SERPAnalysisResponse(BaseModel):
    """Result of get_serp_analysis — shape varies."""
    model_config = ConfigDict(extra="allow")
