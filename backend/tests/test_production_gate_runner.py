import importlib.util
import json
import shlex
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "run-production-gates.py"
ENV_EXAMPLE_PATH = REPO_ROOT / ".env.example"
GITIGNORE_PATH = REPO_ROOT / ".gitignore"
SCRIPT_MODULE_NAMES = {
    "load-test-ingest.py": "load_test_ingest",
    "preflight-deployment.py": "preflight_deployment",
    "smoke-test-billing-override.py": "smoke_test_billing_override",
    "smoke-test-document-integrity.py": "smoke_test_document_integrity",
    "smoke-test-gap-collaboration.py": "smoke_test_gap_collaboration",
    "smoke-test-project-membership.py": "smoke_test_project_membership",
    "smoke-test-rag-provenance.py": "smoke_test_rag_provenance",
    "smoke-test-readiness.py": "smoke_test_readiness",
    "smoke-test-retention-approval.py": "smoke_test_retention_approval",
    "smoke-test-retention-cleanup.py": "smoke_test_retention_cleanup",
    "smoke-test-sitemap-analysis.py": "smoke_test_sitemap_analysis",
    "smoke-test-strategy-review.py": "smoke_test_strategy_review",
    "smoke-test-strategy.py": "smoke_test_strategy",
}

PROJECT_ID = "11111111-1111-4111-8111-111111111111"
PROJECT_2_ID = "11111111-1111-4111-8111-222222222222"
DOMAIN_ID = "22222222-2222-4222-8222-222222222222"
COMPETITOR_ID = "33333333-3333-4333-8333-333333333333"
GAP_ID = "44444444-4444-4444-8444-444444444444"
ENV_PROJECT_ID = "55555555-5555-4555-8555-555555555555"
ENV_DOMAIN_ID = "66666666-6666-4666-8666-666666666666"
ENV_COMPETITOR_ID = "77777777-7777-4777-8777-777777777777"
ENV_GAP_ID = "88888888-8888-4888-8888-888888888888"
ENV_STRATEGY_RUN_ID = "99999999-9999-4999-8999-999999999999"
STRATEGY_RUN_OPENAI_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
STRATEGY_RUN_REVIEW_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
STRATEGY_RUN_SITEMAP_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
HEURISTIC_STRATEGY_RUN_ID = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
EXECUTION_BASE_URL = "https://api.csip-launch.acme-corp.com"
EXECUTION_OTHER_BASE_URL = "https://api-other.csip-launch.acme-corp.com"
EXECUTION_PROJECT_ID = "4f54c399-cf0d-47bd-bd5e-a4f907c27f0a"
EXECUTION_PROJECT_2_ID = "c3520cbe-9d5f-44a7-a37b-311fbe2d07f1"
EXECUTION_DOMAIN_ID = "7d391acc-5628-4d08-a540-f59c5efa1c3f"
EXECUTION_COMPETITOR_ID = "2a7cb8ec-d934-496d-9a1a-6eb7c8619fea"
EXECUTION_GAP_ID = "c9f5e5dc-3530-41b2-b09e-35f581a8541a"
EXECUTION_STRATEGY_RUN_ID = "d4fbb9bb-8fc3-47ee-98c3-cba30dc0f6d8"
EXECUTION_STRATEGY_RUN_REVIEW_ID = "8b39e73b-7dad-4f36-b561-336eb305a683"
EXECUTION_STRATEGY_RUN_SITEMAP_ID = "33ca4dc3-1870-4ddb-a7cf-14ba381b8474"


def _load_script():
    spec = importlib.util.spec_from_file_location("production_gate_runner", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_named_script(path: Path):
    module_name = SCRIPT_MODULE_NAMES[path.name]
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _full_args(module, *extra):
    return module.parse_args(_full_cli_args(*extra))


def _execution_args(module, *extra):
    return module.parse_args(_execution_cli_args(*extra))


def _preflight_env():
    return {
        "CSIP_DEBUG": "false",
        "CSIP_DOCS_ENABLED": "false",
        "CSIP_ALLOW_ANONYMOUS_AUTH": "false",
        "CSIP_CLERK_SECRET_KEY": "sk_test_clerk",
        "CSIP_API_TOKEN_ORG_ID": "org_ops",
        "CSIP_CORS_ORIGINS": "https://app.launch.acme.com",
        "CSIP_DEFAULT_LLM": "gpt-4o-mini",
        "CSIP_DATABASE_URL": "postgresql+asyncpg://csip:strong-password@db.launch.acme.com:5432/csip",
        "CSIP_REDIS_URL": "redis://:strong-redis@redis.launch.acme.com:6379/0",
        "CSIP_REDIS_PASSWORD": "strong-redis",
        "CSIP_RATE_LIMIT_ENABLED": "true",
        "CSIP_RATE_LIMIT_STORAGE_URL": "redis://:strong-redis@redis.launch.acme.com:6379/1",
        "CSIP_DB_POOL_SIZE": "5",
        "CSIP_DB_MAX_OVERFLOW": "5",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "s3",
        "CSIP_DOCUMENT_STORAGE_S3_BUCKET": "csip-documents",
        "CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL": "https://s3.launch.acme.com",
        "CSIP_DOCUMENT_STORAGE_S3_ACCESS_KEY_ID": "access",
        "CSIP_DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY": "secret",
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "bucket-versioning",
        "CSIP_DATABASE_ENCRYPTION_AT_REST": "managed-provider",
        "CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST": "s3-sse",
        "CSIP_BACKUP_ENCRYPTION_AT_REST": "s3-sse",
        "CSIP_DATABASE_RECOVERY_STRATEGY": "managed-pitr",
        "CSIP_BILLING_MODE": "disabled",
        "CSIP_RESTORE_REQUIRE_CHECKSUM": "1",
        "CSIP_BACKUP_S3_BUCKET": "csip-backups",
    }


def _core_env():
    return {
        **_preflight_env(),
        "CSIP_API_TOKEN": "ops-token",
        "CSIP_OPENAI_API_KEY": "sk-proj-openai-test",
        "CSIP_RAG_PROVENANCE_SMOKE_BEARER_TOKEN": "rag-actor-token",
        "CSIP_MEMBERSHIP_SMOKE_VIEWER_BEARER_TOKEN": "viewer-token",
        "CSIP_MEMBERSHIP_SMOKE_EDITOR_BEARER_TOKEN": "editor-token",
        "CSIP_MEMBERSHIP_SMOKE_PROJECT_ADMIN_BEARER_TOKEN": "project-admin-token",
        "CSIP_GAP_SMOKE_COMMENTER_BEARER_TOKEN": "commenter-token",
        "CSIP_GAP_SMOKE_MENTION_BEARER_TOKEN": "mention-token",
        "CSIP_STRATEGY_REVIEW_SMOKE_REVIEWER_BEARER_TOKEN": "strategy-reviewer-token",
        "CSIP_STRATEGY_REVIEW_SMOKE_INITIATOR_BEARER_TOKEN": "strategy-initiator-token",
    }


def _hetzner_filesystem_core_env():
    return {
        **_core_env(),
        "CSIP_DATABASE_URL": "postgresql+asyncpg://csip:strong-password@postgres:5432/csip",
        "CSIP_REDIS_URL": "redis://:strong-redis@redis:6379/0",
        "CSIP_RATE_LIMIT_STORAGE_URL": "redis://:strong-redis@redis:6379/1",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "filesystem",
        "CSIP_DOCUMENT_STORAGE_PATH": "/srv/csip/document_sources",
        "CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY": "host-bind-mount",
        "CSIP_DOCUMENT_STORAGE_S3_BUCKET": "",
        "CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL": "",
        "CSIP_DOCUMENT_STORAGE_S3_ACCESS_KEY_ID": "",
        "CSIP_DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY": "",
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "paired-document-archive",
        "CSIP_DATABASE_ENCRYPTION_AT_REST": "host-volume",
        "CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST": "host-volume",
        "CSIP_DATABASE_RECOVERY_STRATEGY": "volume-snapshots",
        "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP": "1",
    }


def _stripe_preflight_env():
    return {
        "CSIP_BILLING_MODE": "stripe",
        "CSIP_STRIPE_SECRET_KEY": "sk_live_test",
        "CSIP_STRIPE_WEBHOOK_SECRET": "whsec_test",
        "CSIP_STRIPE_PRICE_ID_PRO": "price_pro",
        "CSIP_STRIPE_PRICE_ID_ENTERPRISE": "price_enterprise",
    }


def _clear_preflight_process_env(monkeypatch):
    # The test suite's offline hash model is intentionally invalid in production.
    monkeypatch.delenv("CSIP_EMBEDDING_MODEL", raising=False)
    for name in _preflight_env():
        monkeypatch.delenv(name, raising=False)


def _execution_report_metadata(module):
    return {
        "report_schema_version": module.EXECUTION_REPORT_SCHEMA_VERSION,
        "runner": module.runner_metadata("hetzner"),
    }


def _plan_artifact_metadata(path: str = "production-gate-plan.json"):
    return {
        "path": path,
        "sha256": "a" * 64,
        "archive_filename": Path(path).name,
    }


def _full_cli_args(*extra):
    return [
        "--base-url",
        "https://csip.launch.acme.com",
        "--project-id",
        PROJECT_ID,
        "--domain-id",
        DOMAIN_ID,
        "--competitor-id",
        COMPETITOR_ID,
        "--gap-id",
        GAP_ID,
        "--viewer-user-id",
        "viewer-user",
        "--editor-user-id",
        "editor-user",
        "--project-admin-user-id",
        "project-admin-user",
        "--commenter-user-id",
        "commenter-user",
        "--mention-user-id",
        "mention-user",
        "--strategy-reviewer-user-id",
        "strategy-reviewer-user",
        "--strategy-initiator-user-id",
        "strategy-initiator-user",
        "--strategy-run-id",
        STRATEGY_RUN_OPENAI_ID,
        "--rag-expected-actor-user-id",
        "rag-actor-user",
        *extra,
    ]


def _execution_cli_args(*extra):
    return _full_cli_args(
        "--base-url",
        EXECUTION_BASE_URL,
        "--project-id",
        EXECUTION_PROJECT_ID,
        "--domain-id",
        EXECUTION_DOMAIN_ID,
        "--competitor-id",
        EXECUTION_COMPETITOR_ID,
        "--gap-id",
        EXECUTION_GAP_ID,
        "--strategy-run-id",
        EXECUTION_STRATEGY_RUN_ID,
        *extra,
    )


def _without_flag_value(argv: list[str], flag: str) -> list[str]:
    values = list(argv)
    while flag in values:
        index = values.index(flag)
        del values[index : index + 2]
    return values


def _set_flag_value(argv: list[str], flag: str, value: str) -> None:
    index = argv.index(flag)
    argv[index + 1] = value


def _valid_core_gate_commands(module):
    args = _execution_args(module)
    plans = module.build_plan(args, _core_env())
    return {
        plan.spec.id: list(plan.spec.command)
        for plan in plans
        if plan.spec.id in module.CORE_GATE_IDS
    }


def _valid_core_execution_report(module, plan_artifact=None):
    commands = _valid_core_gate_commands(module)
    return {
        **_execution_report_metadata(module),
        "plan_artifact": dict(plan_artifact or _plan_artifact_metadata()),
        "started_at": "2026-06-08T00:00:00+00:00",
        "updated_at": "2026-06-08T00:00:01+00:00",
        "summary": {
            "status": "passed",
            "selected_gates": len(module.CORE_GATE_IDS),
            "executable_gates": len(module.CORE_GATE_IDS),
            "passed_gates": len(module.CORE_GATE_IDS),
            "failed_gates": 0,
            "not_run_gates": 0,
            "skipped_gates": 0,
            "core_launch_status": "passed",
            "core_launch_passed": True,
            "total_elapsed_seconds": 1.0,
        },
        "gates": [
            {
                "id": gate_id,
                "description": f"{gate_id} evidence",
                "command": commands[gate_id],
                "status": "passed",
                "returncode": 0,
                "elapsed_seconds": 0.1,
                "error": None,
            }
            for gate_id in module.CORE_GATE_IDS
        ],
        "launch_scope": [
            {
                "id": requirement["id"],
                "title": requirement["title"],
                "description": requirement["description"],
                "status": "passed",
                "gates": [
                    {
                        "id": gate_id,
                        "status": "passed",
                        "returncode": 0,
                        "elapsed_seconds": 0.1,
                    }
                    for gate_id in requirement["gate_ids"]
                ],
            }
            for requirement in module.LAUNCH_SCOPE_REQUIREMENTS
        ],
        "optional_billing": {
            "id": "stripe_billing",
            "title": "Stripe/SaaS billing gate",
            "status": "excluded_optional",
            "gate": "billing_override",
            "description": "Excluded from the core self-hosted/managed-backend gate set.",
        },
        "skipped_gates": [],
    }


def _valid_core_execution_report_from_plan(module, plan_report, plan_artifact=None):
    report = _valid_core_execution_report(module, plan_artifact=plan_artifact)
    commands = {
        gate["id"]: gate["command"]
        for gate in plan_report["gates"]
    }
    for gate in report["gates"]:
        gate["command"] = commands[gate["id"]]
    return report


def _write_gate_env_defaults(path: Path) -> None:
    path.write_text(
        "\n".join(
            [
                "CSIP_PRODUCTION_GATE_BASE_URL=https://csip-env.launch.acme.com",
                f"CSIP_PRODUCTION_GATE_PROJECT_ID={ENV_PROJECT_ID}",
                f"CSIP_PRODUCTION_GATE_DOMAIN_ID={ENV_DOMAIN_ID}",
                f"CSIP_PRODUCTION_GATE_COMPETITOR_ID={ENV_COMPETITOR_ID}",
                f"CSIP_PRODUCTION_GATE_GAP_ID={ENV_GAP_ID}",
                "CSIP_PRODUCTION_GATE_VIEWER_USER_ID=viewer-env",
                "CSIP_PRODUCTION_GATE_EDITOR_USER_ID=editor-env",
                "CSIP_PRODUCTION_GATE_PROJECT_ADMIN_USER_ID=project-admin-env",
                "CSIP_PRODUCTION_GATE_COMMENTER_USER_ID=commenter-env",
                "CSIP_PRODUCTION_GATE_MENTION_USER_ID=mention-env",
                "CSIP_PRODUCTION_GATE_STRATEGY_REVIEWER_USER_ID=strategy-reviewer-env",
                "CSIP_PRODUCTION_GATE_STRATEGY_INITIATOR_USER_ID=strategy-initiator-env",
                f"CSIP_PRODUCTION_GATE_STRATEGY_RUN_ID={ENV_STRATEGY_RUN_ID}",
                "CSIP_PRODUCTION_GATE_RAG_EXPECTED_ACTOR_USER_ID=commenter-env",
                *[f"{key}={value}" for key, value in _core_env().items()],
            ]
        )
        + "\n"
    )


def _write_resolved_plan_artifact(module, raw_args, env, path: Path):
    args = module.parse_args(raw_args)
    args = module.apply_env_defaults(args, env)
    args = module.validate_launch_inputs(args)
    plans = module.build_plan(args, env)
    skips = module.build_skips(args)
    report = module.gate_plan_report(plans, skips, args.backend_profile)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _write_release_manifest_for_plan(module, path.parent, path, report)
    return report


def _write_release_manifest_for_plan(module, artifact_dir: Path, plan_path: Path, plan_report: dict) -> Path:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifacts = {
        "production-gate-plan.json": plan_path.read_text(encoding="utf-8"),
        "production-gate-env.template": "# Content Intelligence production gate environment template\n# Core Launch Guardrails\n# Default self-hosted/managed-backend launch proof excludes Stripe/SaaS billing.\n# Do not add --include-saas or CSIP_BILLING_MODE=stripe unless this deployment is intentionally SaaS.\n# GPT-first core launch preflight rejects Anthropic-only overrides; keep CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false.\n# Core launch execution must pass --require-core-launch with all default core gates selected and ready."
        + "\n",
        "production-gate-evidence.md": "# Content Intelligence production gate evidence checklist\n- [ ] --verify-artifacts production-gate-artifacts output captured with exit code 0.\n- [ ] --verify-plan production-gate-plan.json output captured with exit code 0.\n- [ ] Full guarded --execute --require-core-launch --verified-plan --execution-report terminal output captured.\n- [ ] production-gate-plan.json and production-gate-manifest.json archived beside production-gate-execution.json.\n- [ ] production-gate-execution.json archived after verifier acceptance.\n- [ ] --verify-execution-report output captured with exit code 0.\n- [ ] Filled env files and smoke credentials excluded from release notes and committed artifacts.\n## Frontend Release Sanity\n- [ ] frontend npm run build output captured.\n- [ ] Signed-in Clerk browser check captured: /projects or /gaps renders dashboard data and GET /api/v1/projects returns 200 through the deployed frontend."
        + "\n",
        "production-gate-commands.txt": (
            "# Content Intelligence production gate command inventory\n"
            "# Use production-gate-runbook.md for guarded --verify-artifacts, --verify-plan, --execute, and --verify-execution-report commands.\n"
        ),
        "production-gate-runbook.md": "# Content Intelligence production gate runbook\n## Verify Artifact Bundle\n--verify-artifacts\nproduction gate artifacts verified: manifest_hashes=true semantic_checks=true secret_scan=true\n## Verify Plan\n--verify-plan\nproduction gate plan verified: core_launch_ready=true plan_secret_scan=true\n## Core Launch Guardrails\nDefault self-hosted/managed-backend launch proof excludes Stripe/SaaS billing.\nDo not add --include-saas or CSIP_BILLING_MODE=stripe unless this deployment is intentionally SaaS.\nGPT-first core launch preflight rejects Anthropic-only overrides; keep CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false.\n## Frontend Release Sanity\nnpm run build\nNEXT_PUBLIC_CLERK_PUBLISHABLE_KEY\nCSIP_SERVER_API_ORIGIN\nGET /api/v1/projects\n## Execute\n--execute\n--require-core-launch\n--verified-plan\n--execution-report\n## Verify Execution Report\n--verify-execution-report\nexecution report verified: core_launch_passed=true artifact_secret_scan=true report_secret_scan=true"
        + "\n",
    }
    paths = {}
    for filename, contents in artifacts.items():
        artifact_path = artifact_dir / filename
        artifact_path.write_text(contents, encoding="utf-8")
        paths[filename] = artifact_path
    manifest = {
        "artifact_manifest_schema_version": module.ARTIFACT_MANIFEST_SCHEMA_VERSION,
        "execution_report_schema_version": module.EXECUTION_REPORT_SCHEMA_VERSION,
        "runner": plan_report["runner"],
        "summary": plan_report["summary"],
        "launch_scope": plan_report["launch_scope"],
        "optional_billing": plan_report["optional_billing"],
        "artifacts": [
            {
                "filename": filename,
                "sha256": module._file_sha256(path),
                "bytes": path.stat().st_size,
            }
            for filename, path in paths.items()
        ],
        "excluded_files": [],
    }
    manifest_path = artifact_dir / "production-gate-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest_path


def _write_plan_artifact_metadata(module, tmp_path, args, plans, skips=None):
    plan_path = tmp_path / "production-gate-plan.json"
    plan_report = module.gate_plan_report(plans, list(skips or []), args.backend_profile)
    plan_path.write_text(json.dumps(plan_report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest_path = _write_release_manifest_for_plan(module, tmp_path, plan_path, plan_report)
    return {
        "path": str(plan_path),
        "sha256": module._file_sha256(plan_path),
        "archive_filename": plan_path.name,
        "artifact_manifest": {
            "path": str(manifest_path),
            "sha256": module._file_sha256(manifest_path),
            "archive_filename": manifest_path.name,
        },
    }


def _rehash_manifest_artifact(module, artifact_dir: Path, filename: str) -> None:
    artifact_path = artifact_dir / filename
    manifest_path = artifact_dir / "production-gate-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for artifact in manifest["artifacts"]:
        if artifact["filename"] == filename:
            artifact["sha256"] = module._file_sha256(artifact_path)
            artifact["bytes"] = artifact_path.stat().st_size
            break
    else:
        raise AssertionError(f"{filename} not found in artifact manifest")
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _read_plan_report(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _assert_artifact_manifest(module, artifact_dir: Path, plan_report, backend_profile="hetzner", excluded_files=None):
    manifest = json.loads((artifact_dir / "production-gate-manifest.json").read_text())
    assert manifest["artifact_manifest_schema_version"] == module.ARTIFACT_MANIFEST_SCHEMA_VERSION
    assert manifest["execution_report_schema_version"] == module.EXECUTION_REPORT_SCHEMA_VERSION
    assert manifest["runner"] == {
        **_execution_report_metadata(module)["runner"],
        "backend_profile": backend_profile,
    }
    assert manifest["summary"] == plan_report["summary"]
    assert manifest["launch_scope"] == plan_report["launch_scope"]
    assert manifest["optional_billing"] == plan_report["optional_billing"]
    assert {artifact["filename"] for artifact in manifest["artifacts"]} == set(
        module.NO_SECRET_ARTIFACT_FILENAMES
    )
    for artifact in manifest["artifacts"]:
        artifact_path = artifact_dir / artifact["filename"]
        assert artifact["sha256"] == module._file_sha256(artifact_path)
        assert artifact["bytes"] == artifact_path.stat().st_size
    assert manifest["excluded_files"] == list(excluded_files or [])


def test_runner_source_file_metadata_includes_core_backend_implementation_paths():
    module = _load_script()
    paths = {item["path"] for item in module.source_file_metadata()}
    migration_paths = {
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / "backend" / "alembic" / "versions").glob("*.py")
    }

    assert {
        ".env.example",
        "docker-compose.yml",
        "docker-compose.production.yml",
        "backend/alembic.ini",
        "backend/alembic/env.py",
        "backend/alembic/versions/20260604_0004_add_pgvector_store.py",
        "backend/alembic/versions/20260604_0043_add_document_source_update_provenance.py",
        "backend/requirements.txt",
        "backend/requirements-dev.txt",
        "backend/main.py",
        "backend/config.py",
        "backend/utils/llm_client.py",
        "backend/agents/analysis_agent.py",
        "backend/agents/coverage_scorer.py",
        "backend/api/deps.py",
        "backend/storage/vector_store.py",
        "backend/rag/chunker.py",
        "backend/rag/embeddings.py",
        "backend/rag/reranker.py",
        "backend/rag/search.py",
        "backend/rag/service.py",
        "backend/api/routes_admin.py",
        "backend/api/routes_billing.py",
        "backend/api/routes_competitors.py",
        "backend/api/routes_coverage.py",
        "backend/api/routes_ingest.py",
        "backend/api/routes_gaps.py",
        "backend/api/routes_projects.py",
        "backend/api/routes_ontology.py",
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
        "backend/api/routes_notifications.py",
        "backend/services/audit_events.py",
        "backend/services/deployment_preflight.py",
        "backend/services/document_integrity.py",
        "backend/services/document_retention.py",
        "backend/services/notifications.py",
        "backend/services/strategy_runs.py",
        "backend/storage/document_storage.py",
        "backend/models/billing.py",
        "backend/models/ontology.py",
        "backend/models/task_run.py",
        "backend/models/types.py",
        "backend/agents/orchestrator.py",
        "backend/agents/crawl_agent.py",
        "backend/agents/competitor_agent.py",
        "backend/agents/gap_detection_agent.py",
        "backend/agents/seo_agent.py",
        "backend/tasks/analysis_tasks.py",
        "backend/tasks/celery_app.py",
        "backend/tasks/competitor_tasks.py",
        "backend/tasks/crawl_tasks.py",
        "backend/tasks/retention_tasks.py",
        "backend/tasks/seo_tasks.py",
        "backend/utils/content_storage.py",
        "backend/utils/url.py",
        "backend/tests/test_import_hygiene.py",
    }.issubset(paths)
    assert migration_paths.issubset(paths)


def test_default_gate_plan_requires_all_enterprise_core_gates():
    module = _load_script()
    plans = module.build_plan(_full_args(module), _core_env())
    gate_ids = [plan.spec.id for plan in plans]

    assert gate_ids == list(module.CORE_GATE_IDS)
    assert "billing_override" not in gate_ids
    assert all(plan.ready for plan in plans)
    assert [plan.spec.id for plan in plans[:2]] == ["preflight", "runtime_readiness"]
    readiness_command = next(plan.spec.command for plan in plans if plan.spec.id == "runtime_readiness")
    rag_command = next(plan.spec.command for plan in plans if plan.spec.id == "rag_provenance")
    strategy_command = next(plan.spec.command for plan in plans if plan.spec.id == "strategy_openai")
    review_command = next(plan.spec.command for plan in plans if plan.spec.id == "strategy_review")
    sitemap_command = next(plan.spec.command for plan in plans if plan.spec.id == "sitemap_analysis")
    assert readiness_command[1].endswith("smoke-test-readiness.py")
    assert readiness_command[readiness_command.index("--base-url") + 1] == "https://csip.launch.acme.com"
    assert "--expected-actor-user-id" in rag_command
    assert rag_command[rag_command.index("--expected-actor-user-id") + 1] == "rag-actor-user"
    assert "--expect-provider" in strategy_command
    assert strategy_command[strategy_command.index("--expect-provider") + 1] == "openai"
    assert "--require-strategy-sitemap-source-ledger" not in strategy_command
    assert "--require-strategy-sitemap-source-ledger" in sitemap_command
    assert "--require-competitive-sitemap-evidence" in strategy_command
    assert "--expect-notifications" in review_command
    assert review_command[review_command.index("--expected-reviewer-user-id") + 1] == "strategy-reviewer-user"
    assert review_command[review_command.index("--initiator-user-id") + 1] == "strategy-initiator-user"
    report = module.gate_plan_report(plans, [])
    assert {row["id"]: row["status"] for row in report["launch_scope"]} == {
        "core_gate_set": "ready",
        "pgvector": "ready",
        "gpt_first_strategy": "ready",
        "rag_provenance": "ready",
        "collaboration": "ready",
        "sitemap_strategy": "ready",
    }
    assert report["optional_billing"]["status"] == "excluded_optional"


def test_default_core_gate_plan_keeps_saas_billing_optional_even_when_stripe_env_exists():
    module = _load_script()
    env = {
        **_core_env(),
        **_stripe_preflight_env(),
    }

    plans = module.build_plan(_full_args(module), env)
    report = module.gate_plan_report(plans, [])

    assert [plan.spec.id for plan in plans] == list(module.CORE_GATE_IDS)
    assert "billing_override" not in {plan.spec.id for plan in plans}
    assert all(plan.ready for plan in plans)
    assert report["summary"]["core_launch_status"] == "ready"
    assert report["optional_billing"] == {
        "id": "stripe_billing",
        "title": "Stripe/SaaS billing gate",
        "status": "excluded_optional",
        "gate": "billing_override",
        "description": "Excluded from the core self-hosted/managed-backend gate set unless --include-saas is selected.",
    }


def test_rag_provenance_gate_requires_expected_actor_for_core_launch():
    module = _load_script()
    args = module.parse_args(
        [
            "--base-url",
            "https://csip.launch.acme.com",
            "--project-id",
            PROJECT_ID,
            "--only-gates",
            "rag_provenance",
        ]
    )

    [plan] = module.build_plan(args, _core_env())

    assert plan.ready is False
    assert plan.missing_args == ("rag_expected_actor_user_id",)


def test_core_launch_requires_shared_strategy_run_id(monkeypatch):
    module = _load_script()
    monkeypatch.delenv("CSIP_PRODUCTION_GATE_STRATEGY_RUN_ID", raising=False)
    monkeypatch.delenv("CSIP_PRODUCTION_GATE_SITEMAP_STRATEGY_RUN_ID", raising=False)
    args = module.parse_args(_without_flag_value(_full_cli_args(), "--strategy-run-id"))
    plans = module.build_plan(args, _core_env())
    plan_by_id = {plan.spec.id: plan for plan in plans}
    report = module.gate_plan_report(plans, [], args.backend_profile)

    assert plan_by_id["strategy_openai"].missing_args == ("strategy_run_id",)
    assert plan_by_id["strategy_review"].missing_args == ("strategy_run_id",)
    assert plan_by_id["sitemap_analysis"].missing_args == ("strategy_run_id",)
    assert report["summary"]["core_launch_status"] == "missing_prerequisites"
    assert report["summary"]["core_launch_ready"] is False


def test_launch_scope_requires_default_core_gate_set_not_just_objective_subset():
    module = _load_script()
    args = _full_args(
        module,
        "--only-gates",
        ",".join(gate_id for gate_id in module.CORE_GATE_IDS if gate_id != "preflight"),
    )
    plans = module.build_plan(args, _core_env())

    report = module.gate_plan_report(plans, [])
    launch_scope = {requirement["id"]: requirement for requirement in report["launch_scope"]}

    assert all(plan.ready for plan in plans)
    assert launch_scope["pgvector"]["status"] == "not_selected"
    assert launch_scope["gpt_first_strategy"]["status"] == "not_selected"
    assert launch_scope["rag_provenance"]["status"] == "ready"
    assert launch_scope["collaboration"]["status"] == "ready"
    assert launch_scope["sitemap_strategy"]["status"] == "ready"
    assert launch_scope["core_gate_set"]["status"] == "not_selected"
    assert any(
        gate["id"] == "preflight" and gate["status"] == "not_selected"
        for gate in launch_scope["core_gate_set"]["gates"]
    )


def test_env_example_lists_non_secret_production_gate_inputs():
    env_example = ENV_EXAMPLE_PATH.read_text()

    assert "Production gate runner launch inputs" in env_example
    assert "--env-template > .env.production-gates" in env_example
    for name in (
        "CSIP_PRODUCTION_GATE_BASE_URL",
        "CSIP_PRODUCTION_GATE_PROJECT_ID",
        "CSIP_PRODUCTION_GATE_DOMAIN_ID",
        "CSIP_PRODUCTION_GATE_COMPETITOR_ID",
        "CSIP_PRODUCTION_GATE_GAP_ID",
        "CSIP_PRODUCTION_GATE_VIEWER_USER_ID",
        "CSIP_PRODUCTION_GATE_EDITOR_USER_ID",
        "CSIP_PRODUCTION_GATE_PROJECT_ADMIN_USER_ID",
        "CSIP_PRODUCTION_GATE_COMMENTER_USER_ID",
        "CSIP_PRODUCTION_GATE_MENTION_USER_ID",
        "CSIP_PRODUCTION_GATE_STRATEGY_INITIATOR_USER_ID",
        "CSIP_PRODUCTION_GATE_STRATEGY_RUN_ID",
        "CSIP_PRODUCTION_GATE_SITEMAP_STRATEGY_RUN_ID",
        "CSIP_PRODUCTION_GATE_RAG_EXPECTED_ACTOR_USER_ID",
        "CSIP_PRODUCTION_GATE_HEURISTIC_STRATEGY_RUN_ID",
    ):
        assert f"{name}=" in env_example


def test_gitignore_protects_filled_production_gate_env_files():
    gitignore = GITIGNORE_PATH.read_text()

    assert ".env.*" in gitignore
    assert "production-gate.env" in gitignore
    assert "production-gate-env.template" not in gitignore


def test_runner_loads_repeatable_env_files_in_order(tmp_path, monkeypatch):
    module = _load_script()
    base_env = tmp_path / "base.env"
    smoke_env = tmp_path / "smoke.env"
    base_env.write_text("CSIP_TEST_LAYERED=base\nCSIP_TEST_SHARED=base\n")
    smoke_env.write_text("CSIP_TEST_SHARED=smoke\n")
    monkeypatch.setenv("CSIP_TEST_SHARED", "process")
    args = module.parse_args(["--env-file", str(base_env), "--env-file", str(smoke_env)])

    env = module.build_env(args)

    assert args.env_file == [str(base_env), str(smoke_env)]
    assert env["CSIP_TEST_LAYERED"] == "base"
    assert env["CSIP_TEST_SHARED"] == "process"
    preflight_command = module._preflight_command(args)
    assert "--require-gpt-first" in preflight_command
    env_file_positions = [index for index, value in enumerate(preflight_command) if value == "--env-file"]
    assert env_file_positions == [5, 7]
    assert preflight_command[env_file_positions[0] + 1] == str(base_env)
    assert preflight_command[env_file_positions[1] + 1] == str(smoke_env)


def test_runner_applies_production_gate_inputs_from_env_file(tmp_path, monkeypatch):
    module = _load_script()
    _clear_preflight_process_env(monkeypatch)
    for env_name in module.PRODUCTION_GATE_ARG_ENV_DEFAULTS.values():
        monkeypatch.delenv(env_name, raising=False)
    gate_env = tmp_path / "gate.env"
    _write_gate_env_defaults(gate_env)
    args = module.parse_args(["--env-file", str(gate_env), "--backend-profile", "managed-backend"])

    env = module.build_env(args)
    module.apply_env_defaults(args, env)
    plans = module.build_plan(args, env)

    assert all(plan.ready for plan in plans)
    assert args.base_url == "https://csip-env.launch.acme.com"
    assert args.project_id == ENV_PROJECT_ID
    assert args.strategy_initiator_user_id == "strategy-initiator-env"
    assert args.strategy_run_id == ENV_STRATEGY_RUN_ID
    rag_command = next(plan.spec.command for plan in plans if plan.spec.id == "rag_provenance")
    review_command = next(plan.spec.command for plan in plans if plan.spec.id == "strategy_review")
    strategy_command = next(plan.spec.command for plan in plans if plan.spec.id == "strategy_openai")
    sitemap_command = next(plan.spec.command for plan in plans if plan.spec.id == "sitemap_analysis")
    assert rag_command[rag_command.index("--expected-actor-user-id") + 1] == "commenter-env"
    assert review_command[review_command.index("--initiator-user-id") + 1] == "strategy-initiator-env"
    assert strategy_command[strategy_command.index("--strategy-run-id") + 1] == ENV_STRATEGY_RUN_ID
    assert sitemap_command[sitemap_command.index("--strategy-run-id") + 1] == ENV_STRATEGY_RUN_ID


def test_env_file_defaults_do_not_override_explicit_launch_args(monkeypatch):
    module = _load_script()
    for env_name in module.PRODUCTION_GATE_ARG_ENV_DEFAULTS.values():
        monkeypatch.delenv(env_name, raising=False)
    args = module.parse_args(["--base-url", "https://cli.launch.acme.com"])

    module.apply_env_defaults(
        args,
        {
            "CSIP_PRODUCTION_GATE_BASE_URL": "https://env.launch.acme.com",
            "CSIP_PRODUCTION_GATE_PROJECT_ID": ENV_PROJECT_ID,
        },
    )

    assert args.base_url == "https://cli.launch.acme.com"
    assert args.project_id == ENV_PROJECT_ID


def test_runner_normalizes_base_url_origin_before_building_commands():
    module = _load_script()
    args = module.parse_args(
        [
            "--backend-profile",
            "managed-backend",
            "--only-gates",
            "runtime_readiness",
            "--base-url",
            "https://csip.launch.acme.com/",
        ]
    )

    module.validate_launch_inputs(args)
    [plan] = module.build_plan(args, {})

    assert args.base_url == "https://csip.launch.acme.com"
    assert plan.ready is True
    assert plan.spec.command[plan.spec.command.index("--base-url") + 1] == "https://csip.launch.acme.com"


@pytest.mark.parametrize(
    ("base_url", "message"),
    [
        ("http://csip.launch.acme.com", "--base-url must use https"),
        ("https://user:pass@csip.launch.acme.com", "--base-url must not include credentials"),
        ("https://csip.launch.acme.com/api", "--base-url must be an origin without a path"),
        ("https://csip.launch.acme.com?token=secret", "--base-url must not include params, query, or fragment"),
        ("https://csip.launch.acme.com bad", "--base-url must not contain whitespace or control characters"),
        ("https://csip.launch.acme.com:bad", "--base-url must include a valid host and port"),
        ("https://localhost:8001", "--base-url must not use localhost or loopback"),
        ("https://127.0.0.1:8001", "--base-url must not use localhost or loopback"),
        (
            "https://csip.example",
            "--base-url must not use reserved or documentation example hosts",
        ),
        (
            "https://api.example.com",
            "--base-url must not use reserved or documentation example hosts",
        ),
        (
            "https://yourdomain.com",
            "--base-url must not use reserved or documentation example hosts",
        ),
    ],
)
def test_main_rejects_unsafe_production_base_url_without_traceback(base_url, message, capsys):
    module = _load_script()

    assert module.main(["--only-gates", "runtime_readiness", "--base-url", base_url]) == 2

    captured = capsys.readouterr()
    assert message in captured.err
    assert "Traceback" not in captured.err


def test_main_allows_local_http_base_url(capsys):
    module = _load_script()

    assert (
        module.main(
            [
                "--backend-profile",
                "local",
                "--only-gates",
                "runtime_readiness",
                "--base-url",
                "http://localhost:8001",
                "--json",
            ]
        )
        == 0
    )

    captured = capsys.readouterr()
    assert '"core_launch_status": "not_selected"' in captured.out
    assert "production gate setup failed" not in captured.err


def test_main_rejects_launch_ids_with_whitespace_without_traceback(capsys):
    module = _load_script()

    assert (
        module.main(
            [
                "--only-gates",
                "project_membership",
                "--base-url",
                "https://csip.launch.acme.com",
                "--project-id",
                "project 1",
            ]
        )
        == 2
    )

    captured = capsys.readouterr()
    assert "--project-id must not contain whitespace" in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize(
    ("flag", "value", "message"),
    [
        ("--project-id", "project-1", "--project-id must be a UUID"),
        ("--domain-id", "domain-1", "--domain-id must be a UUID"),
        ("--competitor-id", "competitor-1", "--competitor-id must be a UUID"),
        ("--gap-id", "gap-1", "--gap-id must be a UUID"),
        ("--strategy-run-id", "strategy-run-1", "--strategy-run-id must be a UUID"),
    ],
)
def test_main_rejects_non_uuid_internal_launch_ids_without_traceback(flag, value, message, capsys):
    module = _load_script()

    assert (
        module.main(
            [
                "--only-gates",
                "runtime_readiness",
                "--base-url",
                "https://csip.launch.acme.com",
                flag,
                value,
            ]
        )
        == 2
    )

    captured = capsys.readouterr()
    assert message in captured.err
    assert "Traceback" not in captured.err


def test_env_file_artifact_bundle_includes_launch_inputs_without_secret_values(tmp_path, monkeypatch):
    module = _load_script()
    _clear_preflight_process_env(monkeypatch)
    for env_name in module.PRODUCTION_GATE_ARG_ENV_DEFAULTS.values():
        monkeypatch.delenv(env_name, raising=False)
    gate_env = tmp_path / "gate.env"
    artifact_dir = tmp_path / "artifacts"
    _write_gate_env_defaults(gate_env)
    args = module.parse_args(["--env-file", str(gate_env), "--backend-profile", "managed-backend"])

    env = module.build_env(args)
    module.apply_env_defaults(args, env)
    plans = module.build_plan(args, env)
    artifacts = module.write_artifacts(artifact_dir, plans, [], args)

    assert all(plan.ready for plan in plans)
    assert set(artifacts) == {
        "production-gate-plan.json",
        "production-gate-env.template",
        "production-gate-evidence.md",
        "production-gate-commands.txt",
        "production-gate-runbook.md",
        "production-gate-manifest.json",
    }
    bundle_text = "\n".join(path.read_text() for path in artifacts.values())
    plan_report = json.loads((artifact_dir / "production-gate-plan.json").read_text())
    assert plan_report["execution_report_schema_version"] == module.EXECUTION_REPORT_SCHEMA_VERSION
    assert plan_report["runner"] == {
        **_execution_report_metadata(module)["runner"],
        "backend_profile": "managed-backend",
    }
    _assert_artifact_manifest(
        module,
        artifact_dir,
        plan_report,
        backend_profile="managed-backend",
    )
    assert "https://csip-env.launch.acme.com" in bundle_text
    assert ENV_PROJECT_ID in bundle_text
    assert ENV_STRATEGY_RUN_ID in bundle_text
    assert str(gate_env) in bundle_text
    runbook = (artifact_dir / "production-gate-runbook.md").read_text()
    assert f"--env-file {shlex.quote(str(gate_env))}" in runbook
    assert "--base-url https://csip-env.launch.acme.com" not in runbook
    assert f"--project-id {ENV_PROJECT_ID}" not in runbook
    assert f"--strategy-run-id {ENV_STRATEGY_RUN_ID}" not in runbook
    for secret_value in (
        "ops-token",
        "sk-proj-openai-test",
        "viewer-token",
        "editor-token",
        "project-admin-token",
        "commenter-token",
        "mention-token",
        "strategy-initiator-token",
    ):
        assert secret_value not in bundle_text


def test_env_file_artifact_bundle_ignores_stale_generated_env_file(tmp_path, monkeypatch, capsys):
    module = _load_script()
    for env_name in module.PRODUCTION_GATE_ARG_ENV_DEFAULTS.values():
        monkeypatch.delenv(env_name, raising=False)
    gate_env = tmp_path / "gate.env"
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    stale_generated_env = artifact_dir / "production-gate.env"
    stale_generated_env.write_text("CSIP_API_TOKEN=stale-token\n", encoding="utf-8")
    _write_gate_env_defaults(gate_env)
    args = module.parse_args(["--env-file", str(gate_env), "--backend-profile", "managed-backend"])

    env = module.build_env(args)
    module.apply_env_defaults(args, env)
    plans = module.build_plan(args, env)
    module.write_artifacts(artifact_dir, plans, [], args)

    plan_report = _read_plan_report(artifact_dir / "production-gate-plan.json")
    manifest = json.loads((artifact_dir / "production-gate-manifest.json").read_text(encoding="utf-8"))
    preflight = next(gate for gate in plan_report["gates"] if gate["id"] == "preflight")
    assert str(gate_env) in preflight["command"]
    assert str(stale_generated_env) not in preflight["command"]
    assert any(item["filename"] == "production-gate.env" for item in manifest["excluded_files"])
    assert module.verify_artifact_bundle(artifact_dir) == 0
    assert "production gate artifacts verified" in capsys.readouterr().out


def test_env_file_runbook_preserves_explicit_launch_overrides(tmp_path, monkeypatch):
    module = _load_script()
    _clear_preflight_process_env(monkeypatch)
    for env_name in module.PRODUCTION_GATE_ARG_ENV_DEFAULTS.values():
        monkeypatch.delenv(env_name, raising=False)
    gate_env = tmp_path / "gate.env"
    artifact_dir = tmp_path / "artifacts"
    _write_gate_env_defaults(gate_env)
    args = module.parse_args(
        [
            "--env-file",
            str(gate_env),
            "--backend-profile",
            "managed-backend",
            "--base-url",
            "https://cli.launch.acme.com",
            "--strategy-run-id",
            STRATEGY_RUN_OPENAI_ID,
        ]
    )

    env = module.build_env(args)
    module.apply_env_defaults(args, env)
    plans = module.build_plan(args, env)
    module.write_artifacts(artifact_dir, plans, [], args)

    assert all(plan.ready for plan in plans)
    strategy_command = next(plan.spec.command for plan in plans if plan.spec.id == "strategy_openai")
    sitemap_command = next(plan.spec.command for plan in plans if plan.spec.id == "sitemap_analysis")
    assert strategy_command[strategy_command.index("--base-url") + 1] == "https://cli.launch.acme.com"
    assert strategy_command[strategy_command.index("--strategy-run-id") + 1] == STRATEGY_RUN_OPENAI_ID
    assert sitemap_command[sitemap_command.index("--strategy-run-id") + 1] == STRATEGY_RUN_OPENAI_ID

    runbook = (artifact_dir / "production-gate-runbook.md").read_text()
    assert f"--env-file {shlex.quote(str(gate_env))}" in runbook
    assert "--base-url https://cli.launch.acme.com" in runbook
    assert f"--strategy-run-id {STRATEGY_RUN_OPENAI_ID}" in runbook
    assert f"--project-id {ENV_PROJECT_ID}" not in runbook
    assert f"--domain-id {ENV_DOMAIN_ID}" not in runbook


def test_main_reports_missing_env_file_without_traceback(tmp_path, capsys):
    module = _load_script()
    missing_env = tmp_path / "missing.env"

    assert module.main(["--env-file", str(missing_env)]) == 2

    captured = capsys.readouterr()
    assert "production gate setup failed: env file not found" in captured.err
    assert "Traceback" not in captured.err


def test_main_rejects_execution_report_without_execute_or_artifacts(tmp_path, capsys):
    module = _load_script()
    report_path = tmp_path / "execution.json"

    assert module.main(["--only-gates", "preflight", "--execution-report", str(report_path)]) == 2

    captured = capsys.readouterr()
    assert "--execution-report requires --execute or --write-artifacts" in captured.err
    assert not report_path.exists()


def test_main_rejects_verified_plan_without_execute(tmp_path, capsys):
    module = _load_script()
    plan_path = tmp_path / "production-gate-plan.json"
    plan_path.write_text("{}\n")

    assert module.main([*_full_cli_args(), "--verified-plan", str(plan_path)]) == 2

    captured = capsys.readouterr()
    assert "--verified-plan requires --execute" in captured.err


@pytest.mark.parametrize("mode", ["--json", "--env-template", "--evidence-checklist"])
def test_main_rejects_execute_with_output_only_modes(mode, tmp_path, capsys):
    module = _load_script()
    report_path = tmp_path / "execution.json"

    assert module.main(["--only-gates", "preflight", "--execute", mode, "--execution-report", str(report_path)]) == 2

    captured = capsys.readouterr()
    assert f"--execute cannot be combined with output-only mode {mode}" in captured.err
    assert not report_path.exists()


@pytest.mark.parametrize(
    "modes",
    [
        ("--json", "--env-template"),
        ("--json", "--evidence-checklist"),
        ("--env-template", "--evidence-checklist"),
    ],
)
def test_main_rejects_multiple_stdout_output_modes(modes, tmp_path, capsys):
    module = _load_script()
    artifact_dir = tmp_path / "artifacts"

    assert module.main(["--only-gates", "preflight", "--write-artifacts", str(artifact_dir), *modes]) == 2

    captured = capsys.readouterr()
    assert "choose only one output mode" in captured.err
    assert modes[0] in captured.err
    assert modes[1] in captured.err
    assert not artifact_dir.exists()


def test_main_allows_execution_report_with_artifact_generation(tmp_path, capsys, monkeypatch):
    module = _load_script()
    _clear_preflight_process_env(monkeypatch)
    artifact_dir = tmp_path / "artifacts"
    report_path = tmp_path / "execution.json"
    gate_env = tmp_path / "gate.env"
    _write_gate_env_defaults(gate_env)

    assert (
        module.main(
            [
                "--only-gates",
                "preflight",
                "--env-file",
                str(gate_env),
                "--backend-profile",
                "managed-backend",
                "--write-artifacts",
                str(artifact_dir),
                "--execution-report",
                str(report_path),
            ]
        )
        == 0
    )

    captured = capsys.readouterr()
    assert "Summary: 1 ready, 0 missing, 0 skipped, 1 selected" in captured.out
    assert f"--env-file {gate_env}" in captured.out
    runbook = (artifact_dir / "production-gate-runbook.md").read_text()
    assert f"--execution-report {shlex.quote(str(report_path))}" in runbook
    assert not report_path.exists()


def test_env_template_lists_selected_gate_secret_placeholders_without_values():
    module = _load_script()
    args = _full_args(module, "--only-gates", "rag_provenance,project_membership,retention_approval")
    plans = module.build_plan(args, {})

    template = "\n".join(module.env_template_lines(plans))

    assert "# Content Intelligence production gate environment template" in template
    assert "# Core Launch Guardrails" in template
    assert "# Default self-hosted/managed-backend launch proof excludes Stripe/SaaS billing." in template
    assert "# Do not add --include-saas or CSIP_BILLING_MODE=stripe unless this deployment is intentionally SaaS." in template
    assert "# GPT-first core launch preflight rejects Anthropic-only overrides; keep CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false." in template
    assert "# Core launch execution must pass --require-core-launch with all default core gates selected and ready." in template
    assert "# Runner launch inputs" in template
    assert (
        "# required argument: --base-url "
        "(Real deployed backend HTTPS origin; no reserved/example/documentation hosts)"
    ) in template
    assert "# required argument: --project-id (Real target project ID used by project-scoped smoke gates; UUID)" in template
    assert "# optional argument: --domain-id (Real target owned domain ID used by sitemap analysis; UUID)" in template
    assert "# optional argument: --competitor-id (Real target competitor ID used by sitemap analysis; UUID)" in template
    assert "# optional argument: --gap-id (Existing target gap ID used by collaboration checks; UUID)" in template
    assert "# required argument: --viewer-user-id" in template
    assert "# required argument: --viewer-user-id (Clerk viewer user ID; UUID)" not in template
    assert "# optional argument: --strategy-reviewer-user-id" in template
    assert "# required argument: --rag-expected-actor-user-id (Expected RAG actor Clerk user ID)" in template
    assert "CSIP_PRODUCTION_GATE_BASE_URL=" in template
    assert "CSIP_PRODUCTION_GATE_PROJECT_ID=" in template
    assert "CSIP_PRODUCTION_GATE_VIEWER_USER_ID=" in template
    assert "CSIP_PRODUCTION_GATE_STRATEGY_REVIEWER_USER_ID=" in template
    assert "CSIP_PRODUCTION_GATE_RAG_EXPECTED_ACTOR_USER_ID=" in template
    assert "CSIP_PRODUCTION_GATE_BASE_URL=https://csip.launch.acme.com" not in template
    assert f"CSIP_PRODUCTION_GATE_PROJECT_ID={PROJECT_ID}" not in template
    assert "CSIP_PRODUCTION_GATE_VIEWER_USER_ID=viewer-user" not in template
    assert "# gate: rag_provenance" in template
    assert "# gate: project_membership" in template
    assert "# required: CSIP_RAG_PROVENANCE_SMOKE_BEARER_TOKEN" in template
    assert "# gate: retention_approval" in template
    assert "# one of: CSIP_RETENTION_SMOKE_REQUESTER_API_KEY, CSIP_RETENTION_SMOKE_REQUESTER_BEARER_TOKEN, CSIP_API_TOKEN" in template
    assert "# one of: CSIP_RETENTION_SMOKE_REVIEWER_API_KEY, CSIP_RETENTION_SMOKE_REVIEWER_BEARER_TOKEN" in template
    assert "CSIP_MEMBERSHIP_SMOKE_VIEWER_BEARER_TOKEN=" in template
    assert "CSIP_MEMBERSHIP_SMOKE_PROJECT_ADMIN_BEARER_TOKEN=" in template
    assert "CSIP_API_TOKEN=" in template
    assert template.count("CSIP_API_TOKEN=") == 1
    assert "ops-token" not in template


def test_env_template_marks_strategy_review_reviewer_input_required_when_selected():
    module = _load_script()
    args = _full_args(module, "--only-gates", "strategy_review")
    plans = module.build_plan(args, {})

    template = "\n".join(module.env_template_lines(plans))

    assert "# required argument: --strategy-reviewer-user-id" in template
    assert "CSIP_PRODUCTION_GATE_STRATEGY_REVIEWER_USER_ID=" in template
    assert "# required: CSIP_STRATEGY_REVIEW_SMOKE_REVIEWER_BEARER_TOKEN" in template


def test_preflight_env_template_lists_backend_preflight_placeholders_without_values():
    module = _load_script()
    args = module.parse_args(["--only-gates", "preflight"])
    [plan] = module.build_plan(args, {})

    template = "\n".join(module.env_template_lines([plan]))

    assert "# Backend deployment preflight inputs" in template
    assert "scripts/preflight-deployment.py" in template
    for line in (
        "CSIP_DEBUG=false",
        "CSIP_DOCS_ENABLED=false",
        "CSIP_ALLOW_ANONYMOUS_AUTH=false",
        "CSIP_CLERK_SECRET_KEY=",
        "CSIP_API_TOKEN=",
        "CSIP_API_TOKEN_ORG_ID=",
        "CSIP_CORS_ORIGINS=",
        "CSIP_OPENAI_API_KEY=",
        "CSIP_DEFAULT_LLM=gpt-4o-mini",
        "CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false",
        "CSIP_DATABASE_URL=",
        "CSIP_DB_POOL_SIZE=5",
        "CSIP_DB_MAX_OVERFLOW=5",
        "CSIP_REDIS_URL=",
        "CSIP_REDIS_PASSWORD=",
        "CSIP_RATE_LIMIT_ENABLED=true",
        "CSIP_RATE_LIMIT_STORAGE_URL=",
        "CSIP_DOCUMENT_STORAGE_BACKEND=",
        "CSIP_DOCUMENT_STORAGE_PATH=",
        "CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY=",
        "CSIP_DOCUMENT_STORAGE_S3_BUCKET=",
        "CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL=",
        "CSIP_DOCUMENT_STORAGE_S3_ACCESS_KEY_ID=",
        "CSIP_DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY=",
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY=",
        "CSIP_DATABASE_ENCRYPTION_AT_REST=",
        "CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST=",
        "CSIP_BACKUP_ENCRYPTION_AT_REST=",
        "CSIP_DATABASE_RECOVERY_STRATEGY=",
        "CSIP_BILLING_MODE=disabled",
        "CSIP_RESTORE_REQUIRE_CHECKSUM=1",
        "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP=1",
        "CSIP_BACKUP_S3_BUCKET=",
    ):
        assert line in template
    assert template.count("CSIP_API_TOKEN=") == 1
    assert template.count("CSIP_OPENAI_API_KEY=") == 1
    assert "CSIP_DOCUMENT_STORAGE_BACKEND=s3" not in template
    assert "CSIP_DATABASE_ENCRYPTION_AT_REST=managed-provider" not in template
    assert "CSIP_DATABASE_RECOVERY_STRATEGY=managed-pitr" not in template
    assert "ops-token" not in template
    assert "sk-proj-openai-test" not in template


def test_strategy_openai_gate_requires_openai_key_for_gpt_first_path():
    module = _load_script()
    args = _full_args(module, "--only-gates", "strategy_openai")

    [missing_openai] = module.build_plan(args, {"CSIP_API_TOKEN": "ops-token"})
    [with_openai] = module.build_plan(args, _core_env())

    assert missing_openai.ready is False
    assert ("CSIP_OPENAI_API_KEY",) in missing_openai.missing_env_groups
    assert with_openai.ready is True
    template = "\n".join(module.env_template_lines([missing_openai]))
    assert "# required: CSIP_OPENAI_API_KEY" in template
    assert "CSIP_OPENAI_API_KEY=" in template
    assert "sk-proj-openai-test" not in template


def test_gate_plan_reports_missing_args_and_auth_groups_without_secret_values():
    module = _load_script()
    args = module.parse_args(["--only-gates", "project_membership", "--base-url", "https://csip.launch.acme.com"])

    [plan] = module.build_plan(args, {})

    assert plan.ready is False
    assert plan.missing_args == ("project_id", "viewer_user_id", "editor_user_id", "project_admin_user_id")
    assert ("CSIP_MEMBERSHIP_SMOKE_VIEWER_BEARER_TOKEN",) in plan.missing_env_groups
    assert ("CSIP_MEMBERSHIP_SMOKE_PROJECT_ADMIN_BEARER_TOKEN",) in plan.missing_env_groups
    plan_dict = module.gate_plan_to_dict(plan)
    assert "viewer-token" not in str(plan_dict)
    assert plan_dict["evidence"]
    assert any("Clerk" in item for item in plan_dict["evidence"])


def test_gate_plan_report_includes_readiness_summary():
    module = _load_script()
    args = module.parse_args(
        [
            "--only-gates",
            "preflight,project_membership",
            "--base-url",
            "https://csip.launch.acme.com",
            "--project-id",
            PROJECT_ID,
        ]
    )

    plans = module.build_plan(args, {})
    report = module.gate_plan_report(plans, [])

    assert report["execution_report_schema_version"] == module.EXECUTION_REPORT_SCHEMA_VERSION
    assert report["runner"] == _execution_report_metadata(module)["runner"]
    assert report["summary"] == {
        "selected_gates": 2,
        "ready_gates": 0,
        "missing_gates": 2,
        "skipped_gates": 0,
        "core_launch_status": "missing_prerequisites",
        "core_launch_ready": False,
    }
    assert report["gates"][0]["evidence"]
    assert report["gates"][1]["evidence"]
    assert "fail:auth.missing" in report["gates"][0]["missing_checks"]
    assert report["gates"][1]["missing_env_values"] == []
    launch_scope = {requirement["id"]: requirement for requirement in report["launch_scope"]}
    assert launch_scope["collaboration"]["status"] == "missing_prerequisites"
    assert any(
        gate["id"] == "project_membership" and gate["status"] == "missing_prerequisites"
        for gate in launch_scope["collaboration"]["gates"]
    )
    assert launch_scope["sitemap_strategy"]["status"] == "not_selected"


def test_evidence_checklist_is_generated_from_selected_gates_and_skips():
    module = _load_script()
    args = _full_args(
        module,
        "--strategy-run-id",
        STRATEGY_RUN_OPENAI_ID,
        "--only-gates",
        "strategy_openai,gap_collaboration",
        "--skip-gates",
        "gap_collaboration",
        "--skip-reason",
        "gap_collaboration=no seeded collaboration gap in this environment",
    )
    plans = module.build_plan(args, _core_env())
    skips = module.build_skips(args)

    checklist = "\n".join(module.evidence_checklist_lines(plans, skips))

    assert "# Content Intelligence production gate evidence checklist" in checklist
    assert "--verify-artifacts production-gate-artifacts output captured with exit code 0." in checklist
    assert "--verify-plan production-gate-plan.json output captured with exit code 0." in checklist
    assert (
        "Full guarded --execute --require-core-launch --verified-plan --execution-report "
        "terminal output captured."
    ) in checklist
    assert (
        "production-gate-plan.json and production-gate-manifest.json archived "
        "beside production-gate-execution.json."
    ) in checklist
    assert "production-gate-execution.json archived after verifier acceptance." in checklist
    assert "--verify-execution-report output captured with exit code 0." in checklist
    assert "Filled env files and smoke credentials excluded from release notes and committed artifacts." in checklist
    assert "## Launch Scope Proof" in checklist
    assert "| GPT/OpenAI-first strategy | `not_selected` | `preflight`: not selected, `strategy_openai`: ready |" in checklist
    assert "`gap_collaboration`: skipped" in checklist
    assert "## Selected Gates" in checklist
    assert "### strategy_openai" in checklist
    assert "### gap_collaboration" not in checklist
    assert "llm_attempts include a succeeded OpenAI/GPT attempt matching the completed run model" in checklist
    assert "## Skipped Gates" in checklist
    assert "gap_collaboration=no seeded collaboration gap" not in checklist
    assert "gap_collaboration: no seeded collaboration gap in this environment" in checklist


def test_write_artifacts_creates_release_bundle_from_selected_gates_and_skips(tmp_path):
    module = _load_script()
    args = _full_args(
        module,
        "--strategy-run-id",
        STRATEGY_RUN_OPENAI_ID,
        "--only-gates",
        "strategy_openai,gap_collaboration",
        "--skip-gates",
        "gap_collaboration",
        "--skip-reason",
        "gap_collaboration=no seeded collaboration gap in this environment",
    )
    plans = module.build_plan(args, _core_env())
    skips = module.build_skips(args)

    artifacts = module.write_artifacts(tmp_path, plans, skips, args)

    assert set(artifacts) == {
        "production-gate-plan.json",
        "production-gate-env.template",
        "production-gate-evidence.md",
        "production-gate-commands.txt",
        "production-gate-runbook.md",
        "production-gate.env",
        "production-gate-manifest.json",
    }
    plan_report = json.loads((tmp_path / "production-gate-plan.json").read_text())
    assert plan_report["execution_report_schema_version"] == module.EXECUTION_REPORT_SCHEMA_VERSION
    assert plan_report["runner"] == _execution_report_metadata(module)["runner"]
    assert plan_report["summary"] == {
        "selected_gates": 2,
        "ready_gates": 0,
        "missing_gates": 1,
        "skipped_gates": 1,
        "core_launch_status": "missing_prerequisites",
        "core_launch_ready": False,
    }
    assert any(
        requirement["id"] == "core_gate_set"
        and requirement["status"] == "missing_prerequisites"
        and any(gate["id"] == "gap_collaboration" and gate["status"] == "skipped" for gate in requirement["gates"])
        for requirement in plan_report["launch_scope"]
    )
    assert any(
        requirement["id"] == "collaboration"
        and requirement["status"] == "deferred"
        and any(gate["id"] == "gap_collaboration" and gate["status"] == "skipped" for gate in requirement["gates"])
        for requirement in plan_report["launch_scope"]
    )
    assert plan_report["optional_billing"]["status"] == "excluded_optional"
    assert [gate["id"] for gate in plan_report["gates"]] == ["strategy_openai"]
    assert plan_report["gates"][0]["evidence"]
    assert [gate["id"] for gate in plan_report["skipped_gates"]] == ["gap_collaboration"]
    _assert_artifact_manifest(
        module,
        tmp_path,
        plan_report,
        excluded_files=[
            {
                "filename": "production-gate.env",
                "reason": "fillable smoke credential/env file; do not commit or attach after filling",
            }
        ],
    )

    env_template = (tmp_path / "production-gate-env.template").read_text()
    assert "Generated by scripts/run-production-gates.py --write-artifacts" in env_template
    assert "# gate: strategy_openai" in env_template
    assert "# gate: gap_collaboration" not in env_template
    assert "CSIP_STRATEGY_SMOKE_API_KEY=" in env_template
    assert "ops-token" not in env_template
    fillable_env = (tmp_path / "production-gate.env").read_text()
    assert "Generated by scripts/run-production-gates.py --write-artifacts" in fillable_env
    assert "# gate: strategy_openai" in fillable_env
    assert "CSIP_STRATEGY_SMOKE_API_KEY=" in fillable_env
    assert "ops-token" not in fillable_env

    evidence = (tmp_path / "production-gate-evidence.md").read_text()
    assert "--verify-artifacts production-gate-artifacts output captured with exit code 0." in evidence
    assert "--verify-plan production-gate-plan.json output captured with exit code 0." in evidence
    assert (
        "Full guarded --execute --require-core-launch --verified-plan --execution-report "
        "terminal output captured."
    ) in evidence
    assert (
        "production-gate-plan.json and production-gate-manifest.json archived "
        "beside production-gate-execution.json."
    ) in evidence
    assert "production-gate-execution.json archived after verifier acceptance." in evidence
    assert "--verify-execution-report output captured with exit code 0." in evidence
    assert "Filled env files and smoke credentials excluded from release notes and committed artifacts." in evidence
    assert "## Frontend Release Sanity" in evidence
    assert "frontend npm test output captured." in evidence
    assert "frontend npm run lint output captured." in evidence
    assert "frontend npx tsc --noEmit output captured." in evidence
    assert "frontend npm run build output captured." in evidence
    assert "Signed-in Clerk browser check captured" in evidence
    assert "GET /api/v1/projects returns 200" in evidence
    assert "## Launch Scope Proof" in evidence
    assert "| Default core production gate set | `missing_prerequisites` |" in evidence
    assert "| GPT/OpenAI-first strategy | `missing_prerequisites` | `preflight`: not selected, `strategy_openai`: missing prerequisites |" in evidence
    assert "| Project collaboration and review workflow | `deferred` |" in evidence
    assert "| Stripe/SaaS billing gate | `excluded_optional` | `billing_override`: excluded optional |" in evidence
    assert "### strategy_openai" in evidence
    assert "## Skipped Gates" in evidence
    assert "gap_collaboration: no seeded collaboration gap in this environment" in evidence

    commands = (tmp_path / "production-gate-commands.txt").read_text()
    assert "Use production-gate-runbook.md for guarded --verify-artifacts, --verify-plan, --execute, and --verify-execution-report commands." in commands
    assert "# status: missing prerequisites" in commands
    assert "smoke-test-strategy.py" in commands
    assert "smoke-test-gap-collaboration.py" not in commands
    assert "# gap_collaboration: no seeded collaboration gap in this environment" in commands

    runbook = (tmp_path / "production-gate-runbook.md").read_text()
    assert "# Content Intelligence production gate runbook" in runbook
    assert "## Env File" in runbook
    assert f"Fill `{tmp_path / 'production-gate.env'}`" in runbook
    assert f"generated from `{tmp_path / 'production-gate-env.template'}`" in runbook
    assert "Regenerating the bundle leaves an existing `production-gate.env` unchanged" in runbook
    assert f"--env-file {shlex.quote(str(tmp_path / 'production-gate.env'))}" in runbook
    assert f"> {shlex.quote(str(tmp_path / 'production-gate-evidence.md'))}" in runbook
    assert "Core launch status at generation time: missing_prerequisites" in runbook
    assert "## Core Launch Guardrails" in runbook
    assert "Default self-hosted/managed-backend launch proof excludes Stripe/SaaS billing." in runbook
    assert "Do not add --include-saas or CSIP_BILLING_MODE=stripe unless this deployment is intentionally SaaS." in runbook
    assert "GPT-first core launch preflight rejects Anthropic-only overrides; keep CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false." in runbook
    assert "Core launch execution must pass --require-core-launch with all default core gates selected and ready." in runbook
    assert "## Frontend Release Sanity" in runbook
    assert "npm test" in runbook
    assert "npm run lint" in runbook
    assert "npx tsc --noEmit" in runbook
    assert "npm run build" in runbook
    assert "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY" in runbook
    assert "CSIP_SERVER_API_ORIGIN" in runbook
    assert "GET /api/v1/projects" in runbook
    assert "## Launch Scope Proof" in runbook
    assert "| Default core production gate set | `missing_prerequisites` |" in runbook
    assert "| GPT/OpenAI-first strategy | `missing_prerequisites` | `preflight`: not selected, `strategy_openai`: missing prerequisites |" in runbook
    assert "| Project collaboration and review workflow | `deferred` |" in runbook
    assert module.sys.executable in runbook
    assert module.RUNNER_SCRIPT in runbook
    assert "./scripts/run-production-gates.py" not in runbook
    assert f"--strategy-run-id {STRATEGY_RUN_OPENAI_ID}" in runbook
    assert "--only-gates strategy_openai,gap_collaboration" in runbook
    assert "--skip-reason 'gap_collaboration=no seeded collaboration gap in this environment'" in runbook
    assert "--write-artifacts " in runbook
    assert "--allow-missing" in runbook
    assert "--execute" in runbook
    assert "--require-core-launch" in runbook
    assert f"--verified-plan {shlex.quote(str(tmp_path / 'production-gate-plan.json'))}" in runbook
    assert "--execution-report " in runbook
    assert "## Verify Artifact Bundle" in runbook
    assert "--verify-artifacts " in runbook
    assert "production gate artifacts verified: manifest_hashes=true semantic_checks=true secret_scan=true" in runbook
    assert "## Verify Plan" in runbook
    assert "--verify-plan " in runbook
    assert "production gate plan verified: core_launch_ready=true plan_secret_scan=true" in runbook
    assert "## Verify Execution Report" in runbook
    assert "recorded archive filename beside the archived report" in runbook
    assert "--verify-execution-report " in runbook
    assert (
        "execution report verified: core_launch_passed=true "
        "artifact_secret_scan=true report_secret_scan=true"
    ) in runbook
    assert "production-gate-execution.json" in runbook
    assert "ops-token" not in runbook


def test_write_artifacts_accepts_hetzner_filesystem_core_launch_bundle(tmp_path):
    module = _load_script()
    env = _hetzner_filesystem_core_env()
    env_file = tmp_path / "hetzner-filesystem.env"
    env_file.write_text(
        "\n".join(f"{key}={value}" for key, value in env.items()) + "\n",
        encoding="utf-8",
    )
    args = _full_args(module, "--backend-profile", "hetzner", "--env-file", str(env_file))
    plans = module.build_plan(args, env)

    plan_report = module.gate_plan_report(plans, [], args.backend_profile)

    assert plan_report["summary"] == {
        "selected_gates": len(module.CORE_GATE_IDS),
        "ready_gates": len(module.CORE_GATE_IDS),
        "missing_gates": 0,
        "skipped_gates": 0,
        "core_launch_status": "ready",
        "core_launch_ready": True,
    }
    preflight = next(gate for gate in plan_report["gates"] if gate["id"] == "preflight")
    assert "--profile" in preflight["command"]
    assert "hetzner" in preflight["command"]
    assert "--require-gpt-first" in preflight["command"]
    assert plan_report["optional_billing"] == {
        "id": "stripe_billing",
        "title": "Stripe/SaaS billing gate",
        "status": "excluded_optional",
        "gate": "billing_override",
        "description": "Excluded from the core self-hosted/managed-backend gate set unless --include-saas is selected.",
    }

    module.write_artifacts(tmp_path, plans, [], args)

    _assert_artifact_manifest(module, tmp_path, plan_report, backend_profile="hetzner")
    assert module.verify_artifact_bundle(tmp_path) == 0
    assert module.verify_plan_report(tmp_path / "production-gate-plan.json") == 0

    template = (tmp_path / "production-gate-env.template").read_text()
    assert "CSIP_DOCUMENT_STORAGE_BACKEND=" in template
    assert "CSIP_DOCUMENT_STORAGE_PATH=" in template
    assert "CSIP_DOCUMENT_STORAGE_FILESYSTEM_DURABILITY=" in template
    assert "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP=1" in template
    assert "Required when CSIP_DOCUMENT_STORAGE_BACKEND=filesystem" in template

    runbook = (tmp_path / "production-gate-runbook.md").read_text()
    assert "Core launch status at generation time: ready" in runbook
    assert "--backend-profile hetzner" in runbook
    assert f"--env-file {shlex.quote(str(env_file))}" in runbook
    commands = (tmp_path / "production-gate-commands.txt").read_text()
    assert "smoke-test-billing-override.py" not in commands


def test_verify_artifact_bundle_accepts_manifest_hashes_and_semantic_checks(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)

    assert module.verify_artifact_bundle(tmp_path) == 0

    captured = capsys.readouterr()
    assert "production gate artifacts verified: manifest_hashes=true semantic_checks=true secret_scan=true" in captured.out


def test_verify_artifact_bundle_rejects_rehashed_release_artifact_secret_values(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)
    runbook_path = tmp_path / "production-gate-runbook.md"
    runbook_path.write_text(
        runbook_path.read_text(encoding="utf-8") + "\nCSIP_API_TOKEN=ops-token\n",
        encoding="utf-8",
    )
    _rehash_manifest_artifact(module, tmp_path, "production-gate-runbook.md")

    assert module.verify_artifact_bundle(tmp_path) == 1

    captured = capsys.readouterr()
    assert "production gate artifact verification failed:" in captured.err
    assert "release-safe artifact production-gate-runbook.md contains secret-like value" in captured.err
    assert "ops-token" not in captured.err


def test_verify_artifact_bundle_rejects_secret_values_in_manifest(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)
    manifest_path = tmp_path / "production-gate-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["operator_note"] = ("sk_test_" + "0" * 24)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    assert module.verify_artifact_bundle(tmp_path) == 1

    captured = capsys.readouterr()
    assert "release-safe artifact production-gate-manifest.json contains secret-like value" in captured.err
    assert ("sk_test_" + "0" * 24) not in captured.err


def test_verify_artifact_bundle_allows_secret_values_in_excluded_fillable_env(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)
    (tmp_path / "production-gate.env").write_text("CSIP_API_TOKEN=ops-token\n", encoding="utf-8")

    assert module.verify_artifact_bundle(tmp_path) == 0

    captured = capsys.readouterr()
    assert "secret_scan=true" in captured.out


def test_verify_artifact_bundle_rejects_manifest_hash_drift(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)
    (tmp_path / "production-gate-runbook.md").write_text("tampered\n", encoding="utf-8")

    assert module.verify_artifact_bundle(tmp_path) == 1

    captured = capsys.readouterr()
    assert "production gate artifact verification failed:" in captured.err
    assert "artifact production-gate-runbook.md sha256 does not match" in captured.err


def test_verify_artifact_bundle_rejects_manifest_plan_metadata_drift(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)
    plan_path = tmp_path / "production-gate-plan.json"
    plan_report = json.loads(plan_path.read_text())
    plan_report["execution_report_schema_version"] = module.EXECUTION_REPORT_SCHEMA_VERSION - 1
    plan_report["runner"] = {
        **plan_report["runner"],
        "backend_profile": "managed-backend",
    }
    plan_path.write_text(json.dumps(plan_report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest_path = tmp_path / "production-gate-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    for artifact in manifest["artifacts"]:
        if artifact["filename"] == "production-gate-plan.json":
            artifact["sha256"] = module._file_sha256(plan_path)
            artifact["bytes"] = plan_path.stat().st_size
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    assert module.verify_artifact_bundle(tmp_path) == 1

    captured = capsys.readouterr()
    assert "manifest execution_report_schema_version does not match production-gate-plan.json" in captured.err
    assert "manifest runner does not match production-gate-plan.json" in captured.err


def test_verify_artifact_bundle_rejects_rehashed_runbook_missing_guarded_execute(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)
    runbook_path = tmp_path / "production-gate-runbook.md"
    runbook_path.write_text(
        runbook_path.read_text(encoding="utf-8").replace("--verified-plan", "--stale-plan"),
        encoding="utf-8",
    )
    manifest_path = tmp_path / "production-gate-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    for artifact in manifest["artifacts"]:
        if artifact["filename"] == "production-gate-runbook.md":
            artifact["sha256"] = module._file_sha256(runbook_path)
            artifact["bytes"] = runbook_path.stat().st_size
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    assert module.verify_artifact_bundle(tmp_path) == 1

    captured = capsys.readouterr()
    assert "artifact production-gate-runbook.md missing required text: --verified-plan" in captured.err


def test_verify_artifact_bundle_rejects_ready_runbook_with_allow_missing(capsys, tmp_path, monkeypatch):
    module = _load_script()
    _clear_preflight_process_env(monkeypatch)
    for env_name in module.PRODUCTION_GATE_ARG_ENV_DEFAULTS.values():
        monkeypatch.delenv(env_name, raising=False)
    gate_env = tmp_path / "gate.env"
    _write_gate_env_defaults(gate_env)
    args = module.parse_args(["--env-file", str(gate_env), "--backend-profile", "managed-backend"])
    env = module.build_env(args)
    module.apply_env_defaults(args, env)
    plans = module.build_plan(args, env)
    assert all(plan.ready for plan in plans)
    module.write_artifacts(tmp_path, plans, [], args)
    runbook_path = tmp_path / "production-gate-runbook.md"
    runbook_path.write_text(
        runbook_path.read_text(encoding="utf-8") + "\n--allow-missing\n",
        encoding="utf-8",
    )
    _rehash_manifest_artifact(module, tmp_path, "production-gate-runbook.md")

    assert module.verify_artifact_bundle(tmp_path) == 1

    captured = capsys.readouterr()
    assert "production-gate-runbook.md contains --allow-missing" in captured.err
    assert "core-launch ready" in captured.err


def test_verify_artifact_bundle_rejects_rehashed_artifacts_missing_frontend_sanity(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)
    evidence_path = tmp_path / "production-gate-evidence.md"
    evidence_path.write_text(
        evidence_path.read_text(encoding="utf-8").replace("## Frontend Release Sanity", "## Browser Smoke"),
        encoding="utf-8",
    )
    _rehash_manifest_artifact(module, tmp_path, "production-gate-evidence.md")

    assert module.verify_artifact_bundle(tmp_path) == 1

    captured = capsys.readouterr()
    assert (
        "artifact production-gate-evidence.md missing required text: ## Frontend Release Sanity"
        in captured.err
    )


def test_verify_artifact_bundle_rejects_rehashed_plan_missing_generated_env_preflight(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)
    plan_path = tmp_path / "production-gate-plan.json"
    plan_report = json.loads(plan_path.read_text(encoding="utf-8"))
    preflight_gate = next(gate for gate in plan_report["gates"] if gate["id"] == "preflight")
    env_file_index = preflight_gate["command"].index("--env-file")
    del preflight_gate["command"][env_file_index : env_file_index + 2]
    plan_path.write_text(json.dumps(plan_report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _rehash_manifest_artifact(module, tmp_path, "production-gate-plan.json")

    assert module.verify_artifact_bundle(tmp_path) == 1

    captured = capsys.readouterr()
    assert (
        "production-gate-plan.json preflight command missing generated production-gate.env --env-file"
        in captured.err
    )


def test_verify_artifact_bundle_rejects_rehashed_commands_missing_generated_env(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)
    commands_path = tmp_path / "production-gate-commands.txt"
    generated_env = str(tmp_path / "production-gate.env")
    commands_path.write_text(
        commands_path.read_text(encoding="utf-8").replace(generated_env, str(tmp_path / "stale.env")),
        encoding="utf-8",
    )
    _rehash_manifest_artifact(module, tmp_path, "production-gate-commands.txt")

    assert module.verify_artifact_bundle(tmp_path) == 1

    captured = capsys.readouterr()
    assert (
        "artifact production-gate-commands.txt missing generated env file referenced by "
        f"production-gate-plan.json: {generated_env}"
    ) in captured.err


def test_runbook_shell_command_groups_flag_value_pairs():
    module = _load_script()

    formatted = module._format_shell_command(
        [
            "./scripts/run-production-gates.py",
            "--base-url",
            "https://csip.launch.acme.com",
            "--strict-warnings",
            "--skip-reason",
            "gap_collaboration=no seeded gap",
            "--execute",
        ]
    )

    assert "--base-url https://csip.launch.acme.com" in formatted
    assert "--strict-warnings" in formatted
    assert "--skip-reason 'gap_collaboration=no seeded gap'" in formatted
    assert "--execute" in formatted
    assert "--base-url \\\n  https://csip.launch.acme.com" not in formatted


def test_runner_command_pins_current_python_runtime():
    module = _load_script()
    args = _full_args(module, "--only-gates", "strategy_openai")
    plans = module.build_plan(args, _core_env())

    command = module._runner_command(args, plans)

    assert command[:2] == [module.sys.executable, module.RUNNER_SCRIPT]


def test_verify_plan_report_accepts_core_launch_ready_plan(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text(json.dumps(module.gate_plan_report(plans, [], args.backend_profile)) + "\n")

    assert module.verify_plan_report(report_path) == 0

    captured = capsys.readouterr()
    assert "production gate plan verified: core_launch_ready=true" in captured.out


def test_verify_plan_report_rejects_missing_shared_strategy_run_id(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report = module.gate_plan_report(plans, [], args.backend_profile)
    gates = {gate["id"]: gate for gate in report["gates"]}
    for gate_id in ("strategy_openai", "strategy_review", "sitemap_analysis"):
        gates[gate_id]["command"] = _without_flag_value(gates[gate_id]["command"], "--strategy-run-id")
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_plan_report(report_path) == 1

    captured = capsys.readouterr()
    assert "must all include the same explicit --strategy-run-id" in captured.err
    for gate_id in ("strategy_openai", "strategy_review", "sitemap_analysis"):
        assert (
            f"top-level core gate {gate_id} command flag --strategy-run-id "
            "is missing or has empty value"
        ) in captured.err


def test_verify_plan_report_accepts_core_launch_with_optional_saas_skip(capsys, tmp_path):
    module = _load_script()
    args = _full_args(
        module,
        "--include-saas",
        "--skip-gates",
        "billing_override",
        "--skip-reason",
        "billing_override=deferred until core production gates pass",
    )
    plans = module.build_plan(args, _core_env())
    skips = module.build_skips(args)
    report_path = tmp_path / "production-gate-plan.json"
    report = module.gate_plan_report(plans, skips, args.backend_profile)
    report_path.write_text(json.dumps(report) + "\n")

    assert report["summary"]["core_launch_ready"] is True
    assert report["optional_billing"]["status"] == "deferred"
    assert module.verify_plan_report(report_path) == 0

    captured = capsys.readouterr()
    assert "production gate plan verified: core_launch_ready=true" in captured.out


def test_verify_plan_report_rejects_secret_values_in_plan(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report_path = tmp_path / "production-gate-plan.json"
    report = module.gate_plan_report(plans, [], args.backend_profile)
    report["operator_note"] = "CSIP_OPENAI_API_KEY=sk-proj-secretvalue123456"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    assert module.verify_plan_report(report_path) == 1

    captured = capsys.readouterr()
    assert "production gate plan contains secret-like value" in captured.err
    assert "sk-proj-secretvalue123456" not in captured.err


def test_verify_plan_report_rejects_stale_or_incomplete_plan(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report = module.gate_plan_report(plans, [], args.backend_profile)
    report["execution_report_schema_version"] = module.EXECUTION_REPORT_SCHEMA_VERSION - 1
    report["runner"] = {
        **report["runner"],
        "source_sha256": "0" * 64,
        "backend_profile": "managed-backend",
        "core_gate_ids": list(module.CORE_GATE_IDS[:-1]),
    }
    report["summary"]["core_launch_status"] = "missing_prerequisites"
    report["summary"]["core_launch_ready"] = False
    rag_gate = next(gate for gate in report["gates"] if gate["id"] == "rag_provenance")
    rag_gate["ready"] = False
    rag_gate["missing_args"] = ["project_id"]
    rag_scope = next(requirement for requirement in report["launch_scope"] if requirement["id"] == "rag_provenance")
    rag_scope["status"] = "missing_prerequisites"
    rag_scope_gate = next(gate for gate in rag_scope["gates"] if gate["id"] == "rag_provenance")
    rag_scope_gate["status"] = "missing_prerequisites"
    rag_scope_gate["missing_args"] = ["project_id"]
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_plan_report(report_path) == 1

    captured = capsys.readouterr()
    assert f"execution_report_schema_version is {module.EXECUTION_REPORT_SCHEMA_VERSION - 1}" in captured.err
    assert "runner.source_sha256 does not match current runner source" in captured.err
    assert "runner.core_gate_ids does not match current core gate set" in captured.err
    assert "runner.backend_profile 'managed-backend' does not match preflight command --profile 'hetzner'" in captured.err
    assert "summary.core_launch_status is 'missing_prerequisites'" in captured.err
    assert "summary.core_launch_ready is not true" in captured.err
    assert "top-level gate(s) missing prerequisites: rag_provenance" in captured.err
    assert "rag_provenance.status is 'missing_prerequisites'" in captured.err


def test_verify_plan_report_rejects_mixed_core_gate_base_url_origins(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report = module.gate_plan_report(plans, [], args.backend_profile)
    gates = {gate["id"]: gate for gate in report["gates"]}
    sitemap_command = gates["sitemap_analysis"]["command"]
    sitemap_command[sitemap_command.index("--base-url") + 1] = "https://other-csip.launch.acme.com"
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_plan_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "core gate command --base-url values do not all target the same origin; "
        "expected 'https://csip.launch.acme.com', mismatched sitemap_analysis=https://other-csip.launch.acme.com"
    ) in captured.err


def test_verify_plan_report_rejects_mixed_core_gate_project_ids(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report = module.gate_plan_report(plans, [], args.backend_profile)
    gates = {gate["id"]: gate for gate in report["gates"]}
    sitemap_command = gates["sitemap_analysis"]["command"]
    sitemap_command[sitemap_command.index("--project-id") + 1] = PROJECT_2_ID
    gap_command = gates["gap_collaboration"]["command"]
    gap_command[gap_command.index("--project-id") + 1] = "project bad"
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_plan_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "top-level core gate gap_collaboration command flag --project-id "
        "contains whitespace or control characters"
    ) in captured.err
    assert (
        "core gate command --project-id values do not all target the same project; "
        f"expected '{PROJECT_ID}', mismatched sitemap_analysis={PROJECT_2_ID}"
    ) in captured.err


def test_verify_plan_report_rejects_non_uuid_core_launch_ids(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report = module.gate_plan_report(plans, [], args.backend_profile)
    gates = {gate["id"]: gate for gate in report["gates"]}
    gap_command = gates["gap_collaboration"]["command"]
    gap_command[gap_command.index("--gap-id") + 1] = "gap-placeholder"
    sitemap_command = gates["sitemap_analysis"]["command"]
    sitemap_command[sitemap_command.index("--domain-id") + 1] = "domain-placeholder"
    sitemap_command[sitemap_command.index("--competitor-id") + 1] = "competitor-placeholder"
    _set_flag_value(gates["strategy_openai"]["command"], "--strategy-run-id", "strategy-placeholder")
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_plan_report(report_path) == 1

    captured = capsys.readouterr()
    for gate_id, flag in (
        ("gap_collaboration", "--gap-id"),
        ("sitemap_analysis", "--domain-id"),
        ("sitemap_analysis", "--competitor-id"),
        ("strategy_openai", "--strategy-run-id"),
    ):
        assert f"top-level core gate {gate_id} command flag {flag} must be a UUID" in captured.err


def test_verify_plan_report_rejects_core_gate_forbidden_flags(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report = module.gate_plan_report(plans, [], args.backend_profile)
    gates = {gate["id"]: gate for gate in report["gates"]}
    gates["rag_provenance"]["command"].append("--skip-retrieval-check")
    gates["document_integrity"]["command"].append("--skip-orphan-scan")
    gates["strategy_openai"]["command"].append("--allow-non-openai")
    gates["strategy_review"]["command"].append("--skip-audit-event-check")
    gates["retention_cleanup"]["command"].append("--dry-run-only")
    gates["project_membership"]["command"].append("--keep-members")
    gates["gap_collaboration"]["command"].append("--keep-notification-unread")
    gates["sitemap_analysis"]["command"].extend(["--min-owned-sitemap-pages", "0"])
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_plan_report(report_path) == 1

    captured = capsys.readouterr()
    for gate_id, flag in (
        ("rag_provenance", "--skip-retrieval-check"),
        ("document_integrity", "--skip-orphan-scan"),
        ("strategy_openai", "--allow-non-openai"),
        ("strategy_review", "--skip-audit-event-check"),
        ("retention_cleanup", "--dry-run-only"),
        ("project_membership", "--keep-members"),
        ("gap_collaboration", "--keep-notification-unread"),
        ("sitemap_analysis", "--min-owned-sitemap-pages"),
    ):
        assert f"top-level core gate {gate_id} command flag {flag} is forbidden" in captured.err


def test_verify_plan_report_rejects_missing_rag_expected_actor_flag(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report = module.gate_plan_report(plans, [], args.backend_profile)
    rag_command = next(gate for gate in report["gates"] if gate["id"] == "rag_provenance")["command"]
    actor_flag_index = rag_command.index("--expected-actor-user-id")
    del rag_command[actor_flag_index : actor_flag_index + 2]
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_plan_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "top-level core gate rag_provenance command flag --expected-actor-user-id "
        "is missing or has empty value"
    ) in captured.err


def test_verify_plan_report_rejects_generated_missing_plan_without_invalid_command_noise(capsys, tmp_path):
    module = _load_script()
    args = module.parse_args(["--backend-profile", "managed-backend"])
    plans = module.build_plan(args, {})
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text(json.dumps(module.gate_plan_report(plans, [], args.backend_profile)) + "\n")

    assert module.verify_plan_report(report_path) == 1

    captured = capsys.readouterr()
    assert "summary.core_launch_status is 'missing_prerequisites'" in captured.err
    assert "top-level gate(s) missing prerequisites:" in captured.err
    assert "top-level core gate runtime_readiness command flag --base-url is missing or has empty value" in captured.err
    assert "command is missing or invalid" not in captured.err


def test_main_verifies_plan_without_env_resolution(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text(json.dumps(module.gate_plan_report(plans, [], args.backend_profile)) + "\n")
    monkeypatch.setenv("CSIP_PRODUCTION_GATE_BASE_URL", "https://ignored-env.launch.acme.com")

    def fail_build_env(args):
        raise AssertionError("verify mode should not load env files")

    monkeypatch.setattr(module, "build_env", fail_build_env)

    assert module.main(["--verify-plan", str(report_path)]) == 0
    assert "production gate plan verified: core_launch_ready=true" in capsys.readouterr().out


def test_main_verifies_artifact_bundle_without_env_resolution(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    module.write_artifacts(tmp_path, plans, [], args)
    monkeypatch.setenv("CSIP_PRODUCTION_GATE_BASE_URL", "https://ignored-env.launch.acme.com")

    def fail_build_env(args):
        raise AssertionError("verify mode should not load env files")

    monkeypatch.setattr(module, "build_env", fail_build_env)

    assert module.main(["--verify-artifacts", str(tmp_path)]) == 0
    assert "production gate artifacts verified: manifest_hashes=true semantic_checks=true" in capsys.readouterr().out


def test_main_rejects_verify_plan_with_runner_modes(tmp_path, capsys):
    module = _load_script()
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text("{}\n")

    assert module.main(["--verify-plan", str(report_path), "--json"]) == 2

    captured = capsys.readouterr()
    assert "--verify-plan cannot be combined" in captured.err


def test_main_rejects_verify_artifacts_with_runner_modes(tmp_path, capsys):
    module = _load_script()
    assert module.main(["--verify-artifacts", str(tmp_path), "--json"]) == 2

    captured = capsys.readouterr()
    assert "--verify-artifacts cannot be combined" in captured.err


@pytest.mark.parametrize(
    "extra_args",
    [
        ["--base-url", "https://csip.launch.acme.com"],
        [f"--project-id={PROJECT_ID}"],
        ["--env-file", "release.env"],
        ["--backend-profile", "managed-backend"],
        ["--include-saas"],
        ["--only-gates", "preflight"],
        ["--skip-gates", "strategy_openai"],
        ["--load-concurrency=2"],
        ["--allow-missing"],
    ],
)
def test_main_rejects_verify_plan_with_runner_configuration(extra_args, tmp_path, capsys):
    module = _load_script()
    report_path = tmp_path / "production-gate-plan.json"
    report_path.write_text("{}\n")

    assert module.main(["--verify-plan", str(report_path), *extra_args]) == 2

    captured = capsys.readouterr()
    assert "--verify-plan cannot be combined with runner configuration modes" in captured.err


def test_main_rejects_verify_execution_report_with_runner_configuration(tmp_path, capsys):
    module = _load_script()
    report_path = tmp_path / "production-gate-execution.json"
    report_path.write_text("{}\n")

    assert module.main(["--verify-execution-report", str(report_path), "--base-url", "https://csip.launch.acme.com"]) == 2

    captured = capsys.readouterr()
    assert "--verify-execution-report cannot be combined with runner configuration modes" in captured.err


def test_main_rejects_verify_artifacts_with_runner_configuration(tmp_path, capsys):
    module = _load_script()
    assert module.main(["--verify-artifacts", str(tmp_path), "--base-url", "https://csip.launch.acme.com"]) == 2

    captured = capsys.readouterr()
    assert "--verify-artifacts cannot be combined with runner configuration modes" in captured.err


def test_main_rejects_unsupported_python_runtime_before_planning(monkeypatch, capsys):
    module = _load_script()

    def fail_build_env(args):
        raise AssertionError("unsupported Python should fail before env resolution")

    monkeypatch.setattr(module.sys, "version_info", (3, 9, 6))
    monkeypatch.setattr(module, "build_env", fail_build_env)

    assert module.main(["--only-gates", "preflight"]) == 2

    captured = capsys.readouterr()
    assert "Content Intelligence backend tooling requires Python 3.11+" in captured.err
    assert "current interpreter is Python 3.9.6" in captured.err
    assert "Traceback" not in captured.err


def test_main_rejects_combined_verification_modes(tmp_path, capsys):
    module = _load_script()
    plan_path = tmp_path / "production-gate-plan.json"
    report_path = tmp_path / "production-gate-execution.json"
    plan_path.write_text("{}\n")
    report_path.write_text("{}\n")

    assert (
        module.main(
            [
                "--verify-artifacts",
                str(tmp_path),
                "--verify-plan",
                str(plan_path),
                "--verify-execution-report",
                str(report_path),
            ]
        )
        == 2
    )

    captured = capsys.readouterr()
    assert "choose only one verification mode" in captured.err


def test_command_inventory_marks_unresolved_gate_commands_not_runnable():
    module = _load_script()
    args = module.parse_args(["--only-gates", "rag_provenance"])
    plans = module.build_plan(args, {})

    commands = "\n".join(module.command_inventory_lines(plans, []))

    assert "# gate: rag_provenance" in commands
    assert "# status: missing prerequisites; regenerate after filling env files before running directly" in commands
    assert "# missing args: --base-url, --project-id" in commands
    assert "# missing one of env: CSIP_RAG_PROVENANCE_SMOKE_BEARER_TOKEN" in commands
    assert any(
        Path(parts[1]).name == "smoke-test-rag-provenance.py"
        and parts[2:6] == ["--base-url", "", "--project-id", ""]
        for line in commands.splitlines()
        if "smoke-test-rag-provenance.py" in line and len(parts := shlex.split(line.lstrip("# "))) >= 6
    )


def test_runbook_lists_missing_prerequisites_without_secret_values(tmp_path):
    module = _load_script()
    args = _full_args(module, "--only-gates", "project_membership,billing_override")
    plans = module.build_plan(args, {})

    runbook = "\n".join(module.runbook_lines(args, plans, [], tmp_path))

    assert "## Missing Prerequisites At Generation Time" in runbook
    assert "### project_membership" in runbook
    assert "`CSIP_MEMBERSHIP_SMOKE_VIEWER_BEARER_TOKEN`" in runbook
    assert "`CSIP_MEMBERSHIP_SMOKE_EDITOR_BEARER_TOKEN`" in runbook
    assert "### billing_override" in runbook
    assert "`CSIP_BILLING_MODE=stripe`" in runbook
    assert "Resolve the missing prerequisites above and regenerate this bundle before running execute." in runbook
    assert "ops-token" not in runbook


def test_runbook_uses_generated_filled_env_when_no_env_file_was_selected(tmp_path):
    module = _load_script()
    args = module.parse_args(["--only-gates", "rag_provenance"])
    plans = module.build_plan(args, {})

    runbook = "\n".join(module.runbook_lines(args, plans, [], tmp_path))

    filled_env = tmp_path / "production-gate.env"
    template = tmp_path / "production-gate-env.template"
    assert "## Env File" in runbook
    assert f"Fill `{filled_env}`, generated from `{template}`" in runbook
    assert "Regenerating the bundle leaves an existing `production-gate.env` unchanged" in runbook
    assert f"--env-file {shlex.quote(str(filled_env))}" in runbook
    assert f"--env-file {shlex.quote(str(template))}" not in runbook
    refresh_section = runbook.split("## Dry Run", 1)[0]
    execute_section = runbook.split("## Execute", 1)[1]
    assert f"--env-file {shlex.quote(str(filled_env))}" in refresh_section
    assert f"--env-file {shlex.quote(str(filled_env))}" in execute_section


def test_runbook_uses_selected_env_files_instead_of_generated_filled_env(tmp_path):
    module = _load_script()
    selected_env = tmp_path / "selected.env"
    args = module.parse_args(["--env-file", str(selected_env), "--only-gates", "rag_provenance"])
    plans = module.build_plan(args, {})

    runbook = "\n".join(module.runbook_lines(args, plans, [], tmp_path))

    assert "## Env Files" in runbook
    assert f"The generated template `{tmp_path / 'production-gate-env.template'}`" in runbook
    assert f"--env-file {shlex.quote(str(selected_env))}" in runbook
    assert f"--env-file {shlex.quote(str(tmp_path / 'production-gate.env'))}" not in runbook


def test_write_artifacts_does_not_overwrite_existing_filled_env(tmp_path):
    module = _load_script()
    filled_env = tmp_path / "production-gate.env"
    filled_env.write_text("CSIP_API_TOKEN=keep-this-secret\n", encoding="utf-8")
    args = module.parse_args(["--only-gates", "rag_provenance"])
    plans = module.build_plan(args, {})

    artifacts = module.write_artifacts(tmp_path, plans, [], args)

    assert "production-gate.env" not in artifacts
    assert filled_env.read_text(encoding="utf-8") == "CSIP_API_TOKEN=keep-this-secret\n"
    runbook = (tmp_path / "production-gate-runbook.md").read_text()
    assert f"--env-file {shlex.quote(str(filled_env))}" in runbook


def test_write_artifacts_recomputes_generated_env_readiness_from_fillable_env(tmp_path):
    module = _load_script()
    args = _full_args(module, "--only-gates", "strategy_openai")
    plans = module.build_plan(args, _core_env())
    assert all(plan.ready for plan in plans)

    module.write_artifacts(tmp_path, plans, [], args)

    scaffold_report = _read_plan_report(tmp_path / "production-gate-plan.json")
    [scaffold_gate] = scaffold_report["gates"]
    assert scaffold_gate["id"] == "strategy_openai"
    assert scaffold_gate["ready"] is False
    assert scaffold_gate["missing_env_groups"]
    assert scaffold_report["summary"]["core_launch_status"] == "missing_prerequisites"

    _write_gate_env_defaults(tmp_path / "production-gate.env")
    refreshed_artifacts = module.write_artifacts(tmp_path, plans, [], args)

    refreshed_report = _read_plan_report(tmp_path / "production-gate-plan.json")
    [refreshed_gate] = refreshed_report["gates"]
    assert "production-gate.env" not in refreshed_artifacts
    assert refreshed_gate["ready"] is True
    assert refreshed_report["summary"]["core_launch_status"] == "not_selected"


def test_write_artifacts_generated_env_plan_matches_execute_configuration(tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    _write_gate_env_defaults(tmp_path / "production-gate.env")

    module.write_artifacts(tmp_path, plans, [], args)

    generated_env = tmp_path / "production-gate.env"
    plan_path = tmp_path / "production-gate-plan.json"
    plan_report = _read_plan_report(plan_path)
    preflight_gate = next(gate for gate in plan_report["gates"] if gate["id"] == "preflight")
    assert "--env-file" in preflight_gate["command"]
    assert preflight_gate["command"][preflight_gate["command"].index("--env-file") + 1] == str(generated_env)

    execute_args = module.parse_args(["--env-file", str(generated_env), *_full_cli_args()])
    env = _core_env()
    module.apply_env_defaults(execute_args, env)
    execute_args = module.validate_launch_inputs(execute_args)
    execute_plans = module.build_plan(execute_args, env)
    execute_report = module.gate_plan_report(execute_plans, [], execute_args.backend_profile)
    artifact, error_message, status_code = module.verified_plan_artifact(plan_path, execute_report)

    assert error_message is None
    assert status_code == 0
    assert artifact["archive_filename"] == "production-gate-plan.json"


def test_runbook_all_ready_execute_section_is_unblocked(tmp_path):
    module = _load_script()
    args = _full_args(module, "--only-gates", "strategy_openai")
    plans = module.build_plan(args, _core_env())

    runbook = "\n".join(module.runbook_lines(args, plans, [], tmp_path))

    assert "## Missing Prerequisites At Generation Time" not in runbook
    assert "Run only after the dry run reports `Core launch status: ready`." in runbook
    assert "Resolve the missing prerequisites above" not in runbook
    refresh_section = runbook.split("## Dry Run", 1)[0]
    assert "--write-artifacts " in refresh_section
    assert "--allow-missing" not in refresh_section


def test_runbook_preserves_custom_execution_report_path_on_refresh(tmp_path):
    module = _load_script()
    custom_report = tmp_path / "custom-execution.json"
    args = _full_args(
        module,
        "--only-gates",
        "strategy_openai",
        "--execution-report",
        str(custom_report),
    )
    plans = module.build_plan(args, _core_env())

    runbook = "\n".join(module.runbook_lines(args, plans, [], tmp_path))

    assert f"--execution-report {shlex.quote(str(custom_report))}" in runbook
    assert runbook.count(f"--execution-report {shlex.quote(str(custom_report))}") == 2
    refresh_section = runbook.split("## Dry Run", 1)[0]
    execute_section = runbook.split("## Execute", 1)[1]
    assert f"--execution-report {shlex.quote(str(custom_report))}" in refresh_section
    assert f"--execution-report {shlex.quote(str(custom_report))}" in execute_section
    assert "production-gate-execution.json" not in runbook


def test_verified_plan_artifact_requires_current_resolved_plan(tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    plan_path = tmp_path / "production-gate-plan.json"
    plan_report = module.gate_plan_report(plans, [], args.backend_profile)
    plan_path.write_text(json.dumps(plan_report, indent=2, sort_keys=True) + "\n")
    manifest_path = _write_release_manifest_for_plan(module, tmp_path, plan_path, plan_report)

    artifact, error_message, status_code = module.verified_plan_artifact(plan_path, plan_report)

    assert error_message is None
    assert status_code == 0
    assert artifact == {
        "path": str(plan_path),
        "sha256": module._file_sha256(plan_path),
        "archive_filename": plan_path.name,
        "artifact_manifest": {
            "path": str(manifest_path.resolve()),
            "sha256": module._file_sha256(manifest_path),
            "archive_filename": manifest_path.name,
        },
    }

    mismatched_report = module.gate_plan_report(
        module.build_plan(_full_args(module, "--strategy-run-id", STRATEGY_RUN_REVIEW_ID), _core_env()),
        [],
        args.backend_profile,
    )
    artifact, error_message, status_code = module.verified_plan_artifact(plan_path, mismatched_report)

    assert artifact is None
    assert status_code == 1
    assert "does not match the current runner configuration" in error_message


def test_verified_plan_artifact_requires_generated_manifest(tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    plan_path = tmp_path / "production-gate-plan.json"
    plan_report = module.gate_plan_report(plans, [], args.backend_profile)
    plan_path.write_text(json.dumps(plan_report, indent=2, sort_keys=True) + "\n")

    artifact, error_message, status_code = module.verified_plan_artifact(plan_path, plan_report)

    assert artifact is None
    assert status_code == 2
    assert "requires production-gate-manifest.json beside the plan" in error_message


def test_verified_plan_artifact_records_manifest_when_plan_is_from_bundle(tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    _write_gate_env_defaults(tmp_path / "production-gate.env")
    module.write_artifacts(tmp_path, plans, [], args)
    plan_path = tmp_path / "production-gate-plan.json"
    manifest_path = tmp_path / "production-gate-manifest.json"
    plan_report = _read_plan_report(plan_path)

    artifact, error_message, status_code = module.verified_plan_artifact(plan_path, plan_report)

    assert error_message is None
    assert status_code == 0
    assert artifact["artifact_manifest"] == {
        "path": str(manifest_path.resolve()),
        "sha256": module._file_sha256(manifest_path),
        "archive_filename": manifest_path.name,
    }


def test_main_records_verified_plan_artifact_before_execute(monkeypatch, capsys, tmp_path):
    module = _load_script()
    raw_args = _full_cli_args()
    env = _core_env()
    plan_path = tmp_path / "production-gate-plan.json"
    report_path = tmp_path / "production-gate-execution.json"
    _write_resolved_plan_artifact(module, raw_args, env, plan_path)
    commands = []

    def fake_build_env(args):
        return env

    def fake_run(command, cwd, env, check):
        commands.append(command)
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(module, "build_env", fake_build_env)
    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert (
        module.main(
            [
                *raw_args,
                "--execute",
                "--require-core-launch",
                "--verified-plan",
                str(plan_path),
                "--execution-report",
                str(report_path),
            ]
        )
        == 0
    )

    captured = capsys.readouterr()
    assert "production gate plan verified: core_launch_ready=true" in captured.out
    assert len(commands) == len(module.CORE_GATE_IDS)
    report = json.loads(report_path.read_text())
    manifest_path = tmp_path / "production-gate-manifest.json"
    assert report["plan_artifact"] == {
        "path": str(plan_path),
        "sha256": module._file_sha256(plan_path),
        "archive_filename": plan_path.name,
        "artifact_manifest": {
            "path": str(manifest_path.resolve()),
            "sha256": module._file_sha256(manifest_path),
            "archive_filename": manifest_path.name,
        },
    }


def test_main_refuses_tampered_verified_plan_bundle_before_execute(monkeypatch, capsys, tmp_path):
    module = _load_script()
    raw_args = _full_cli_args()
    env = _core_env()
    plan_path = tmp_path / "production-gate-plan.json"
    report_path = tmp_path / "production-gate-execution.json"
    _write_resolved_plan_artifact(module, raw_args, env, plan_path)
    (tmp_path / "production-gate-runbook.md").write_text("tampered\n", encoding="utf-8")

    def fake_build_env(args):
        return env

    def fail_run(command, cwd, env, check):
        raise AssertionError("tampered verified plan bundle should fail before execution")

    monkeypatch.setattr(module, "build_env", fake_build_env)
    monkeypatch.setattr(module.subprocess, "run", fail_run)

    assert (
        module.main(
            [
                *raw_args,
                "--execute",
                "--require-core-launch",
                "--verified-plan",
                str(plan_path),
                "--execution-report",
                str(report_path),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    assert "production gate artifact verification failed:" in captured.err
    assert "artifact production-gate-runbook.md sha256 does not match" in captured.err
    assert "--verified-plan artifact bundle did not pass verification" in captured.err
    assert "==> Running" not in captured.out
    assert not report_path.exists()


def test_main_records_absolute_verified_plan_artifact_for_relative_cli_path(monkeypatch, capsys, tmp_path):
    module = _load_script()
    raw_args = _execution_cli_args()
    env = _core_env()
    plan_path = tmp_path / "production-gate-plan.json"
    report_path = tmp_path / "production-gate-execution.json"
    _write_resolved_plan_artifact(module, raw_args, env, plan_path)

    def fake_build_env(args):
        return env

    def fake_run(command, cwd, env, check):
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(module, "build_env", fake_build_env)
    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.chdir(tmp_path)

    assert (
        module.main(
            [
                *raw_args,
                "--execute",
                "--require-core-launch",
                "--verified-plan",
                "production-gate-plan.json",
                "--execution-report",
                str(report_path),
            ]
        )
        == 0
    )

    captured = capsys.readouterr()
    assert "production gate plan verified: core_launch_ready=true" in captured.out
    report = json.loads(report_path.read_text())
    manifest_path = tmp_path / "production-gate-manifest.json"
    assert report["plan_artifact"] == {
        "path": str(plan_path),
        "sha256": module._file_sha256(plan_path),
        "archive_filename": plan_path.name,
        "artifact_manifest": {
            "path": str(manifest_path.resolve()),
            "sha256": module._file_sha256(manifest_path),
            "archive_filename": manifest_path.name,
        },
    }
    assert Path(report["plan_artifact"]["path"]).is_absolute()
    assert module.verify_execution_report(report_path) == 0


def test_main_refuses_mismatched_verified_plan_before_execute(monkeypatch, capsys, tmp_path):
    module = _load_script()
    raw_args = _full_cli_args()
    env = _core_env()
    plan_path = tmp_path / "production-gate-plan.json"
    report_path = tmp_path / "production-gate-execution.json"
    _write_resolved_plan_artifact(module, raw_args, env, plan_path)

    def fake_build_env(args):
        return env

    def fail_run(command, cwd, env, check):
        raise AssertionError("mismatched verified plan should fail before execution")

    monkeypatch.setattr(module, "build_env", fake_build_env)
    monkeypatch.setattr(module.subprocess, "run", fail_run)

    assert (
        module.main(
            [
                *_full_cli_args("--strategy-run-id", STRATEGY_RUN_REVIEW_ID),
                "--execute",
                "--require-core-launch",
                "--verified-plan",
                str(plan_path),
                "--execution-report",
                str(report_path),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    assert "does not match the current runner configuration" in captured.err
    assert not report_path.exists()


def test_main_refuses_ready_core_launch_execute_without_execution_report(monkeypatch, capsys):
    module = _load_script()

    def fake_build_env(args):
        return _core_env()

    def fail_run(command, cwd, env, check):
        raise AssertionError("core launch execute without a report should fail before execution")

    monkeypatch.setattr(module, "build_env", fake_build_env)
    monkeypatch.setattr(module.subprocess, "run", fail_run)

    assert module.main([*_full_cli_args(), "--execute", "--require-core-launch"]) == 2

    captured = capsys.readouterr()
    assert "--require-core-launch execution requires --execution-report" in captured.err


def test_main_refuses_ready_core_launch_execute_without_verified_plan(monkeypatch, capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "production-gate-execution.json"

    def fake_build_env(args):
        return _core_env()

    def fail_run(command, cwd, env, check):
        raise AssertionError("core launch execute without verified plan should fail before execution")

    monkeypatch.setattr(module, "build_env", fake_build_env)
    monkeypatch.setattr(module.subprocess, "run", fail_run)

    assert (
        module.main(
            [
                *_full_cli_args(),
                "--execute",
                "--require-core-launch",
                "--execution-report",
                str(report_path),
            ]
        )
        == 2
    )

    captured = capsys.readouterr()
    assert "--require-core-launch execution requires --verified-plan" in captured.err
    assert not report_path.exists()


def test_print_plan_includes_readiness_summary(capsys):
    module = _load_script()
    plans = module.build_plan(_full_args(module), _core_env())

    module.print_plan(plans)

    output = capsys.readouterr().out
    assert "Content Intelligence production gate plan" in output
    assert "Summary: 10 ready, 0 missing, 0 skipped, 10 selected" in output
    assert "Core launch status: ready" in output


def test_optional_gate_flags_add_saas_regulated_load_restore_and_heuristic_gates():
    module = _load_script()
    args = _full_args(
        module,
        "--include-saas",
        "--include-regulated",
        "--include-load",
        "--include-restore",
        "--include-heuristic",
        "--heuristic-strategy-run-id",
        HEURISTIC_STRATEGY_RUN_ID,
        "--require-strategy-topic-sitemap-gaps",
        "--require-strategy-intent-sitemap-gaps",
        "--require-strategy-query-intent-gaps",
        "--rag-expected-actor-user-id",
        "user-editor",
    )
    env = {
        **_core_env(),
        **_stripe_preflight_env(),
        "CSIP_RETENTION_SMOKE_REQUESTER_BEARER_TOKEN": "requester-token",
        "CSIP_RETENTION_SMOKE_REVIEWER_BEARER_TOKEN": "reviewer-token",
        "CSIP_BACKUP_DIR": "/backups",
    }

    plans = module.build_plan(args, env)

    gate_ids = {plan.spec.id for plan in plans}
    assert {
        "billing_override",
        "retention_approval",
        "load_ingest",
        "restore_validate",
        "strategy_heuristic",
    }.issubset(gate_ids)
    assert all(plan.ready for plan in plans)


def test_saas_billing_gate_requires_explicit_stripe_mode():
    module = _load_script()
    args = _full_args(module, "--only-gates", "billing_override")

    [missing_mode] = module.build_plan(args, _core_env())
    [disabled_mode] = module.build_plan(args, {**_core_env(), "CSIP_BILLING_MODE": "internal_contract"})
    [stripe_mode] = module.build_plan(args, {**_core_env(), "CSIP_BILLING_MODE": "stripe"})

    assert missing_mode.ready is False
    assert missing_mode.missing_env_values == (("CSIP_BILLING_MODE", "stripe"),)
    assert disabled_mode.ready is False
    assert disabled_mode.missing_env_values == (("CSIP_BILLING_MODE", "stripe"),)
    assert stripe_mode.ready is True

    plan_dict = module.gate_plan_to_dict(missing_mode)
    assert plan_dict["missing_env_values"] == [{"name": "CSIP_BILLING_MODE", "expected": "stripe"}]


def test_saas_billing_gate_env_template_documents_stripe_mode():
    module = _load_script()
    args = _full_args(module, "--only-gates", "billing_override")
    [plan] = module.build_plan(args, {})

    template = "\n".join(module.env_template_lines([plan]))

    assert "# gate: billing_override" in template
    assert "# required value: CSIP_BILLING_MODE=stripe" in template
    assert "CSIP_BILLING_MODE=stripe" in template


def test_retention_approval_gate_accepts_script_api_key_or_bearer_auth_modes():
    module = _load_script()
    args = _full_args(module, "--only-gates", "retention_approval")

    [api_key_plan] = module.build_plan(
        args,
        {
            "CSIP_API_TOKEN": "ops-token",
            "CSIP_RETENTION_SMOKE_REVIEWER_API_KEY": "reviewer-api-key",
        },
    )
    [bearer_plan] = module.build_plan(
        args,
        {
            "CSIP_RETENTION_SMOKE_REQUESTER_BEARER_TOKEN": "requester-token",
            "CSIP_RETENTION_SMOKE_REVIEWER_BEARER_TOKEN": "reviewer-token",
        },
    )
    [missing_reviewer] = module.build_plan(
        args,
        {
            "CSIP_RETENTION_SMOKE_REQUESTER_API_KEY": "requester-api-key",
        },
    )

    assert api_key_plan.ready is True
    assert bearer_plan.ready is True
    assert missing_reviewer.ready is False
    assert (
        "CSIP_RETENTION_SMOKE_REVIEWER_API_KEY",
        "CSIP_RETENTION_SMOKE_REVIEWER_BEARER_TOKEN",
    ) in missing_reviewer.missing_env_groups


def test_restore_validate_gate_accepts_explicit_file_or_backup_dir():
    module = _load_script()
    args = _full_args(module, "--only-gates", "restore_validate")

    [file_plan] = module.build_plan(args, {"CSIP_RESTORE_BACKUP_FILE": "/backups/csip.sql.gz"})
    [dir_plan] = module.build_plan(args, {"CSIP_BACKUP_DIR": "/backups"})
    [missing_plan] = module.build_plan(args, {})

    assert file_plan.ready is True
    assert dir_plan.ready is True
    assert missing_plan.ready is False
    assert ("CSIP_RESTORE_BACKUP_FILE", "CSIP_BACKUP_DIR") in missing_plan.missing_env_groups


def test_sitemap_strategy_gap_flags_are_forwarded_to_sitemap_gate():
    module = _load_script()
    args = _full_args(
        module,
        "--require-strategy-topic-sitemap-gaps",
        "--require-strategy-intent-sitemap-gaps",
        "--require-strategy-query-intent-gaps",
    )

    plans = module.build_plan(args, _core_env())

    sitemap_command = next(plan.spec.command for plan in plans if plan.spec.id == "sitemap_analysis")
    assert "--require-strategy-topic-sitemap-gaps" in sitemap_command
    assert "--require-strategy-intent-sitemap-gaps" in sitemap_command
    assert "--require-strategy-query-intent-gaps" in sitemap_command


def test_strategy_run_id_is_forwarded_to_strategy_review_and_sitemap_gates():
    module = _load_script()
    args = _full_args(module, "--strategy-run-id", STRATEGY_RUN_OPENAI_ID)

    plans = module.build_plan(args, _core_env())

    strategy_command = next(plan.spec.command for plan in plans if plan.spec.id == "strategy_openai")
    review_command = next(plan.spec.command for plan in plans if plan.spec.id == "strategy_review")
    sitemap_command = next(plan.spec.command for plan in plans if plan.spec.id == "sitemap_analysis")
    assert "--strategy-run-id" in strategy_command
    assert strategy_command[strategy_command.index("--strategy-run-id") + 1] == STRATEGY_RUN_OPENAI_ID
    assert "--strategy-run-id" in review_command
    assert review_command[review_command.index("--strategy-run-id") + 1] == STRATEGY_RUN_OPENAI_ID
    assert "--strategy-run-id" in sitemap_command
    assert sitemap_command[sitemap_command.index("--strategy-run-id") + 1] == STRATEGY_RUN_OPENAI_ID


def test_sitemap_strategy_run_id_must_match_shared_strategy_run_id_for_launch_proof():
    module = _load_script()
    args = _full_args(
        module,
        "--strategy-run-id",
        STRATEGY_RUN_OPENAI_ID,
        "--sitemap-strategy-run-id",
        STRATEGY_RUN_SITEMAP_ID,
    )

    with pytest.raises(ValueError, match="must match --strategy-run-id"):
        module.validate_launch_inputs(args)


def test_rag_expected_actor_is_forwarded_to_provenance_gate():
    module = _load_script()
    args = _full_args(module, "--rag-expected-actor-user-id", "user-editor")

    plans = module.build_plan(args, _core_env())

    rag_command = next(plan.spec.command for plan in plans if plan.spec.id == "rag_provenance")
    assert "--expected-actor-user-id" in rag_command
    assert rag_command[rag_command.index("--expected-actor-user-id") + 1] == "user-editor"


def test_gap_collaboration_gate_uses_real_user_ids_and_assignment_notifications():
    module = _load_script()
    plans = module.build_plan(_full_args(module), _core_env())

    gap_command = next(plan.spec.command for plan in plans if plan.spec.id == "gap_collaboration")

    assert gap_command[gap_command.index("--gap-id") + 1] == GAP_ID
    assert gap_command[gap_command.index("--commenter-user-id") + 1] == "commenter-user"
    assert gap_command[gap_command.index("--mention-user-id") + 1] == "mention-user"
    assert "--verify-assignment-notifications" in gap_command


def test_only_gates_overrides_default_selection_and_rejects_unknown_gate():
    module = _load_script()
    args = _full_args(module, "--only-gates", "preflight,sitemap_analysis")

    plans = module.build_plan(args, _core_env())

    assert [plan.spec.id for plan in plans] == ["preflight", "sitemap_analysis"]

    with pytest.raises(ValueError, match="unknown gate id"):
        module.build_plan(_full_args(module, "--only-gates", "missing_gate"), _core_env())


def test_skipped_gates_require_a_reason_and_are_reported():
    module = _load_script()
    args = _full_args(
        module,
        "--skip-gates",
        "gap_collaboration",
        "--skip-reason",
        "gap_collaboration=no live collaboration gap seeded in this environment",
    )

    plans = module.build_plan(args, _core_env())
    skips = module.build_skips(args)

    assert "gap_collaboration" not in {plan.spec.id for plan in plans}
    assert [skip.spec.id for skip in skips] == ["gap_collaboration"]
    assert skips[0].reason == "no live collaboration gap seeded in this environment"
    report = module.gate_plan_report(plans, skips)
    assert report["skipped_gates"] == [
        {
            "id": "gap_collaboration",
            "description": module.all_gate_specs(args)["gap_collaboration"].description,
            "reason": "no live collaboration gap seeded in this environment",
        }
    ]

    with pytest.raises(ValueError, match="skip reason required"):
        module.build_plan(_full_args(module, "--skip-gates", "gap_collaboration"), _core_env())


def test_skip_only_plan_can_be_inventoried_but_not_executed(tmp_path, capsys):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    base_args = [
        "--only-gates",
        "gap_collaboration",
        "--skip-gates",
        "gap_collaboration",
        "--skip-reason",
        "gap_collaboration=no seeded collaboration gap in this environment",
    ]

    assert module.main([*base_args, "--allow-missing"]) == 0
    dry_run = capsys.readouterr()
    assert "Summary: 0 ready, 0 missing, 1 skipped, 1 selected" in dry_run.out
    assert "No selected gates will run." in dry_run.out
    assert "dry-run only; pass --execute to run these gates." in dry_run.out

    assert (
        module.main(
            [
                *base_args,
                "--execute",
                "--execution-report",
                str(report_path),
            ]
        )
        == 1
    )
    execute = capsys.readouterr()
    assert "Summary: 0 ready, 0 missing, 1 skipped, 1 selected" in execute.out
    assert "refusing to execute because no executable gates are selected" in execute.err
    assert not report_path.exists()


def test_allow_missing_does_not_relax_execute_prerequisites(monkeypatch, tmp_path, capsys):
    module = _load_script()
    report_path = tmp_path / "execution.json"

    def fake_build_env(args):
        return {}

    def fail_run(command, cwd, env, check):
        raise AssertionError("--allow-missing must not allow subprocess execution")

    monkeypatch.setattr(module, "build_env", fake_build_env)
    monkeypatch.setattr(module.subprocess, "run", fail_run)

    assert (
        module.main(
            [
                "--only-gates",
                "rag_provenance",
                "--base-url",
                "https://csip.launch.acme.com",
                "--project-id",
                PROJECT_ID,
                "--allow-missing",
                "--execute",
                "--execution-report",
                str(report_path),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    assert "Summary: 0 ready, 1 missing, 0 skipped, 1 selected" in captured.out
    assert "dry-run only; pass --execute" not in captured.out
    assert "refusing to execute gates with missing prerequisites" in captured.err
    assert "==> Running" not in captured.out
    assert not report_path.exists()


def test_skip_reasons_reject_malformed_stale_and_unselected_values():
    module = _load_script()

    with pytest.raises(ValueError, match="gate_id=reason"):
        module.build_plan(
            _full_args(
                module,
                "--skip-gates",
                "gap_collaboration",
                "--skip-reason",
                "gap_collaboration",
            ),
            _core_env(),
        )

    with pytest.raises(ValueError, match="not listed in --skip-gates"):
        module.build_plan(
            _full_args(module, "--skip-reason", "gap_collaboration=not part of this run"),
            _core_env(),
        )

    with pytest.raises(ValueError, match="not selected"):
        module.build_plan(
            _full_args(
                module,
                "--skip-gates",
                "billing_override",
                "--skip-reason",
                "billing_override=this deployment is not SaaS",
            ),
            _core_env(),
        )


def test_execute_plan_stops_on_first_failed_gate_and_writes_report(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _full_args(module, "--only-gates", "preflight,sitemap_analysis")
    plans = module.build_plan(args, _core_env())
    calls = []
    report_path = tmp_path / "execution.json"

    def fake_run(command, cwd, env, check):
        calls.append((command, cwd, env, check))
        return type("Result", (), {"returncode": 7 if len(calls) == 1 else 0})()

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.execute_plan(plans, _core_env(), report_path) == 7
    assert len(calls) == 1
    assert calls[0][0][1].endswith("preflight-deployment.py")
    captured = capsys.readouterr()
    assert "==> Running preflight" in captured.out
    assert "gate preflight failed with exit code 7" in captured.err
    assert (
        "Execution summary: 0 passed, 1 failed, 1 not run, "
        "0 skipped, 2 executable, 2 selected"
    ) in captured.err
    report = json.loads(report_path.read_text())
    assert report["summary"]["status"] == "failed"
    assert report["summary"]["passed_gates"] == 0
    assert report["summary"]["failed_gates"] == 1
    assert report["summary"]["not_run_gates"] == 1
    assert report["gates"][0]["id"] == "preflight"
    assert report["gates"][0]["status"] == "failed"
    assert report["gates"][0]["returncode"] == 7
    assert report["gates"][1]["id"] == "sitemap_analysis"
    assert report["gates"][1]["status"] == "not_run"
    launch_scope = {requirement["id"]: requirement for requirement in report["launch_scope"]}
    assert launch_scope["core_gate_set"]["status"] == "failed"
    assert launch_scope["pgvector"]["status"] == "failed"
    assert launch_scope["sitemap_strategy"]["status"] == "not_run"
    assert "ops-token" not in report_path.read_text()


def test_execute_plan_records_subprocess_start_failure(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _full_args(module, "--only-gates", "preflight,sitemap_analysis")
    plans = module.build_plan(args, _core_env())
    report_path = tmp_path / "execution.json"

    def fake_run(command, cwd, env, check):
        raise OSError("missing executable")

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.execute_plan(plans, _core_env(), report_path) == 127

    captured = capsys.readouterr()
    assert "==> Running preflight" in captured.out
    assert "gate preflight could not start" in captured.err
    assert (
        "Execution summary: 0 passed, 1 failed, 1 not run, "
        "0 skipped, 2 executable, 2 selected"
    ) in captured.err
    report = json.loads(report_path.read_text())
    assert report["summary"]["status"] == "failed"
    assert report["summary"]["passed_gates"] == 0
    assert report["summary"]["failed_gates"] == 1
    assert report["summary"]["not_run_gates"] == 1
    assert report["gates"][0]["id"] == "preflight"
    assert report["gates"][0]["status"] == "failed"
    assert report["gates"][0]["returncode"] == 127
    assert report["gates"][0]["error"] == "missing executable"
    assert report["gates"][1]["id"] == "sitemap_analysis"
    assert report["gates"][1]["status"] == "not_run"
    assert report["gates"][1]["error"] is None
    assert "ops-token" not in report_path.read_text()


def test_execute_plan_reports_success_summary_and_writes_report(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _full_args(module, "--only-gates", "preflight,runtime_readiness")
    plans = module.build_plan(args, _core_env())
    calls = []
    report_path = tmp_path / "execution.json"

    def fake_run(command, cwd, env, check):
        calls.append((command, cwd, env, check))
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.execute_plan(plans, _core_env(), report_path) == 0
    assert len(calls) == 2
    output = capsys.readouterr().out
    assert "gate preflight passed in" in output
    assert "gate runtime_readiness passed in" in output
    assert (
        "Execution summary: 2 passed, 0 failed, 0 not run, "
        "0 skipped, 2 executable, 2 selected"
    ) in output
    report = json.loads(report_path.read_text())
    assert report["report_schema_version"] == module.EXECUTION_REPORT_SCHEMA_VERSION
    assert report["runner"] == _execution_report_metadata(module)["runner"]
    assert report["summary"]["status"] == "passed"
    assert report["summary"]["passed_gates"] == 2
    assert report["summary"]["failed_gates"] == 0
    assert report["summary"]["not_run_gates"] == 0
    assert report["summary"]["core_launch_status"] == "not_selected"
    assert report["summary"]["core_launch_passed"] is False
    assert [gate["status"] for gate in report["gates"]] == ["passed", "passed"]
    assert all(gate["returncode"] == 0 for gate in report["gates"])
    assert all(isinstance(gate["elapsed_seconds"], float) for gate in report["gates"])
    launch_scope = {requirement["id"]: requirement for requirement in report["launch_scope"]}
    assert launch_scope["core_gate_set"]["status"] == "not_selected"
    assert launch_scope["pgvector"]["status"] == "not_selected"
    assert any(
        gate["id"] == "runtime_readiness" and gate["status"] == "passed"
        for gate in launch_scope["pgvector"]["gates"]
    )
    assert report["optional_billing"]["status"] == "excluded_optional"
    assert "ops-token" not in report_path.read_text()


def test_execute_plan_can_require_core_launch_for_partial_success(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _full_args(module, "--only-gates", "preflight,runtime_readiness")
    plans = module.build_plan(args, _core_env())
    report_path = tmp_path / "execution.json"

    def fake_run(command, cwd, env, check):
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.execute_plan(plans, _core_env(), report_path, require_core_launch=True) == 1

    captured = capsys.readouterr()
    assert "core launch requirement failed: core_launch_status=not_selected" in captured.err
    report = json.loads(report_path.read_text())
    assert report["summary"]["status"] == "core_launch_incomplete"
    assert report["summary"]["passed_gates"] == 2
    assert report["summary"]["core_launch_status"] == "not_selected"
    assert report["summary"]["core_launch_passed"] is False
    assert "ops-token" not in report_path.read_text()


def test_execute_report_marks_core_launch_scope_passed_when_all_core_gates_pass(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    report_path = tmp_path / "execution.json"
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)

    def fake_run(command, cwd, env, check):
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert (
        module.execute_plan(
            plans,
            _core_env(),
            report_path,
            require_core_launch=True,
            plan_artifact=plan_artifact,
        )
        == 0
    )

    capsys.readouterr()
    report = json.loads(report_path.read_text())
    assert report["summary"]["status"] == "passed"
    assert report["summary"]["passed_gates"] == len(module.CORE_GATE_IDS)
    assert report["summary"]["core_launch_status"] == "passed"
    assert report["summary"]["core_launch_passed"] is True
    assert {requirement["id"]: requirement["status"] for requirement in report["launch_scope"]} == {
        "core_gate_set": "passed",
        "pgvector": "passed",
        "gpt_first_strategy": "passed",
        "rag_provenance": "passed",
        "collaboration": "passed",
        "sitemap_strategy": "passed",
    }
    assert report["optional_billing"]["status"] == "excluded_optional"
    assert "ops-token" not in report_path.read_text()


def test_verify_execution_report_accepts_core_launch_passed(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _execution_args(module)
    plans = module.build_plan(args, _core_env())
    report_path = tmp_path / "execution.json"
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)

    def fake_run(command, cwd, env, check):
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert (
        module.execute_plan(
            plans,
            _core_env(),
            report_path,
            require_core_launch=True,
            plan_artifact=plan_artifact,
        )
        == 0
    )
    capsys.readouterr()

    assert module.verify_execution_report(report_path) == 0
    captured = capsys.readouterr()
    assert "execution report verified: core_launch_passed=true" in captured.out


def test_verify_execution_report_accepts_verified_plan_manifest_metadata(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _execution_args(module)
    plans = module.build_plan(args, _core_env())
    _write_gate_env_defaults(tmp_path / "production-gate.env")
    module.write_artifacts(tmp_path, plans, [], args)
    plan_report = _read_plan_report(tmp_path / "production-gate-plan.json")
    plan_artifact, error_message, status_code = module.verified_plan_artifact(
        tmp_path / "production-gate-plan.json",
        plan_report,
    )
    report_path = tmp_path / "execution.json"
    report_path.write_text(
        json.dumps(_valid_core_execution_report_from_plan(module, plan_report, plan_artifact=plan_artifact)) + "\n"
    )

    assert error_message is None
    assert status_code == 0
    assert module.verify_execution_report(report_path) == 0

    captured = capsys.readouterr()
    assert "execution report verified: core_launch_passed=true" in captured.out


def test_verify_execution_report_rejects_secret_values_in_execution_report(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    _write_gate_env_defaults(tmp_path / "production-gate.env")
    module.write_artifacts(tmp_path, plans, [], args)
    plan_report = _read_plan_report(tmp_path / "production-gate-plan.json")
    plan_artifact, error_message, status_code = module.verified_plan_artifact(
        tmp_path / "production-gate-plan.json",
        plan_report,
    )
    assert error_message is None
    assert status_code == 0
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report_from_plan(module, plan_report, plan_artifact=plan_artifact)
    report["operator_note"] = ("CLERK_SECRET_KEY=sk_test_" + "0" * 24)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "execution report contains secret-like value" in captured.err
    assert ("sk_test_" + "0" * 24) not in captured.err


def test_verify_execution_report_accepts_core_launch_with_optional_saas_skip(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _execution_args(
        module,
        "--include-saas",
        "--skip-gates",
        "billing_override",
        "--skip-reason",
        "billing_override=deferred until core production gates pass",
    )
    plans = module.build_plan(args, _core_env())
    skips = module.build_skips(args)
    report_path = tmp_path / "execution.json"
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans, skips)

    def fake_run(command, cwd, env, check):
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert (
        module.execute_plan(
            plans,
            _core_env(),
            report_path,
            skips,
            require_core_launch=True,
            plan_artifact=plan_artifact,
        )
        == 0
    )
    capsys.readouterr()

    report = json.loads(report_path.read_text())
    assert report["summary"]["status"] == "passed_with_skips"
    assert report["summary"]["core_launch_passed"] is True
    assert report["optional_billing"]["status"] == "deferred"
    assert module.verify_execution_report(report_path) == 0
    captured = capsys.readouterr()
    assert "execution report verified: core_launch_passed=true" in captured.out


def test_verify_execution_report_rejects_partial_passed_report(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _full_args(module, "--only-gates", "preflight,runtime_readiness")
    plans = module.build_plan(args, _core_env())
    report_path = tmp_path / "execution.json"
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)

    def fake_run(command, cwd, env, check):
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.execute_plan(plans, _core_env(), report_path, plan_artifact=plan_artifact) == 0
    capsys.readouterr()

    assert module.verify_execution_report(report_path) == 1
    captured = capsys.readouterr()
    assert "execution report verification failed:" in captured.err
    assert "summary.core_launch_passed is not true" in captured.err


def test_verify_execution_report_rejects_report_missing_gate_and_scope_rows(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report_path.write_text(
        json.dumps(
            {
                **_execution_report_metadata(module),
                "summary": {
                    "status": "passed",
                    "core_launch_status": "passed",
                    "core_launch_passed": True,
                },
                "launch_scope": [
                    {
                        "id": "core_gate_set",
                        "status": "passed",
                        "gates": [{"id": gate_id, "status": "passed"} for gate_id in module.CORE_GATE_IDS],
                    }
                ],
            }
        )
        + "\n"
    )

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "gates list missing" in captured.err
    assert "pgvector launch_scope row missing" in captured.err


def test_verify_execution_report_rejects_missing_runner_metadata(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report_path.write_text(
        json.dumps(
            {
                "summary": {
                    "status": "passed",
                    "core_launch_status": "passed",
                    "core_launch_passed": True,
                },
                "gates": [
                    {"id": gate_id, "status": "passed", "returncode": 0}
                    for gate_id in module.CORE_GATE_IDS
                ],
                "launch_scope": [
                    {
                        "id": requirement["id"],
                        "status": "passed",
                        "gates": [{"id": gate_id, "status": "passed"} for gate_id in requirement["gate_ids"]],
                    }
                    for requirement in module.LAUNCH_SCOPE_REQUIREMENTS
                ],
            }
        )
        + "\n"
    )

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "report_schema_version is None" in captured.err
    assert "runner object missing" in captured.err


def test_verify_execution_report_rejects_missing_verified_plan_artifact(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    report.pop("plan_artifact")
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "plan_artifact object missing" in captured.err
    assert "plan_artifact.path is missing" in captured.err
    assert "plan_artifact.sha256 is missing or invalid" in captured.err
    assert "plan_artifact.archive_filename is missing or invalid" in captured.err


def test_verify_execution_report_rejects_malformed_verified_plan_artifact(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    report["plan_artifact"] = {"path": "", "sha256": "not-a-sha", "archive_filename": "../plan.json"}
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "plan_artifact.path is missing" in captured.err
    assert "plan_artifact.sha256 is missing or invalid" in captured.err
    assert "plan_artifact.archive_filename is missing or invalid" in captured.err


def test_verify_execution_report_rejects_verified_plan_archive_filename_drift(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)
    plan_artifact["archive_filename"] = "renamed-production-gate-plan.json"
    report_path = tmp_path / "execution.json"
    report_path.write_text(json.dumps(_valid_core_execution_report(module, plan_artifact=plan_artifact)) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "plan_artifact.archive_filename does not match plan_artifact.path basename" in captured.err


def test_verify_execution_report_rejects_unreadable_verified_plan_artifact(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    missing_plan = tmp_path / "missing-production-gate-plan.json"
    report = _valid_core_execution_report(
        module,
        plan_artifact={
            "path": str(missing_plan),
            "sha256": "a" * 64,
            "archive_filename": missing_plan.name,
        },
    )
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "plan_artifact.path could not be read" in captured.err


def test_verify_execution_report_accepts_archived_verified_plan_next_to_report(capsys, tmp_path):
    module = _load_script()
    original_dir = tmp_path / "original"
    archive_dir = tmp_path / "archive"
    original_dir.mkdir()
    archive_dir.mkdir()
    args = _execution_args(module)
    plans = module.build_plan(args, _core_env())
    plan_artifact = _write_plan_artifact_metadata(module, original_dir, args, plans)
    for filename in (*module.NO_SECRET_ARTIFACT_FILENAMES, "production-gate-manifest.json"):
        original_path = original_dir / filename
        archived_path = archive_dir / filename
        archived_path.write_text(original_path.read_text(encoding="utf-8"), encoding="utf-8")
        original_path.unlink()
    report_path = archive_dir / "production-gate-execution.json"
    report_path.write_text(
        json.dumps(_valid_core_execution_report(module, plan_artifact=plan_artifact)) + "\n",
        encoding="utf-8",
    )

    assert module.verify_execution_report(report_path) == 0

    captured = capsys.readouterr()
    assert "execution report verified: core_launch_passed=true" in captured.out


def test_verify_execution_report_rejects_verified_plan_artifact_sha_drift(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)
    plan_artifact["sha256"] = "0" * 64
    report_path = tmp_path / "execution.json"
    report_path.write_text(json.dumps(_valid_core_execution_report(module, plan_artifact=plan_artifact)) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "plan_artifact.sha256 does not match referenced plan file" in captured.err


def test_verify_execution_report_rejects_verified_plan_manifest_sha_drift(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    _write_gate_env_defaults(tmp_path / "production-gate.env")
    module.write_artifacts(tmp_path, plans, [], args)
    plan_report = _read_plan_report(tmp_path / "production-gate-plan.json")
    plan_artifact, error_message, status_code = module.verified_plan_artifact(
        tmp_path / "production-gate-plan.json",
        plan_report,
    )
    assert error_message is None
    assert status_code == 0
    (tmp_path / "production-gate-manifest.json").write_text("{}\n", encoding="utf-8")
    report_path = tmp_path / "execution.json"
    report_path.write_text(
        json.dumps(_valid_core_execution_report_from_plan(module, plan_report, plan_artifact=plan_artifact)) + "\n"
    )

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "plan_artifact.artifact_manifest.sha256 does not match referenced manifest file" in captured.err


def test_verify_execution_report_rejects_verified_plan_manifest_metadata_drift(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    _write_gate_env_defaults(tmp_path / "production-gate.env")
    module.write_artifacts(tmp_path, plans, [], args)
    plan_report = _read_plan_report(tmp_path / "production-gate-plan.json")
    plan_artifact, error_message, status_code = module.verified_plan_artifact(
        tmp_path / "production-gate-plan.json",
        plan_report,
    )
    assert error_message is None
    assert status_code == 0
    manifest_path = tmp_path / "production-gate-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["summary"]["core_launch_ready"] = False
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    plan_artifact["artifact_manifest"]["sha256"] = module._file_sha256(manifest_path)
    report_path = tmp_path / "execution.json"
    report_path.write_text(
        json.dumps(_valid_core_execution_report_from_plan(module, plan_report, plan_artifact=plan_artifact)) + "\n"
    )

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "plan_artifact.artifact_manifest summary does not match verified plan" in captured.err


def test_verify_execution_report_rejects_secret_values_in_verified_manifest(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    _write_gate_env_defaults(tmp_path / "production-gate.env")
    module.write_artifacts(tmp_path, plans, [], args)
    plan_report = _read_plan_report(tmp_path / "production-gate-plan.json")
    plan_artifact, error_message, status_code = module.verified_plan_artifact(
        tmp_path / "production-gate-plan.json",
        plan_report,
    )
    assert error_message is None
    assert status_code == 0
    manifest_path = tmp_path / "production-gate-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["operator_note"] = ("sk_live_" + "0" * 24)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    plan_artifact["artifact_manifest"]["sha256"] = module._file_sha256(manifest_path)
    report_path = tmp_path / "execution.json"
    report_path.write_text(
        json.dumps(_valid_core_execution_report_from_plan(module, plan_report, plan_artifact=plan_artifact)) + "\n",
        encoding="utf-8",
    )

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "release-safe artifact production-gate-manifest.json contains secret-like value" in captured.err
    assert ("sk_live_" + "0" * 24) not in captured.err


def test_verify_execution_report_rejects_secret_values_in_archived_manifest_payload(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    _write_gate_env_defaults(tmp_path / "production-gate.env")
    module.write_artifacts(tmp_path, plans, [], args)
    plan_report = _read_plan_report(tmp_path / "production-gate-plan.json")
    plan_artifact, error_message, status_code = module.verified_plan_artifact(
        tmp_path / "production-gate-plan.json",
        plan_report,
    )
    assert error_message is None
    assert status_code == 0
    runbook_path = tmp_path / "production-gate-runbook.md"
    runbook_path.write_text(
        runbook_path.read_text(encoding="utf-8") + "\nCSIP_API_TOKEN=ops-token\n",
        encoding="utf-8",
    )
    _rehash_manifest_artifact(module, tmp_path, "production-gate-runbook.md")
    manifest_path = tmp_path / "production-gate-manifest.json"
    plan_artifact["artifact_manifest"]["sha256"] = module._file_sha256(manifest_path)
    report_path = tmp_path / "execution.json"
    report_path.write_text(
        json.dumps(_valid_core_execution_report_from_plan(module, plan_report, plan_artifact=plan_artifact)) + "\n",
        encoding="utf-8",
    )

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "release-safe artifact production-gate-runbook.md contains secret-like value" in captured.err
    assert "ops-token" not in captured.err


def test_verify_execution_report_rejects_missing_manifest_payload_artifact(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)
    (tmp_path / "production-gate-runbook.md").unlink()
    report_path = tmp_path / "execution.json"
    report_path.write_text(json.dumps(_valid_core_execution_report(module, plan_artifact=plan_artifact)) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "plan_artifact.artifact_manifest artifact production-gate-runbook.md could not be read"
        in captured.err
    )


def test_verify_execution_report_rejects_manifest_payload_hash_drift(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)
    (tmp_path / "production-gate-commands.txt").write_text("tampered\n", encoding="utf-8")
    report_path = tmp_path / "execution.json"
    report_path.write_text(json.dumps(_valid_core_execution_report(module, plan_artifact=plan_artifact)) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "plan_artifact.artifact_manifest artifact production-gate-commands.txt sha256 does not match"
        in captured.err
    )


def test_verify_execution_report_rejects_command_drift_from_verified_plan_artifact(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)
    report = _valid_core_execution_report(module, plan_artifact=plan_artifact)
    gates = {gate["id"]: gate for gate in report["gates"]}
    gates["strategy_openai"]["command"] = [
        *gates["strategy_openai"]["command"],
        "--strategy-run-id",
        "different-run",
    ]
    report_path = tmp_path / "execution.json"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "execution gate strategy_openai command does not match verified plan artifact" in captured.err


def test_verify_execution_report_rejects_runner_drift_from_verified_plan_artifact(capsys, tmp_path):
    module = _load_script()
    args = _full_args(module)
    plans = module.build_plan(args, _core_env())
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)
    report = _valid_core_execution_report(module, plan_artifact=plan_artifact)
    report["runner"] = {
        **report["runner"],
        "backend_profile": "managed-backend",
    }
    report_path = tmp_path / "execution.json"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "execution report runner does not match verified plan artifact" in captured.err


def test_verify_execution_report_rejects_stale_runner_metadata(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    metadata = _execution_report_metadata(module)
    metadata["report_schema_version"] = module.EXECUTION_REPORT_SCHEMA_VERSION + 1
    metadata["runner"] = {
        **metadata["runner"],
        "script": "scripts/old-production-gates.py",
        "source_sha256": "0" * 64,
        "backend_profile": "local",
        "launch_backend_profiles": ["local"],
        "core_gate_ids": list(module.CORE_GATE_IDS[:-1]),
        "optional_gate_ids": ["billing_override"],
        "launch_scope_requirement_ids": ["core_gate_set"],
        "source_files": metadata["runner"]["source_files"][:-1],
    }
    report_path.write_text(
        json.dumps(
            {
                **metadata,
                "summary": {
                    "status": "passed",
                    "core_launch_status": "passed",
                    "core_launch_passed": True,
                },
                "gates": [
                    {"id": gate_id, "status": "passed", "returncode": 0}
                    for gate_id in module.CORE_GATE_IDS
                ],
                "launch_scope": [
                    {
                        "id": requirement["id"],
                        "status": "passed",
                        "gates": [{"id": gate_id, "status": "passed"} for gate_id in requirement["gate_ids"]],
                    }
                    for requirement in module.LAUNCH_SCOPE_REQUIREMENTS
                ],
            }
        )
        + "\n"
    )

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert f"report_schema_version is {module.EXECUTION_REPORT_SCHEMA_VERSION + 1}" in captured.err
    assert "runner.script is 'scripts/old-production-gates.py'" in captured.err
    assert "runner.source_sha256 does not match current runner source" in captured.err
    assert "runner.backend_profile is 'local', expected one of 'hetzner', 'managed-backend'" in captured.err
    assert "runner.launch_backend_profiles does not match current launch backend profiles" in captured.err
    assert "runner.core_gate_ids does not match current core gate set" in captured.err
    assert "runner.optional_gate_ids does not match current optional gate set" in captured.err
    assert "runner.launch_scope_requirement_ids does not match current launch scope" in captured.err
    assert "runner.source_files does not match current production gate source files" in captured.err


def test_verify_execution_report_rejects_legacy_schema_without_backend_profile(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    report["report_schema_version"] = module.EXECUTION_REPORT_SCHEMA_VERSION - 1
    report["runner"].pop("backend_profile")
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert f"report_schema_version is {module.EXECUTION_REPORT_SCHEMA_VERSION - 1}" in captured.err
    assert "runner.backend_profile is None, expected one of 'hetzner', 'managed-backend'" in captured.err


def test_verify_execution_report_rejects_incomplete_execution_evidence(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    report.pop("started_at")
    report.pop("optional_billing")
    report["summary"]["skipped_gates"] = 1
    report["gates"][0].pop("command")
    report["gates"][1]["elapsed_seconds"] = None
    report["gates"][2]["error"] = "masked failure"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "started_at timestamp missing" in captured.err
    assert "optional_billing object missing" in captured.err
    assert "summary.skipped_gates is 1, expected 0" in captured.err
    assert "top-level core gate preflight command is missing or invalid" in captured.err
    assert "top-level core gate runtime_readiness elapsed_seconds is None" in captured.err
    assert "top-level core gate rag_provenance error is 'masked failure'" in captured.err


def test_verify_execution_report_rejects_invalid_execution_timestamps(capsys, tmp_path):
    module = _load_script()
    malformed_report_path = tmp_path / "malformed-execution.json"
    malformed_report = _valid_core_execution_report(module)
    malformed_report["started_at"] = "not-a-timestamp"
    malformed_report["updated_at"] = "2035-01-01T00:00:00+00:00"
    malformed_report_path.write_text(json.dumps(malformed_report) + "\n")

    assert module.verify_execution_report(malformed_report_path) == 1

    captured = capsys.readouterr()
    assert "started_at timestamp is not valid ISO-8601: 'not-a-timestamp'" in captured.err
    assert "updated_at timestamp is more than 1 day in the future" in captured.err

    naive_report_path = tmp_path / "naive-execution.json"
    naive_report = _valid_core_execution_report(module)
    naive_report["started_at"] = "2026-06-08T00:00:00"
    naive_report_path.write_text(json.dumps(naive_report) + "\n")

    assert module.verify_execution_report(naive_report_path) == 1

    captured = capsys.readouterr()
    assert "started_at timestamp must include timezone offset" in captured.err

    inverted_report_path = tmp_path / "inverted-execution.json"
    inverted_report = _valid_core_execution_report(module)
    inverted_report["started_at"] = "2026-06-08T00:02:00+00:00"
    inverted_report["updated_at"] = "2026-06-08T00:01:00+00:00"
    inverted_report_path.write_text(json.dumps(inverted_report) + "\n")

    assert module.verify_execution_report(inverted_report_path) == 1

    captured = capsys.readouterr()
    assert "updated_at timestamp is before started_at" in captured.err


def test_verify_execution_report_rejects_elapsed_timestamp_drift(capsys, tmp_path):
    module = _load_script()
    excessive_total_path = tmp_path / "excessive-total.json"
    excessive_total_report = _valid_core_execution_report(module)
    excessive_total_report["summary"]["total_elapsed_seconds"] = 30.0
    excessive_total_path.write_text(json.dumps(excessive_total_report) + "\n")

    assert module.verify_execution_report(excessive_total_path) == 1

    captured = capsys.readouterr()
    assert (
        "summary.total_elapsed_seconds exceeds report timestamp span by more than 5s"
        in captured.err
    )

    excessive_wall_path = tmp_path / "excessive-wall.json"
    excessive_wall_report = _valid_core_execution_report(module)
    excessive_wall_report["updated_at"] = "2026-06-08T00:01:00+00:00"
    excessive_wall_path.write_text(json.dumps(excessive_wall_report) + "\n")

    assert module.verify_execution_report(excessive_wall_path) == 1

    captured = capsys.readouterr()
    assert (
        "report timestamp span exceeds summary.total_elapsed_seconds by more than 5s"
        in captured.err
    )


def test_verify_execution_report_rejects_hidden_optional_failures_and_count_drift(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    report["gates"].append(
        {
            "id": "load_ingest",
            "description": "load test evidence",
            "command": ["/usr/bin/python3", "scripts/load-test-ingest.py"],
            "status": "failed",
            "returncode": 9,
            "elapsed_seconds": 0.2,
            "error": None,
        }
    )
    report["optional_billing"]["status"] = "passed"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "summary.selected_gates is 10, expected 11" in captured.err
    assert "summary.executable_gates is 10, expected 11" in captured.err
    assert "summary.failed_gates is 0, expected 1" in captured.err
    assert "top-level gate(s) failed: load_ingest" in captured.err
    assert "optional_billing.status must be 'excluded_optional' when billing_override is not selected" in captured.err


def test_verify_execution_report_rejects_passed_optional_gate_with_failure_metadata(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _full_args(module, "--include-saas")
    env = {**_core_env(), **_stripe_preflight_env()}
    plans = module.build_plan(args, env)
    assert all(plan.ready for plan in plans)
    report_path = tmp_path / "execution.json"
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)

    def fake_run(command, cwd, env, check):
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    assert (
        module.execute_plan(
            plans,
            env,
            report_path,
            require_core_launch=True,
            plan_artifact=plan_artifact,
        )
        == 0
    )
    capsys.readouterr()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    billing_gate = next(gate for gate in report["gates"] if gate["id"] == "billing_override")
    billing_gate["returncode"] = 9
    billing_gate["elapsed_seconds"] = None
    billing_gate["error"] = "masked optional failure"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "top-level passed gate billing_override returncode is 9" in captured.err
    assert "top-level passed gate billing_override elapsed_seconds is None" in captured.err
    assert "top-level passed gate billing_override error is 'masked optional failure'" in captured.err


def test_verify_execution_report_rejects_launch_scope_drift_from_top_level_gates(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    pgvector_scope = next(row for row in report["launch_scope"] if row["id"] == "pgvector")
    runtime_gate = next(gate for gate in pgvector_scope["gates"] if gate["id"] == "runtime_readiness")
    runtime_gate["returncode"] = 99
    runtime_gate["elapsed_seconds"] = 9.9
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "pgvector gate runtime_readiness returncode 99 does not match top-level 0" in captured.err
    assert "pgvector gate runtime_readiness elapsed_seconds 9.9 does not match top-level 0.1" in captured.err


def test_verify_execution_report_rejects_core_gate_command_script_drift(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    strategy_gate = next(gate for gate in report["gates"] if gate["id"] == "strategy_openai")
    strategy_gate["command"][1] = "scripts/smoke-test-strategy-review.py"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "top-level core gate strategy_openai command script is "
        "'smoke-test-strategy-review.py', expected 'smoke-test-strategy.py'"
    ) in captured.err


def test_verify_execution_report_rejects_local_backend_profile_as_launch_evidence(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    preflight_gate = next(gate for gate in report["gates"] if gate["id"] == "preflight")
    preflight_command = preflight_gate["command"]
    preflight_command[preflight_command.index("--profile") + 1] = "local"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "top-level core gate preflight command flag --profile is 'local', "
        "expected one of 'hetzner', 'managed-backend'"
    ) in captured.err


def test_verify_execution_report_rejects_runner_backend_profile_drift(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    report["runner"]["backend_profile"] = "managed-backend"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "runner.backend_profile 'managed-backend' does not match "
        "preflight command --profile 'hetzner'"
    ) in captured.err


def test_verify_execution_report_rejects_core_gate_command_flag_drift(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    gates = {gate["id"]: gate for gate in report["gates"]}

    preflight_command = gates["preflight"]["command"]
    preflight_command[preflight_command.index("--profile") + 1] = "development"
    preflight_command.remove("--require-gpt-first")

    rag_command = gates["rag_provenance"]["command"]
    rag_command[rag_command.index("--expected-actor-user-id") + 1] = ""

    strategy_command = gates["strategy_openai"]["command"]
    strategy_command[strategy_command.index("--expect-provider") + 1] = "anthropic"
    strategy_command.remove("--require-competitive-sitemap-evidence")
    strategy_command.remove("competitor_sitemap")

    review_command = gates["strategy_review"]["command"]
    review_command[review_command.index("--initiator-user-id") + 1] = ""
    review_command.remove("--expect-notifications")

    membership_command = gates["project_membership"]["command"]
    membership_command[membership_command.index("--viewer-user-id") + 1] = ""

    gap_command = gates["gap_collaboration"]["command"]
    gap_command.remove("--verify-assignment-notifications")

    sitemap_command = gates["sitemap_analysis"]["command"]
    sitemap_command.remove("--require-strategy-sitemap-source-ledger")

    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "top-level core gate preflight command flag --profile is 'development', "
        "expected one of 'hetzner', 'managed-backend'"
    ) in captured.err
    assert "top-level core gate preflight command flag --require-gpt-first is missing" in captured.err
    assert (
        "top-level core gate rag_provenance command flag --expected-actor-user-id "
        "is missing or has empty value"
    ) in captured.err
    assert (
        "top-level core gate strategy_openai command flag --expect-provider is "
        "'anthropic', expected 'openai'"
    ) in captured.err
    assert (
        "top-level core gate strategy_openai command flag "
        "--require-competitive-sitemap-evidence is missing"
    ) in captured.err
    assert (
        "top-level core gate strategy_openai command flag --require-input-context "
        "missing value(s): competitor_sitemap"
    ) in captured.err
    assert (
        "top-level core gate strategy_review command flag --initiator-user-id "
        "is missing or has empty value"
    ) in captured.err
    assert (
        "top-level core gate strategy_review command flag "
        "--expect-notifications is missing"
    ) in captured.err
    assert (
        "top-level core gate project_membership command flag --viewer-user-id "
        "is missing or has empty value"
    ) in captured.err
    assert (
        "top-level core gate gap_collaboration command flag "
        "--verify-assignment-notifications is missing"
    ) in captured.err
    assert (
        "top-level core gate sitemap_analysis command flag "
        "--require-strategy-sitemap-source-ledger is missing"
    ) in captured.err


def test_verify_execution_report_rejects_synthetic_smoke_user_ids(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    gates = {gate["id"]: gate for gate in report["gates"]}

    rag_command = gates["rag_provenance"]["command"]
    rag_command[rag_command.index("--expected-actor-user-id") + 1] = "user_rag_smoke"

    membership_command = gates["project_membership"]["command"]
    membership_command[membership_command.index("--viewer-user-id") + 1] = "placeholder-viewer-user"

    gap_command = gates["gap_collaboration"]["command"]
    gap_command[gap_command.index("--commenter-user-id") + 1] = "synthetic-commenter-user"

    review_command = gates["strategy_review"]["command"]
    review_command[review_command.index("--expected-reviewer-user-id") + 1] = "user_strategy_reviewer_smoke"
    review_command[review_command.index("--initiator-user-id") + 1] = "placeholder-initiator-user"

    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    for gate_id, flag in (
        ("rag_provenance", "--expected-actor-user-id"),
        ("project_membership", "--viewer-user-id"),
        ("gap_collaboration", "--commenter-user-id"),
        ("strategy_review", "--expected-reviewer-user-id"),
        ("strategy_review", "--initiator-user-id"),
    ):
        assert (
            f"top-level core gate {gate_id} command flag {flag} uses a synthetic or placeholder user ID"
            in captured.err
        )


def test_verify_execution_report_rejects_synthetic_launch_targets(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    gates = {gate["id"]: gate for gate in report["gates"]}

    readiness_command = gates["runtime_readiness"]["command"]
    readiness_command[readiness_command.index("--base-url") + 1] = "https://csip.launch.acme.com"

    rag_command = gates["rag_provenance"]["command"]
    rag_command[rag_command.index("--project-id") + 1] = PROJECT_ID

    gap_command = gates["gap_collaboration"]["command"]
    gap_command[gap_command.index("--gap-id") + 1] = GAP_ID

    sitemap_command = gates["sitemap_analysis"]["command"]
    sitemap_command[sitemap_command.index("--domain-id") + 1] = DOMAIN_ID
    sitemap_command[sitemap_command.index("--competitor-id") + 1] = COMPETITOR_ID

    strategy_command = gates["strategy_openai"]["command"]
    strategy_command[strategy_command.index("--strategy-run-id") + 1] = STRATEGY_RUN_OPENAI_ID

    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "top-level core gate runtime_readiness command flag --base-url "
        "uses a synthetic launch base URL"
    ) in captured.err
    for gate_id, flag in (
        ("rag_provenance", "--project-id"),
        ("gap_collaboration", "--gap-id"),
        ("sitemap_analysis", "--domain-id"),
        ("sitemap_analysis", "--competitor-id"),
        ("strategy_openai", "--strategy-run-id"),
    ):
        assert f"top-level core gate {gate_id} command flag {flag} uses a synthetic launch UUID" in captured.err


def test_verify_execution_report_rejects_core_gate_forbidden_flags(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    gates = {gate["id"]: gate for gate in report["gates"]}
    gates["rag_provenance"]["command"].append("--skip-audit-event-check")
    gates["rag_provenance"]["command"].extend(["--min-vector-score", "0"])
    gates["document_integrity"]["command"].append("--cleanup-storage-orphans")
    gates["strategy_openai"]["command"].append("--skip-llm-attempt-check")
    gates["strategy_review"]["command"].append("--keep-status")
    gates["retention_cleanup"]["command"].append("--allow-existing-storage-orphans")
    gates["project_membership"]["command"].append("--skip-ready")
    gates["gap_collaboration"]["command"].append("--skip-audit-event-check")
    gates["sitemap_analysis"]["command"].append("--skip-competitor")
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    for gate_id, flag in (
        ("rag_provenance", "--skip-audit-event-check"),
        ("rag_provenance", "--min-vector-score"),
        ("document_integrity", "--cleanup-storage-orphans"),
        ("strategy_openai", "--skip-llm-attempt-check"),
        ("strategy_review", "--keep-status"),
        ("retention_cleanup", "--allow-existing-storage-orphans"),
        ("project_membership", "--skip-ready"),
        ("gap_collaboration", "--skip-audit-event-check"),
        ("sitemap_analysis", "--skip-competitor"),
    ):
        assert f"top-level core gate {gate_id} command flag {flag} is forbidden" in captured.err


def test_verify_execution_report_rejects_unsafe_launch_base_urls(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    gates = {gate["id"]: gate for gate in report["gates"]}

    readiness_command = gates["runtime_readiness"]["command"]
    readiness_command[readiness_command.index("--base-url") + 1] = "http://csip.launch.acme.com"

    rag_command = gates["rag_provenance"]["command"]
    rag_command[rag_command.index("--base-url") + 1] = "https://localhost:8001"

    strategy_command = gates["strategy_openai"]["command"]
    strategy_command[strategy_command.index("--base-url") + 1] = "https://csip.launch.acme.com/api"

    sitemap_command = gates["sitemap_analysis"]["command"]
    sitemap_command[sitemap_command.index("--base-url") + 1] = "https://user:pass@csip.launch.acme.com"

    document_command = gates["document_integrity"]["command"]
    document_command[document_command.index("--base-url") + 1] = "https://api.example.com"

    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "top-level core gate runtime_readiness command flag --base-url must be an https origin"
        in captured.err
    )
    assert (
        "top-level core gate rag_provenance command flag --base-url must not use localhost or loopback"
        in captured.err
    )
    assert (
        "top-level core gate strategy_openai command flag --base-url must be an origin without a path"
        in captured.err
    )
    assert (
        "top-level core gate sitemap_analysis command flag --base-url must not include credentials"
        in captured.err
    )
    assert (
        "top-level core gate document_integrity command flag --base-url must not use reserved or documentation example hosts"
        in captured.err
    )


def test_verify_execution_report_rejects_mixed_core_gate_base_url_origins(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    gates = {gate["id"]: gate for gate in report["gates"]}
    sitemap_command = gates["sitemap_analysis"]["command"]
    sitemap_command[sitemap_command.index("--base-url") + 1] = EXECUTION_OTHER_BASE_URL
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "core gate command --base-url values do not all target the same origin; "
        f"expected '{EXECUTION_BASE_URL}', mismatched sitemap_analysis={EXECUTION_OTHER_BASE_URL}"
    ) in captured.err


def test_verify_execution_report_rejects_mixed_core_gate_project_ids(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    gates = {gate["id"]: gate for gate in report["gates"]}
    sitemap_command = gates["sitemap_analysis"]["command"]
    sitemap_command[sitemap_command.index("--project-id") + 1] = EXECUTION_PROJECT_2_ID
    gap_command = gates["gap_collaboration"]["command"]
    gap_command[gap_command.index("--project-id") + 1] = "project bad"
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "top-level core gate gap_collaboration command flag --project-id "
        "contains whitespace or control characters"
    ) in captured.err
    assert (
        "core gate command --project-id values do not all target the same project; "
        f"expected '{EXECUTION_PROJECT_ID}', mismatched sitemap_analysis={EXECUTION_PROJECT_2_ID}"
    ) in captured.err


def test_verify_execution_report_rejects_non_uuid_core_launch_ids(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    gates = {gate["id"]: gate for gate in report["gates"]}
    gap_command = gates["gap_collaboration"]["command"]
    gap_command[gap_command.index("--gap-id") + 1] = "gap-placeholder"
    sitemap_command = gates["sitemap_analysis"]["command"]
    sitemap_command[sitemap_command.index("--domain-id") + 1] = "domain-placeholder"
    sitemap_command[sitemap_command.index("--competitor-id") + 1] = "competitor-placeholder"
    _set_flag_value(gates["strategy_openai"]["command"], "--strategy-run-id", "strategy-placeholder")
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    for gate_id, flag in (
        ("gap_collaboration", "--gap-id"),
        ("sitemap_analysis", "--domain-id"),
        ("sitemap_analysis", "--competitor-id"),
        ("strategy_openai", "--strategy-run-id"),
    ):
        assert f"top-level core gate {gate_id} command flag {flag} must be a UUID" in captured.err


def test_verify_execution_report_rejects_missing_shared_strategy_run_id(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    gates = {gate["id"]: gate for gate in report["gates"]}
    for gate_id in ("strategy_openai", "strategy_review", "sitemap_analysis"):
        gates[gate_id]["command"] = _without_flag_value(gates[gate_id]["command"], "--strategy-run-id")
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "must all include the same explicit --strategy-run-id" in captured.err
    for gate_id in ("strategy_openai", "strategy_review", "sitemap_analysis"):
        assert (
            f"top-level core gate {gate_id} command flag --strategy-run-id "
            "is missing or has empty value"
        ) in captured.err


def test_verify_execution_report_rejects_strategy_run_id_drift(capsys, tmp_path):
    module = _load_script()
    mismatch_path = tmp_path / "mismatched-strategy-run.json"
    mismatch_report = _valid_core_execution_report(module)
    mismatch_gates = {gate["id"]: gate for gate in mismatch_report["gates"]}
    _set_flag_value(mismatch_gates["strategy_openai"]["command"], "--strategy-run-id", EXECUTION_STRATEGY_RUN_ID)
    _set_flag_value(
        mismatch_gates["strategy_review"]["command"],
        "--strategy-run-id",
        EXECUTION_STRATEGY_RUN_REVIEW_ID,
    )
    _set_flag_value(
        mismatch_gates["sitemap_analysis"]["command"],
        "--strategy-run-id",
        EXECUTION_STRATEGY_RUN_SITEMAP_ID,
    )
    mismatch_path.write_text(json.dumps(mismatch_report) + "\n")

    assert module.verify_execution_report(mismatch_path) == 1

    captured = capsys.readouterr()
    assert (
        "strategy_openai, strategy_review, and sitemap_analysis command --strategy-run-id values differ; "
        f"sitemap_analysis='{EXECUTION_STRATEGY_RUN_SITEMAP_ID}', strategy_openai='{EXECUTION_STRATEGY_RUN_ID}', "
        f"strategy_review='{EXECUTION_STRATEGY_RUN_REVIEW_ID}'"
    ) in captured.err

    malformed_path = tmp_path / "malformed-strategy-run.json"
    malformed_report = _valid_core_execution_report(module)
    malformed_gates = {gate["id"]: gate for gate in malformed_report["gates"]}
    _set_flag_value(malformed_gates["strategy_openai"]["command"], "--strategy-run-id", "strategy bad")
    malformed_path.write_text(json.dumps(malformed_report) + "\n")

    assert module.verify_execution_report(malformed_path) == 1

    captured = capsys.readouterr()
    assert (
        "top-level core gate strategy_openai command flag --strategy-run-id "
        "contains whitespace or control characters"
    ) in captured.err


def test_verify_execution_report_rejects_duplicate_singleton_command_flags(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    gates = {gate["id"]: gate for gate in report["gates"]}

    strategy_command = gates["strategy_openai"]["command"]
    strategy_command.extend(["--base-url", "https://other-csip.launch.acme.com"])
    strategy_command.extend(["--expect-provider", "anthropic"])
    strategy_command.extend(["--require-input-context", "gaps"])

    sitemap_command = gates["sitemap_analysis"]["command"]
    sitemap_command.append("--require-strategy-sitemap-source-ledger")

    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert (
        "top-level core gate strategy_openai command flag --base-url appears multiple times"
        in captured.err
    )
    assert (
        "top-level core gate strategy_openai command flag --expect-provider appears multiple times"
        in captured.err
    )
    assert (
        "top-level core gate strategy_openai command flag --require-input-context appears multiple times"
        in captured.err
    )
    assert (
        "top-level core gate sitemap_analysis command flag "
        "--require-strategy-sitemap-source-ledger appears multiple times"
    ) in captured.err


def test_verify_execution_report_rejects_extra_duplicate_launch_scope_rows(capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report = _valid_core_execution_report(module)
    pgvector_scope = next(row for row in report["launch_scope"] if row["id"] == "pgvector")
    pgvector_scope["gates"].append(dict(pgvector_scope["gates"][0]))
    pgvector_scope["gates"].append(
        {
            "id": "billing_override",
            "status": "passed",
            "returncode": 0,
            "elapsed_seconds": 0.1,
        }
    )
    report["launch_scope"].append(dict(pgvector_scope))
    report["launch_scope"].append({"id": "manual_extra", "status": "passed", "gates": []})
    report_path.write_text(json.dumps(report) + "\n")

    assert module.verify_execution_report(report_path) == 1

    captured = capsys.readouterr()
    assert "duplicate launch_scope row(s): pgvector" in captured.err
    assert "launch_scope row manual_extra is not a current launch requirement" in captured.err
    assert "pgvector includes unexpected gate billing_override" in captured.err
    assert "pgvector has duplicate gate row(s): preflight" in captured.err


def test_main_verifies_execution_report_without_env_resolution(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _execution_args(module)
    plans = module.build_plan(args, _core_env())
    plan_artifact = _write_plan_artifact_metadata(module, tmp_path, args, plans)
    report_path = tmp_path / "execution.json"
    report_path.write_text(json.dumps(_valid_core_execution_report(module, plan_artifact=plan_artifact)) + "\n")

    def fail_build_env(args):
        raise AssertionError("verify mode should not load env files")

    monkeypatch.setattr(module, "build_env", fail_build_env)

    assert module.main(["--verify-execution-report", str(report_path)]) == 0
    assert "execution report verified: core_launch_passed=true" in capsys.readouterr().out


def test_main_rejects_verify_execution_report_with_runner_modes(tmp_path, capsys):
    module = _load_script()
    report_path = tmp_path / "execution.json"
    report_path.write_text("{}\n")

    assert module.main(["--verify-execution-report", str(report_path), "--json"]) == 2

    captured = capsys.readouterr()
    assert "--verify-execution-report cannot be combined" in captured.err


def test_main_refuses_require_core_launch_for_partial_selected_plan(monkeypatch, capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"

    def fake_build_env(args):
        return _core_env()

    monkeypatch.setattr(module, "build_env", fake_build_env)

    assert (
        module.main(
            [
                "--only-gates",
                "preflight",
                "--execute",
                "--require-core-launch",
                "--execution-report",
                str(report_path),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    assert "Core launch status: not_selected" in captured.out
    assert "refusing to execute because core launch status is not_selected" in captured.err
    assert "==> Running preflight" not in captured.out
    assert not report_path.exists()


def test_main_refuses_require_core_launch_for_core_skip(monkeypatch, capsys, tmp_path):
    module = _load_script()
    report_path = tmp_path / "execution.json"

    def fake_build_env(args):
        return _core_env()

    def fail_run(command, cwd, env, check):
        raise AssertionError("core skip should be rejected before subprocess execution")

    monkeypatch.setattr(module, "build_env", fake_build_env)
    monkeypatch.setattr(module.subprocess, "run", fail_run)

    assert (
        module.main(
            [
                "--base-url",
                "https://csip.launch.acme.com",
                "--project-id",
                PROJECT_ID,
                "--domain-id",
                DOMAIN_ID,
                "--competitor-id",
                COMPETITOR_ID,
                "--gap-id",
                GAP_ID,
                "--viewer-user-id",
                "viewer-user",
                "--editor-user-id",
                "editor-user",
                "--project-admin-user-id",
                "project-admin-user",
                "--commenter-user-id",
                "commenter-user",
                    "--mention-user-id",
                    "mention-user",
                    "--strategy-reviewer-user-id",
                    "strategy-reviewer-user",
                    "--strategy-initiator-user-id",
                    "strategy-initiator-user",
                "--strategy-run-id",
                STRATEGY_RUN_OPENAI_ID,
                "--rag-expected-actor-user-id",
                "rag-actor-user",
                "--skip-gates",
                "gap_collaboration",
                "--skip-reason",
                "gap_collaboration=not seeded in this target",
                "--execute",
                "--require-core-launch",
                "--execution-report",
                str(report_path),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    assert "Core launch status: deferred" in captured.out
    assert "gap_collaboration: not seeded in this target" in captured.out
    assert "refusing to execute because core launch status is deferred" in captured.err
    assert "==> Running" not in captured.out
    assert not report_path.exists()


def test_execute_report_includes_skipped_gates(monkeypatch, capsys, tmp_path):
    module = _load_script()
    args = _full_args(
        module,
        "--only-gates",
        "preflight,sitemap_analysis",
        "--skip-gates",
        "sitemap_analysis",
        "--skip-reason",
        "sitemap_analysis=validated in a separate sitemap drill",
    )
    plans = module.build_plan(args, _core_env())
    skips = module.build_skips(args)
    report_path = tmp_path / "execution.json"

    def fake_run(command, cwd, env, check):
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    assert module.execute_plan(plans, _core_env(), report_path, skips) == 0

    output = capsys.readouterr().out
    assert (
        "Execution summary: 1 passed, 0 failed, 0 not run, "
        "1 skipped, 1 executable, 2 selected"
    ) in output

    report = json.loads(report_path.read_text())
    assert report["summary"]["status"] == "passed_with_skips"
    assert report["summary"]["selected_gates"] == 2
    assert report["summary"]["executable_gates"] == 1
    assert report["summary"]["passed_gates"] == 1
    assert report["summary"]["skipped_gates"] == 1
    assert report["summary"]["core_launch_status"] == "deferred"
    assert report["summary"]["core_launch_passed"] is False
    assert [gate["id"] for gate in report["gates"]] == ["preflight"]
    launch_scope = {requirement["id"]: requirement for requirement in report["launch_scope"]}
    assert launch_scope["core_gate_set"]["status"] == "deferred"
    assert launch_scope["pgvector"]["status"] == "deferred"
    assert launch_scope["sitemap_strategy"]["status"] == "deferred"
    assert report["skipped_gates"] == [
        {
            "id": "sitemap_analysis",
            "description": module.all_gate_specs(args)["sitemap_analysis"].description,
            "reason": "validated in a separate sitemap drill",
        }
    ]
    assert "ops-token" not in report_path.read_text()


def test_generated_python_gate_commands_match_target_script_parsers(monkeypatch):
    module = _load_script()
    args = _full_args(
        module,
        "--include-saas",
        "--include-regulated",
        "--include-load",
        "--include-heuristic",
        "--heuristic-strategy-run-id",
        HEURISTIC_STRATEGY_RUN_ID,
    )
    env = {
        **_core_env(),
        "CSIP_RETENTION_SMOKE_REQUESTER_BEARER_TOKEN": "requester-token",
        "CSIP_RETENTION_SMOKE_REVIEWER_BEARER_TOKEN": "reviewer-token",
    }
    plans = module.build_plan(args, env)

    for plan in plans:
        command = plan.spec.command
        script_path = Path(command[1])
        if script_path.suffix != ".py" or script_path.name == "run-production-gates.py":
            continue
        target = _load_named_script(script_path)
        previous_argv = sys.argv
        try:
            monkeypatch.setattr(sys, "argv", [str(script_path), *command[2:]])
            target.parse_args()
        finally:
            monkeypatch.setattr(sys, "argv", previous_argv)
