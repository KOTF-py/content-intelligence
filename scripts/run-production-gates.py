#!/usr/bin/env python3
"""Run Content Intelligence production-readiness gates in a repeatable order.

The individual smoke scripts remain the source of truth for each live drill.
This wrapper gives release operators one checklist, validates obvious
prerequisites up front, and defaults to a dry run unless --execute is passed.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import urlparse, urlunparse


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_PROFILES = {"hetzner", "managed-backend", "local"}
LAUNCH_BACKEND_PROFILES = {"hetzner", "managed-backend"}
MIN_BACKEND_PYTHON = (3, 11)
EXECUTION_REPORT_SCHEMA_VERSION = 13
ARTIFACT_MANIFEST_SCHEMA_VERSION = 1
RUNNER_SCRIPT = "scripts/run-production-gates.py"
ALEMBIC_VERSION_FILE_PATHS = tuple(
    path.relative_to(REPO_ROOT).as_posix()
    for path in sorted((REPO_ROOT / "backend" / "alembic" / "versions").glob("*.py"))
)
GATE_SOURCE_FILE_PATHS = (
    RUNNER_SCRIPT,
    ".env.example",
    "docker-compose.yml",
    "docker-compose.production.yml",
    "scripts/preflight-deployment.py",
    "scripts/smoke-test-readiness.py",
    "scripts/smoke-test-rag-provenance.py",
    "scripts/smoke-test-document-integrity.py",
    "scripts/smoke-test-strategy.py",
    "scripts/smoke-test-strategy-review.py",
    "backend/alembic.ini",
    "backend/alembic/env.py",
    *ALEMBIC_VERSION_FILE_PATHS,
    "backend/requirements.txt",
    "backend/constraints-linux.txt",
    "backend/requirements-ocr.txt",
    "backend/requirements-dev.txt",
    "backend/main.py",
    "backend/config.py",
    "backend/utils/llm_client.py",
    "backend/agents/analysis_agent.py",
    "backend/agents/coverage_scorer.py",
    "backend/agents/orchestrator.py",
    "backend/agents/crawl_agent.py",
    "backend/agents/competitor_agent.py",
    "backend/agents/gap_detection_agent.py",
    "backend/agents/seo_agent.py",
    "backend/api/deps.py",
    "backend/api/project_access.py",
    "backend/api/routes_admin.py",
    "backend/api/routes_billing.py",
    "backend/api/routes_competitors.py",
    "backend/api/routes_coverage.py",
    "backend/api/routes_gaps.py",
    "backend/api/routes_ingest.py",
    "backend/api/routes_notifications.py",
    "backend/api/routes_ontology.py",
    "backend/api/routes_projects.py",
    "backend/api/routes_reports.py",
    "backend/api/routes_seo.py",
    "backend/api/routes_strategy.py",
    "backend/api/routes_tasks.py",
    "backend/api/schemas.py",
    "backend/api/task_registry.py",
    "backend/billing/deps.py",
    "backend/billing/plans.py",
    "backend/billing/stripe_client.py",
    "backend/billing/usage.py",
    "backend/billing/webhooks.py",
    "backend/agents/tools/content_parser.py",
    "backend/agents/tools/seo_api.py",
    "backend/agents/tools/sitemap_parser.py",
    "backend/agents/tools/web_scrape.py",
    "backend/models/audit.py",
    "backend/models/billing.py",
    "backend/models/competitor.py",
    "backend/models/domain.py",
    "backend/models/gap.py",
    "backend/models/notification.py",
    "backend/models/ontology.py",
    "backend/models/strategy.py",
    "backend/models/task_run.py",
    "backend/models/types.py",
    "backend/rag/chunker.py",
    "backend/rag/embeddings.py",
    "backend/rag/reranker.py",
    "backend/rag/search.py",
    "backend/rag/service.py",
    "backend/services/audit_events.py",
    "backend/services/deployment_preflight.py",
    "backend/services/document_integrity.py",
    "backend/services/document_retention.py",
    "backend/services/notifications.py",
    "backend/services/strategy_runs.py",
    "backend/storage/document_storage.py",
    "backend/storage/vector_store.py",
    "backend/tasks/analysis_tasks.py",
    "backend/tasks/celery_app.py",
    "backend/tasks/competitor_tasks.py",
    "backend/tasks/crawl_tasks.py",
    "backend/tasks/retention_tasks.py",
    "backend/tasks/seo_tasks.py",
    "backend/utils/content_storage.py",
    "backend/utils/url.py",
    "backend/tests/test_import_hygiene.py",
    "scripts/smoke-test-retention-cleanup.py",
    "scripts/smoke-test-project-membership.py",
    "scripts/smoke-test-gap-collaboration.py",
    "scripts/smoke-test-sitemap-analysis.py",
    "scripts/smoke-test-billing-override.py",
    "scripts/smoke-test-retention-approval.py",
    "scripts/load-test-ingest.py",
    "scripts/restore-validate-postgres.sh",
)
EXECUTION_REPORT_DURATION_SKEW_TOLERANCE_SECONDS = 5.0
NO_SECRET_ARTIFACT_FILENAMES = (
    "production-gate-plan.json",
    "production-gate-env.template",
    "production-gate-evidence.md",
    "production-gate-commands.txt",
    "production-gate-runbook.md",
)
SECRET_ARTIFACT_FILENAMES = ("production-gate.env",)
PREFLIGHT_ENV_TEMPLATE_ENTRIES = (
    ("CSIP_DEBUG", "false", "Production debug mode must be disabled."),
    ("CSIP_DOCS_ENABLED", "false", "Disable Swagger/OpenAPI docs on production backends."),
    ("CSIP_ALLOW_ANONYMOUS_AUTH", "false", "Anonymous API access must be disabled outside local development."),
    ("CSIP_CLERK_SECRET_KEY", "", "Secret Clerk backend key, or use CSIP_API_TOKEN plus CSIP_API_TOKEN_ORG_ID for machine smoke access."),
    ("CSIP_API_TOKEN", "", "Secret machine token accepted by smoke scripts and API-key automation."),
    ("CSIP_API_TOKEN_ORG_ID", "", "Required when CSIP_API_TOKEN is set; identifies the operator organization."),
    ("CSIP_CORS_ORIGINS", "", "Comma-separated public HTTPS frontend origins allowed to call the backend."),
    ("CSIP_OPENAI_API_KEY", "", "Required for the GPT/OpenAI-first production path."),
    ("CSIP_DEFAULT_LLM", "gpt-4o-mini", "Must be an OpenAI/GPT generation model for core launch proof."),
    ("CSIP_ALLOW_ANTHROPIC_ONLY_LLM", "false", "Keep false for the GPT-first core launch proof."),
    ("CSIP_DATABASE_URL", "", "Production PostgreSQL async URL; managed-backend must use an external host."),
    ("CSIP_DB_POOL_SIZE", "5", "Managed PostgreSQL-friendly starting pool size; tune for the actual plan."),
    ("CSIP_DB_MAX_OVERFLOW", "5", "Managed PostgreSQL-friendly overflow; tune for the actual plan."),
    ("CSIP_REDIS_URL", "", "Production Redis URL with password for workers and cache state."),
    ("CSIP_REDIS_PASSWORD", "", "Redis password when not embedded in CSIP_REDIS_URL."),
    ("CSIP_RATE_LIMIT_ENABLED", "true", "Production rate limiting must stay enabled."),
    ("CSIP_RATE_LIMIT_STORAGE_URL", "", "Shared Redis/Memcached/Mongo rate-limit storage; Redis is recommended."),
    (
        "CSIP_DOCUMENT_STORAGE_BACKEND",
        "",
        "Choose retained-source storage explicitly: postgres, filesystem, or s3. Managed-backend launches should use durable external storage.",
    ),
    ("CSIP_DOCUMENT_STORAGE_PATH", "", "Absolute durable retained-source path when CSIP_DOCUMENT_STORAGE_BACKEND=filesystem."),
    (
        "CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY",
        "",
        "Required for production filesystem retained-source storage, for example host-bind-mount, docker-volume, cloud-volume, network-volume, or kubernetes-persistent-volume.",
    ),
    ("CSIP_DOCUMENT_STORAGE_S3_BUCKET", "", "Retained-source object storage bucket when the retained-source backend is S3-compatible storage."),
    ("CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL", "", "Public HTTPS S3-compatible endpoint when required by the S3 provider."),
    ("CSIP_DOCUMENT_STORAGE_S3_ACCESS_KEY_ID", "", "Retained-source object storage access key."),
    ("CSIP_DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY", "", "Secret retained-source object storage key."),
    (
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY",
        "",
        "Recovery declaration for retained-source originals, for example paired-document-archive, bucket-versioning, or object-lock.",
    ),
    ("CSIP_DATABASE_ENCRYPTION_AT_REST", "", "Declaration for PostgreSQL/pgvector encryption at rest, for example managed-provider."),
    ("CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST", "", "Declaration for retained-source object encryption, for example s3-sse."),
    ("CSIP_BACKUP_ENCRYPTION_AT_REST", "", "Declaration for backup storage encryption, for example s3-sse."),
    ("CSIP_DATABASE_RECOVERY_STRATEGY", "", "Managed PostgreSQL/pgvector recovery declaration, for example managed-pitr."),
    ("CSIP_BILLING_MODE", "disabled", "Keep Stripe out of the default self-hosted/managed-backend gate set."),
    ("CSIP_RESTORE_REQUIRE_CHECKSUM", "1", "Restore validation should require checksum sidecars."),
    (
        "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP",
        "1",
        "Required when CSIP_DOCUMENT_STORAGE_BACKEND=filesystem so restore drills require the paired retained-source archive.",
    ),
    ("CSIP_BACKUP_S3_BUCKET", "", "Backup bucket declaration used by deployment preflight."),
)
RELEASE_ARTIFACT_SECRET_PATTERNS = (
    (
        "OpenAI-style API key",
        re.compile(r"\bsk-(?:proj|live|test)-[A-Za-z0-9_-]{8,}"),
    ),
    (
        "test/live publishable or secret key",
        re.compile(r"\b(?:sk|pk)_(?:live|test)_[A-Za-z0-9_$-]{8,}"),
    ),
    (
        "secret environment assignment",
        re.compile(
            r"(?m)\b(?:"
            r"CSIP_API_TOKEN|"
            r"CSIP_OPENAI_API_KEY|"
            r"OPENAI_API_KEY|"
            r"CSIP_CLERK_SECRET_KEY|"
            r"CLERK_SECRET_KEY|"
            r"CSIP_STRIPE_SECRET_KEY|"
            r"STRIPE_SECRET_KEY|"
            r"CSIP_RAG_PROVENANCE_SMOKE_API_KEY|"
            r"CSIP_DOCUMENT_INTEGRITY_SMOKE_API_KEY|"
            r"CSIP_STRATEGY_SMOKE_API_KEY|"
            r"CSIP_STRATEGY_REVIEW_SMOKE_REVIEWER_API_KEY|"
            r"CSIP_STRATEGY_REVIEW_SMOKE_ADMIN_API_KEY|"
            r"CSIP_RETENTION_CLEANUP_SMOKE_API_KEY|"
            r"CSIP_MEMBERSHIP_SMOKE_ADMIN_API_KEY|"
            r"CSIP_GAP_SMOKE_ADMIN_API_KEY|"
            r"CSIP_SITEMAP_SMOKE_API_KEY|"
            r"CSIP_BILLING_SMOKE_ADMIN_API_KEY|"
            r"CSIP_LOAD_TEST_API_KEY"
            r")[ \t]*=[ \t]*['\"]?[^ \t\r\n#,'\"}]+"
        ),
    ),
)

CORE_GATE_IDS = (
    "preflight",
    "runtime_readiness",
    "rag_provenance",
    "document_integrity",
    "strategy_openai",
    "strategy_review",
    "retention_cleanup",
    "project_membership",
    "gap_collaboration",
    "sitemap_analysis",
)

CORE_GATE_SCRIPT_NAMES = {
    "preflight": "preflight-deployment.py",
    "runtime_readiness": "smoke-test-readiness.py",
    "rag_provenance": "smoke-test-rag-provenance.py",
    "document_integrity": "smoke-test-document-integrity.py",
    "strategy_openai": "smoke-test-strategy.py",
    "strategy_review": "smoke-test-strategy-review.py",
    "retention_cleanup": "smoke-test-retention-cleanup.py",
    "project_membership": "smoke-test-project-membership.py",
    "gap_collaboration": "smoke-test-gap-collaboration.py",
    "sitemap_analysis": "smoke-test-sitemap-analysis.py",
}

CORE_GATE_REQUIRED_VALUE_FLAGS = {
    "runtime_readiness": ("--base-url",),
    "rag_provenance": ("--base-url", "--project-id", "--expected-actor-user-id"),
    "document_integrity": ("--base-url", "--project-id"),
    "strategy_openai": ("--base-url", "--project-id", "--strategy-run-id"),
    "strategy_review": (
        "--base-url",
        "--project-id",
        "--strategy-run-id",
        "--initiator-user-id",
        "--expected-reviewer-user-id",
    ),
    "retention_cleanup": ("--base-url", "--project-id"),
    "project_membership": (
        "--base-url",
        "--project-id",
        "--viewer-user-id",
        "--editor-user-id",
        "--project-admin-user-id",
    ),
    "gap_collaboration": (
        "--base-url",
        "--project-id",
        "--gap-id",
        "--commenter-user-id",
        "--mention-user-id",
    ),
    "sitemap_analysis": ("--base-url", "--project-id", "--domain-id", "--competitor-id", "--strategy-run-id"),
}

CORE_GATE_REQUIRED_EXACT_FLAG_VALUES = {
    "preflight": {"--profile": LAUNCH_BACKEND_PROFILES},
    "strategy_openai": {"--expect-provider": {"openai"}},
}

CORE_GATE_REQUIRED_BOOLEAN_FLAGS = {
    "preflight": ("--require-gpt-first",),
    "strategy_openai": (
        "--require-evidence-quality-audit",
        "--require-input-quality-audit",
        "--require-sitemap-evidence",
        "--require-competitive-sitemap-evidence",
    ),
    "strategy_review": ("--expect-notifications",),
    "gap_collaboration": ("--verify-assignment-notifications",),
    "sitemap_analysis": (
        "--require-strategy-sitemap-context",
        "--require-strategy-sitemap-source-ledger",
    ),
}

CORE_GATE_REQUIRED_MULTI_FLAG_VALUES = {
    "strategy_openai": {
        "--require-input-context": ("gaps", "seo", "owned_sitemap", "competitor_sitemap"),
    },
}

UUID_LAUNCH_ID_ARGS = {
    "project_id",
    "domain_id",
    "competitor_id",
    "gap_id",
    "strategy_run_id",
    "sitemap_strategy_run_id",
    "heuristic_strategy_run_id",
}

CORE_GATE_UUID_FLAGS = {
    "rag_provenance": ("--project-id",),
    "document_integrity": ("--project-id",),
    "strategy_openai": ("--project-id", "--strategy-run-id"),
    "strategy_review": ("--project-id", "--strategy-run-id"),
    "retention_cleanup": ("--project-id",),
    "project_membership": ("--project-id",),
    "gap_collaboration": ("--project-id", "--gap-id"),
    "sitemap_analysis": ("--project-id", "--domain-id", "--competitor-id", "--strategy-run-id"),
}

CORE_GATE_FORBIDDEN_FLAGS = {
    "rag_provenance": (
        "--skip-retrieval-check",
        "--skip-audit-event-check",
        "--skip-ready",
        "--keep-document",
        "--min-vector-score",
    ),
    "document_integrity": (
        "--skip-orphan-scan",
        "--allow-reported-sources",
        "--allow-truncated-report-rows",
        "--skip-vector-repair-action-check",
        "--repair-vector-drift",
        "--cleanup-temporary-storage-orphans",
        "--cleanup-storage-orphans",
        "--skip-ready",
    ),
    "strategy_openai": (
        "--allow-non-openai",
        "--skip-llm-attempt-check",
        "--skip-ready",
    ),
    "strategy_review": (
        "--keep-notification-unread",
        "--keep-status",
        "--skip-audit-event-check",
        "--skip-ready",
    ),
    "retention_cleanup": (
        "--dry-run-only",
        "--skip-post-cleanup-integrity",
        "--allow-existing-storage-orphans",
        "--allow-missing-task-result",
        "--skip-ready",
    ),
    "project_membership": (
        "--skip-audit-event-check",
        "--keep-members",
        "--skip-ready",
    ),
    "gap_collaboration": (
        "--skip-audit-event-check",
        "--keep-members",
        "--keep-notification-unread",
        "--skip-ready",
    ),
    "sitemap_analysis": (
        "--skip-owned",
        "--skip-competitor",
        "--min-owned-sitemap-pages",
        "--min-owned-sitemap-url-pages",
        "--min-owned-chunked-pages",
        "--min-owned-sitemap-lastmod-pages",
        "--min-competitor-pages",
        "--min-competitor-sitemap-metadata-pages",
        "--min-competitor-sitemap-url-pages",
        "--min-competitor-sitemap-pages",
        "--skip-ready",
    ),
}

CORE_GATE_SINGLETON_FLAGS = {
    "preflight": ("--profile",),
    "runtime_readiness": ("--base-url",),
    "rag_provenance": ("--base-url", "--project-id", "--expected-actor-user-id"),
    "document_integrity": ("--base-url", "--project-id"),
    "strategy_openai": (
        "--base-url",
        "--project-id",
        "--strategy-run-id",
        "--expect-provider",
        "--require-input-context",
        "--require-evidence-quality-audit",
        "--require-input-quality-audit",
        "--require-sitemap-evidence",
        "--require-competitive-sitemap-evidence",
    ),
    "strategy_review": (
        "--base-url",
        "--project-id",
        "--strategy-run-id",
        "--initiator-user-id",
        "--expected-reviewer-user-id",
        "--expect-notifications",
    ),
    "retention_cleanup": ("--base-url", "--project-id"),
    "project_membership": (
        "--base-url",
        "--project-id",
        "--viewer-user-id",
        "--editor-user-id",
        "--project-admin-user-id",
    ),
    "gap_collaboration": (
        "--base-url",
        "--project-id",
        "--gap-id",
        "--commenter-user-id",
        "--mention-user-id",
        "--verify-assignment-notifications",
    ),
    "sitemap_analysis": (
        "--base-url",
        "--project-id",
        "--domain-id",
        "--competitor-id",
        "--strategy-run-id",
        "--trigger-owned-crawl",
        "--trigger-competitor-analysis",
        "--require-strategy-sitemap-context",
        "--require-strategy-topic-sitemap-gaps",
        "--require-strategy-intent-sitemap-gaps",
        "--require-strategy-query-intent-gaps",
        "--require-strategy-sitemap-source-ledger",
    ),
}

CORE_GATE_LIVE_USER_PROOF_FLAGS = {
    "rag_provenance": ("--expected-actor-user-id",),
    "strategy_review": ("--expected-reviewer-user-id", "--initiator-user-id"),
    "project_membership": (
        "--viewer-user-id",
        "--editor-user-id",
        "--project-admin-user-id",
    ),
    "gap_collaboration": ("--commenter-user-id", "--mention-user-id"),
}

SYNTHETIC_USER_ID_MARKERS = ("placeholder", "synthetic", "smoke")
SYNTHETIC_LAUNCH_BASE_URLS = frozenset(
    {
        "https://csip.launch.acme.com",
        "https://csip-env.launch.acme.com",
    }
)
SYNTHETIC_LAUNCH_UUID_VALUES = frozenset(
    {
        "11111111-1111-4111-8111-111111111111",
        "11111111-1111-4111-8111-222222222222",
        "22222222-2222-4222-8222-222222222222",
        "33333333-3333-4333-8333-333333333333",
        "44444444-4444-4444-8444-444444444444",
        "55555555-5555-4555-8555-555555555555",
        "66666666-6666-4666-8666-666666666666",
        "77777777-7777-4777-8777-777777777777",
        "88888888-8888-4888-8888-888888888888",
        "99999999-9999-4999-8999-999999999999",
        "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
    }
)

OPTIONAL_GATE_FLAGS = {
    "billing_override": "include_saas",
    "retention_approval": "include_regulated",
    "load_ingest": "include_load",
    "restore_validate": "include_restore",
    "strategy_heuristic": "include_heuristic",
}

LAUNCH_SCOPE_REQUIREMENTS = (
    {
        "id": "core_gate_set",
        "title": "Default core production gate set",
        "description": "Prove the complete default core launch gate set was selected, including deployment preflight.",
        "gate_ids": CORE_GATE_IDS,
    },
    {
        "id": "pgvector",
        "title": "PostgreSQL/pgvector vector store",
        "description": "Prove pgvector-compatible configuration plus live readiness, chunking, integrity, cleanup, and sitemap evidence paths.",
        "gate_ids": (
            "preflight",
            "runtime_readiness",
            "rag_provenance",
            "document_integrity",
            "retention_cleanup",
            "sitemap_analysis",
        ),
    },
    {
        "id": "gpt_first_strategy",
        "title": "GPT/OpenAI-first strategy",
        "description": "Prove preflight rejects Anthropic-only overrides and the core strategy path uses the OpenAI provider with required evidence and input-quality context.",
        "gate_ids": ("preflight", "strategy_openai"),
    },
    {
        "id": "rag_provenance",
        "title": "RAG provenance and document integrity",
        "description": "Prove disposable RAG upload, inventory provenance, citations, audit events, retained bytes, and vector freshness.",
        "gate_ids": ("rag_provenance", "document_integrity"),
    },
    {
        "id": "collaboration",
        "title": "Project collaboration and review workflow",
        "description": "Prove real Clerk roster RBAC, gap comments, mentions, assignment notifications, exact strategy reviewer actor evidence, and strategy review audit trail.",
        "gate_ids": ("project_membership", "gap_collaboration", "strategy_review"),
    },
    {
        "id": "sitemap_strategy",
        "title": "Sitemap-backed strategy evidence",
        "description": "Prove strategy recommendations and sitemap analysis share owned and competitor sitemap context and source ledgers.",
        "gate_ids": ("strategy_openai", "sitemap_analysis"),
    },
)

PRODUCTION_GATE_ARG_ENV_DEFAULTS = {
    "base_url": "CSIP_PRODUCTION_GATE_BASE_URL",
    "project_id": "CSIP_PRODUCTION_GATE_PROJECT_ID",
    "domain_id": "CSIP_PRODUCTION_GATE_DOMAIN_ID",
    "competitor_id": "CSIP_PRODUCTION_GATE_COMPETITOR_ID",
    "gap_id": "CSIP_PRODUCTION_GATE_GAP_ID",
    "viewer_user_id": "CSIP_PRODUCTION_GATE_VIEWER_USER_ID",
    "editor_user_id": "CSIP_PRODUCTION_GATE_EDITOR_USER_ID",
    "project_admin_user_id": "CSIP_PRODUCTION_GATE_PROJECT_ADMIN_USER_ID",
    "commenter_user_id": "CSIP_PRODUCTION_GATE_COMMENTER_USER_ID",
    "mention_user_id": "CSIP_PRODUCTION_GATE_MENTION_USER_ID",
    "strategy_reviewer_user_id": "CSIP_PRODUCTION_GATE_STRATEGY_REVIEWER_USER_ID",
    "strategy_initiator_user_id": "CSIP_PRODUCTION_GATE_STRATEGY_INITIATOR_USER_ID",
    "strategy_run_id": "CSIP_PRODUCTION_GATE_STRATEGY_RUN_ID",
    "sitemap_strategy_run_id": "CSIP_PRODUCTION_GATE_SITEMAP_STRATEGY_RUN_ID",
    "heuristic_strategy_run_id": "CSIP_PRODUCTION_GATE_HEURISTIC_STRATEGY_RUN_ID",
    "rag_expected_actor_user_id": "CSIP_PRODUCTION_GATE_RAG_EXPECTED_ACTOR_USER_ID",
}

PRODUCTION_GATE_ARG_LABELS = {
    "base_url": "Real deployed backend HTTPS origin; no reserved/example/documentation hosts",
    "project_id": "Real target project ID used by project-scoped smoke gates",
    "domain_id": "Real target owned domain ID used by sitemap analysis",
    "competitor_id": "Real target competitor ID used by sitemap analysis",
    "gap_id": "Existing target gap ID used by collaboration checks",
    "viewer_user_id": "Clerk viewer user ID",
    "editor_user_id": "Clerk editor user ID",
    "project_admin_user_id": "Clerk project-admin user ID",
    "commenter_user_id": "Clerk commenter user ID",
    "mention_user_id": "Clerk mentioned user ID",
    "strategy_reviewer_user_id": "Clerk strategy reviewer user ID",
    "strategy_initiator_user_id": "Clerk strategy-run initiator user ID",
    "strategy_run_id": "Required shared OpenAI strategy run ID for strategy, review, and sitemap proof",
    "sitemap_strategy_run_id": "Optional sitemap strategy run ID; must match the shared strategy run ID for core launch proof",
    "heuristic_strategy_run_id": "Optional staging heuristic strategy run ID",
    "rag_expected_actor_user_id": "Expected RAG actor Clerk user ID",
}

PRODUCTION_GATE_ID_ARGS = tuple(
    arg_name for arg_name in PRODUCTION_GATE_ARG_ENV_DEFAULTS if arg_name != "base_url"
)

PRODUCTION_GATE_ARG_FORMAT_HINTS = {
    "project_id": "UUID",
    "domain_id": "UUID",
    "competitor_id": "UUID",
    "gap_id": "UUID",
    "strategy_run_id": "UUID",
    "sitemap_strategy_run_id": "UUID",
    "heuristic_strategy_run_id": "UUID",
}

VERIFICATION_MODE_FORBIDDEN_CONFIG_FLAGS = (
    "--base-url",
    "--project-id",
    "--domain-id",
    "--competitor-id",
    "--gap-id",
    "--viewer-user-id",
    "--editor-user-id",
    "--project-admin-user-id",
    "--commenter-user-id",
    "--mention-user-id",
    "--strategy-reviewer-user-id",
    "--strategy-initiator-user-id",
    "--strategy-run-id",
    "--sitemap-strategy-run-id",
    "--heuristic-strategy-run-id",
    "--rag-expected-actor-user-id",
    "--env-file",
    "--backend-profile",
    "--strict-warnings",
    "--trigger-sitemap-jobs",
    "--require-strategy-topic-sitemap-gaps",
    "--require-strategy-intent-sitemap-gaps",
    "--require-strategy-query-intent-gaps",
    "--include-saas",
    "--include-regulated",
    "--include-load",
    "--include-restore",
    "--include-heuristic",
    "--only-gates",
    "--skip-gates",
    "--skip-reason",
    "--load-requests",
    "--load-concurrency",
    "--load-payload-bytes",
    "--load-max-error-rate",
    "--allow-missing",
    "--verified-plan",
)


@dataclass(frozen=True)
class GateSpec:
    id: str
    description: str
    command: list[str]
    required_args: tuple[str, ...] = ()
    required_env_groups: tuple[tuple[str, ...], ...] = ()
    required_env_values: tuple[tuple[str, str], ...] = ()
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class GatePlan:
    spec: GateSpec
    missing_args: tuple[str, ...]
    missing_env_groups: tuple[tuple[str, ...], ...]
    missing_env_values: tuple[tuple[str, str], ...] = ()
    missing_checks: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return (
            not self.missing_args
            and not self.missing_env_groups
            and not self.missing_env_values
            and not self.missing_checks
        )


@dataclass(frozen=True)
class GateSkip:
    spec: GateSpec
    reason: str


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        raise FileNotFoundError(f"env file not found: {path}")
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def build_env(args: argparse.Namespace) -> dict[str, str]:
    env: dict[str, str] = {}
    for env_file in args.env_file or ():
        env.update(load_env_file(Path(env_file).expanduser()))
    env.update({key: value for key, value in os.environ.items() if value is not None})
    return env


def apply_env_defaults(args: argparse.Namespace, env: Mapping[str, str]) -> argparse.Namespace:
    env_defaulted_args = set(getattr(args, "_env_defaulted_args", ()))
    for attr, env_name in PRODUCTION_GATE_ARG_ENV_DEFAULTS.items():
        current = str(getattr(args, attr, "") or "").strip()
        if current:
            continue
        value = str(env.get(env_name, "") or "").strip()
        if value:
            setattr(args, attr, value)
            env_defaulted_args.add(attr)
    setattr(args, "_env_defaulted_args", env_defaulted_args)
    return args


def _is_local_or_loopback_host(hostname: str) -> bool:
    normalized = hostname.rstrip(".").lower()
    if normalized in {"localhost", "localhost.localdomain"} or normalized.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(normalized)
    except ValueError:
        return False
    return address.is_loopback


def _is_reserved_or_documentation_host(hostname: str) -> bool:
    normalized = hostname.rstrip(".").lower()
    reserved_suffixes = (".example", ".invalid", ".localhost", ".test")
    reserved_domains = ("example.com", "example.net", "example.org")
    documentation_domains = ("yourdomain.com", "your-domain.com")
    if normalized in {"example", "invalid", "localhost", "test"}:
        return True
    if normalized.endswith(reserved_suffixes):
        return True
    if any(normalized == domain or normalized.endswith(f".{domain}") for domain in reserved_domains):
        return True
    return any(normalized == domain or normalized.endswith(f".{domain}") for domain in documentation_domains)


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except (TypeError, ValueError, AttributeError):
        return False
    return True


def _uuid_flag_errors(gate_id: str, flag: str, value: str) -> list[str]:
    errors: list[str] = []
    if any(char.isspace() for char in value) or any(ord(char) < 32 or ord(char) == 127 for char in value):
        errors.append(f"top-level core gate {gate_id} command flag {flag} contains whitespace or control characters")
        return errors
    if not _is_uuid(value):
        errors.append(f"top-level core gate {gate_id} command flag {flag} must be a UUID")
    return errors


def validate_launch_inputs(args: argparse.Namespace) -> argparse.Namespace:
    raw_base_url = str(args.base_url or "").strip()
    if raw_base_url:
        if any(char.isspace() for char in raw_base_url) or any(
            ord(char) < 32 or ord(char) == 127 for char in raw_base_url
        ):
            raise ValueError("--base-url must not contain whitespace or control characters")
        parsed = urlparse(raw_base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("--base-url must be an http(s) origin")
        try:
            hostname = parsed.hostname
            _port = parsed.port
        except ValueError as exc:
            raise ValueError("--base-url must include a valid host and port") from exc
        if not hostname:
            raise ValueError("--base-url must include a host")
        if parsed.username or parsed.password:
            raise ValueError("--base-url must not include credentials")
        if parsed.params or parsed.query or parsed.fragment:
            raise ValueError("--base-url must not include params, query, or fragment")
        if parsed.path not in {"", "/"}:
            raise ValueError("--base-url must be an origin without a path")
        if args.backend_profile != "local" and parsed.scheme != "https":
            raise ValueError("--base-url must use https for hetzner and managed-backend profiles")
        if args.backend_profile != "local" and _is_local_or_loopback_host(hostname):
            raise ValueError("--base-url must not use localhost or loopback for hetzner and managed-backend profiles")
        if args.backend_profile != "local" and _is_reserved_or_documentation_host(hostname):
            raise ValueError(
                "--base-url must not use reserved or documentation example hosts "
                "for hetzner and managed-backend profiles"
            )
        normalized = urlunparse((parsed.scheme, parsed.netloc, "", "", "", ""))
        setattr(args, "base_url", normalized)

    for attr in PRODUCTION_GATE_ID_ARGS:
        value = str(getattr(args, attr, "") or "")
        if any(char.isspace() for char in value):
            raise ValueError(f"--{attr.replace('_', '-')} must not contain whitespace")
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError(f"--{attr.replace('_', '-')} must not contain control characters")
        if value and attr in UUID_LAUNCH_ID_ARGS and not _is_uuid(value):
            raise ValueError(f"--{attr.replace('_', '-')} must be a UUID")
    if (
        str(getattr(args, "strategy_run_id", "") or "").strip()
        and str(getattr(args, "sitemap_strategy_run_id", "") or "").strip()
        and args.strategy_run_id != args.sitemap_strategy_run_id
    ):
        raise ValueError(
            "--sitemap-strategy-run-id must match --strategy-run-id for core launch proof; "
            "use the standalone sitemap smoke script for separate sitemap-only drills"
        )
    return args


def _split_gate_ids(raw_values: Sequence[str] | None) -> set[str]:
    selected: set[str] = set()
    for raw_value in raw_values or ():
        for item in raw_value.split(","):
            gate_id = item.strip()
            if gate_id:
                selected.add(gate_id)
    return selected


def _parse_skip_reasons(raw_values: Sequence[str] | None) -> dict[str, str]:
    reasons: dict[str, str] = {}
    for raw_value in raw_values or ():
        if "=" not in raw_value:
            raise ValueError("--skip-reason must use gate_id=reason")
        gate_id, reason = raw_value.split("=", 1)
        gate_id = gate_id.strip()
        reason = reason.strip()
        if not gate_id or not reason:
            raise ValueError("--skip-reason must use gate_id=reason with non-empty gate ID and reason")
        reasons[gate_id] = reason
    return reasons


def _script(name: str, *args: str) -> list[str]:
    return [sys.executable, str(SCRIPTS_DIR / name), *args]


def _base_project_args(args: argparse.Namespace) -> list[str]:
    return ["--base-url", args.base_url or "", "--project-id", args.project_id or ""]


def _preflight_command(args: argparse.Namespace) -> list[str]:
    command = _script(
        "preflight-deployment.py",
        "--profile",
        args.backend_profile,
        "--require-gpt-first",
    )
    for env_file in args.env_file or ():
        command.extend(["--env-file", env_file])
    if args.strict_warnings:
        command.append("--strict-warnings")
    return command


def _preflight_missing_checks(args: argparse.Namespace, env: Mapping[str, str]) -> tuple[str, ...]:
    if str(args.backend_profile).strip() not in BACKEND_PROFILES:
        return (f"preflight.unsupported_profile:{args.backend_profile}",)

    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    try:
        from services.deployment_preflight import run_deployment_preflight
    except Exception as exc:  # pragma: no cover - defensive release-tool guard
        return (f"preflight.import_error:{type(exc).__name__}",)

    try:
        report = run_deployment_preflight(
            env,
            profile=args.backend_profile,
            require_gpt_first=True,
            python_version=tuple(sys.version_info[:3]),
        )
    except Exception as exc:  # pragma: no cover - defensive release-tool guard
        return (f"preflight.error:{type(exc).__name__}",)

    missing: list[str] = []
    for finding in report.get("findings", []):
        if not isinstance(finding, dict):
            continue
        level = str(finding.get("level", ""))
        if level != "fail" and not (args.strict_warnings and level == "warn"):
            continue
        code = str(finding.get("code", "")).strip()
        if code:
            missing.append(f"{level}:{code}")
    return tuple(missing)


def _rag_provenance_command(args: argparse.Namespace) -> list[str]:
    command = _script("smoke-test-rag-provenance.py", *_base_project_args(args))
    if args.rag_expected_actor_user_id:
        command.extend(["--expected-actor-user-id", args.rag_expected_actor_user_id])
    return command


def _strategy_openai_command(args: argparse.Namespace) -> list[str]:
    command = _script("smoke-test-strategy.py", *_base_project_args(args))
    if args.strategy_run_id:
        command.extend(["--strategy-run-id", args.strategy_run_id])
    command.extend(
        [
            "--expect-provider",
            "openai",
            "--require-input-context",
            "gaps",
            "seo",
            "owned_sitemap",
            "competitor_sitemap",
            "--require-evidence-quality-audit",
            "--require-input-quality-audit",
            "--require-sitemap-evidence",
            "--require-competitive-sitemap-evidence",
        ]
    )
    return command


def _strategy_review_command(args: argparse.Namespace) -> list[str]:
    command = _script(
        "smoke-test-strategy-review.py",
        *_base_project_args(args),
        "--expected-reviewer-user-id",
        args.strategy_reviewer_user_id or "",
        "--initiator-user-id",
        args.strategy_initiator_user_id or "",
        "--expect-notifications",
    )
    if args.strategy_run_id:
        command.extend(["--strategy-run-id", args.strategy_run_id])
    return command


def all_gate_specs(args: argparse.Namespace) -> dict[str, GateSpec]:
    common_auth = ("CSIP_API_TOKEN",)
    return {
        "preflight": GateSpec(
            id="preflight",
            description="Validate deployment environment variables for the selected backend profile.",
            command=_preflight_command(args),
            evidence=(
                "Text or JSON preflight output for the selected backend profile with zero fail findings.",
            ),
        ),
        "runtime_readiness": GateSpec(
            id="runtime_readiness",
            description="Verify live /health and /health/ready, including pgvector, Alembic, storage, Redis, and schema checks.",
            command=_script("smoke-test-readiness.py", "--base-url", args.base_url or ""),
            required_args=("base_url",),
            evidence=(
                "Readiness smoke output proving /health and /health/ready passed on the target backend.",
                "Captured /health/ready body showing database, pgvector, Alembic, storage, Redis, and schema checks.",
            ),
        ),
        "rag_provenance": GateSpec(
            id="rag_provenance",
            description="Upload a disposable RAG document and verify inventory, provenance, retrieval, and audit evidence.",
            command=_rag_provenance_command(args),
            required_args=("base_url", "project_id", "rag_expected_actor_user_id"),
            required_env_groups=(
                ("CSIP_RAG_PROVENANCE_SMOKE_BEARER_TOKEN",),
            ),
            evidence=(
                "RAG provenance smoke output showing a Clerk bearer upload, inventory provenance, pgvector chunks, vector-backed retrieval citation, document event, and audit event.",
                "Expected actor user ID evidence across upload, inventory, retrieval citation, document event, and audit event.",
            ),
        ),
        "document_integrity": GateSpec(
            id="document_integrity",
            description="Verify retained-source bytes, pgvector chunks, vector freshness, and storage orphan posture.",
            command=_script("smoke-test-document-integrity.py", *_base_project_args(args)),
            required_args=("base_url", "project_id"),
            required_env_groups=(
                ("CSIP_DOCUMENT_INTEGRITY_SMOKE_API_KEY", "CSIP_DOCUMENT_INTEGRITY_SMOKE_BEARER_TOKEN", *common_auth),
            ),
            evidence=(
                "Document integrity smoke output showing retained-source checksum/size, pgvector chunk count, vector freshness, and orphan posture.",
            ),
        ),
        "strategy_openai": GateSpec(
            id="strategy_openai",
            description="Trigger or inspect an OpenAI/GPT-backed strategy run with evidence, sitemap, and input-quality checks.",
            command=_strategy_openai_command(args),
            required_args=("base_url", "project_id", "strategy_run_id"),
            required_env_groups=(
                ("CSIP_STRATEGY_SMOKE_API_KEY", "CSIP_STRATEGY_SMOKE_BEARER_TOKEN", *common_auth),
                ("CSIP_OPENAI_API_KEY",),
            ),
            evidence=(
                "Strategy smoke output showing --expect-provider openai passed and llm_attempts include a succeeded OpenAI/GPT attempt matching the completed run model.",
                "Evidence-quality and input-quality audit checks passed with gap, SEO, owned sitemap, and competitor sitemap context.",
                "Stored recommendation evidence includes sitemap and competitive sitemap citations.",
            ),
        ),
        "strategy_review": GateSpec(
            id="strategy_review",
            description="Verify recommendation review comments, exact Clerk reviewer actor evidence, status changes, audit trail, and initiator notifications.",
            command=_strategy_review_command(args),
            required_args=(
                "base_url",
                "project_id",
                "strategy_run_id",
                "strategy_reviewer_user_id",
                "strategy_initiator_user_id",
            ),
            required_env_groups=(
                ("CSIP_STRATEGY_REVIEW_SMOKE_REVIEWER_BEARER_TOKEN",),
                ("CSIP_STRATEGY_REVIEW_SMOKE_ADMIN_API_KEY", "CSIP_STRATEGY_REVIEW_SMOKE_ADMIN_BEARER_TOKEN", *common_auth),
                ("CSIP_STRATEGY_REVIEW_SMOKE_INITIATOR_BEARER_TOKEN",),
            ),
            evidence=(
                "Strategy review smoke output showing the expected Clerk reviewer actor on the comment, status change, audit trail, and initiator notification checks.",
            ),
        ),
        "retention_cleanup": GateSpec(
            id="retention_cleanup",
            description="Create an expired retained upload and verify queued cleanup removes rows, chunks, bytes, and orphans.",
            command=_script("smoke-test-retention-cleanup.py", *_base_project_args(args)),
            required_args=("base_url", "project_id"),
            required_env_groups=(
                ("CSIP_RETENTION_CLEANUP_SMOKE_API_KEY", "CSIP_RETENTION_CLEANUP_SMOKE_BEARER_TOKEN", *common_auth),
            ),
            evidence=(
                "Retention cleanup smoke output showing expired source cleanup removed SQL rows, retained bytes, pgvector chunks, and orphans.",
            ),
        ),
        "project_membership": GateSpec(
            id="project_membership",
            description="Verify real Clerk viewer/editor/project-admin bearer sessions against project roster RBAC.",
            command=_script(
                "smoke-test-project-membership.py",
                *_base_project_args(args),
                "--viewer-user-id",
                args.viewer_user_id or "",
                "--editor-user-id",
                args.editor_user_id or "",
                "--project-admin-user-id",
                args.project_admin_user_id or "",
            ),
            required_args=("base_url", "project_id", "viewer_user_id", "editor_user_id", "project_admin_user_id"),
            required_env_groups=(
                ("CSIP_MEMBERSHIP_SMOKE_ADMIN_API_KEY", "CSIP_MEMBERSHIP_SMOKE_ADMIN_BEARER_TOKEN", *common_auth),
                ("CSIP_MEMBERSHIP_SMOKE_VIEWER_BEARER_TOKEN",),
                ("CSIP_MEMBERSHIP_SMOKE_EDITOR_BEARER_TOKEN",),
                ("CSIP_MEMBERSHIP_SMOKE_PROJECT_ADMIN_BEARER_TOKEN",),
            ),
            evidence=(
                "Project membership smoke output showing real viewer, editor, and project-admin Clerk sessions enforced roster RBAC.",
                "Admin-denial/project-admin add-remove/audit evidence from the smoke run.",
            ),
        ),
        "gap_collaboration": GateSpec(
            id="gap_collaboration",
            description="Verify real Clerk collaboration comments, @mentions, notifications, assignment, and audit events.",
            command=_script(
                "smoke-test-gap-collaboration.py",
                *_base_project_args(args),
                "--gap-id",
                args.gap_id or "",
                "--commenter-user-id",
                args.commenter_user_id or "",
                "--mention-user-id",
                args.mention_user_id or "",
                "--verify-assignment-notifications",
            ),
            required_args=("base_url", "project_id", "gap_id", "commenter_user_id", "mention_user_id"),
            required_env_groups=(
                ("CSIP_GAP_SMOKE_ADMIN_API_KEY", "CSIP_GAP_SMOKE_ADMIN_BEARER_TOKEN", *common_auth),
                ("CSIP_GAP_SMOKE_COMMENTER_BEARER_TOKEN",),
                ("CSIP_GAP_SMOKE_MENTION_BEARER_TOKEN",),
            ),
            evidence=(
                "Gap collaboration smoke output showing comment, actor/event-linked mention notification, assignment notification, status notification, and audit events.",
            ),
        ),
        "sitemap_analysis": GateSpec(
            id="sitemap_analysis",
            description="Verify owner and competitor sitemap metadata, freshness, pgvector evidence, and strategy source ledger.",
            command=_sitemap_command(args),
            required_args=("base_url", "project_id", "domain_id", "competitor_id", "strategy_run_id"),
            required_env_groups=(("CSIP_SITEMAP_SMOKE_API_KEY", "CSIP_SITEMAP_SMOKE_BEARER_TOKEN", *common_auth),),
            evidence=(
                "Sitemap analysis smoke output showing owned and competitor sitemap metadata, pgvector evidence, and freshness.",
                "Strategy source ledger evidence for the selected owned domain and competitor sitemap inputs.",
                "Strict sitemap gap evidence when --require-strategy-topic/intent/query sitemap flags are selected.",
            ),
        ),
        "billing_override": GateSpec(
            id="billing_override",
            description="In SaaS mode, prove project-level payment gateway exemption, restore, and audit evidence.",
            command=_script(
                "smoke-test-billing-override.py",
                *_base_project_args(args),
                "--require-global-stripe",
            ),
            required_args=("base_url", "project_id"),
            required_env_groups=(
                ("CSIP_BILLING_SMOKE_ADMIN_API_KEY", "CSIP_BILLING_SMOKE_ADMIN_BEARER_TOKEN", *common_auth),
            ),
            required_env_values=(("CSIP_BILLING_MODE", "stripe"),),
            evidence=(
                "SaaS-only billing override smoke output showing Stripe-gated exemption, blocked checkout, restore, and audit evidence.",
            ),
        ),
        "retention_approval": GateSpec(
            id="retention_approval",
            description="For regulated deployments, verify two-admin protected-document approval and consumption.",
            command=_script("smoke-test-retention-approval.py", *_base_project_args(args)),
            required_args=("base_url", "project_id"),
            required_env_groups=(
                (
                    "CSIP_RETENTION_SMOKE_REQUESTER_API_KEY",
                    "CSIP_RETENTION_SMOKE_REQUESTER_BEARER_TOKEN",
                    *common_auth,
                ),
                ("CSIP_RETENTION_SMOKE_REVIEWER_API_KEY", "CSIP_RETENTION_SMOKE_REVIEWER_BEARER_TOKEN"),
            ),
            evidence=(
                "Regulated retention approval smoke output showing requester/reviewer separation, approval consumption, delete, and cleanup evidence.",
            ),
        ),
        "load_ingest": GateSpec(
            id="load_ingest",
            description="Run concurrent retained-source upload load testing with checksum download and cleanup.",
            command=_script(
                "load-test-ingest.py",
                *_base_project_args(args),
                "--requests",
                str(args.load_requests),
                "--concurrency",
                str(args.load_concurrency),
                "--payload-bytes",
                str(args.load_payload_bytes),
                "--max-error-rate",
                str(args.load_max_error_rate),
                "--verify-download",
                "--delete-after",
            ),
            required_args=("base_url", "project_id"),
            required_env_groups=(("CSIP_LOAD_TEST_API_KEY", "CSIP_LOAD_TEST_BEARER_TOKEN", *common_auth),),
            evidence=(
                "Load ingest output showing request count, concurrency, latency, error rate, checksum download verification, and cleanup.",
            ),
        ),
        "restore_validate": GateSpec(
            id="restore_validate",
            description="Run the checksum-aware PostgreSQL/pgvector restore validator against the configured backup.",
            command=[str(SCRIPTS_DIR / "restore-validate-postgres.sh")],
            required_env_groups=(("CSIP_RESTORE_BACKUP_FILE", "CSIP_BACKUP_DIR"),),
            evidence=(
                "Restore validator output showing checksum verification, temporary restore success, pgvector extension/dimension checks, and enterprise schema checks.",
                "Retained-source archive validation output when filesystem document storage or paired archive recovery applies.",
            ),
        ),
        "strategy_heuristic": GateSpec(
            id="strategy_heuristic",
            description="Validate a deterministic heuristic strategy fallback run in staging.",
            command=_script(
                "smoke-test-strategy.py",
                *_base_project_args(args),
                "--strategy-run-id",
                args.heuristic_strategy_run_id or "",
                "--expect-provider",
                "heuristic",
            ),
            required_args=("base_url", "project_id", "heuristic_strategy_run_id"),
            required_env_groups=(("CSIP_STRATEGY_SMOKE_API_KEY", "CSIP_STRATEGY_SMOKE_BEARER_TOKEN", *common_auth),),
            evidence=(
                "Staging-only heuristic strategy smoke output showing the deterministic fallback run passed.",
            ),
        ),
    }


def _sitemap_command(args: argparse.Namespace) -> list[str]:
    command = _script(
        "smoke-test-sitemap-analysis.py",
        *_base_project_args(args),
        "--domain-id",
        args.domain_id or "",
        "--competitor-id",
        args.competitor_id or "",
        "--require-strategy-sitemap-context",
        "--require-strategy-sitemap-source-ledger",
    )
    strategy_run_id = args.sitemap_strategy_run_id or args.strategy_run_id
    if strategy_run_id:
        command.extend(["--strategy-run-id", strategy_run_id])
    if args.trigger_sitemap_jobs:
        command.extend(["--trigger-owned-crawl", "--trigger-competitor-analysis"])
    if args.require_strategy_topic_sitemap_gaps:
        command.append("--require-strategy-topic-sitemap-gaps")
    if args.require_strategy_intent_sitemap_gaps:
        command.append("--require-strategy-intent-sitemap-gaps")
    if args.require_strategy_query_intent_gaps:
        command.append("--require-strategy-query-intent-gaps")
    return command


def selected_gate_ids(args: argparse.Namespace, specs: Mapping[str, GateSpec]) -> list[str]:
    selected, skip, _skip_reasons = resolved_gate_selection(args, specs)
    selected -= skip
    return [gate_id for gate_id in specs if gate_id in selected]


def resolved_gate_selection(
    args: argparse.Namespace,
    specs: Mapping[str, GateSpec],
) -> tuple[set[str], set[str], dict[str, str]]:
    only = _split_gate_ids(args.only_gates)
    skip = _split_gate_ids(args.skip_gates)
    skip_reasons = _parse_skip_reasons(args.skip_reason)
    unknown = (only | skip | set(skip_reasons)) - set(specs)
    if unknown:
        raise ValueError(f"unknown gate id(s): {', '.join(sorted(unknown))}")

    if only:
        selected = only
    else:
        selected = set(CORE_GATE_IDS)
        for gate_id, flag_name in OPTIONAL_GATE_FLAGS.items():
            if getattr(args, flag_name):
                selected.add(gate_id)

    unselected_skip = skip - selected
    if unselected_skip:
        raise ValueError(f"cannot skip gate(s) that are not selected: {', '.join(sorted(unselected_skip))}")
    missing_reasons = skip - set(skip_reasons)
    if missing_reasons:
        raise ValueError(f"skip reason required for skipped gate(s): {', '.join(sorted(missing_reasons))}")
    extra_reasons = set(skip_reasons) - skip
    if extra_reasons:
        raise ValueError(
            "skip reason provided for gate(s) not listed in --skip-gates: "
            + ", ".join(sorted(extra_reasons))
        )

    return set(selected), skip, skip_reasons


def missing_for_gate(spec: GateSpec, args: argparse.Namespace, env: Mapping[str, str]) -> GatePlan:
    missing_args = tuple(name for name in spec.required_args if not str(getattr(args, name, "") or "").strip())
    missing_env_groups = tuple(
        group
        for group in spec.required_env_groups
        if not any(str(env.get(name, "")).strip() for name in group)
    )
    missing_env_values = tuple(
        (name, expected)
        for name, expected in spec.required_env_values
        if str(env.get(name, "")).strip() != expected
    )
    missing_checks = _preflight_missing_checks(args, env) if spec.id == "preflight" else ()
    return GatePlan(
        spec=spec,
        missing_args=missing_args,
        missing_env_groups=missing_env_groups,
        missing_env_values=missing_env_values,
        missing_checks=missing_checks,
    )


def build_plan(args: argparse.Namespace, env: Mapping[str, str]) -> list[GatePlan]:
    specs = all_gate_specs(args)
    gate_ids = selected_gate_ids(args, specs)
    return [missing_for_gate(specs[gate_id], args, env) for gate_id in gate_ids]


def build_skips(args: argparse.Namespace) -> list[GateSkip]:
    specs = all_gate_specs(args)
    selected, skip, skip_reasons = resolved_gate_selection(args, specs)
    selected_skips = selected & skip
    return [GateSkip(spec=specs[gate_id], reason=skip_reasons[gate_id]) for gate_id in specs if gate_id in selected_skips]


def validate_command_modes(args: argparse.Namespace) -> None:
    output_modes = [
        ("--json", args.json),
        ("--env-template", args.env_template),
        ("--evidence-checklist", args.evidence_checklist),
    ]
    selected_output_modes = [name for name, enabled in output_modes if enabled]
    if len(selected_output_modes) > 1:
        raise ValueError("choose only one output mode: " + ", ".join(selected_output_modes))
    if args.execute and selected_output_modes:
        raise ValueError("--execute cannot be combined with output-only mode " + selected_output_modes[0])


def gate_plan_to_dict(plan: GatePlan) -> dict[str, Any]:
    return {
        "id": plan.spec.id,
        "description": plan.spec.description,
        "ready": plan.ready,
        "missing_args": list(plan.missing_args),
        "missing_env_groups": [list(group) for group in plan.missing_env_groups],
        "missing_env_values": [
            {"name": name, "expected": expected}
            for name, expected in plan.missing_env_values
        ],
        "missing_checks": list(plan.missing_checks),
        "command": plan.spec.command,
        "evidence": list(plan.spec.evidence),
    }


def gate_skip_to_dict(skip: GateSkip) -> dict[str, Any]:
    return {
        "id": skip.spec.id,
        "description": skip.spec.description,
        "reason": skip.reason,
    }


def _launch_requirement_status(gate_statuses: Sequence[Mapping[str, Any]]) -> str:
    statuses = {str(gate.get("status", "")) for gate in gate_statuses}
    if "missing_prerequisites" in statuses:
        return "missing_prerequisites"
    if "skipped" in statuses:
        return "deferred"
    if "not_selected" in statuses:
        return "not_selected"
    return "ready"


def launch_scope_report(plans: Sequence[GatePlan], skips: Sequence[GateSkip]) -> list[dict[str, Any]]:
    plan_by_id = {plan.spec.id: plan for plan in plans}
    skip_by_id = {skip.spec.id: skip for skip in skips}
    rows: list[dict[str, Any]] = []
    for requirement in LAUNCH_SCOPE_REQUIREMENTS:
        gate_statuses: list[dict[str, Any]] = []
        for gate_id in requirement["gate_ids"]:
            if gate_id in plan_by_id:
                plan = plan_by_id[gate_id]
                if plan.ready:
                    gate_statuses.append({"id": gate_id, "status": "ready"})
                    continue
                gate_statuses.append(
                    {
                        "id": gate_id,
                        "status": "missing_prerequisites",
                        "missing_args": list(plan.missing_args),
                        "missing_env_groups": [list(group) for group in plan.missing_env_groups],
                        "missing_env_values": [
                            {"name": name, "expected": expected}
                            for name, expected in plan.missing_env_values
                        ],
                        "missing_checks": list(plan.missing_checks),
                    }
                )
                continue
            if gate_id in skip_by_id:
                gate_statuses.append(
                    {
                        "id": gate_id,
                        "status": "skipped",
                        "reason": skip_by_id[gate_id].reason,
                    }
                )
                continue
            gate_statuses.append({"id": gate_id, "status": "not_selected"})
        rows.append(
            {
                "id": requirement["id"],
                "title": requirement["title"],
                "description": requirement["description"],
                "status": _launch_requirement_status(gate_statuses),
                "gates": gate_statuses,
            }
        )
    return rows


def optional_billing_report(plans: Sequence[GatePlan], skips: Sequence[GateSkip]) -> dict[str, Any]:
    plan_by_id = {plan.spec.id: plan for plan in plans}
    skip_by_id = {skip.spec.id: skip for skip in skips}
    if "billing_override" in plan_by_id:
        plan = plan_by_id["billing_override"]
        return {
            "id": "stripe_billing",
            "title": "Stripe/SaaS billing gate",
            "status": "ready" if plan.ready else "missing_prerequisites",
            "gate": gate_plan_to_dict(plan),
            "description": "Selected only when the target launch intentionally runs CSIP_BILLING_MODE=stripe.",
        }
    if "billing_override" in skip_by_id:
        return {
            "id": "stripe_billing",
            "title": "Stripe/SaaS billing gate",
            "status": "deferred",
            "gate": gate_skip_to_dict(skip_by_id["billing_override"]),
            "description": "SaaS billing was selected and then explicitly skipped with a recorded reason.",
        }
    return {
        "id": "stripe_billing",
        "title": "Stripe/SaaS billing gate",
        "status": "excluded_optional",
        "gate": "billing_override",
        "description": "Excluded from the core self-hosted/managed-backend gate set unless --include-saas is selected.",
    }


def _repo_file_sha256(relative_path: str) -> str:
    return hashlib.sha256((REPO_ROOT / relative_path).read_bytes()).hexdigest()


def runner_source_sha256() -> str:
    return _repo_file_sha256(RUNNER_SCRIPT)


def source_file_metadata() -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for relative_path in GATE_SOURCE_FILE_PATHS:
        path = REPO_ROOT / relative_path
        files.append(
            {
                "path": relative_path,
                "sha256": _repo_file_sha256(relative_path),
                "bytes": path.stat().st_size,
            }
        )
    return files


def runner_metadata(backend_profile: str) -> dict[str, Any]:
    return {
        "script": RUNNER_SCRIPT,
        "source_sha256": runner_source_sha256(),
        "source_files": source_file_metadata(),
        "backend_profile": backend_profile,
        "launch_backend_profiles": sorted(LAUNCH_BACKEND_PROFILES),
        "core_gate_ids": list(CORE_GATE_IDS),
        "optional_gate_ids": list(OPTIONAL_GATE_FLAGS),
        "launch_scope_requirement_ids": [
            str(requirement["id"]) for requirement in LAUNCH_SCOPE_REQUIREMENTS
        ],
    }


def gate_plan_report(
    plans: Sequence[GatePlan],
    skips: Sequence[GateSkip],
    backend_profile: str = "hetzner",
) -> dict[str, Any]:
    launch_scope = launch_scope_report(plans, skips)
    return {
        "execution_report_schema_version": EXECUTION_REPORT_SCHEMA_VERSION,
        "runner": runner_metadata(backend_profile),
        "summary": gate_plan_summary(plans, skips, launch_scope),
        "launch_scope": launch_scope,
        "optional_billing": optional_billing_report(plans, skips),
        "gates": [gate_plan_to_dict(plan) for plan in plans],
        "skipped_gates": [gate_skip_to_dict(skip) for skip in skips],
    }


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.expanduser().read_bytes()).hexdigest()


def verified_plan_manifest_artifact(plan_path: Path) -> tuple[dict[str, Any] | None, str | None]:
    manifest_path = plan_path.parent / "production-gate-manifest.json"
    if not manifest_path.exists():
        return (
            None,
            "--verified-plan requires production-gate-manifest.json beside the plan; "
            "regenerate the artifact bundle before executing",
        )
    try:
        resolved_manifest_path = manifest_path.resolve()
        digest = _file_sha256(resolved_manifest_path)
    except OSError as exc:
        return None, f"--verified-plan artifact manifest could not be hashed: {exc}"
    return {
        "path": str(resolved_manifest_path),
        "sha256": digest,
        "archive_filename": resolved_manifest_path.name,
    }, None


def verified_plan_artifact(path: Path, expected_report: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str | None, int]:
    artifact_path = path.expanduser().resolve()
    manifest_artifact, manifest_error = verified_plan_manifest_artifact(artifact_path)
    if manifest_error:
        return None, manifest_error, 2
    bundle_result = verify_artifact_bundle(artifact_path.parent)
    if bundle_result != 0:
        return None, "--verified-plan artifact bundle did not pass verification", bundle_result
    result = verify_plan_report(artifact_path)
    if result != 0:
        return None, "--verified-plan did not pass verification", result
    try:
        report = json.loads(artifact_path.read_text(encoding="utf-8"))
    except OSError as exc:
        return None, f"--verified-plan could not be read after verification: {exc}", 2
    except json.JSONDecodeError as exc:
        return None, f"--verified-plan became invalid JSON after verification: {exc}", 2
    if report != dict(expected_report):
        return (
            None,
            "--verified-plan does not match the current runner configuration; regenerate the artifact bundle before executing",
            1,
        )
    try:
        digest = _file_sha256(artifact_path)
    except OSError as exc:
        return None, f"--verified-plan could not be hashed after verification: {exc}", 2
    artifact = {
        "path": str(artifact_path),
        "sha256": digest,
        "archive_filename": artifact_path.name,
    }
    if manifest_artifact:
        artifact["artifact_manifest"] = manifest_artifact
    return artifact, None, 0


def _scope_status(scope: Sequence[Mapping[str, Any]], requirement_id: str) -> str:
    for requirement in scope:
        if requirement.get("id") == requirement_id:
            return str(requirement.get("status", "unknown"))
    return "unknown"


def gate_plan_summary(
    plans: Sequence[GatePlan],
    skips: Sequence[GateSkip],
    launch_scope: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    ready_count = sum(1 for plan in plans if plan.ready)
    missing_count = sum(1 for plan in plans if not plan.ready)
    scope = launch_scope if launch_scope is not None else launch_scope_report(plans, skips)
    core_launch_status = _scope_status(scope, "core_gate_set")
    return {
        "selected_gates": len(plans) + len(skips),
        "ready_gates": ready_count,
        "missing_gates": missing_count,
        "skipped_gates": len(skips),
        "core_launch_status": core_launch_status,
        "core_launch_ready": core_launch_status == "ready",
    }


def print_plan(plans: Sequence[GatePlan], skips: Sequence[GateSkip] = ()) -> None:
    print("Content Intelligence production gate plan")
    summary = gate_plan_summary(plans, skips)
    print(
        "Summary: "
        f"{summary['ready_gates']} ready, "
        f"{summary['missing_gates']} missing, "
        f"{summary['skipped_gates']} skipped, "
        f"{summary['selected_gates']} selected"
    )
    print(f"Core launch status: {summary['core_launch_status']}")
    if not plans:
        print("No selected gates will run.")
    for index, plan in enumerate(plans, start=1):
        status = "ready" if plan.ready else "missing"
        print(f"{index}. [{status}] {plan.spec.id}: {plan.spec.description}")
        if plan.missing_args:
            print("   missing args: " + ", ".join(f"--{name.replace('_', '-')}" for name in plan.missing_args))
        for group in plan.missing_env_groups:
            print("   missing one of env: " + ", ".join(group))
        for name, expected in plan.missing_env_values:
            print(f"   missing env value: {name}={expected}")
        if plan.missing_checks:
            print("   failing checks: " + ", ".join(plan.missing_checks))
        print("   command: " + " ".join(plan.spec.command))
    if skips:
        print("\nSkipped gates")
        for skip in skips:
            print(f"- {skip.spec.id}: {skip.reason}")


def _launch_input_template_lines(plans: Sequence[GatePlan]) -> list[str]:
    if not plans:
        return []
    required_args = {arg_name for plan in plans for arg_name in plan.spec.required_args}
    lines = [
        "# Runner launch inputs",
        "# Supply these here or as CLI flags; explicit CLI flags take precedence.",
        "# Leave optional values blank unless the selected target evidence needs them.",
        "",
    ]
    emitted_any = False
    for attr, env_name in PRODUCTION_GATE_ARG_ENV_DEFAULTS.items():
        label = PRODUCTION_GATE_ARG_LABELS.get(attr, attr.replace("_", " "))
        format_hint = PRODUCTION_GATE_ARG_FORMAT_HINTS.get(attr)
        if format_hint:
            label = f"{label}; {format_hint}"
        required_marker = "required" if attr in required_args else "optional"
        lines.append(f"# {required_marker} argument: --{attr.replace('_', '-')} ({label})")
        lines.append(f"{env_name}=")
        emitted_any = True
    if emitted_any:
        lines.append("")
    return lines


def core_launch_guardrail_lines(*, comment_prefix: str = "") -> list[str]:
    prefix = comment_prefix
    return [
        f"{prefix}Core Launch Guardrails",
        f"{prefix}Default self-hosted/managed-backend launch proof excludes Stripe/SaaS billing.",
        f"{prefix}Do not add --include-saas or CSIP_BILLING_MODE=stripe unless this deployment is intentionally SaaS.",
        f"{prefix}GPT-first core launch preflight rejects Anthropic-only overrides; keep CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false.",
        f"{prefix}Core launch execution must pass --require-core-launch with all default core gates selected and ready.",
        f"{prefix}Run --verify-plan before --execute and --verify-execution-report after the guarded execution report is archived.",
    ]


def _preflight_env_template_lines(plans: Sequence[GatePlan], emitted: set[str]) -> list[str]:
    if not any(plan.spec.id == "preflight" for plan in plans):
        return []
    lines = [
        "# Backend deployment preflight inputs",
        "# These feed scripts/preflight-deployment.py through the production gate runner.",
        "# Secret-bearing and deployment-specific posture values stay blank in this release-safe template.",
        "# Add real values here or load a backend env file with --env-file before launch.",
        "",
    ]
    for name, default_value, comment in PREFLIGHT_ENV_TEMPLATE_ENTRIES:
        if name in emitted:
            continue
        if comment:
            lines.append(f"# {comment}")
        lines.append(f"{name}={default_value}")
        emitted.add(name)
    lines.append("")
    return lines


def env_template_lines(plans: Sequence[GatePlan], generated_by: str = "--env-template") -> list[str]:
    emitted: set[str] = set()
    lines = [
        "# Content Intelligence production gate environment template",
        f"# Generated by scripts/run-production-gates.py {generated_by}",
        "# Fill launch inputs plus one variable from each '# one of:' credential group unless the line says required.",
        "# Variables referenced by multiple gates are emitted only once.",
        "# Do not commit this file after adding secrets.",
        "",
        *core_launch_guardrail_lines(comment_prefix="# "),
        "",
        *_launch_input_template_lines(plans),
        *_preflight_env_template_lines(plans, emitted),
    ]
    found_env_requirements = False
    for plan in plans:
        if not plan.spec.required_env_groups:
            if plan.spec.required_env_values:
                found_env_requirements = True
                lines.append(f"# gate: {plan.spec.id}")
                for name, expected in plan.spec.required_env_values:
                    if name in emitted:
                        continue
                    lines.append(f"# required value: {name}={expected}")
                    lines.append(f"{name}={expected}")
                    emitted.add(name)
                    lines.append("")
            continue
        found_env_requirements = True
        lines.append(f"# gate: {plan.spec.id}")
        for group in plan.spec.required_env_groups:
            if len(group) == 1:
                lines.append(f"# required: {group[0]}")
            else:
                lines.append("# one of: " + ", ".join(group))
            for name in group:
                if name in emitted:
                    continue
                lines.append(f"{name}=")
                emitted.add(name)
            lines.append("")
        for name, expected in plan.spec.required_env_values:
            if name in emitted:
                continue
            lines.append(f"# required value: {name}={expected}")
            lines.append(f"{name}={expected}")
            emitted.add(name)
            lines.append("")

    if not found_env_requirements:
        lines.append("# selected gates do not require smoke credential environment variables")
    return lines


def print_env_template(plans: Sequence[GatePlan]) -> None:
    print("\n".join(env_template_lines(plans)))


def _gate_status_label(gate: Mapping[str, Any]) -> str:
    text = str(gate.get("status", "unknown"))
    return text.replace("_", " ")


def launch_scope_lines(plans: Sequence[GatePlan], skips: Sequence[GateSkip]) -> list[str]:
    lines = [
        "## Launch Scope Proof",
        "",
        "| Requirement | Status | Gates |",
        "| --- | --- | --- |",
    ]
    for requirement in launch_scope_report(plans, skips):
        gate_summary = ", ".join(
            f"`{gate['id']}`: {_gate_status_label(gate)}"
            for gate in requirement["gates"]
        )
        lines.append(
            f"| {requirement['title']} | `{requirement['status']}` | {gate_summary} |"
        )
    billing = optional_billing_report(plans, skips)
    lines.append(
        f"| {billing['title']} | `{billing['status']}` | `billing_override`: {_gate_status_label(billing)} |"
    )
    return lines


FRONTEND_RELEASE_SANITY_ITEMS = (
    "frontend npm test output captured.",
    "frontend npm run lint output captured.",
    "frontend npx tsc --noEmit output captured.",
    "frontend npm run build output captured.",
    (
        "Signed-in Clerk browser check captured: /projects or /gaps renders "
        "dashboard data and GET /api/v1/projects returns 200 through the deployed frontend."
    ),
)


def frontend_release_sanity_lines(*, checklist: bool = False) -> list[str]:
    lines = [
        "## Frontend Release Sanity",
        "",
        (
            "The backend production gates do not replace a user-facing Next.js/Clerk "
            "release check. Run these from the frontend package before launch:"
        ),
        "",
        "```bash",
        "cd frontend",
        "npm test",
        "npm run lint",
        "npx tsc --noEmit",
        "npm run build",
        "```",
        "",
        (
            "For same-origin deployments, leave `NEXT_PUBLIC_API_URL` empty and set "
            "`CSIP_SERVER_API_ORIGIN` to the backend API origin used by Next rewrites."
        ),
        (
            "Keep backend secrets such as database URLs, Redis URLs, OpenAI keys, "
            "Clerk secret keys, and Stripe secret keys out of the frontend environment; "
            "the frontend should receive public Next.js/Clerk/API-origin configuration "
            "such as `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`."
        ),
        (
            "After deploy, sign in through Clerk and load `/projects` or `/gaps`; "
            "`GET /api/v1/projects` should return `200` through the deployed frontend "
            "and the browser console should not show relevant framework or API errors."
        ),
    ]
    if checklist:
        lines.extend([""])
        lines.extend(f"- [ ] {item}" for item in FRONTEND_RELEASE_SANITY_ITEMS)
    return lines


def evidence_checklist_lines(plans: Sequence[GatePlan], skips: Sequence[GateSkip]) -> list[str]:
    lines = [
        "# Content Intelligence production gate evidence checklist",
        "",
        "- [ ] Dry-run text output or --json inventory captured.",
        "- [ ] --verify-artifacts production-gate-artifacts output captured with exit code 0.",
        "- [ ] --verify-plan production-gate-plan.json output captured with exit code 0.",
        (
            "- [ ] Full guarded --execute --require-core-launch --verified-plan "
            "--execution-report terminal output captured."
        ),
        (
            "- [ ] production-gate-plan.json and production-gate-manifest.json archived "
            "beside production-gate-execution.json."
        ),
        "- [ ] production-gate-execution.json archived after verifier acceptance.",
        "- [ ] --verify-execution-report output captured with exit code 0.",
        "- [ ] Target /health/ready body captured after deployment.",
        "- [ ] Filled env files and smoke credentials excluded from release notes and committed artifacts.",
    ]
    if skips:
        lines.append("- [ ] Skip decisions captured with operator approval.")
    lines.extend(["", *frontend_release_sanity_lines(checklist=True)])
    lines.extend(["", *launch_scope_lines(plans, skips)])
    if plans:
        lines.extend(["", "## Selected Gates"])
        for plan in plans:
            lines.append("")
            lines.append(f"### {plan.spec.id}")
            for item in plan.spec.evidence:
                lines.append(f"- [ ] {item}")
    if skips:
        lines.extend(["", "## Skipped Gates"])
        for skip in skips:
            lines.append(f"- [ ] {skip.spec.id}: {skip.reason}")
    return lines


def print_evidence_checklist(plans: Sequence[GatePlan], skips: Sequence[GateSkip]) -> None:
    print("\n".join(evidence_checklist_lines(plans, skips)))


def command_inventory_lines(plans: Sequence[GatePlan], skips: Sequence[GateSkip]) -> list[str]:
    lines = [
        "# Content Intelligence production gate command inventory",
        "# Generated by scripts/run-production-gates.py --write-artifacts",
        "# Review env files and gate readiness before running commands directly.",
        "# Use production-gate-runbook.md for guarded --verify-artifacts, --verify-plan, --execute, and --verify-execution-report commands.",
        "",
    ]
    if plans:
        for plan in plans:
            lines.append(f"# gate: {plan.spec.id}")
            if plan.ready:
                lines.append("# status: ready")
            else:
                lines.append("# status: missing prerequisites; regenerate after filling env files before running directly")
                if plan.missing_args:
                    lines.append(
                        "# missing args: "
                        + ", ".join(f"--{name.replace('_', '-')}" for name in plan.missing_args)
                    )
                for group in plan.missing_env_groups:
                    lines.append("# missing one of env: " + ", ".join(group))
                for name, expected in plan.missing_env_values:
                    lines.append(f"# missing env value: {name}={expected}")
                if plan.missing_checks:
                    lines.append("# failing checks: " + ", ".join(plan.missing_checks))
            lines.append(shlex.join(plan.spec.command))
            lines.append("")
    else:
        lines.append("# no selected gates will run")
    if skips:
        lines.append("# skipped gates")
        for skip in skips:
            lines.append(f"# {skip.spec.id}: {skip.reason}")
    return lines


def _append_option(command: list[str], flag: str, value: object | None) -> None:
    if value is None:
        return
    text = str(value).strip()
    if text:
        command.extend([flag, text])


def _append_repeatable(command: list[str], flag: str, values: Sequence[str] | None) -> None:
    for value in values or ():
        _append_option(command, flag, value)


def _runner_invocation() -> list[str]:
    return [sys.executable, RUNNER_SCRIPT]


def _runner_command(
    args: argparse.Namespace,
    plans: Sequence[GatePlan],
    *extra_flags: str,
    extra_env_files: Sequence[str] | None = None,
) -> list[str]:
    command = _runner_invocation()
    _append_repeatable(command, "--env-file", args.env_file)
    _append_repeatable(command, "--env-file", extra_env_files)
    command.extend(["--backend-profile", args.backend_profile])
    env_defaulted_args = set(getattr(args, "_env_defaulted_args", ()))
    for attr in (
        "base_url",
        "project_id",
        "domain_id",
        "competitor_id",
        "gap_id",
        "viewer_user_id",
        "editor_user_id",
        "project_admin_user_id",
        "commenter_user_id",
        "mention_user_id",
        "strategy_reviewer_user_id",
        "strategy_initiator_user_id",
        "strategy_run_id",
        "sitemap_strategy_run_id",
        "heuristic_strategy_run_id",
        "rag_expected_actor_user_id",
    ):
        if attr in env_defaulted_args and args.env_file:
            continue
        _append_option(command, f"--{attr.replace('_', '-')}", getattr(args, attr, None))

    for attr in (
        "strict_warnings",
        "trigger_sitemap_jobs",
        "require_strategy_topic_sitemap_gaps",
        "require_strategy_intent_sitemap_gaps",
        "require_strategy_query_intent_gaps",
        "include_saas",
        "include_regulated",
        "include_load",
        "include_restore",
        "include_heuristic",
    ):
        if getattr(args, attr, False):
            command.append(f"--{attr.replace('_', '-')}")

    _append_repeatable(command, "--only-gates", args.only_gates)
    _append_repeatable(command, "--skip-gates", args.skip_gates)
    _append_repeatable(command, "--skip-reason", args.skip_reason)

    if args.include_load or any(plan.spec.id == "load_ingest" for plan in plans):
        command.extend(
            [
                "--load-requests",
                str(args.load_requests),
                "--load-concurrency",
                str(args.load_concurrency),
                "--load-payload-bytes",
                str(args.load_payload_bytes),
                "--load-max-error-rate",
                str(args.load_max_error_rate),
            ]
        )

    command.extend(extra_flags)
    return command


def _format_shell_command(command: Sequence[str]) -> str:
    if not command:
        return ""
    grouped = [shlex.quote(command[0])]
    index = 1
    while index < len(command):
        item = command[index]
        next_item = command[index + 1] if index + 1 < len(command) else None
        if item.startswith("--") and next_item is not None and not next_item.startswith("--"):
            grouped.append(f"{shlex.quote(item)} {shlex.quote(next_item)}")
            index += 2
            continue
        grouped.append(shlex.quote(item))
        index += 1
    separator = " " + "\\" + "\n  "
    return separator.join(grouped)


def missing_prerequisite_lines(plans: Sequence[GatePlan]) -> list[str]:
    lines: list[str] = []
    for plan in plans:
        if plan.ready:
            continue
        lines.append(f"### {plan.spec.id}")
        for arg_name in plan.missing_args:
            lines.append(f"- Missing argument: `--{arg_name.replace('_', '-')}`")
        for group in plan.missing_env_groups:
            if len(group) == 1:
                lines.append(f"- Missing environment variable: `{group[0]}`")
            else:
                joined = "`, `".join(group)
                lines.append(f"- Missing one of environment variables: `{joined}`")
        for name, expected in plan.missing_env_values:
            lines.append(f"- Missing environment value: `{name}={expected}`")
        for check in plan.missing_checks:
            lines.append(f"- Failing preflight check: `{check}`")
        lines.append("")
    return lines


def runbook_lines(
    args: argparse.Namespace,
    plans: Sequence[GatePlan],
    skips: Sequence[GateSkip],
    artifact_dir: Path,
) -> list[str]:
    summary = gate_plan_summary(plans, skips)
    generated_template = artifact_dir / "production-gate-env.template"
    generated_env_file = artifact_dir / "production-gate.env"
    runbook_env_files = () if args.env_file else (str(generated_env_file),)
    base_command = _runner_command(args, plans, extra_env_files=runbook_env_files)
    evidence_path = artifact_dir / "production-gate-evidence.md"
    evidence_command = (
        _format_shell_command([*base_command, "--evidence-checklist"])
        + f" > {shlex.quote(str(evidence_path))}"
    )
    artifacts_verify_command = [
        *_runner_invocation(),
        "--verify-artifacts",
        str(artifact_dir),
    ]
    plan_verify_command = [
        *_runner_invocation(),
        "--verify-plan",
        str(artifact_dir / "production-gate-plan.json"),
    ]
    execution_report = args.execution_report or str(artifact_dir / "production-gate-execution.json")
    execute_command = [
        *base_command,
        "--execute",
        "--require-core-launch",
        "--verified-plan",
        str(artifact_dir / "production-gate-plan.json"),
        "--execution-report",
        execution_report,
    ]
    verify_command = [*_runner_invocation(), "--verify-execution-report", execution_report]
    execution_report_name = Path(execution_report).name
    refresh_command = [*base_command, "--write-artifacts", str(artifact_dir)]
    if summary["missing_gates"] or summary["skipped_gates"]:
        refresh_command.append("--allow-missing")
    if args.execution_report:
        refresh_command.extend(["--execution-report", args.execution_report])
    lines = [
        "# Content Intelligence production gate runbook",
        "",
        "Generated by `scripts/run-production-gates.py --write-artifacts`.",
        "Run these commands from the repository root after filling the selected env files.",
        "",
        "## Selected Plan",
        "",
        f"- Selected gates: {summary['selected_gates']}",
        f"- Ready gates at generation time: {summary['ready_gates']}",
        f"- Missing gates at generation time: {summary['missing_gates']}",
        f"- Skipped gates: {summary['skipped_gates']}",
        f"- Core launch status at generation time: {summary['core_launch_status']}",
        "",
    ]
    if args.env_file:
        lines.extend(
            [
                "## Env Files",
                "",
                "The commands below use the env files selected at generation time.",
                f"The generated template `{generated_template}` is a no-secret reference for launch inputs and smoke credentials.",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "## Env File",
                "",
                f"Fill `{generated_env_file}`, generated from `{generated_template}`, before running the commands below.",
                "Regenerating the bundle leaves an existing `production-gate.env` unchanged so filled secrets are not overwritten.",
                "Keep backend runtime configuration in the same file or add your backend env file when regenerating the bundle.",
                "The generated commands already include this filled env file.",
                "",
            ]
        )
    missing_lines = missing_prerequisite_lines(plans)
    if missing_lines:
        lines.extend(["## Missing Prerequisites At Generation Time", "", *missing_lines])
    lines.extend(["## Core Launch Guardrails", "", *core_launch_guardrail_lines()[1:], ""])
    lines.extend([*frontend_release_sanity_lines(), ""])
    lines.extend(["## Launch Scope Proof", "", *launch_scope_lines(plans, skips)[2:], ""])
    lines.extend(
        [
            "## Refresh This Bundle",
            "",
            "```bash",
            _format_shell_command(refresh_command),
            "```",
            "",
            "## Dry Run",
            "",
            "```bash",
            _format_shell_command(base_command),
            "```",
            "",
            "## Evidence Checklist",
            "",
            "```bash",
            evidence_command,
            "```",
            "",
            "## Verify Artifact Bundle",
            "",
            "Run after regenerating the bundle and before verifying the plan.",
            "",
            "```bash",
            _format_shell_command(artifacts_verify_command),
            "```",
            "",
            "Accepted output includes:",
            "",
            "```text",
            "production gate artifacts verified: manifest_hashes=true semantic_checks=true secret_scan=true",
            "```",
            "",
            "## Verify Plan",
            "",
            "Run after the dry run reports `Core launch status: ready` and the bundle has been regenerated.",
            "",
            "```bash",
            _format_shell_command(plan_verify_command),
            "```",
            "",
            "Accepted output includes:",
            "",
            "```text",
            "production gate plan verified: core_launch_ready=true plan_secret_scan=true",
            "```",
            "",
            "## Execute",
            "",
            (
                "Resolve the missing prerequisites above and regenerate this bundle before running execute."
                if summary["missing_gates"]
                else "Run only after the dry run reports `Core launch status: ready`."
            ),
            "",
            "```bash",
            _format_shell_command(execute_command),
            "```",
            "",
            "## Verify Execution Report",
            "",
            (
                f"Keep `production-gate-plan.json` and `production-gate-manifest.json` beside `{execution_report_name}` "
                "when archiving; the verifier re-reads the recorded paths first and then "
                "files matching the recorded archive filename beside the archived report."
            ),
            "",
            "```bash",
            _format_shell_command(verify_command),
            "```",
            "",
            "Accepted output includes:",
            "",
            "```text",
            "execution report verified: core_launch_passed=true artifact_secret_scan=true report_secret_scan=true",
            "```",
        ]
    )
    if skips:
        lines.extend(["", "## Skipped Gates", ""])
        for skip in skips:
            lines.append(f"- `{skip.spec.id}`: {skip.reason}")
    return lines


def artifact_bundle_manifest(
    output_dir: Path,
    paths: Mapping[str, Path],
    plans: Sequence[GatePlan],
    skips: Sequence[GateSkip],
    args: argparse.Namespace,
) -> dict[str, Any]:
    launch_scope = launch_scope_report(plans, skips)
    safe_artifacts: list[dict[str, Any]] = []
    for filename in NO_SECRET_ARTIFACT_FILENAMES:
        path = paths[filename]
        safe_artifacts.append(
            {
                "filename": filename,
                "sha256": _file_sha256(path),
                "bytes": path.stat().st_size,
            }
        )
    excluded_files: list[dict[str, str]] = []
    for filename in SECRET_ARTIFACT_FILENAMES:
        if (output_dir / filename).exists() or filename in paths:
            excluded_files.append(
                {
                    "filename": filename,
                    "reason": "fillable smoke credential/env file; do not commit or attach after filling",
                }
            )
    return {
        "artifact_manifest_schema_version": ARTIFACT_MANIFEST_SCHEMA_VERSION,
        "execution_report_schema_version": EXECUTION_REPORT_SCHEMA_VERSION,
        "runner": runner_metadata(args.backend_profile),
        "summary": gate_plan_summary(plans, skips, launch_scope),
        "launch_scope": launch_scope,
        "optional_billing": optional_billing_report(plans, skips),
        "artifacts": safe_artifacts,
        "excluded_files": excluded_files,
    }


def _valid_artifact_filename(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    if value in {".", ".."}:
        return False
    return Path(value).name == value and "/" not in value and "\\" not in value


def _load_json_object(path: Path, label: str, errors: list[str]) -> Mapping[str, Any] | None:
    try:
        value = json.loads(path.expanduser().read_text(encoding="utf-8"))
    except OSError as exc:
        errors.append(f"{label} could not be read: {exc}")
        return None
    except json.JSONDecodeError as exc:
        errors.append(f"{label} is not valid JSON: {exc}")
        return None
    if not isinstance(value, dict):
        errors.append(f"{label} root is not an object")
        return None
    return value


def _require_artifact_text(
    artifact_dir: Path,
    filename: str,
    required_fragments: Sequence[str],
    errors: list[str],
) -> None:
    path = artifact_dir / filename
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"artifact {filename} could not be read for semantic checks: {exc}")
        return
    for fragment in required_fragments:
        if fragment not in text:
            errors.append(f"artifact {filename} missing required text: {fragment}")


def _artifact_text_for_semantic_check(artifact_dir: Path, filename: str, errors: list[str]) -> str | None:
    path = artifact_dir / filename
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"artifact {filename} could not be read for generated env consistency checks: {exc}")
        return None


def _scan_text_for_secret_like_values(subject: str, text: str, errors: list[str]) -> None:
    for label, pattern in RELEASE_ARTIFACT_SECRET_PATTERNS:
        if pattern.search(text):
            errors.append(
                f"{subject} contains secret-like value "
                f"matching {label}; move secrets into production-gate.env or an external env file"
            )


def _scan_release_artifact_text_for_secrets(filename: str, text: str, errors: list[str]) -> None:
    _scan_text_for_secret_like_values(f"release-safe artifact {filename}", text, errors)


def _scan_release_artifact_file_for_secrets(path: Path, filename: str, errors: list[str]) -> None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"release-safe artifact {filename} could not be read for secret scan: {exc}")
        return
    except UnicodeDecodeError as exc:
        errors.append(f"release-safe artifact {filename} is not valid UTF-8 for secret scan: {exc}")
        return
    _scan_release_artifact_text_for_secrets(filename, text, errors)


def _repeated_flag_values(command: Sequence[str], flag: str) -> list[str]:
    values: list[str] = []
    index = 0
    while index < len(command):
        if command[index] != flag:
            index += 1
            continue
        if index + 1 < len(command):
            value = command[index + 1]
            if isinstance(value, str) and value.strip() and not value.startswith("--"):
                values.append(value)
        index += 2
    return values


def _plan_gate_command(
    plan_report: Mapping[str, Any],
    gate_id: str,
    errors: list[str],
) -> list[str] | None:
    raw_gates = plan_report.get("gates")
    if not isinstance(raw_gates, list):
        errors.append("production-gate-plan.json gates list missing")
        return None
    for gate in raw_gates:
        if not isinstance(gate, dict) or gate.get("id") != gate_id:
            continue
        raw_command = gate.get("command")
        if not isinstance(raw_command, list) or not all(isinstance(item, str) for item in raw_command):
            errors.append(f"production-gate-plan.json gate {gate_id} command is missing or invalid")
            return None
        return list(raw_command)
    return None


def _require_generated_env_consistency(
    artifact_dir: Path,
    plan_report: Mapping[str, Any] | None,
    excluded_names: set[str],
    errors: list[str],
) -> None:
    if "production-gate.env" not in excluded_names and not (artifact_dir / "production-gate.env").exists():
        return
    if plan_report is None:
        return

    preflight_command = _plan_gate_command(plan_report, "preflight", errors)
    if preflight_command is None:
        return

    env_files = _repeated_flag_values(preflight_command, "--env-file")
    if any(Path(env_file).name == "production-gate-env.template" for env_file in env_files):
        errors.append(
            "production-gate-plan.json preflight command uses production-gate-env.template; "
            "use the fillable production-gate.env instead"
        )
    generated_env_files = [
        env_file for env_file in env_files if Path(env_file).name == "production-gate.env"
    ]
    if not generated_env_files:
        runbook_text = _artifact_text_for_semantic_check(artifact_dir, "production-gate-runbook.md", errors)
        runbook_expects_generated_env = (
            runbook_text is not None
            and f"Fill `{artifact_dir / 'production-gate.env'}`" in runbook_text
        )
        if not env_files or runbook_expects_generated_env:
            errors.append(
                "production-gate-plan.json preflight command missing generated production-gate.env --env-file"
            )
        return

    generated_env_file = generated_env_files[0]
    for filename in ("production-gate-runbook.md", "production-gate-commands.txt"):
        text = _artifact_text_for_semantic_check(artifact_dir, filename, errors)
        if text is not None and generated_env_file not in text:
            errors.append(
                f"artifact {filename} missing generated env file referenced by "
                f"production-gate-plan.json: {generated_env_file}"
            )


def _require_ready_runbook_without_allow_missing(
    artifact_dir: Path,
    plan_report: Mapping[str, Any] | None,
    errors: list[str],
) -> None:
    if plan_report is None:
        return
    raw_summary = plan_report.get("summary")
    if not isinstance(raw_summary, dict):
        return
    if (
        raw_summary.get("core_launch_status") != "ready"
        or raw_summary.get("missing_gates") != 0
        or raw_summary.get("skipped_gates") != 0
    ):
        return
    runbook_text = _artifact_text_for_semantic_check(artifact_dir, "production-gate-runbook.md", errors)
    if runbook_text is not None and "--allow-missing" in runbook_text:
        errors.append(
            "artifact production-gate-runbook.md contains --allow-missing even though "
            "production-gate-plan.json is core-launch ready"
        )


def verify_artifact_bundle(path: Path) -> int:
    artifact_dir = path.expanduser()
    manifest_path = artifact_dir / "production-gate-manifest.json"
    errors: list[str] = []
    manifest = _load_json_object(manifest_path, "artifact manifest", errors)
    if manifest is None:
        print("production gate artifact verification failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 2
    _scan_release_artifact_file_for_secrets(
        manifest_path,
        "production-gate-manifest.json",
        errors,
    )

    if manifest.get("artifact_manifest_schema_version") != ARTIFACT_MANIFEST_SCHEMA_VERSION:
        errors.append(
            "artifact_manifest_schema_version is "
            f"{manifest.get('artifact_manifest_schema_version')!r}"
        )
    if manifest.get("execution_report_schema_version") != EXECUTION_REPORT_SCHEMA_VERSION:
        errors.append(
            "execution_report_schema_version is "
            f"{manifest.get('execution_report_schema_version')!r}"
        )
    raw_runner = manifest.get("runner")
    runner = raw_runner if isinstance(raw_runner, dict) else {}
    if not isinstance(raw_runner, dict):
        errors.append("runner object missing")
    _validate_runner_metadata(runner, errors)

    plan_report = _load_json_object(artifact_dir / "production-gate-plan.json", "production-gate-plan.json", errors)
    if plan_report is not None:
        if manifest.get("execution_report_schema_version") != plan_report.get("execution_report_schema_version"):
            errors.append(
                "manifest execution_report_schema_version does not match production-gate-plan.json"
            )
        if manifest.get("runner") != plan_report.get("runner"):
            errors.append("manifest runner does not match production-gate-plan.json")
        for key in ("summary", "launch_scope", "optional_billing"):
            if manifest.get(key) != plan_report.get(key):
                errors.append(f"manifest {key} does not match production-gate-plan.json")

    raw_artifacts = manifest.get("artifacts")
    artifacts = raw_artifacts if isinstance(raw_artifacts, list) else []
    if not isinstance(raw_artifacts, list):
        errors.append("artifacts list missing")
    artifact_names: list[str] = []
    for index, artifact in enumerate(artifacts):
        if not isinstance(artifact, dict):
            errors.append(f"artifact at index {index} is not an object")
            continue
        filename = artifact.get("filename")
        if not _valid_artifact_filename(filename):
            errors.append(f"artifact at index {index} has invalid filename {filename!r}")
            continue
        filename_text = str(filename)
        artifact_names.append(filename_text)
        if filename_text not in NO_SECRET_ARTIFACT_FILENAMES:
            errors.append(f"artifact {filename_text} is not a release-safe artifact")
        digest = artifact.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(
            char not in "0123456789abcdef" for char in digest
        ):
            errors.append(f"artifact {filename_text} sha256 is missing or invalid")
        expected_bytes = artifact.get("bytes")
        if not isinstance(expected_bytes, int) or expected_bytes < 0:
            errors.append(f"artifact {filename_text} bytes is missing or invalid")
        artifact_path = artifact_dir / filename_text
        try:
            artifact_bytes = artifact_path.read_bytes()
        except OSError as exc:
            errors.append(f"artifact {filename_text} could not be read: {exc}")
            continue
        try:
            artifact_text = artifact_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append(f"release-safe artifact {filename_text} is not valid UTF-8 for secret scan: {exc}")
        else:
            _scan_release_artifact_text_for_secrets(filename_text, artifact_text, errors)
        actual_digest = hashlib.sha256(artifact_bytes).hexdigest()
        if isinstance(digest, str) and actual_digest != digest:
            errors.append(f"artifact {filename_text} sha256 does not match")
        if isinstance(expected_bytes, int) and len(artifact_bytes) != expected_bytes:
            errors.append(f"artifact {filename_text} byte count does not match")

    duplicate_artifacts = sorted({name for name in artifact_names if artifact_names.count(name) > 1})
    if duplicate_artifacts:
        errors.append("artifacts list has duplicate file(s): " + ", ".join(duplicate_artifacts))
    missing_artifacts = sorted(set(NO_SECRET_ARTIFACT_FILENAMES) - set(artifact_names))
    if missing_artifacts:
        errors.append("artifacts list missing release-safe file(s): " + ", ".join(missing_artifacts))

    raw_excluded = manifest.get("excluded_files")
    excluded_files = raw_excluded if isinstance(raw_excluded, list) else []
    if not isinstance(raw_excluded, list):
        errors.append("excluded_files list missing")
    excluded_names: set[str] = set()
    for index, item in enumerate(excluded_files):
        if not isinstance(item, dict):
            errors.append(f"excluded file at index {index} is not an object")
            continue
        filename = item.get("filename")
        reason = item.get("reason")
        if not _valid_artifact_filename(filename):
            errors.append(f"excluded file at index {index} has invalid filename {filename!r}")
            continue
        filename_text = str(filename)
        excluded_names.add(filename_text)
        if filename_text not in SECRET_ARTIFACT_FILENAMES:
            errors.append(f"excluded file {filename_text} is not a known fillable secret artifact")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"excluded file {filename_text} reason is missing")
    for filename in SECRET_ARTIFACT_FILENAMES:
        if (artifact_dir / filename).exists() and filename not in excluded_names:
            errors.append(f"excluded_files missing fillable secret artifact: {filename}")

    _require_generated_env_consistency(artifact_dir, plan_report, excluded_names, errors)
    _require_ready_runbook_without_allow_missing(artifact_dir, plan_report, errors)

    _require_artifact_text(
        artifact_dir,
        "production-gate-runbook.md",
        (
            "## Verify Artifact Bundle",
            "--verify-artifacts",
            "production gate artifacts verified: manifest_hashes=true semantic_checks=true secret_scan=true",
            "## Verify Plan",
            "--verify-plan",
            "production gate plan verified: core_launch_ready=true plan_secret_scan=true",
            "## Execute",
            "--execute",
            "--require-core-launch",
            "--verified-plan",
            "--execution-report",
            "## Verify Execution Report",
            "--verify-execution-report",
            "execution report verified: core_launch_passed=true artifact_secret_scan=true report_secret_scan=true",
            "## Core Launch Guardrails",
            "Default self-hosted/managed-backend launch proof excludes Stripe/SaaS billing.",
            "Do not add --include-saas or CSIP_BILLING_MODE=stripe unless this deployment is intentionally SaaS.",
            "GPT-first core launch preflight rejects Anthropic-only overrides; keep CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false.",
            "## Frontend Release Sanity",
            "npm run build",
            "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY",
            "CSIP_SERVER_API_ORIGIN",
            "GET /api/v1/projects",
        ),
        errors,
    )
    _require_artifact_text(
        artifact_dir,
        "production-gate-evidence.md",
        (
            "--verify-artifacts production-gate-artifacts output captured with exit code 0.",
            "--verify-plan production-gate-plan.json output captured with exit code 0.",
            "Full guarded --execute --require-core-launch --verified-plan --execution-report",
            "production-gate-plan.json and production-gate-manifest.json archived beside production-gate-execution.json.",
            "production-gate-execution.json archived after verifier acceptance.",
            "--verify-execution-report output captured with exit code 0.",
            "Filled env files and smoke credentials excluded from release notes and committed artifacts.",
            "## Frontend Release Sanity",
            "frontend npm run build output captured.",
            "Signed-in Clerk browser check captured",
            "GET /api/v1/projects returns 200",
        ),
        errors,
    )
    _require_artifact_text(
        artifact_dir,
        "production-gate-env.template",
        (
            "# Core Launch Guardrails",
            "# Default self-hosted/managed-backend launch proof excludes Stripe/SaaS billing.",
            "# Do not add --include-saas or CSIP_BILLING_MODE=stripe unless this deployment is intentionally SaaS.",
            "# GPT-first core launch preflight rejects Anthropic-only overrides; keep CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false.",
            "# Core launch execution must pass --require-core-launch with all default core gates selected and ready.",
        ),
        errors,
    )
    _require_artifact_text(
        artifact_dir,
        "production-gate-commands.txt",
        (
            "Use production-gate-runbook.md for guarded --verify-artifacts, --verify-plan, --execute, and --verify-execution-report commands.",
        ),
        errors,
    )

    if errors:
        print("production gate artifact verification failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    print("production gate artifacts verified: manifest_hashes=true semantic_checks=true secret_scan=true")
    return 0


def _artifact_plans_for_write(
    plans: Sequence[GatePlan],
    args: argparse.Namespace,
    output_dir: Path,
) -> list[GatePlan]:
    if args.env_file:
        return list(plans)

    artifact_args = argparse.Namespace(**vars(args))
    generated_env_file = output_dir / "production-gate.env"
    artifact_args.env_file = (str(generated_env_file),)
    artifact_env = load_env_file(generated_env_file) if generated_env_file.exists() else {}
    updated_plans: list[GatePlan] = []
    for plan in plans:
        spec = plan.spec
        if plan.spec.id != "preflight":
            updated_plans.append(missing_for_gate(spec, artifact_args, artifact_env))
        else:
            updated_plans.append(
                missing_for_gate(
                    replace(spec, command=_preflight_command(artifact_args)),
                    artifact_args,
                    artifact_env,
                )
            )
    return updated_plans


def write_artifacts(
    output_dir: Path,
    plans: Sequence[GatePlan],
    skips: Sequence[GateSkip],
    args: argparse.Namespace,
) -> dict[str, Path]:
    output_dir = output_dir.expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    artifact_plans = _artifact_plans_for_write(plans, args, output_dir)
    artifacts = {
        "production-gate-plan.json": json.dumps(
            gate_plan_report(artifact_plans, skips, args.backend_profile),
            indent=2,
            sort_keys=True,
        )
        + "\n",
        "production-gate-env.template": "\n".join(env_template_lines(artifact_plans, generated_by="--write-artifacts")) + "\n",
        "production-gate-evidence.md": "\n".join(evidence_checklist_lines(artifact_plans, skips)) + "\n",
        "production-gate-commands.txt": "\n".join(command_inventory_lines(artifact_plans, skips)) + "\n",
        "production-gate-runbook.md": "\n".join(runbook_lines(args, artifact_plans, skips, output_dir)) + "\n",
    }
    fillable_env_path = output_dir / "production-gate.env"
    if not args.env_file and not fillable_env_path.exists():
        artifacts["production-gate.env"] = "\n".join(env_template_lines(artifact_plans, generated_by="--write-artifacts")) + "\n"
    written: dict[str, Path] = {}
    for filename, contents in artifacts.items():
        path = output_dir / filename
        path.write_text(contents, encoding="utf-8")
        written[filename] = path
    manifest_path = output_dir / "production-gate-manifest.json"
    manifest_path.write_text(
        json.dumps(
            artifact_bundle_manifest(output_dir, written, artifact_plans, skips, args),
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    written["production-gate-manifest.json"] = manifest_path
    return written


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_report_timestamp(field_name: str, value: object, errors: list[str]) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{field_name} timestamp missing")
        return None
    timestamp_text = value.strip()
    if timestamp_text.endswith("Z"):
        timestamp_text = timestamp_text[:-1] + "+00:00"
    try:
        timestamp = datetime.fromisoformat(timestamp_text)
    except ValueError:
        errors.append(f"{field_name} timestamp is not valid ISO-8601: {value!r}")
        return None
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        errors.append(f"{field_name} timestamp must include timezone offset")
        return None
    return timestamp.astimezone(timezone.utc)


def _command_flag_value(command: Sequence[str], flag: str) -> str | None:
    try:
        index = command.index(flag)
    except ValueError:
        return None
    if index + 1 >= len(command):
        return None
    value = command[index + 1]
    if not isinstance(value, str) or not value.strip() or value.startswith("--"):
        return None
    return value


def _command_multi_flag_values(command: Sequence[str], flag: str) -> list[str]:
    try:
        index = command.index(flag)
    except ValueError:
        return []
    values: list[str] = []
    for value in command[index + 1 :]:
        if value.startswith("--"):
            break
        if value.strip():
            values.append(value)
    return values


def _format_expected_values(values: set[str]) -> str:
    if len(values) == 1:
        return repr(next(iter(values)))
    return "one of " + ", ".join(repr(value) for value in sorted(values))


def _argv_has_option(argv: Sequence[str], option: str) -> bool:
    return any(item == option or item.startswith(f"{option}=") for item in argv)


def unsupported_python_runtime_message(version_info=None) -> str | None:
    """Return the backend Python runtime error used by gate planning/execution."""
    version_info = version_info or sys.version_info
    current = tuple(version_info[:3])
    if current >= MIN_BACKEND_PYTHON:
        return None
    required = ".".join(str(part) for part in MIN_BACKEND_PYTHON)
    actual = ".".join(str(part) for part in current)
    return (
        f"Content Intelligence backend tooling requires Python {required}+; current interpreter is "
        f"Python {actual}. Use the Docker image or a Python {required}+ virtualenv."
    )


def _validate_launch_base_url_for_report(gate_id: str, value: str) -> tuple[list[str], str | None]:
    errors: list[str] = []
    if any(char.isspace() for char in value) or any(ord(char) < 32 or ord(char) == 127 for char in value):
        errors.append(f"top-level core gate {gate_id} command flag --base-url contains whitespace or control characters")
        return errors, None
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        errors.append(f"top-level core gate {gate_id} command flag --base-url must be an https origin")
        return errors, None
    try:
        hostname = parsed.hostname
        _port = parsed.port
    except ValueError:
        errors.append(f"top-level core gate {gate_id} command flag --base-url must include a valid host and port")
        return errors, None
    if not hostname:
        errors.append(f"top-level core gate {gate_id} command flag --base-url must include a host")
        return errors, None
    if parsed.username or parsed.password:
        errors.append(f"top-level core gate {gate_id} command flag --base-url must not include credentials")
    if parsed.params or parsed.query or parsed.fragment:
        errors.append(f"top-level core gate {gate_id} command flag --base-url must not include params, query, or fragment")
    if parsed.path not in {"", "/"}:
        errors.append(f"top-level core gate {gate_id} command flag --base-url must be an origin without a path")
    if _is_local_or_loopback_host(hostname):
        errors.append(f"top-level core gate {gate_id} command flag --base-url must not use localhost or loopback")
    if _is_reserved_or_documentation_host(hostname):
        errors.append(
            f"top-level core gate {gate_id} command flag --base-url must not use reserved or documentation example hosts"
        )
    if errors:
        return errors, None
    normalized = urlunparse((parsed.scheme, parsed.netloc, "", "", "", ""))
    return errors, normalized


def _validate_core_gate_command_flags(gate_id: str, command: Sequence[str]) -> tuple[list[str], str | None]:
    errors: list[str] = []
    normalized_base_url: str | None = None
    for flag in CORE_GATE_FORBIDDEN_FLAGS.get(gate_id, ()):
        if flag in command:
            errors.append(f"top-level core gate {gate_id} command flag {flag} is forbidden")
    for flag in CORE_GATE_SINGLETON_FLAGS.get(gate_id, ()):
        if command.count(flag) > 1:
            errors.append(f"top-level core gate {gate_id} command flag {flag} appears multiple times")
    for flag in CORE_GATE_REQUIRED_VALUE_FLAGS.get(gate_id, ()):
        if _command_flag_value(command, flag) is None:
            errors.append(f"top-level core gate {gate_id} command flag {flag} is missing or has empty value")
    for flag in CORE_GATE_UUID_FLAGS.get(gate_id, ()):
        value = _command_flag_value(command, flag)
        if value is not None:
            errors.extend(_uuid_flag_errors(gate_id, flag, value))
    base_url = _command_flag_value(command, "--base-url")
    if base_url is not None:
        base_url_errors, normalized_base_url = _validate_launch_base_url_for_report(gate_id, base_url)
        errors.extend(base_url_errors)
    for flag, expected_values in CORE_GATE_REQUIRED_EXACT_FLAG_VALUES.get(gate_id, {}).items():
        value = _command_flag_value(command, flag)
        if value is None:
            errors.append(f"top-level core gate {gate_id} command flag {flag} is missing or has empty value")
        elif value not in expected_values:
            errors.append(
                f"top-level core gate {gate_id} command flag {flag} is {value!r}, "
                f"expected {_format_expected_values(expected_values)}"
            )
    for flag in CORE_GATE_REQUIRED_BOOLEAN_FLAGS.get(gate_id, ()):
        if flag not in command:
            errors.append(f"top-level core gate {gate_id} command flag {flag} is missing")
    for flag, expected_values in CORE_GATE_REQUIRED_MULTI_FLAG_VALUES.get(gate_id, {}).items():
        actual_values = _command_multi_flag_values(command, flag)
        if not actual_values:
            errors.append(f"top-level core gate {gate_id} command flag {flag} is missing or empty")
            continue
        missing_values = [value for value in expected_values if value not in actual_values]
        if missing_values:
            errors.append(
                f"top-level core gate {gate_id} command flag {flag} missing value(s): "
                + ", ".join(missing_values)
            )
    return errors, normalized_base_url


def _looks_like_synthetic_user_id(value: str) -> bool:
    normalized = value.strip().lower()
    return any(marker in normalized for marker in SYNTHETIC_USER_ID_MARKERS)


def _validate_live_user_proof_flags(gate_id: str, command: Sequence[str], errors: list[str]) -> None:
    for flag in CORE_GATE_LIVE_USER_PROOF_FLAGS.get(gate_id, ()):
        value = _command_flag_value(command, flag)
        if value is not None and _looks_like_synthetic_user_id(value):
            errors.append(
                f"top-level core gate {gate_id} command flag {flag} uses a synthetic or placeholder "
                "user ID; use a real Clerk user ID for execution evidence"
            )


def _looks_like_synthetic_launch_base_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
        hostname = parsed.hostname
        _port = parsed.port
    except ValueError:
        return False
    if not parsed.scheme or not parsed.netloc or not hostname:
        return False
    normalized = urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), "", "", "", ""))
    return normalized in SYNTHETIC_LAUNCH_BASE_URLS


def _looks_like_synthetic_launch_uuid(value: str) -> bool:
    try:
        parsed = uuid.UUID(value)
    except (TypeError, ValueError, AttributeError):
        return False
    canonical = str(parsed)
    if canonical in SYNTHETIC_LAUNCH_UUID_VALUES:
        return True
    compact = canonical.replace("-", "")
    uuid_body = compact[:12] + compact[13:16] + compact[17:]
    return len(set(uuid_body)) == 1


def _validate_live_execution_target_flags(gate_id: str, command: Sequence[str], errors: list[str]) -> None:
    base_url = _command_flag_value(command, "--base-url")
    if base_url is not None and _looks_like_synthetic_launch_base_url(base_url):
        errors.append(
            f"top-level core gate {gate_id} command flag --base-url uses a synthetic launch base URL; "
            "use the real deployed backend origin for execution evidence"
        )
    for flag in CORE_GATE_UUID_FLAGS.get(gate_id, ()):
        value = _command_flag_value(command, flag)
        if value is not None and _looks_like_synthetic_launch_uuid(value):
            errors.append(
                f"top-level core gate {gate_id} command flag {flag} uses a synthetic launch UUID; "
                "use a real target record ID for execution evidence"
            )


def _validate_shared_strategy_run_binding(explicit_strategy_run_ids_by_gate: Mapping[str, str], errors: list[str]) -> None:
    required_gates = ("strategy_openai", "strategy_review", "sitemap_analysis")
    missing_gates = [
        gate_id
        for gate_id in required_gates
        if gate_id not in explicit_strategy_run_ids_by_gate
    ]
    if missing_gates:
        errors.append(
            "strategy_openai, strategy_review, and sitemap_analysis commands must all include "
            "the same explicit --strategy-run-id; missing " + ", ".join(missing_gates)
        )

    strategy_run_ids = {
        gate_id: explicit_strategy_run_ids_by_gate[gate_id]
        for gate_id in required_gates
        if gate_id in explicit_strategy_run_ids_by_gate
    }
    if len(set(strategy_run_ids.values())) > 1:
        errors.append(
            "strategy_openai, strategy_review, and sitemap_analysis command --strategy-run-id values differ; "
            + ", ".join(f"{gate_id}={strategy_run_id!r}" for gate_id, strategy_run_id in sorted(strategy_run_ids.items()))
        )


def _validate_runner_metadata(runner: Mapping[str, Any], errors: list[str]) -> str | None:
    if runner.get("script") != RUNNER_SCRIPT:
        errors.append(f"runner.script is {runner.get('script')!r}")
    if runner.get("source_sha256") != runner_source_sha256():
        errors.append("runner.source_sha256 does not match current runner source")
    if runner.get("source_files") != source_file_metadata():
        errors.append("runner.source_files does not match current production gate source files")
    raw_backend_profile = runner.get("backend_profile")
    if not isinstance(raw_backend_profile, str) or raw_backend_profile not in LAUNCH_BACKEND_PROFILES:
        errors.append(
            f"runner.backend_profile is {raw_backend_profile!r}, "
            f"expected {_format_expected_values(LAUNCH_BACKEND_PROFILES)}"
        )
        backend_profile = None
    else:
        backend_profile = raw_backend_profile
    if runner.get("launch_backend_profiles") != sorted(LAUNCH_BACKEND_PROFILES):
        errors.append("runner.launch_backend_profiles does not match current launch backend profiles")
    if runner.get("core_gate_ids") != list(CORE_GATE_IDS):
        errors.append("runner.core_gate_ids does not match current core gate set")
    if runner.get("optional_gate_ids") != list(OPTIONAL_GATE_FLAGS):
        errors.append("runner.optional_gate_ids does not match current optional gate set")
    if runner.get("launch_scope_requirement_ids") != [
        str(requirement["id"]) for requirement in LAUNCH_SCOPE_REQUIREMENTS
    ]:
        errors.append("runner.launch_scope_requirement_ids does not match current launch scope")
    return backend_profile


def _validate_plan_artifact_metadata(plan_artifact: Mapping[str, Any], errors: list[str]) -> None:
    path = plan_artifact.get("path")
    if not isinstance(path, str) or not path.strip():
        errors.append("plan_artifact.path is missing")
    digest = plan_artifact.get("sha256")
    if not isinstance(digest, str) or len(digest) != 64 or any(
        char not in "0123456789abcdef" for char in digest
    ):
        errors.append("plan_artifact.sha256 is missing or invalid")
    archive_filename = plan_artifact.get("archive_filename")
    if not _valid_plan_artifact_archive_filename(archive_filename):
        errors.append("plan_artifact.archive_filename is missing or invalid")
    elif isinstance(path, str) and path.strip() and archive_filename != Path(path).expanduser().name:
        errors.append("plan_artifact.archive_filename does not match plan_artifact.path basename")


def _validate_plan_artifact_manifest_metadata(
    manifest_artifact: Mapping[str, Any],
    errors: list[str],
) -> None:
    path = manifest_artifact.get("path")
    if not isinstance(path, str) or not path.strip():
        errors.append("plan_artifact.artifact_manifest.path is missing")
    digest = manifest_artifact.get("sha256")
    if not isinstance(digest, str) or len(digest) != 64 or any(
        char not in "0123456789abcdef" for char in digest
    ):
        errors.append("plan_artifact.artifact_manifest.sha256 is missing or invalid")
    archive_filename = manifest_artifact.get("archive_filename")
    if not _valid_plan_artifact_archive_filename(archive_filename):
        errors.append("plan_artifact.artifact_manifest.archive_filename is missing or invalid")
    elif archive_filename != "production-gate-manifest.json":
        errors.append("plan_artifact.artifact_manifest.archive_filename must be production-gate-manifest.json")
    elif isinstance(path, str) and path.strip() and archive_filename != Path(path).expanduser().name:
        errors.append("plan_artifact.artifact_manifest.archive_filename does not match path basename")


def _valid_plan_artifact_archive_filename(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    if value in {".", ".."}:
        return False
    return Path(value).name == value and "/" not in value and "\\" not in value


def _plan_artifact_candidate_paths(
    path: str,
    execution_report_path: Path | None,
    archive_filename: str | None = None,
) -> list[Path]:
    raw_path = Path(path)
    primary_path = raw_path.expanduser()
    candidates = [primary_path]
    if execution_report_path is not None:
        report_dir = execution_report_path.expanduser().resolve().parent
        if _valid_plan_artifact_archive_filename(archive_filename):
            archived_path = report_dir / str(archive_filename)
        elif primary_path.is_absolute():
            archived_path = report_dir / primary_path.name
        else:
            archived_path = report_dir / raw_path
        if archived_path not in candidates:
            candidates.append(archived_path)
    return candidates


def _load_plan_artifact_report(
    plan_artifact: Mapping[str, Any],
    errors: list[str],
    execution_report_path: Path | None = None,
) -> Mapping[str, Any] | None:
    path = plan_artifact.get("path")
    digest = plan_artifact.get("sha256")
    archive_filename = plan_artifact.get("archive_filename")
    if not isinstance(path, str) or not path.strip() or not isinstance(digest, str):
        return None
    read_errors: list[str] = []
    saw_digest_mismatch = False
    for artifact_path in _plan_artifact_candidate_paths(
        path,
        execution_report_path,
        archive_filename if isinstance(archive_filename, str) else None,
    ):
        try:
            artifact_bytes = artifact_path.read_bytes()
        except OSError as exc:
            read_errors.append(f"{artifact_path}: {exc}")
            continue
        actual_digest = hashlib.sha256(artifact_bytes).hexdigest()
        if actual_digest != digest:
            saw_digest_mismatch = True
            continue
        try:
            report = json.loads(artifact_bytes.decode("utf-8"))
        except UnicodeDecodeError as exc:
            errors.append(f"plan_artifact.path is not valid UTF-8: {exc}")
            return None
        except json.JSONDecodeError as exc:
            errors.append(f"plan_artifact.path is not valid JSON: {exc}")
            return None
        if not isinstance(report, dict):
            errors.append("plan_artifact root is not an object")
            return None
        return report

    if saw_digest_mismatch:
        errors.append("plan_artifact.sha256 does not match referenced plan file")
    else:
        errors.append("plan_artifact.path could not be read: " + "; ".join(read_errors))
    return None


def _load_plan_artifact_manifest_report(
    manifest_artifact: Mapping[str, Any],
    errors: list[str],
    execution_report_path: Path | None = None,
) -> Mapping[str, Any] | None:
    path = manifest_artifact.get("path")
    digest = manifest_artifact.get("sha256")
    archive_filename = manifest_artifact.get("archive_filename")
    if not isinstance(path, str) or not path.strip() or not isinstance(digest, str):
        return None
    read_errors: list[str] = []
    saw_digest_mismatch = False
    for artifact_path in _plan_artifact_candidate_paths(
        path,
        execution_report_path,
        archive_filename if isinstance(archive_filename, str) else None,
    ):
        try:
            artifact_bytes = artifact_path.read_bytes()
        except OSError as exc:
            read_errors.append(f"{artifact_path}: {exc}")
            continue
        actual_digest = hashlib.sha256(artifact_bytes).hexdigest()
        if actual_digest != digest:
            saw_digest_mismatch = True
            continue
        try:
            artifact_text = artifact_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            errors.append(f"plan_artifact.artifact_manifest.path is not valid UTF-8: {exc}")
            return None
        _scan_release_artifact_text_for_secrets(
            "production-gate-manifest.json",
            artifact_text,
            errors,
        )
        try:
            manifest = json.loads(artifact_text)
        except json.JSONDecodeError as exc:
            errors.append(f"plan_artifact.artifact_manifest.path is not valid JSON: {exc}")
            return None
        if not isinstance(manifest, dict):
            errors.append("plan_artifact.artifact_manifest root is not an object")
            return None
        return manifest

    if saw_digest_mismatch:
        errors.append("plan_artifact.artifact_manifest.sha256 does not match referenced manifest file")
    else:
        errors.append("plan_artifact.artifact_manifest.path could not be read: " + "; ".join(read_errors))
    return None


def _manifest_payload_candidate_paths(
    manifest_artifact: Mapping[str, Any],
    filename: str,
    execution_report_path: Path | None,
) -> list[Path]:
    candidates: list[Path] = []
    manifest_path = manifest_artifact.get("path")
    if isinstance(manifest_path, str) and manifest_path.strip():
        candidates.append(Path(manifest_path).expanduser().parent / filename)
    if execution_report_path is not None:
        archived_path = execution_report_path.expanduser().resolve().parent / filename
        if archived_path not in candidates:
            candidates.append(archived_path)
    return candidates


def _validate_manifest_payload_artifacts(
    manifest_artifact: Mapping[str, Any],
    artifacts: Sequence[object],
    errors: list[str],
    execution_report_path: Path | None,
) -> None:
    artifact_names: list[str] = []
    for index, artifact in enumerate(artifacts):
        if not isinstance(artifact, dict):
            errors.append(f"plan_artifact.artifact_manifest artifact at index {index} is not an object")
            continue
        filename = artifact.get("filename")
        if not _valid_artifact_filename(filename):
            errors.append(
                f"plan_artifact.artifact_manifest artifact at index {index} "
                f"has invalid filename {filename!r}"
            )
            continue
        filename_text = str(filename)
        artifact_names.append(filename_text)
        if filename_text not in NO_SECRET_ARTIFACT_FILENAMES:
            errors.append(f"plan_artifact.artifact_manifest artifact {filename_text} is not release-safe")
        digest = artifact.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(
            char not in "0123456789abcdef" for char in digest
        ):
            errors.append(f"plan_artifact.artifact_manifest artifact {filename_text} sha256 is missing or invalid")
        expected_bytes = artifact.get("bytes")
        if isinstance(expected_bytes, bool) or not isinstance(expected_bytes, int) or expected_bytes < 0:
            errors.append(f"plan_artifact.artifact_manifest artifact {filename_text} bytes is missing or invalid")
        if not isinstance(digest, str) or isinstance(expected_bytes, bool) or not isinstance(expected_bytes, int):
            continue
        read_errors: list[str] = []
        saw_digest_mismatch = False
        saw_byte_mismatch = False
        for artifact_path in _manifest_payload_candidate_paths(
            manifest_artifact,
            filename_text,
            execution_report_path,
        ):
            try:
                artifact_bytes = artifact_path.read_bytes()
            except OSError as exc:
                read_errors.append(f"{artifact_path}: {exc}")
                continue
            actual_digest = hashlib.sha256(artifact_bytes).hexdigest()
            if actual_digest != digest:
                saw_digest_mismatch = True
                continue
            if len(artifact_bytes) != expected_bytes:
                saw_byte_mismatch = True
                continue
            try:
                artifact_text = artifact_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                errors.append(
                    f"plan_artifact.artifact_manifest artifact {filename_text} "
                    f"is not valid UTF-8 for secret scan: {exc}"
                )
            else:
                _scan_release_artifact_text_for_secrets(filename_text, artifact_text, errors)
            break
        else:
            if saw_digest_mismatch:
                errors.append(f"plan_artifact.artifact_manifest artifact {filename_text} sha256 does not match")
            elif saw_byte_mismatch:
                errors.append(f"plan_artifact.artifact_manifest artifact {filename_text} byte count does not match")
            else:
                errors.append(
                    f"plan_artifact.artifact_manifest artifact {filename_text} could not be read: "
                    + "; ".join(read_errors)
                )
    duplicate_artifacts = sorted({name for name in artifact_names if artifact_names.count(name) > 1})
    if duplicate_artifacts:
        errors.append(
            "plan_artifact.artifact_manifest artifacts list has duplicate file(s): "
            + ", ".join(duplicate_artifacts)
        )
    missing_artifacts = sorted(set(NO_SECRET_ARTIFACT_FILENAMES) - set(artifact_names))
    if missing_artifacts:
        errors.append(
            "plan_artifact.artifact_manifest artifacts missing release-safe file(s): "
            + ", ".join(missing_artifacts)
        )


def _validate_execution_manifest_matches_plan_artifact(
    plan_artifact: Mapping[str, Any],
    plan_report: Mapping[str, Any],
    errors: list[str],
    execution_report_path: Path | None,
) -> None:
    raw_manifest_artifact = plan_artifact.get("artifact_manifest")
    if raw_manifest_artifact is None:
        errors.append("plan_artifact.artifact_manifest object missing")
        return
    if not isinstance(raw_manifest_artifact, dict):
        errors.append("plan_artifact.artifact_manifest object is invalid")
        return
    manifest_artifact = raw_manifest_artifact
    _validate_plan_artifact_manifest_metadata(manifest_artifact, errors)
    manifest = _load_plan_artifact_manifest_report(manifest_artifact, errors, execution_report_path)
    if manifest is None:
        return
    if manifest.get("artifact_manifest_schema_version") != ARTIFACT_MANIFEST_SCHEMA_VERSION:
        errors.append(
            "plan_artifact.artifact_manifest.artifact_manifest_schema_version is "
            f"{manifest.get('artifact_manifest_schema_version')!r}"
        )
    if manifest.get("execution_report_schema_version") != plan_report.get("execution_report_schema_version"):
        errors.append("plan_artifact.artifact_manifest execution_report_schema_version does not match verified plan")
    for key in ("runner", "summary", "launch_scope", "optional_billing"):
        if manifest.get(key) != plan_report.get(key):
            errors.append(f"plan_artifact.artifact_manifest {key} does not match verified plan")

    raw_artifacts = manifest.get("artifacts")
    artifacts = raw_artifacts if isinstance(raw_artifacts, list) else []
    if not isinstance(raw_artifacts, list):
        errors.append("plan_artifact.artifact_manifest artifacts list missing")
        return
    _validate_manifest_payload_artifacts(
        manifest_artifact,
        artifacts,
        errors,
        execution_report_path,
    )
    plan_archive_filename = plan_artifact.get("archive_filename")
    plan_digest = plan_artifact.get("sha256")
    plan_manifest_entry = next(
        (
            artifact
            for artifact in artifacts
            if isinstance(artifact, dict) and artifact.get("filename") == plan_archive_filename
        ),
        None,
    )
    if not isinstance(plan_manifest_entry, dict):
        errors.append("plan_artifact.artifact_manifest does not list the verified plan artifact")
        return
    if plan_manifest_entry.get("sha256") != plan_digest:
        errors.append("plan_artifact.artifact_manifest plan sha256 does not match plan_artifact.sha256")


def _dict_items_by_id(
    items: Sequence[Mapping[str, Any]],
    collection_name: str,
    errors: list[str],
) -> dict[str, Mapping[str, Any]]:
    by_id: dict[str, Mapping[str, Any]] = {}
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"{collection_name} item at index {index} is not an object")
            continue
        raw_id = item.get("id")
        if not isinstance(raw_id, str) or not raw_id:
            errors.append(f"{collection_name} item at index {index} has invalid id {raw_id!r}")
            continue
        if raw_id in by_id:
            errors.append(f"{collection_name} has duplicate item {raw_id}")
            continue
        by_id[raw_id] = item
    return by_id


def _validate_execution_matches_plan_artifact(
    plan_report: Mapping[str, Any],
    gate_results: Sequence[Mapping[str, Any]],
    skipped_gates: Sequence[Mapping[str, Any]],
    errors: list[str],
) -> None:
    if plan_report.get("execution_report_schema_version") != EXECUTION_REPORT_SCHEMA_VERSION:
        errors.append(
            "plan_artifact.execution_report_schema_version is "
            f"{plan_report.get('execution_report_schema_version')!r}"
        )
    raw_plan_runner = plan_report.get("runner")
    if not isinstance(raw_plan_runner, dict):
        errors.append("plan_artifact.runner object missing")
    else:
        runner_errors: list[str] = []
        _validate_runner_metadata(raw_plan_runner, runner_errors)
        errors.extend(f"plan_artifact.{error}" for error in runner_errors)

    raw_summary = plan_report.get("summary")
    plan_summary = raw_summary if isinstance(raw_summary, dict) else {}
    if not isinstance(raw_summary, dict):
        errors.append("plan_artifact.summary object missing")
    elif plan_summary.get("core_launch_status") != "ready":
        errors.append(f"plan_artifact.summary.core_launch_status is {plan_summary.get('core_launch_status')!r}")
    if isinstance(raw_summary, dict) and plan_summary.get("core_launch_ready") is not True:
        errors.append("plan_artifact.summary.core_launch_ready is not true")

    raw_plan_gates = plan_report.get("gates")
    raw_plan_skips = plan_report.get("skipped_gates")
    plan_gates = raw_plan_gates if isinstance(raw_plan_gates, list) else []
    plan_skips = raw_plan_skips if isinstance(raw_plan_skips, list) else []
    if not isinstance(raw_plan_gates, list):
        errors.append("plan_artifact.gates list missing")
    if not isinstance(raw_plan_skips, list):
        errors.append("plan_artifact.skipped_gates list missing")

    plan_gate_by_id = _dict_items_by_id(plan_gates, "plan_artifact.gates", errors)
    report_gate_by_id = _dict_items_by_id(gate_results, "execution_report.gates", errors)
    plan_skip_by_id = _dict_items_by_id(plan_skips, "plan_artifact.skipped_gates", errors)
    report_skip_by_id = _dict_items_by_id(skipped_gates, "execution_report.skipped_gates", errors)

    for gate_id, plan_gate in plan_gate_by_id.items():
        if plan_gate.get("ready") is not True:
            errors.append(f"plan_artifact gate {gate_id} is not ready")
        report_gate = report_gate_by_id.get(gate_id)
        if report_gate is None:
            errors.append(f"execution report missing gate selected by verified plan artifact: {gate_id}")
            continue
        if report_gate.get("command") != plan_gate.get("command"):
            errors.append(f"execution gate {gate_id} command does not match verified plan artifact")
    for gate_id in sorted(set(report_gate_by_id) - set(plan_gate_by_id)):
        errors.append(f"execution gate {gate_id} was not selected by verified plan artifact")

    for gate_id, plan_skip in plan_skip_by_id.items():
        report_skip = report_skip_by_id.get(gate_id)
        if report_skip is None:
            errors.append(f"execution report missing skipped gate from verified plan artifact: {gate_id}")
            continue
        if report_skip.get("reason") != plan_skip.get("reason"):
            errors.append(f"execution skipped gate {gate_id} reason does not match verified plan artifact")
    for gate_id in sorted(set(report_skip_by_id) - set(plan_skip_by_id)):
        errors.append(f"execution skipped gate {gate_id} was not skipped by verified plan artifact")


def verify_plan_report(path: Path) -> int:
    try:
        report_text = path.expanduser().read_text(encoding="utf-8")
        report = json.loads(report_text)
    except OSError as exc:
        print(f"production gate plan verification failed: {exc}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"production gate plan verification failed: invalid JSON: {exc}", file=sys.stderr)
        return 2

    errors: list[str] = []
    _scan_text_for_secret_like_values("production gate plan", report_text, errors)
    if not isinstance(report, dict):
        errors.append("plan root is not an object")
        summary: Mapping[str, Any] = {}
        launch_scope: Sequence[Mapping[str, Any]] = ()
        gate_results: Sequence[Mapping[str, Any]] = ()
        skipped_gates: Sequence[Mapping[str, Any]] = ()
        optional_billing: Mapping[str, Any] = {}
        runner: Mapping[str, Any] = {}
    else:
        raw_summary = report.get("summary")
        summary = raw_summary if isinstance(raw_summary, dict) else {}
        raw_launch_scope = report.get("launch_scope")
        launch_scope = raw_launch_scope if isinstance(raw_launch_scope, list) else ()
        raw_gate_results = report.get("gates")
        gate_results = raw_gate_results if isinstance(raw_gate_results, list) else ()
        raw_skipped_gates = report.get("skipped_gates")
        skipped_gates = raw_skipped_gates if isinstance(raw_skipped_gates, list) else ()
        raw_optional_billing = report.get("optional_billing")
        optional_billing = raw_optional_billing if isinstance(raw_optional_billing, dict) else {}
        raw_runner = report.get("runner")
        runner = raw_runner if isinstance(raw_runner, dict) else {}
        if not isinstance(raw_summary, dict):
            errors.append("summary object missing")
        if not isinstance(raw_launch_scope, list):
            errors.append("launch_scope list missing")
        if not isinstance(raw_gate_results, list):
            errors.append("gates list missing")
        if not isinstance(raw_skipped_gates, list):
            errors.append("skipped_gates list missing")
        if not isinstance(raw_optional_billing, dict):
            errors.append("optional_billing object missing")
        if not isinstance(raw_runner, dict):
            errors.append("runner object missing")
        if report.get("execution_report_schema_version") != EXECUTION_REPORT_SCHEMA_VERSION:
            errors.append(
                f"execution_report_schema_version is {report.get('execution_report_schema_version')!r}"
            )

    plan_backend_profile = _validate_runner_metadata(runner, errors)
    known_gate_ids = set(CORE_GATE_IDS) | set(OPTIONAL_GATE_FLAGS)
    gate_ids: list[str] = []
    ready_gate_ids: set[str] = set()
    missing_gate_ids: set[str] = set()
    core_base_urls_by_gate: dict[str, str] = {}
    core_project_ids_by_gate: dict[str, str] = {}
    explicit_strategy_run_ids_by_gate: dict[str, str] = {}

    for index, item in enumerate(gate_results):
        if not isinstance(item, dict):
            errors.append(f"gate plan at index {index} is not an object")
            continue
        raw_gate_id = item.get("id")
        if not isinstance(raw_gate_id, str) or not raw_gate_id:
            errors.append(f"gate plan at index {index} has invalid id {raw_gate_id!r}")
            continue
        gate_id = raw_gate_id
        gate_ids.append(gate_id)
        if gate_id not in known_gate_ids:
            errors.append(f"top-level gate {gate_id} is not a known production gate")
        ready = item.get("ready")
        if ready is True:
            ready_gate_ids.add(gate_id)
        elif ready is False:
            missing_gate_ids.add(gate_id)
        else:
            errors.append(f"top-level gate {gate_id} ready is {ready!r}")
        command = item.get("command")
        command_is_string_list = (
            isinstance(command, list)
            and len(command) >= 2
            and all(isinstance(part, str) for part in command)
        )
        if not command_is_string_list or not command[0] or not command[1]:
            errors.append(f"top-level gate {gate_id} command is missing or invalid")
        if command_is_string_list and gate_id in CORE_GATE_IDS:
            script_name = Path(command[1]).name
            expected_script_name = CORE_GATE_SCRIPT_NAMES[gate_id]
            if script_name != expected_script_name:
                errors.append(
                    f"top-level core gate {gate_id} command script is {script_name!r}, "
                    f"expected {expected_script_name!r}"
                )
            command_errors, normalized_base_url = _validate_core_gate_command_flags(gate_id, command)
            errors.extend(command_errors)
            if gate_id == "preflight":
                preflight_profile = _command_flag_value(command, "--profile")
                if (
                    preflight_profile is not None
                    and plan_backend_profile is not None
                    and preflight_profile != plan_backend_profile
                ):
                    errors.append(
                        f"runner.backend_profile {plan_backend_profile!r} does not match "
                        f"preflight command --profile {preflight_profile!r}"
                    )
            if normalized_base_url is not None:
                core_base_urls_by_gate[gate_id] = normalized_base_url
            project_id = _command_flag_value(command, "--project-id")
            if project_id is not None and _is_uuid(project_id):
                core_project_ids_by_gate[gate_id] = project_id
            if gate_id in {"strategy_openai", "strategy_review", "sitemap_analysis"}:
                strategy_run_id = _command_flag_value(command, "--strategy-run-id")
                if strategy_run_id is not None and _is_uuid(strategy_run_id):
                    explicit_strategy_run_ids_by_gate[gate_id] = strategy_run_id
        for field_name in ("missing_args", "missing_env_groups", "missing_env_values", "missing_checks"):
            raw_missing = item.get(field_name)
            if not isinstance(raw_missing, list):
                errors.append(f"top-level gate {gate_id} {field_name} is not a list")
            elif ready is True and raw_missing:
                errors.append(f"top-level gate {gate_id} is ready but {field_name} is not empty")
    duplicate_gate_ids = sorted({gate_id for gate_id in gate_ids if gate_ids.count(gate_id) > 1})
    if duplicate_gate_ids:
        errors.append("duplicate top-level gate plan(s): " + ", ".join(duplicate_gate_ids))

    skipped_gate_ids: list[str] = []
    for index, item in enumerate(skipped_gates):
        if not isinstance(item, dict):
            errors.append(f"skipped gate at index {index} is not an object")
            continue
        raw_gate_id = item.get("id")
        reason = item.get("reason")
        if not isinstance(raw_gate_id, str) or not raw_gate_id:
            errors.append(f"skipped gate at index {index} has invalid id {raw_gate_id!r}")
            continue
        gate_id = raw_gate_id
        skipped_gate_ids.append(gate_id)
        if gate_id not in known_gate_ids:
            errors.append(f"skipped gate {gate_id} is not a known production gate")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"skipped gate {gate_id} reason is missing")
        if gate_id in gate_ids:
            errors.append(f"gate {gate_id} appears in both gates and skipped_gates")
    duplicate_skipped_gate_ids = sorted(
        {gate_id for gate_id in skipped_gate_ids if skipped_gate_ids.count(gate_id) > 1}
    )
    if duplicate_skipped_gate_ids:
        errors.append("duplicate skipped gate result(s): " + ", ".join(duplicate_skipped_gate_ids))
    skipped_core_ids = {gate_id for gate_id in skipped_gate_ids if gate_id in CORE_GATE_IDS}
    if skipped_core_ids:
        errors.append("core gate(s) listed as skipped: " + ", ".join(sorted(skipped_core_ids)))

    expected_summary_counts = {
        "selected_gates": len(gate_results) + len(skipped_gates),
        "ready_gates": len(ready_gate_ids),
        "missing_gates": len(missing_gate_ids),
        "skipped_gates": len(skipped_gates),
    }
    for field_name, expected in expected_summary_counts.items():
        if summary.get(field_name) != expected:
            errors.append(f"summary.{field_name} is {summary.get(field_name)!r}, expected {expected}")
    if summary.get("core_launch_status") != "ready":
        errors.append(f"summary.core_launch_status is {summary.get('core_launch_status')!r}")
    if summary.get("core_launch_ready") is not True:
        errors.append("summary.core_launch_ready is not true")
    if missing_gate_ids:
        errors.append("top-level gate(s) missing prerequisites: " + ", ".join(sorted(missing_gate_ids)))

    if optional_billing.get("status") not in {"excluded_optional", "deferred", "missing_prerequisites", "ready"}:
        errors.append(f"optional_billing.status is {optional_billing.get('status')!r}")
    billing_selected = "billing_override" in gate_ids
    billing_skipped = "billing_override" in skipped_gate_ids
    if billing_selected:
        expected_status = "ready" if "billing_override" in ready_gate_ids else "missing_prerequisites"
        if optional_billing.get("status") != expected_status:
            errors.append(
                "optional_billing.status does not match billing_override gate readiness "
                f"{expected_status!r}"
            )
    elif billing_skipped:
        if optional_billing.get("status") != "deferred":
            errors.append("optional_billing.status must be 'deferred' when billing_override is skipped")
    elif optional_billing.get("status") != "excluded_optional":
        errors.append("optional_billing.status must be 'excluded_optional' when billing_override is not selected")

    launch_requirement_ids = [str(requirement["id"]) for requirement in LAUNCH_SCOPE_REQUIREMENTS]
    scope_ids: list[str] = []
    for index, item in enumerate(launch_scope):
        if not isinstance(item, dict):
            errors.append(f"launch_scope row at index {index} is not an object")
            continue
        raw_requirement_id = item.get("id")
        if not isinstance(raw_requirement_id, str) or not raw_requirement_id:
            errors.append(f"launch_scope row at index {index} has invalid id {raw_requirement_id!r}")
            continue
        requirement_id = raw_requirement_id
        scope_ids.append(requirement_id)
        if requirement_id not in launch_requirement_ids:
            errors.append(f"launch_scope row {requirement_id} is not a current launch requirement")
    duplicate_scope_ids = sorted({requirement_id for requirement_id in scope_ids if scope_ids.count(requirement_id) > 1})
    if duplicate_scope_ids:
        errors.append("duplicate launch_scope row(s): " + ", ".join(duplicate_scope_ids))

    for requirement in LAUNCH_SCOPE_REQUIREMENTS:
        requirement_id = str(requirement["id"])
        scope = next(
            (item for item in launch_scope if isinstance(item, dict) and item.get("id") == requirement_id),
            None,
        )
        if not isinstance(scope, dict):
            errors.append(f"{requirement_id} launch_scope row missing")
            continue
        if scope.get("status") != "ready":
            errors.append(f"{requirement_id}.status is {scope.get('status')!r}")
        raw_scope_gates = scope.get("gates")
        scope_gates = raw_scope_gates if isinstance(raw_scope_gates, list) else []
        if not isinstance(raw_scope_gates, list):
            errors.append(f"{requirement_id}.gates missing")
        expected_scope_gate_ids = [str(gate_id) for gate_id in requirement["gate_ids"]]
        scope_gate_ids: list[str] = []
        for index, item in enumerate(scope_gates):
            if not isinstance(item, dict):
                errors.append(f"{requirement_id} gate at index {index} is not an object")
                continue
            raw_gate_id = item.get("id")
            if not isinstance(raw_gate_id, str) or not raw_gate_id:
                errors.append(f"{requirement_id} gate at index {index} has invalid id {raw_gate_id!r}")
                continue
            gate_id = raw_gate_id
            scope_gate_ids.append(gate_id)
            if gate_id not in expected_scope_gate_ids:
                errors.append(f"{requirement_id} includes unexpected gate {gate_id}")
            if item.get("status") != "ready":
                errors.append(f"{requirement_id} gate {gate_id} status is {item.get('status')!r}")
        duplicate_scope_gate_ids = sorted(
            {gate_id for gate_id in scope_gate_ids if scope_gate_ids.count(gate_id) > 1}
        )
        if duplicate_scope_gate_ids:
            errors.append(
                f"{requirement_id} has duplicate gate row(s): " + ", ".join(duplicate_scope_gate_ids)
            )
        for gate_id in requirement["gate_ids"]:
            if gate_id not in scope_gate_ids:
                errors.append(f"{requirement_id} gate {gate_id} missing")
    for gate_id in CORE_GATE_IDS:
        if gate_id not in ready_gate_ids:
            errors.append(f"top-level core gate {gate_id} is not ready")

    if core_base_urls_by_gate:
        expected_base_url = next(iter(core_base_urls_by_gate.values()))
        mismatched_base_url_gates = [
            f"{gate_id}={base_url}"
            for gate_id, base_url in core_base_urls_by_gate.items()
            if base_url != expected_base_url
        ]
        if mismatched_base_url_gates:
            errors.append(
                "core gate command --base-url values do not all target the same origin; "
                f"expected {expected_base_url!r}, mismatched "
                + ", ".join(mismatched_base_url_gates)
            )
    if core_project_ids_by_gate:
        expected_project_id = next(iter(core_project_ids_by_gate.values()))
        mismatched_project_id_gates = [
            f"{gate_id}={project_id}"
            for gate_id, project_id in core_project_ids_by_gate.items()
            if project_id != expected_project_id
        ]
        if mismatched_project_id_gates:
            errors.append(
                "core gate command --project-id values do not all target the same project; "
                f"expected {expected_project_id!r}, mismatched "
                + ", ".join(mismatched_project_id_gates)
            )
    _validate_shared_strategy_run_binding(explicit_strategy_run_ids_by_gate, errors)

    if errors:
        print("production gate plan verification failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    print("production gate plan verified: core_launch_ready=true plan_secret_scan=true")
    return 0


def verify_execution_report(path: Path) -> int:
    try:
        report_text = path.expanduser().read_text(encoding="utf-8")
        report = json.loads(report_text)
    except OSError as exc:
        print(f"execution report verification failed: {exc}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"execution report verification failed: invalid JSON: {exc}", file=sys.stderr)
        return 2

    errors: list[str] = []
    _scan_text_for_secret_like_values("execution report", report_text, errors)
    if not isinstance(report, dict):
        errors.append("report root is not an object")
        summary: Mapping[str, Any] = {}
        launch_scope: Sequence[Mapping[str, Any]] = ()
        gate_results: Sequence[Mapping[str, Any]] = ()
        skipped_gates: Sequence[Mapping[str, Any]] = ()
        optional_billing: Mapping[str, Any] = {}
        plan_artifact: Mapping[str, Any] = {}
    else:
        raw_summary = report.get("summary")
        summary = raw_summary if isinstance(raw_summary, dict) else {}
        raw_launch_scope = report.get("launch_scope")
        launch_scope = raw_launch_scope if isinstance(raw_launch_scope, list) else ()
        raw_gate_results = report.get("gates")
        gate_results = raw_gate_results if isinstance(raw_gate_results, list) else ()
        raw_runner = report.get("runner")
        runner = raw_runner if isinstance(raw_runner, dict) else {}
        raw_skipped_gates = report.get("skipped_gates")
        skipped_gates = raw_skipped_gates if isinstance(raw_skipped_gates, list) else ()
        raw_optional_billing = report.get("optional_billing")
        optional_billing = raw_optional_billing if isinstance(raw_optional_billing, dict) else {}
        raw_plan_artifact = report.get("plan_artifact")
        plan_artifact = raw_plan_artifact if isinstance(raw_plan_artifact, dict) else {}
        if not isinstance(raw_summary, dict):
            errors.append("summary object missing")
        if not isinstance(raw_launch_scope, list):
            errors.append("launch_scope list missing")
        if not isinstance(raw_gate_results, list):
            errors.append("gates list missing")
        if not isinstance(raw_runner, dict):
            errors.append("runner object missing")
        if not isinstance(raw_skipped_gates, list):
            errors.append("skipped_gates list missing")
        if not isinstance(raw_optional_billing, dict):
            errors.append("optional_billing object missing")
        if not isinstance(raw_plan_artifact, dict):
            errors.append("plan_artifact object missing")

    parsed_timestamps: dict[str, datetime] = {}
    report_backend_profile: str | None = None
    if isinstance(report, dict):
        for field_name in ("started_at", "updated_at"):
            timestamp = _parse_report_timestamp(field_name, report.get(field_name), errors)
            if timestamp is not None:
                parsed_timestamps[field_name] = timestamp
        if {"started_at", "updated_at"} <= set(parsed_timestamps) and (
            parsed_timestamps["updated_at"] < parsed_timestamps["started_at"]
        ):
            errors.append("updated_at timestamp is before started_at")
        future_cutoff = datetime.now(timezone.utc) + timedelta(days=1)
        for field_name, timestamp in parsed_timestamps.items():
            if timestamp > future_cutoff:
                errors.append(f"{field_name} timestamp is more than 1 day in the future")
        if report.get("report_schema_version") != EXECUTION_REPORT_SCHEMA_VERSION:
            errors.append(f"report_schema_version is {report.get('report_schema_version')!r}")
        report_backend_profile = _validate_runner_metadata(runner, errors)
        _validate_plan_artifact_metadata(plan_artifact, errors)
        plan_report = _load_plan_artifact_report(plan_artifact, errors, path)
        if plan_report is not None:
            if isinstance(plan_report.get("runner"), dict) and runner != plan_report.get("runner"):
                errors.append("execution report runner does not match verified plan artifact")
            _validate_execution_manifest_matches_plan_artifact(
                plan_artifact,
                plan_report,
                errors,
                path,
            )
            _validate_execution_matches_plan_artifact(
                plan_report,
                gate_results,
                skipped_gates,
                errors,
            )

    known_gate_ids = set(CORE_GATE_IDS) | set(OPTIONAL_GATE_FLAGS)
    gate_ids: list[str] = []
    actual_passed_gates = 0
    actual_failed_gate_ids: list[str] = []
    actual_not_run_gate_ids: list[str] = []
    for index, item in enumerate(gate_results):
        if not isinstance(item, dict):
            errors.append(f"gate result at index {index} is not an object")
            continue
        raw_gate_id = item.get("id")
        if not isinstance(raw_gate_id, str) or not raw_gate_id:
            errors.append(f"gate result at index {index} has invalid id {raw_gate_id!r}")
            continue
        gate_id = raw_gate_id
        gate_ids.append(gate_id)
        if gate_id not in known_gate_ids:
            errors.append(f"top-level gate {gate_id} is not a known production gate")
        status = item.get("status")
        if status == "passed":
            actual_passed_gates += 1
        elif status == "failed":
            actual_failed_gate_ids.append(gate_id)
        elif status == "not_run":
            actual_not_run_gate_ids.append(gate_id)
        else:
            errors.append(f"top-level gate {gate_id} status is {status!r}")
        command = item.get("command")
        command_is_string_list = (
            isinstance(command, list)
            and len(command) >= 2
            and all(isinstance(part, str) and part for part in command)
        )
        if not command_is_string_list:
            errors.append(f"top-level gate {gate_id} command is missing or invalid")
        if status == "passed" and item.get("returncode") != 0:
            errors.append(f"top-level passed gate {gate_id} returncode is {item.get('returncode')!r}")
        elapsed_seconds = item.get("elapsed_seconds")
        if (
            status == "passed"
            and (
                isinstance(elapsed_seconds, bool)
                or not isinstance(elapsed_seconds, (int, float))
                or elapsed_seconds < 0
            )
        ):
            errors.append(f"top-level passed gate {gate_id} elapsed_seconds is {elapsed_seconds!r}")
        if status == "passed" and item.get("error") not in (None, ""):
            errors.append(f"top-level passed gate {gate_id} error is {item.get('error')!r}")
    duplicate_gate_ids = sorted({gate_id for gate_id in gate_ids if gate_ids.count(gate_id) > 1})
    if duplicate_gate_ids:
        errors.append("duplicate top-level gate result(s): " + ", ".join(duplicate_gate_ids))
    gate_result_by_id = {
        str(item.get("id")): item
        for item in gate_results
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }

    skipped_gate_ids: list[str] = []
    for index, item in enumerate(skipped_gates):
        if not isinstance(item, dict):
            errors.append(f"skipped gate at index {index} is not an object")
            continue
        raw_gate_id = item.get("id")
        reason = item.get("reason")
        if not isinstance(raw_gate_id, str) or not raw_gate_id:
            errors.append(f"skipped gate at index {index} has invalid id {raw_gate_id!r}")
            continue
        gate_id = raw_gate_id
        skipped_gate_ids.append(gate_id)
        if gate_id not in known_gate_ids:
            errors.append(f"skipped gate {gate_id} is not a known production gate")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"skipped gate {gate_id} reason is missing")
        if gate_id in gate_ids:
            errors.append(f"gate {gate_id} appears in both gates and skipped_gates")
    duplicate_skipped_gate_ids = sorted(
        {gate_id for gate_id in skipped_gate_ids if skipped_gate_ids.count(gate_id) > 1}
    )
    if duplicate_skipped_gate_ids:
        errors.append("duplicate skipped gate result(s): " + ", ".join(duplicate_skipped_gate_ids))

    if summary.get("status") not in {"passed", "passed_with_skips"}:
        errors.append(f"summary.status is {summary.get('status')!r}")
    if summary.get("core_launch_status") != "passed":
        errors.append(f"summary.core_launch_status is {summary.get('core_launch_status')!r}")
    if summary.get("core_launch_passed") is not True:
        errors.append("summary.core_launch_passed is not true")
    expected_summary_counts = {
        "selected_gates": len(gate_results) + len(skipped_gates),
        "executable_gates": len(gate_results),
        "passed_gates": actual_passed_gates,
        "failed_gates": len(actual_failed_gate_ids),
        "not_run_gates": len(actual_not_run_gate_ids),
        "skipped_gates": len(skipped_gates),
    }
    for field_name, expected in expected_summary_counts.items():
        if summary.get(field_name) != expected:
            errors.append(f"summary.{field_name} is {summary.get(field_name)!r}, expected {expected}")
    total_elapsed_seconds = summary.get("total_elapsed_seconds")
    if (
        isinstance(total_elapsed_seconds, bool)
        or not isinstance(total_elapsed_seconds, (int, float))
        or total_elapsed_seconds < 0
    ):
        errors.append(f"summary.total_elapsed_seconds is {total_elapsed_seconds!r}")
    elif {"started_at", "updated_at"} <= set(parsed_timestamps):
        wall_elapsed_seconds = (
            parsed_timestamps["updated_at"] - parsed_timestamps["started_at"]
        ).total_seconds()
        if total_elapsed_seconds > wall_elapsed_seconds + EXECUTION_REPORT_DURATION_SKEW_TOLERANCE_SECONDS:
            errors.append(
                "summary.total_elapsed_seconds exceeds report timestamp span "
                f"by more than {EXECUTION_REPORT_DURATION_SKEW_TOLERANCE_SECONDS:g}s"
            )
        if wall_elapsed_seconds > total_elapsed_seconds + EXECUTION_REPORT_DURATION_SKEW_TOLERANCE_SECONDS:
            errors.append(
                "report timestamp span exceeds summary.total_elapsed_seconds "
                f"by more than {EXECUTION_REPORT_DURATION_SKEW_TOLERANCE_SECONDS:g}s"
            )
    if summary.get("status") == "passed_with_skips" and not skipped_gates:
        errors.append("summary.status is passed_with_skips but skipped_gates is empty")
    if summary.get("status") == "passed" and skipped_gates:
        errors.append("summary.status is passed but skipped_gates is not empty")
    if actual_failed_gate_ids:
        errors.append("top-level gate(s) failed: " + ", ".join(sorted(actual_failed_gate_ids)))
    if actual_not_run_gate_ids:
        errors.append("top-level gate(s) not run: " + ", ".join(sorted(actual_not_run_gate_ids)))

    skipped_core_ids = {
        str(item.get("id"))
        for item in skipped_gates
        if isinstance(item, dict) and str(item.get("id")) in CORE_GATE_IDS
    }
    if skipped_core_ids:
        errors.append("core gate(s) listed as skipped: " + ", ".join(sorted(skipped_core_ids)))

    if optional_billing.get("status") not in {"excluded_optional", "deferred", "passed"}:
        errors.append(f"optional_billing.status is {optional_billing.get('status')!r}")
    billing_gate = next(
        (item for item in gate_results if isinstance(item, dict) and item.get("id") == "billing_override"),
        None,
    )
    billing_skipped = "billing_override" in skipped_gate_ids
    if isinstance(billing_gate, dict):
        if optional_billing.get("status") != billing_gate.get("status"):
            errors.append(
                "optional_billing.status does not match billing_override gate status "
                f"{billing_gate.get('status')!r}"
            )
    elif billing_skipped:
        if optional_billing.get("status") != "deferred":
            errors.append("optional_billing.status must be 'deferred' when billing_override is skipped")
    elif optional_billing.get("status") != "excluded_optional":
        errors.append("optional_billing.status must be 'excluded_optional' when billing_override is not selected")

    launch_requirement_ids = [str(requirement["id"]) for requirement in LAUNCH_SCOPE_REQUIREMENTS]
    scope_ids: list[str] = []
    for index, item in enumerate(launch_scope):
        if not isinstance(item, dict):
            errors.append(f"launch_scope row at index {index} is not an object")
            continue
        raw_requirement_id = item.get("id")
        if not isinstance(raw_requirement_id, str) or not raw_requirement_id:
            errors.append(f"launch_scope row at index {index} has invalid id {raw_requirement_id!r}")
            continue
        requirement_id = raw_requirement_id
        scope_ids.append(requirement_id)
        if requirement_id not in launch_requirement_ids:
            errors.append(f"launch_scope row {requirement_id} is not a current launch requirement")
    duplicate_scope_ids = sorted({requirement_id for requirement_id in scope_ids if scope_ids.count(requirement_id) > 1})
    if duplicate_scope_ids:
        errors.append("duplicate launch_scope row(s): " + ", ".join(duplicate_scope_ids))

    core_base_urls_by_gate: dict[str, str] = {}
    core_project_ids_by_gate: dict[str, str] = {}
    explicit_strategy_run_ids_by_gate: dict[str, str] = {}
    for gate_id in CORE_GATE_IDS:
        gate = next((item for item in gate_results if isinstance(item, dict) and item.get("id") == gate_id), None)
        if not isinstance(gate, dict):
            errors.append(f"top-level core gate {gate_id} missing")
            continue
        if gate.get("status") != "passed":
            errors.append(f"top-level core gate {gate_id} status is {gate.get('status')!r}")
        if gate.get("returncode") != 0:
            errors.append(f"top-level core gate {gate_id} returncode is {gate.get('returncode')!r}")
        command = gate.get("command")
        command_is_string_list = (
            isinstance(command, list)
            and len(command) >= 2
            and all(isinstance(part, str) for part in command)
        )
        if not command_is_string_list or not all(part for part in command):
            errors.append(f"top-level core gate {gate_id} command is missing or invalid")
        if command_is_string_list:
            script_name = Path(command[1]).name
            expected_script_name = CORE_GATE_SCRIPT_NAMES[gate_id]
            if script_name != expected_script_name:
                errors.append(
                    f"top-level core gate {gate_id} command script is {script_name!r}, "
                    f"expected {expected_script_name!r}"
                )
            command_errors, normalized_base_url = _validate_core_gate_command_flags(gate_id, command)
            errors.extend(command_errors)
            _validate_live_user_proof_flags(gate_id, command, errors)
            _validate_live_execution_target_flags(gate_id, command, errors)
            if gate_id == "preflight":
                preflight_profile = _command_flag_value(command, "--profile")
                if (
                    preflight_profile is not None
                    and report_backend_profile is not None
                    and preflight_profile != report_backend_profile
                ):
                    errors.append(
                        f"runner.backend_profile {report_backend_profile!r} does not match "
                        f"preflight command --profile {preflight_profile!r}"
                    )
            if normalized_base_url is not None:
                core_base_urls_by_gate[gate_id] = normalized_base_url
            project_id = _command_flag_value(command, "--project-id")
            if project_id is not None and _is_uuid(project_id):
                core_project_ids_by_gate[gate_id] = project_id
            if gate_id in {"strategy_openai", "strategy_review", "sitemap_analysis"}:
                strategy_run_id = _command_flag_value(command, "--strategy-run-id")
                if strategy_run_id is not None and _is_uuid(strategy_run_id):
                    explicit_strategy_run_ids_by_gate[gate_id] = strategy_run_id
        elapsed_seconds = gate.get("elapsed_seconds")
        if (
            isinstance(elapsed_seconds, bool)
            or not isinstance(elapsed_seconds, (int, float))
            or elapsed_seconds < 0
        ):
            errors.append(f"top-level core gate {gate_id} elapsed_seconds is {elapsed_seconds!r}")
        if gate.get("error") not in (None, ""):
            errors.append(f"top-level core gate {gate_id} error is {gate.get('error')!r}")

    if core_base_urls_by_gate:
        expected_base_url = next(iter(core_base_urls_by_gate.values()))
        mismatched_base_url_gates = [
            f"{gate_id}={base_url}"
            for gate_id, base_url in core_base_urls_by_gate.items()
            if base_url != expected_base_url
        ]
        if mismatched_base_url_gates:
            errors.append(
                "core gate command --base-url values do not all target the same origin; "
                f"expected {expected_base_url!r}, mismatched "
                + ", ".join(mismatched_base_url_gates)
            )
    if core_project_ids_by_gate:
        expected_project_id = next(iter(core_project_ids_by_gate.values()))
        mismatched_project_id_gates = [
            f"{gate_id}={project_id}"
            for gate_id, project_id in core_project_ids_by_gate.items()
            if project_id != expected_project_id
        ]
        if mismatched_project_id_gates:
            errors.append(
                "core gate command --project-id values do not all target the same project; "
                f"expected {expected_project_id!r}, mismatched "
                + ", ".join(mismatched_project_id_gates)
            )
    _validate_shared_strategy_run_binding(explicit_strategy_run_ids_by_gate, errors)

    for requirement in LAUNCH_SCOPE_REQUIREMENTS:
        requirement_id = str(requirement["id"])
        scope = next(
            (item for item in launch_scope if isinstance(item, dict) and item.get("id") == requirement_id),
            None,
        )
        if not isinstance(scope, dict):
            errors.append(f"{requirement_id} launch_scope row missing")
            continue
        if scope.get("status") != "passed":
            errors.append(f"{requirement_id}.status is {scope.get('status')!r}")
        raw_scope_gates = scope.get("gates")
        scope_gates = raw_scope_gates if isinstance(raw_scope_gates, list) else []
        if not isinstance(raw_scope_gates, list):
            errors.append(f"{requirement_id}.gates missing")
        expected_scope_gate_ids = [str(gate_id) for gate_id in requirement["gate_ids"]]
        scope_gate_ids: list[str] = []
        for index, item in enumerate(scope_gates):
            if not isinstance(item, dict):
                errors.append(f"{requirement_id} gate at index {index} is not an object")
                continue
            raw_gate_id = item.get("id")
            if not isinstance(raw_gate_id, str) or not raw_gate_id:
                errors.append(f"{requirement_id} gate at index {index} has invalid id {raw_gate_id!r}")
                continue
            gate_id = raw_gate_id
            scope_gate_ids.append(gate_id)
            if gate_id not in expected_scope_gate_ids:
                errors.append(f"{requirement_id} includes unexpected gate {gate_id}")
        duplicate_scope_gate_ids = sorted(
            {gate_id for gate_id in scope_gate_ids if scope_gate_ids.count(gate_id) > 1}
        )
        if duplicate_scope_gate_ids:
            errors.append(
                f"{requirement_id} has duplicate gate row(s): " + ", ".join(duplicate_scope_gate_ids)
            )
        for gate_id in requirement["gate_ids"]:
            gate = next(
                (item for item in scope_gates if isinstance(item, dict) and item.get("id") == gate_id),
                None,
            )
            if not isinstance(gate, dict):
                errors.append(f"{requirement_id} gate {gate_id} missing")
                continue
            if gate.get("status") != "passed":
                errors.append(f"{requirement_id} gate {gate_id} status is {gate.get('status')!r}")
            top_level_gate = gate_result_by_id.get(gate_id)
            if isinstance(top_level_gate, dict):
                for field_name in ("status", "returncode", "elapsed_seconds"):
                    if gate.get(field_name) != top_level_gate.get(field_name):
                        errors.append(
                            f"{requirement_id} gate {gate_id} {field_name} "
                            f"{gate.get(field_name)!r} does not match top-level "
                            f"{top_level_gate.get(field_name)!r}"
                        )

    if errors:
        print("execution report verification failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    print("execution report verified: core_launch_passed=true artifact_secret_scan=true report_secret_scan=true")
    return 0


def _execution_summary(
    gates: Sequence[dict[str, Any]],
    skipped_gates: Sequence[dict[str, Any]],
    status: str,
    total_elapsed: float,
    launch_scope: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    core_launch_status = _scope_status(launch_scope, "core_gate_set")
    return {
        "status": status,
        "selected_gates": len(gates) + len(skipped_gates),
        "executable_gates": len(gates),
        "passed_gates": sum(1 for gate in gates if gate["status"] == "passed"),
        "failed_gates": sum(1 for gate in gates if gate["status"] == "failed"),
        "not_run_gates": sum(1 for gate in gates if gate["status"] == "not_run"),
        "skipped_gates": len(skipped_gates),
        "core_launch_status": core_launch_status,
        "core_launch_passed": core_launch_status == "passed",
        "total_elapsed_seconds": round(total_elapsed, 3),
    }


def _execution_requirement_status(gate_statuses: Sequence[Mapping[str, Any]]) -> str:
    statuses = {str(gate.get("status", "")) for gate in gate_statuses}
    if "failed" in statuses:
        return "failed"
    if "not_run" in statuses:
        return "not_run"
    if "skipped" in statuses:
        return "deferred"
    if "not_selected" in statuses:
        return "not_selected"
    return "passed"


def execution_launch_scope_report(
    gates: Sequence[dict[str, Any]],
    skipped_gates: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    gate_by_id = {str(gate["id"]): gate for gate in gates}
    skip_by_id = {str(skip["id"]): skip for skip in skipped_gates}
    rows: list[dict[str, Any]] = []
    for requirement in LAUNCH_SCOPE_REQUIREMENTS:
        gate_statuses: list[dict[str, Any]] = []
        for gate_id in requirement["gate_ids"]:
            if gate_id in gate_by_id:
                gate = gate_by_id[gate_id]
                gate_status = {
                    "id": gate_id,
                    "status": gate["status"],
                    "returncode": gate.get("returncode"),
                    "elapsed_seconds": gate.get("elapsed_seconds"),
                }
                if gate.get("error"):
                    gate_status["error"] = gate["error"]
                gate_statuses.append(gate_status)
                continue
            if gate_id in skip_by_id:
                gate_statuses.append(
                    {
                        "id": gate_id,
                        "status": "skipped",
                        "reason": skip_by_id[gate_id]["reason"],
                    }
                )
                continue
            gate_statuses.append({"id": gate_id, "status": "not_selected"})
        rows.append(
            {
                "id": requirement["id"],
                "title": requirement["title"],
                "description": requirement["description"],
                "status": _execution_requirement_status(gate_statuses),
                "gates": gate_statuses,
            }
        )
    return rows


def execution_optional_billing_report(
    gates: Sequence[dict[str, Any]],
    skipped_gates: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    gate_by_id = {str(gate["id"]): gate for gate in gates}
    skip_by_id = {str(skip["id"]): skip for skip in skipped_gates}
    if "billing_override" in gate_by_id:
        gate = gate_by_id["billing_override"]
        return {
            "id": "stripe_billing",
            "title": "Stripe/SaaS billing gate",
            "status": gate["status"],
            "gate": gate,
            "description": "Selected only when the target launch intentionally runs CSIP_BILLING_MODE=stripe.",
        }
    if "billing_override" in skip_by_id:
        return {
            "id": "stripe_billing",
            "title": "Stripe/SaaS billing gate",
            "status": "deferred",
            "gate": skip_by_id["billing_override"],
            "description": "SaaS billing was selected and then explicitly skipped with a recorded reason.",
        }
    return {
        "id": "stripe_billing",
        "title": "Stripe/SaaS billing gate",
        "status": "excluded_optional",
        "gate": "billing_override",
        "description": "Excluded from the core self-hosted/managed-backend gate set unless --include-saas is selected.",
    }


def _write_execution_report(
    path: Path,
    *,
    gates: Sequence[dict[str, Any]],
    skipped_gates: Sequence[dict[str, Any]] = (),
    status: str,
    started_at: str,
    total_elapsed: float,
    backend_profile: str = "hetzner",
    plan_artifact: Mapping[str, Any] | None = None,
) -> None:
    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    launch_scope = execution_launch_scope_report(gates, skipped_gates)
    report = {
        "report_schema_version": EXECUTION_REPORT_SCHEMA_VERSION,
        "runner": runner_metadata(backend_profile),
        "plan_artifact": dict(plan_artifact or {}),
        "started_at": started_at,
        "updated_at": _utc_now(),
        "summary": _execution_summary(gates, skipped_gates, status, total_elapsed, launch_scope),
        "launch_scope": launch_scope,
        "optional_billing": execution_optional_billing_report(gates, skipped_gates),
        "gates": list(gates),
        "skipped_gates": list(skipped_gates),
    }
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def execute_plan(
    plans: Sequence[GatePlan],
    env: Mapping[str, str],
    execution_report: Path | None = None,
    skips: Sequence[GateSkip] = (),
    require_core_launch: bool = False,
    backend_profile: str = "hetzner",
    plan_artifact: Mapping[str, Any] | None = None,
) -> int:
    passed = 0
    skipped_gate_results = [gate_skip_to_dict(skip) for skip in skips]
    skipped_count = len(skipped_gate_results)
    selected_count = len(plans) + skipped_count
    gate_results = [
        {
            "id": plan.spec.id,
            "description": plan.spec.description,
            "command": list(plan.spec.command),
            "status": "not_run",
            "returncode": None,
            "elapsed_seconds": None,
            "error": None,
        }
        for plan in plans
    ]
    started_at = time.monotonic()
    started_at_text = _utc_now()
    if execution_report:
        _write_execution_report(
            execution_report,
            gates=gate_results,
            skipped_gates=skipped_gate_results,
            status="running",
            started_at=started_at_text,
            total_elapsed=0.0,
            backend_profile=backend_profile,
            plan_artifact=plan_artifact,
    )
    for index, plan in enumerate(plans):
        print(f"\n==> Running {plan.spec.id}", flush=True)
        gate_started_at = time.monotonic()
        try:
            result = subprocess.run(plan.spec.command, cwd=str(REPO_ROOT), env=dict(env), check=False)
        except OSError as exc:
            elapsed = time.monotonic() - gate_started_at
            gate_results[index]["status"] = "failed"
            gate_results[index]["returncode"] = 127
            gate_results[index]["elapsed_seconds"] = round(elapsed, 3)
            gate_results[index]["error"] = str(exc)
            not_run = len(plans) - passed - 1
            print(
                f"gate {plan.spec.id} could not start after {elapsed:.1f}s: {exc}",
                file=sys.stderr,
            )
            print(
                "Execution summary: "
                f"{passed} passed, 1 failed, {not_run} not run, "
                f"{skipped_count} skipped, {len(plans)} executable, {selected_count} selected",
                file=sys.stderr,
            )
            if execution_report:
                _write_execution_report(
                    execution_report,
                    gates=gate_results,
                    skipped_gates=skipped_gate_results,
                    status="failed",
                    started_at=started_at_text,
                    total_elapsed=time.monotonic() - started_at,
                    backend_profile=backend_profile,
                    plan_artifact=plan_artifact,
                )
            return 127
        elapsed = time.monotonic() - gate_started_at
        gate_results[index]["returncode"] = result.returncode
        gate_results[index]["elapsed_seconds"] = round(elapsed, 3)
        if result.returncode != 0:
            gate_results[index]["status"] = "failed"
            not_run = len(plans) - passed - 1
            print(
                f"gate {plan.spec.id} failed with exit code {result.returncode} after {elapsed:.1f}s",
                file=sys.stderr,
            )
            print(
                "Execution summary: "
                f"{passed} passed, 1 failed, {not_run} not run, "
                f"{skipped_count} skipped, {len(plans)} executable, {selected_count} selected",
                file=sys.stderr,
            )
            if execution_report:
                _write_execution_report(
                    execution_report,
                    gates=gate_results,
                    skipped_gates=skipped_gate_results,
                    status="failed",
                    started_at=started_at_text,
                    total_elapsed=time.monotonic() - started_at,
                    backend_profile=backend_profile,
                    plan_artifact=plan_artifact,
                )
            return result.returncode
        passed += 1
        gate_results[index]["status"] = "passed"
        print(f"gate {plan.spec.id} passed in {elapsed:.1f}s")
        if execution_report:
            _write_execution_report(
                execution_report,
                gates=gate_results,
                skipped_gates=skipped_gate_results,
                status="running",
                started_at=started_at_text,
                total_elapsed=time.monotonic() - started_at,
                backend_profile=backend_profile,
                plan_artifact=plan_artifact,
            )
    total_elapsed = time.monotonic() - started_at
    print(
        "Execution summary: "
        f"{passed} passed, 0 failed, 0 not run, "
        f"{skipped_count} skipped, {len(plans)} executable, {selected_count} selected "
        f"in {total_elapsed:.1f}s"
    )
    if execution_report:
        final_status = "passed_with_skips" if skipped_count else "passed"
        final_launch_scope = execution_launch_scope_report(gate_results, skipped_gate_results)
        core_launch_status = _scope_status(final_launch_scope, "core_gate_set")
        if require_core_launch and core_launch_status != "passed":
            final_status = "core_launch_incomplete"
        _write_execution_report(
            execution_report,
            gates=gate_results,
            skipped_gates=skipped_gate_results,
            status=final_status,
            started_at=started_at_text,
            total_elapsed=total_elapsed,
            backend_profile=backend_profile,
            plan_artifact=plan_artifact,
        )
    elif require_core_launch:
        final_launch_scope = execution_launch_scope_report(gate_results, skipped_gate_results)
        core_launch_status = _scope_status(final_launch_scope, "core_gate_set")
        if core_launch_status != "passed":
            print(
                f"core launch requirement failed: core_launch_status={core_launch_status}",
                file=sys.stderr,
            )
            return 1
    if execution_report and require_core_launch:
        final_launch_scope = execution_launch_scope_report(gate_results, skipped_gate_results)
        core_launch_status = _scope_status(final_launch_scope, "core_gate_set")
        if core_launch_status != "passed":
            print(
                f"core launch requirement failed: core_launch_status={core_launch_status}",
                file=sys.stderr,
            )
            return 1
    return 0


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Content Intelligence production-readiness gates.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_PRODUCTION_GATE_BASE_URL"))
    parser.add_argument("--project-id", default=os.getenv("CSIP_PRODUCTION_GATE_PROJECT_ID"))
    parser.add_argument("--domain-id", default=os.getenv("CSIP_PRODUCTION_GATE_DOMAIN_ID"))
    parser.add_argument("--competitor-id", default=os.getenv("CSIP_PRODUCTION_GATE_COMPETITOR_ID"))
    parser.add_argument("--gap-id", default=os.getenv("CSIP_PRODUCTION_GATE_GAP_ID"))
    parser.add_argument("--viewer-user-id", default=os.getenv("CSIP_PRODUCTION_GATE_VIEWER_USER_ID"))
    parser.add_argument("--editor-user-id", default=os.getenv("CSIP_PRODUCTION_GATE_EDITOR_USER_ID"))
    parser.add_argument("--project-admin-user-id", default=os.getenv("CSIP_PRODUCTION_GATE_PROJECT_ADMIN_USER_ID"))
    parser.add_argument("--commenter-user-id", default=os.getenv("CSIP_PRODUCTION_GATE_COMMENTER_USER_ID"))
    parser.add_argument("--mention-user-id", default=os.getenv("CSIP_PRODUCTION_GATE_MENTION_USER_ID"))
    parser.add_argument(
        "--strategy-reviewer-user-id",
        default=os.getenv("CSIP_PRODUCTION_GATE_STRATEGY_REVIEWER_USER_ID"),
    )
    parser.add_argument(
        "--strategy-initiator-user-id",
        default=os.getenv("CSIP_PRODUCTION_GATE_STRATEGY_INITIATOR_USER_ID"),
    )
    parser.add_argument("--strategy-run-id", default=os.getenv("CSIP_PRODUCTION_GATE_STRATEGY_RUN_ID"))
    parser.add_argument(
        "--sitemap-strategy-run-id",
        default=os.getenv("CSIP_PRODUCTION_GATE_SITEMAP_STRATEGY_RUN_ID"),
        help="Strategy run ID to use for the sitemap gate; defaults to --strategy-run-id when omitted.",
    )
    parser.add_argument("--heuristic-strategy-run-id", default=os.getenv("CSIP_PRODUCTION_GATE_HEURISTIC_STRATEGY_RUN_ID"))
    parser.add_argument(
        "--rag-expected-actor-user-id",
        default=os.getenv("CSIP_PRODUCTION_GATE_RAG_EXPECTED_ACTOR_USER_ID"),
        help="Expected creator/actor user ID for the RAG provenance gate.",
    )
    parser.add_argument(
        "--env-file",
        action="append",
        default=None,
        help="Repeatable .env file to read before process env overrides. Later files override earlier files.",
    )
    parser.add_argument("--backend-profile", choices=sorted(BACKEND_PROFILES), default="hetzner")
    parser.add_argument("--strict-warnings", action="store_true")
    parser.add_argument("--trigger-sitemap-jobs", action="store_true")
    parser.add_argument(
        "--require-strategy-topic-sitemap-gaps",
        action="store_true",
        help="Require the sitemap gate to prove topic-level sitemap gap rows in the selected strategy run.",
    )
    parser.add_argument(
        "--require-strategy-intent-sitemap-gaps",
        action="store_true",
        help="Require the sitemap gate to prove URL-intent sitemap gap rows in the selected strategy run.",
    )
    parser.add_argument(
        "--require-strategy-query-intent-gaps",
        action="store_true",
        help="Require the sitemap gate to prove query-intent-vs-sitemap gap rows in the selected strategy run.",
    )
    parser.add_argument(
        "--include-saas",
        action="store_true",
        help="Include the SaaS billing override gate; use only when CSIP_BILLING_MODE=stripe.",
    )
    parser.add_argument("--include-regulated", action="store_true", help="Include the two-admin retention approval gate.")
    parser.add_argument("--include-load", action="store_true", help="Include concurrent upload load testing.")
    parser.add_argument("--include-restore", action="store_true", help="Include restore validation.")
    parser.add_argument("--include-heuristic", action="store_true", help="Include a staging heuristic-strategy fallback gate.")
    parser.add_argument("--only-gates", action="append", help="Comma-separated gate IDs to run instead of the default set.")
    parser.add_argument("--skip-gates", action="append", help="Comma-separated gate IDs to omit.")
    parser.add_argument(
        "--skip-reason",
        action="append",
        help="Required with --skip-gates. Use gate_id=reason and repeat for each skipped gate.",
    )
    parser.add_argument("--load-requests", type=int, default=250)
    parser.add_argument("--load-concurrency", type=int, default=20)
    parser.add_argument("--load-payload-bytes", type=int, default=16384)
    parser.add_argument("--load-max-error-rate", type=float, default=0.01)
    parser.add_argument("--execute", action="store_true", help="Actually run gates. Without this, only print the plan.")
    parser.add_argument(
        "--require-core-launch",
        action="store_true",
        help="With --execute, return nonzero unless the full default core launch gate set passes.",
    )
    parser.add_argument("--json", action="store_true", help="Print the resolved gate plan as JSON.")
    parser.add_argument(
        "--env-template",
        action="store_true",
        help="Print a no-secret .env template for launch inputs and selected gate credentials, then exit.",
    )
    parser.add_argument(
        "--evidence-checklist",
        action="store_true",
        help="Print a Markdown evidence checklist for the selected gates and exit.",
    )
    parser.add_argument(
        "--write-artifacts",
        metavar="DIR",
        help=(
            "Write a release artifact bundle containing the selected gate plan JSON, "
            "env template, evidence checklist, command inventory, runbook, and no-secret manifest."
        ),
    )
    parser.add_argument(
        "--execution-report",
        metavar="PATH",
        help=(
            "With --execute, write a structured JSON pass/fail/not-run report. "
            "With --write-artifacts, pin the report path in the generated runbook."
        ),
    )
    parser.add_argument(
        "--verified-plan",
        metavar="PATH",
        help=(
            "With --execute, verify this production-gate-plan.json matches the "
            "current resolved plan before running and record its hash in the execution report."
        ),
    )
    parser.add_argument(
        "--verify-execution-report",
        metavar="PATH",
        help="Verify an existing execution report proves the full default core launch gate passed.",
    )
    parser.add_argument(
        "--verify-artifacts",
        metavar="DIR",
        help="Verify a generated artifact bundle manifest and release-safe file hashes.",
    )
    parser.add_argument(
        "--verify-plan",
        metavar="PATH",
        help="Verify an existing gate plan JSON is current and proves the full default core launch gate is ready.",
    )
    parser.add_argument(
        "--allow-missing",
        action="store_true",
        help="Allow dry-run output even when selected gates are missing prerequisites.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(raw_argv)
    verification_modes = [
        flag
        for flag, selected in (
            ("--verify-artifacts", args.verify_artifacts),
            ("--verify-plan", args.verify_plan),
            ("--verify-execution-report", args.verify_execution_report),
        )
        if selected
    ]
    if verification_modes:
        if len(verification_modes) > 1:
            print(
                "production gate setup failed: choose only one verification mode: "
                "--verify-artifacts, --verify-plan, --verify-execution-report",
                file=sys.stderr,
            )
            return 2
        if any(
            (
                args.execute,
                args.json,
                args.env_template,
                args.evidence_checklist,
                args.write_artifacts,
                args.execution_report,
                args.verified_plan,
            )
        ):
            verify_flag = verification_modes[0]
            print(
                f"production gate setup failed: {verify_flag} cannot be combined "
                "with runner output or execution modes",
                file=sys.stderr,
            )
            return 2
        if any(_argv_has_option(raw_argv, flag) for flag in VERIFICATION_MODE_FORBIDDEN_CONFIG_FLAGS):
            verify_flag = verification_modes[0]
            print(
                f"production gate setup failed: {verify_flag} cannot be combined "
                "with runner configuration modes",
                file=sys.stderr,
            )
            return 2
        if args.verify_artifacts:
            return verify_artifact_bundle(Path(args.verify_artifacts))
        if args.verify_plan:
            return verify_plan_report(Path(args.verify_plan))
        return verify_execution_report(Path(args.verify_execution_report))

    runtime_error = unsupported_python_runtime_message()
    if runtime_error:
        print(f"production gate setup failed: {runtime_error}", file=sys.stderr)
        return 2

    try:
        env = build_env(args)
        args = apply_env_defaults(args, env)
        args = validate_launch_inputs(args)
        plans = build_plan(args, env)
        skips = build_skips(args)
        validate_command_modes(args)
    except (FileNotFoundError, ValueError) as exc:
        print(f"production gate setup failed: {exc}", file=sys.stderr)
        return 2

    if args.execution_report and not args.execute and not args.write_artifacts:
        print(
            "production gate setup failed: --execution-report requires --execute "
            "or --write-artifacts",
            file=sys.stderr,
        )
        return 2
    if args.verified_plan and not args.execute:
        print("production gate setup failed: --verified-plan requires --execute", file=sys.stderr)
        return 2

    if args.write_artifacts:
        artifact_dir = Path(args.write_artifacts).expanduser()
        try:
            written = write_artifacts(artifact_dir, plans, skips, args)
        except OSError as exc:
            print(f"production gate artifact write failed: {exc}", file=sys.stderr)
            return 2
        plans = _artifact_plans_for_write(plans, args, artifact_dir)
        print(f"wrote production gate artifacts to {artifact_dir}", file=sys.stderr)
        for filename in sorted(written):
            print(f"- {filename}", file=sys.stderr)

    if args.env_template:
        print_env_template(plans)
        return 0
    if args.evidence_checklist:
        print_evidence_checklist(plans, skips)
        return 0

    if args.json:
        print(json.dumps(gate_plan_report(plans, skips, args.backend_profile), indent=2, sort_keys=True))
    else:
        print_plan(plans, skips)

    missing = [plan for plan in plans if not plan.ready]
    if missing and not args.allow_missing:
        print(
            "selected gates are missing prerequisites; fix the plan or pass --allow-missing for dry-run inventory",
            file=sys.stderr,
        )
        return 1
    if not args.execute:
        if not args.json:
            print("\ndry-run only; pass --execute to run these gates.")
        return 0
    sys.stdout.flush()
    sys.stderr.flush()
    if not plans:
        print("refusing to execute because no executable gates are selected", file=sys.stderr)
        return 1
    if missing:
        print("refusing to execute gates with missing prerequisites", file=sys.stderr)
        return 1
    if args.require_core_launch:
        summary = gate_plan_summary(plans, skips)
        if summary["core_launch_status"] != "ready":
            print(
                f"refusing to execute because core launch status is {summary['core_launch_status']}",
                file=sys.stderr,
            )
            return 1
        if not args.execution_report:
            print(
                "production gate setup failed: --require-core-launch execution requires --execution-report",
                file=sys.stderr,
            )
            return 2
        if not args.verified_plan:
            print(
                "production gate setup failed: --require-core-launch execution requires --verified-plan",
                file=sys.stderr,
            )
            return 2
    plan_artifact = None
    if args.verified_plan:
        plan_artifact, error_message, status_code = verified_plan_artifact(
            Path(args.verified_plan),
            gate_plan_report(plans, skips, args.backend_profile),
        )
        if error_message:
            print(f"production gate setup failed: {error_message}", file=sys.stderr)
            return status_code
    try:
        return execute_plan(
            plans,
            env,
            Path(args.execution_report) if args.execution_report else None,
            skips,
            require_core_launch=args.require_core_launch,
            backend_profile=args.backend_profile,
            plan_artifact=plan_artifact,
        )
    except OSError as exc:
        print(f"production gate execution report write failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
