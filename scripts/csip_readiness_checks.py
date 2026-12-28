"""Shared live-readiness checks used by production gate scripts."""

from __future__ import annotations

from typing import Any, Sequence


REQUIRED_READY_CHECKS = (
    "database",
    "pgvector",
    "projects_table",
    "domains_table",
    "pages_table",
    "vector_chunks_table",
    "content_gaps_table",
    "seo_data_table",
    "topic_nodes_table",
    "competitor_domains_table",
    "competitor_pages_table",
    "project_members_table",
    "gap_comments_table",
    "subscriptions_table",
    "usage_records_table",
    "project_billing_override_columns",
    "usage_records_project_scope_columns",
    "page_sitemap_provenance_columns",
    "competitor_sitemap_provenance_columns",
    "document_source_provenance_columns",
    "document_event_audit_columns",
    "gap_collaboration_columns",
    "gap_comment_metadata_columns",
    "strategy_run_audit_columns",
    "strategy_recommendation_evidence_columns",
    "strategy_gap_link_columns",
    "migrations",
    "vector_embedding_dimension",
    "document_sources_table",
    "document_events_table",
    "document_retention_approvals_table",
    "crawl_runs_table",
    "crawl_run_urls_table",
    "strategy_runs_table",
    "strategy_recommendations_table",
    "strategy_recommendation_gap_links_table",
    "strategy_review_events_table",
    "notifications_table",
    "audit_events_table",
    "document_storage",
    "redis",
    "rate_limit",
)


def readiness_failures(
    payload: dict[str, Any],
    required_checks: Sequence[str] = REQUIRED_READY_CHECKS,
) -> list[str]:
    checks = payload.get("checks")
    if not isinstance(checks, dict):
        return ["readiness payload did not include checks"]

    failures: list[str] = []
    for check_name in required_checks:
        check = checks.get(check_name)
        if not isinstance(check, dict):
            failures.append(f"{check_name}: missing")
            continue
        if check.get("ok") is not True:
            status = check.get("status") or "not ok"
            detail = check.get("detail")
            failures.append(f"{check_name}: {status}{f' ({detail})' if detail else ''}")
    return failures
