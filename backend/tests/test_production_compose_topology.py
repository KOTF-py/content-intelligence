import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from yaml.constructor import ConstructorError

REPO_ROOT = Path(__file__).resolve().parents[2]
_DIGEST_REF_RE = re.compile(r"@sha256:[0-9a-f]{64}(?:\s|$)")
_BACKEND_RUNTIME_ENV_KEYS = {
    "CSIP_ANONYMOUS_ROLE",
    "CSIP_DEFAULT_LLM",
    "CSIP_DEFAULT_AUTH_ROLE",
    "CSIP_ANTHROPIC_FALLBACK_LLM",
    "CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM",
    "CSIP_ALLOW_ANTHROPIC_ONLY_LLM",
    "CSIP_LLM_REQUEST_TIMEOUT_SECONDS",
    "CSIP_API_TOKEN_ROLE",
    "CSIP_BILLING_MODE",
    "CSIP_INTERNAL_CONTRACT_DEFAULT_PLAN",
    "CSIP_LOG_FORMAT",
    "CSIP_LOG_LEVEL",
    "CSIP_MAX_UPLOAD_BYTES",
    "CSIP_PDF_OCR_ENABLED",
    "CSIP_PDF_OCR_LANGUAGE",
    "CSIP_PDF_OCR_MAX_PAGES",
    "CSIP_PDF_OCR_DPI",
    "CSIP_EMBEDDING_MODEL",
    "CSIP_EMBEDDING_DIMENSION",
    "CSIP_EMBEDDING_BATCH_SIZE",
    "CSIP_RAG_BM25_CACHE_TTL_SECONDS",
    "CSIP_RAG_BM25_CACHE_MAX_ENTRIES",
    "CSIP_RAG_CHUNK_MAX_CHARS",
    "CSIP_RAG_CHUNK_OVERLAP_CHARS",
    "CSIP_RAG_SEARCH_OVERSAMPLE_FACTOR",
    "CSIP_RAG_CONTEXT_MIN_RELEVANCE",
    "CSIP_RAG_CONTEXT_FALLBACK_RESULTS",
    "CSIP_RAG_QUERY_MAX_SUBQUERIES",
    "CSIP_RAG_RRF_K",
    "CSIP_COVERAGE_SEARCH_RESULTS",
    "CSIP_COVERAGE_MISSING_THRESHOLD",
    "CSIP_COVERAGE_SHALLOW_THRESHOLD",
    "CSIP_COVERAGE_STALE_FRESHNESS_THRESHOLD",
    "CSIP_MAX_PAGES_PER_CRAWL",
    "CSIP_CRAWL_DELAY_SECONDS",
    "CSIP_CRAWL_RUN_STALE_AFTER_MINUTES",
    "CSIP_MAX_CRAWL_CONTENT_CHARS",
    "CSIP_MAX_COMPETITOR_CONTENT_CHARS",
    "CSIP_CRAWL_ALLOWED_PORTS",
    "CSIP_MAX_SITEMAP_BYTES",
    "CSIP_MAX_ROBOTS_TXT_BYTES",
    "CSIP_MAX_SITEMAP_INDEX_CHILDREN",
    "CSIP_MAX_SITEMAP_FETCHES_PER_CRAWL",
    "CSIP_ONTOLOGY_MAX_DEPTH",
    "CSIP_ONTOLOGY_MAX_NODES",
    "CSIP_ONTOLOGY_MAX_CHILDREN_PER_NODE",
    "CSIP_SEO_SERP_INTENT_LIMIT",
    "CSIP_TASK_RUN_STALE_AFTER_MINUTES",
    "CSIP_TASK_RUN_HEARTBEAT_SECONDS",
    "CSIP_CELERY_VISIBILITY_TIMEOUT_SECONDS",
    "CSIP_RATE_LIMIT_ENABLED",
    "CSIP_RATE_LIMIT_KEY_PREFIX",
    "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVAL_REFERENCE",
    "CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVED_REQUEST",
}


class UniqueKeyLoader(yaml.SafeLoader):
    pass


def _construct_mapping_without_duplicate_keys(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key ({key})",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping_without_duplicate_keys,
)


def _compose_env() -> dict[str, str]:
    return {
        **os.environ,
        "CSIP_DB_PASSWORD": "dummy-db-password",
        "CSIP_REDIS_PASSWORD": "dummy-redis-password",
        "CSIP_CLERK_SECRET_KEY": "sk_test_clerk",
        "CSIP_CLERK_AUTHORIZED_PARTIES": "https://example.com",
        "CSIP_CORS_ORIGINS": "https://example.com",
        "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY": "pk_test_clerk",
        "CSIP_OPENAI_API_KEY": "sk-test-openai",
        "CSIP_ANTHROPIC_API_KEY": "",
        "CSIP_API_TOKEN": "",
        "CSIP_DATAFORSEO_LOGIN": "",
        "CSIP_DATAFORSEO_PASSWORD": "",
        "CSIP_DATABASE_RECOVERY_STRATEGY": "volume-snapshots",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "s3",
        "CSIP_DOCUMENT_STORAGE_S3_BUCKET": "csip-documents",
        "CSIP_DOCUMENT_STORAGE_S3_ENDPOINT_URL": "https://s3.example.com",
        "CSIP_DOCUMENT_STORAGE_S3_ACCESS_KEY_ID": "document-access",
        "CSIP_DOCUMENT_STORAGE_S3_SECRET_ACCESS_KEY": "document-secret",
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "bucket-versioning",
        "CSIP_DATABASE_ENCRYPTION_AT_REST": "host-volume",
        "CSIP_DOCUMENT_STORAGE_ENCRYPTION_AT_REST": "s3-sse",
        "CSIP_BACKUP_ENCRYPTION_AT_REST": "s3-sse",
    }


def _service_networks(compose_config: dict, service: str) -> set[str]:
    networks = compose_config["services"][service].get("networks", {})
    if isinstance(networks, dict):
        return set(networks)
    return set(networks)


def _docker_compose_config(*args: str) -> dict:
    if shutil.which("docker"):
        command = ["docker", "compose"]
    elif shutil.which("docker-compose"):
        command = ["docker-compose"]
    else:
        pytest.skip("Docker Compose is not installed")

    result = subprocess.run(
        [*command, *args, "config", "--format", "json"],
        cwd=REPO_ROOT,
        env=_compose_env(),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(result.stdout)


def _assert_service_env_is_valid_backend_settings(env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in env.items():
        if name.startswith("CSIP_"):
            monkeypatch.setenv(name, str(value))
    settings_module = importlib.import_module("config")
    settings = settings_module.Settings(_env_file=None)
    assert settings.debug is False
    assert settings.document_storage_backend == "s3"
    assert settings.document_storage_recovery_strategy == "bucket-versioning"


def test_yaml_files_do_not_contain_duplicate_mapping_keys():
    for path in (
        REPO_ROOT / "docker-compose.yml",
        REPO_ROOT / "docker-compose.production.yml",
        REPO_ROOT / ".github/workflows/ci.yml",
    ):
        try:
            yaml.load(path.read_text(), Loader=UniqueKeyLoader)
        except ConstructorError as exc:
            pytest.fail(f"{path.relative_to(REPO_ROOT)} contains a duplicate YAML key: {exc}")


def test_production_compose_isolates_data_network():
    config = _docker_compose_config("-f", str(REPO_ROOT / "docker-compose.production.yml"), "--profile", "ops")

    assert config["networks"]["data"]["internal"] is True
    assert _service_networks(config, "postgres") == {"data"}
    assert _service_networks(config, "redis") == {"data"}
    assert _service_networks(config, "backend") == {"app", "data"}
    assert _service_networks(config, "celery-worker") == {"app", "data"}
    assert _service_networks(config, "restore-validate") == {"data"}
    assert _service_networks(config, "backup") == {"data", "ops"}
    assert _service_networks(config, "frontend") == {"app"}
    assert _service_networks(config, "nginx") == {"edge", "app"}
    assert _service_networks(config, "certbot") == {"ops"}


def test_production_compose_requires_database_recovery_strategy():
    config = _docker_compose_config("-f", str(REPO_ROOT / "docker-compose.production.yml"), "--profile", "ops")

    for service_name in ("backend", "celery-worker", "backup", "restore-validate"):
        env = config["services"][service_name]["environment"]
        assert env["CSIP_DATABASE_RECOVERY_STRATEGY"] == "volume-snapshots"


def test_production_compose_wires_document_storage_recovery_strategy():
    config = _docker_compose_config("-f", str(REPO_ROOT / "docker-compose.production.yml"), "--profile", "ops")

    for service_name in ("backend", "celery-worker", "backup", "restore-validate"):
        env = config["services"][service_name]["environment"]
        assert env["CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY"] == "bucket-versioning"


def test_production_backend_service_envs_match_startup_settings_validator(monkeypatch):
    config = _docker_compose_config("-f", str(REPO_ROOT / "docker-compose.production.yml"), "--profile", "ops")

    for service_name in ("backend", "celery-worker"):
        _assert_service_env_is_valid_backend_settings(
            config["services"][service_name]["environment"],
            monkeypatch,
        )


def test_production_compose_wires_retention_override_approval_policy():
    config = _docker_compose_config("-f", str(REPO_ROOT / "docker-compose.production.yml"), "--profile", "ops")

    for service_name in ("backend", "celery-worker"):
        env = config["services"][service_name]["environment"]
        assert env["CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVAL_REFERENCE"] == "false"
        assert env["CSIP_REQUIRE_RETENTION_OVERRIDE_APPROVED_REQUEST"] == "false"


def test_compose_keeps_anthropic_fallback_explicitly_disabled_by_default():
    dev_config = _docker_compose_config("-f", str(REPO_ROOT / "docker-compose.yml"))
    prod_config = _docker_compose_config("-f", str(REPO_ROOT / "docker-compose.production.yml"), "--profile", "ops")

    for config in (dev_config, prod_config):
        for service_name in ("backend", "celery-worker"):
            env = config["services"][service_name]["environment"]
            assert env["CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM"] == "false"


def test_backend_runtime_settings_are_wired_into_compose_services():
    for path in (
        REPO_ROOT / "docker-compose.yml",
        REPO_ROOT / "docker-compose.production.yml",
    ):
        compose = yaml.load(path.read_text(), Loader=UniqueKeyLoader)
        for service_name in ("backend", "celery-worker"):
            env = compose["services"][service_name]["environment"]
            build = compose["services"][service_name]["build"]
            assert build["args"]["CSIP_PDF_OCR_ENABLED"] == env["CSIP_PDF_OCR_ENABLED"]
            missing = sorted(_BACKEND_RUNTIME_ENV_KEYS - set(env))
            assert missing == [], f"{path.name}:{service_name} missing {missing}"
            for key in _BACKEND_RUNTIME_ENV_KEYS:
                assert "${" in str(env[key]) or env[key] in {"true", "false"}, f"{path.name}:{service_name}:{key}"


def test_production_compose_sets_resource_limits_on_all_services():
    config = _docker_compose_config("-f", str(REPO_ROOT / "docker-compose.production.yml"), "--profile", "ops")

    for service_name, service in config["services"].items():
        limits = service.get("deploy", {}).get("resources", {}).get("limits", {})
        assert limits.get("memory"), f"{service_name} is missing a memory limit"
        assert limits.get("cpus"), f"{service_name} is missing a CPU limit"


def test_dev_compose_binds_datastores_to_loopback_only():
    config = _docker_compose_config("-f", str(REPO_ROOT / "docker-compose.yml"))

    for service_name in ("postgres", "redis"):
        ports = config["services"][service_name].get("ports", [])
        assert ports, f"{service_name} should expose a dev port"
        assert all(port.get("host_ip") == "127.0.0.1" for port in ports), ports


def test_compose_redis_uses_appendonly_for_queue_durability():
    dev_compose = yaml.load((REPO_ROOT / "docker-compose.yml").read_text(), Loader=UniqueKeyLoader)
    prod_compose = yaml.load(
        (REPO_ROOT / "docker-compose.production.yml").read_text(),
        Loader=UniqueKeyLoader,
    )

    assert dev_compose["services"]["redis"]["command"] == "redis-server --appendonly yes"
    prod_redis_command = prod_compose["services"]["redis"]["command"]
    assert "--appendonly yes" in prod_redis_command
    assert "--maxmemory-policy noeviction" in prod_redis_command
    assert "allkeys-lru" not in prod_redis_command


def test_default_compose_does_not_bind_mount_source_tree():
    config = _docker_compose_config("-f", str(REPO_ROOT / "docker-compose.yml"))
    source_roots = {
        str(REPO_ROOT / "backend"),
        str(REPO_ROOT / "frontend"),
    }

    failures = []
    for service_name, service in config["services"].items():
        for volume in service.get("volumes", []):
            if volume.get("type") == "bind" and volume.get("source") in source_roots:
                failures.append(f"{service_name}:{volume.get('source')}->{volume.get('target')}")

    assert failures == []


def test_celery_workers_have_configurable_graceful_shutdown_window():
    for path in (
        REPO_ROOT / "docker-compose.yml",
        REPO_ROOT / "docker-compose.production.yml",
    ):
        compose = yaml.load(path.read_text(), Loader=UniqueKeyLoader)
        celery_worker = compose["services"]["celery-worker"]
        assert celery_worker["stop_grace_period"] == "${CSIP_CELERY_WORKER_STOP_GRACE_PERIOD:-10m}"


def test_nginx_rate_limiting_and_server_tokens_are_configured():
    config = (REPO_ROOT / "nginx" / "nginx.conf").read_text()

    assert "server_tokens off;" in config
    assert "limit_req_zone $binary_remote_addr zone=api:10m rate=30r/s;" in config
    assert "limit_req zone=api burst=50 nodelay;" in config


def test_container_image_references_are_digest_pinned():
    failures = []
    for path in (
        REPO_ROOT / "docker-compose.yml",
        REPO_ROOT / "docker-compose.production.yml",
        REPO_ROOT / ".github/workflows/ci.yml",
    ):
        for lineno, line in enumerate(path.read_text().splitlines(), start=1):
            match = re.match(r"^\s*image:\s*(\S+)", line)
            if match and not _DIGEST_REF_RE.search(match.group(1)):
                failures.append(f"{path.relative_to(REPO_ROOT)}:{lineno} {match.group(1)}")

    for path in (REPO_ROOT / "backend/Dockerfile", REPO_ROOT / "frontend/Dockerfile"):
        stage_aliases = set()
        for lineno, line in enumerate(path.read_text().splitlines(), start=1):
            match = re.match(r"^FROM\s+(\S+)(?:\s+AS\s+(\S+))?", line, flags=re.IGNORECASE)
            if not match:
                continue
            image_ref, alias = match.groups()
            if image_ref not in stage_aliases and not _DIGEST_REF_RE.search(image_ref):
                failures.append(f"{path.relative_to(REPO_ROOT)}:{lineno} {image_ref}")
            if alias:
                stage_aliases.add(alias)

    assert failures == []


def test_ci_runs_clean_migration_verifier_before_restore_drill():
    workflow = yaml.load(
        (REPO_ROOT / ".github/workflows/ci.yml").read_text(),
        Loader=UniqueKeyLoader,
    )
    backend_steps = workflow["jobs"]["backend"]["steps"]
    step_names = [step.get("name") for step in backend_steps if "name" in step]

    clean_migration_index = step_names.index("Run clean migration verifier")
    assert clean_migration_index < step_names.index("Run tests")
    assert clean_migration_index < step_names.index("Run checksum restore drill")

    clean_migration_step = next(
        step for step in backend_steps if step.get("name") == "Run clean migration verifier"
    )
    assert "../scripts/verify-clean-migration.py" in clean_migration_step["run"]
    assert clean_migration_step["env"]["CSIP_EMBEDDING_MODEL"] == "hash"
    assert clean_migration_step["env"]["CSIP_EMBEDDING_DIMENSION"] == "1024"


def test_ci_backend_tests_have_postgres_and_redis_services():
    workflow = yaml.load(
        (REPO_ROOT / ".github/workflows/ci.yml").read_text(),
        Loader=UniqueKeyLoader,
    )
    backend_job = workflow["jobs"]["backend"]
    services = backend_job["services"]

    assert services["postgres"]["image"].startswith("pgvector/pgvector:pg15@sha256:")
    assert "5432:5432" in services["postgres"]["ports"]
    assert services["redis"]["image"].startswith("redis:7-alpine@sha256:")
    assert "6379:6379" in services["redis"]["ports"]
    assert "redis-cli ping" in services["redis"]["options"]

    test_step = next(step for step in backend_job["steps"] if step.get("name") == "Run tests")
    assert test_step["env"]["CSIP_DATABASE_URL"] == "postgresql+asyncpg://csip:test_password@localhost:5432/csip_test"
    assert test_step["env"]["CSIP_REDIS_URL"] == "redis://localhost:6379/0"
    assert test_step["env"]["CSIP_RATE_LIMIT_STORAGE_URL"] == "redis://localhost:6379/1"


def test_ci_builds_backend_and_frontend_docker_images():
    workflow = yaml.load(
        (REPO_ROOT / ".github/workflows/ci.yml").read_text(),
        Loader=UniqueKeyLoader,
    )

    backend_steps = workflow["jobs"]["backend"]["steps"]
    backend_build = next(
        step for step in backend_steps if step.get("name") == "Build backend Docker image"
    )
    assert "docker build --tag csip-backend-ci ." in backend_build["run"]

    frontend_steps = workflow["jobs"]["frontend"]["steps"]
    step_names = [step.get("name") for step in frontend_steps if "name" in step]
    docker_build_index = step_names.index("Build frontend Docker image")
    assert step_names.index("Build") < docker_build_index

    frontend_build = next(
        step for step in frontend_steps if step.get("name") == "Build frontend Docker image"
    )
    assert "docker build" in frontend_build["run"]
    assert "--tag csip-frontend-ci" in frontend_build["run"]
    assert "--build-arg CSIP_SERVER_API_ORIGIN=http://backend:8000" in frontend_build["run"]


def test_docker_contexts_exclude_secrets_and_generated_artifacts():
    backend_dockerignore = (REPO_ROOT / "backend/.dockerignore").read_text().splitlines()
    frontend_dockerignore = (REPO_ROOT / "frontend/.dockerignore").read_text().splitlines()

    for rules in (backend_dockerignore, frontend_dockerignore):
        for pattern in (".env", ".env.*", "*.env", ".csip", "*.pem", "*.key", "credentials.json", "setup-code"):
            assert f"**/{pattern}" in rules

    for pattern in (".next", "node_modules", "test-results", "playwright-report", "*.tsbuildinfo"):
        assert f"**/{pattern}" in frontend_dockerignore
    # Exclude test output without dropping the Coverage page and its components.
    assert "/coverage" in frontend_dockerignore and "**/coverage" not in frontend_dockerignore


@pytest.fixture
def check_install_origin(tmp_path, monkeypatch):
    script = shutil.copyfile(REPO_ROOT / "start.py", tmp_path / "start.py")
    spec = importlib.util.spec_from_file_location("installer", script)
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.setattr(installer, "shutil", Mock())
    monkeypatch.setattr(installer, "sp", Mock(run=Mock(return_value=subprocess.CompletedProcess([], 0))))
    monkeypatch.setattr(installer, "check_new_ports", lambda args: None)

    def run(origin):
        monkeypatch.setattr(sys, "argv", ["start.py", "--check", "--origin", origin])
        installer.main()

    return run


@pytest.mark.parametrize(("supplied", "expected"), [
    ("https://Portal.Example.org:443/", "https://portal.example.org"),
    ("https://Portal.example.org:8443/", "https://portal.example.org:8443"),
    ("https://[::1]:443/", "https://[::1]"),
    ("http://127.0.0.1:3000/", "http://127.0.0.1:3000"),
])
def test_install_uses_browser_origin_for_setup_and_restart(check_install_origin, tmp_path, supplied, expected):
    check_install_origin(supplied)
    private = tmp_path / ".csip"
    assert json.loads((private / "installation.json").read_text())["origin"] == expected
    settings = (private / "server.env").read_text().splitlines()
    assert f"CSIP_PUBLIC_ORIGIN={expected}" in settings
    assert f"CSIP_CORS_ORIGINS={expected}" in settings
    assert f"CSIP_GOOGLE_REDIRECT_URI={expected}/search" in settings
    check_install_origin(expected)
    check_install_origin(supplied)
    with pytest.raises(SystemExit, match="existing installation settings"):
        check_install_origin("https://another.example.org")


@pytest.mark.parametrize("origin", [
    "https://example.org:notaport", "https://example.org:77999", "https://example.org:0",
    "https://example.org/path", "https://user@example.org", "https://[::1", "https://[::1]junk",
    "http://example.org", "http://127.0.0.1:3333",
])
def test_invalid_install_origin_saves_nothing(check_install_origin, tmp_path, origin):
    with pytest.raises(SystemExit, match="HTTPS origin"):
        check_install_origin(origin)
    assert not (tmp_path / ".csip").exists()
