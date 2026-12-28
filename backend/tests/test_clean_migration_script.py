import importlib.util
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "verify-clean-migration.py"


def _load_script_module():
    spec = importlib.util.spec_from_file_location("verify_clean_migration", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_parse_heads_reads_single_head():
    script = _load_script_module()

    assert script.parse_heads("20260604_0041 (head)\n") == ["20260604_0041"]


def test_build_alembic_env_uses_debug_pgvector_defaults(monkeypatch):
    script = _load_script_module()
    monkeypatch.delenv("CSIP_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("CSIP_EMBEDDING_DIMENSION", raising=False)

    env = script.build_alembic_env(
        "postgresql+asyncpg://csip:secret@127.0.0.1:5433/csip"
    )

    assert env["CSIP_DEBUG"] == "true"
    assert env["CSIP_DOCS_ENABLED"] == "false"
    assert env["CSIP_DATABASE_URL"] == "postgresql+asyncpg://csip:secret@127.0.0.1:5433/csip"
    assert env["CSIP_EMBEDDING_MODEL"] == "BAAI/bge-m3"
    assert env["CSIP_EMBEDDING_DIMENSION"] == "1024"


def test_database_urls_quote_credentials_and_database_name():
    script = _load_script_module()

    assert script.async_database_url(
        user="csip user",
        password="secret/with:chars",
        host="127.0.0.1",
        port=5433,
        database="csip/test",
    ) == (
        "postgresql+asyncpg://csip%20user:secret%2Fwith%3Achars"
        "@127.0.0.1:5433/csip%2Ftest"
    )
    assert script.sync_database_url(
        user="csip user",
        password="secret/with:chars",
        host="127.0.0.1",
        port=5433,
        database="csip/test",
    ) == (
        "postgresql://csip%20user:secret%2Fwith%3Achars"
        "@127.0.0.1:5433/csip%2Ftest"
    )


def test_parse_python_version_accepts_major_minor_patch():
    script = _load_script_module()

    assert script.parse_python_version("3.12.13\n") == (3, 12, 13)
    assert script.parse_python_version("3.11\n") == (3, 11, 0)


def test_check_python_executable_rejects_unsupported_runtime(monkeypatch):
    script = _load_script_module()

    def fake_run_command(command, **kwargs):
        assert command[:2] == ["/usr/bin/python3", "-c"]
        assert kwargs == {"check": False}
        return subprocess.CompletedProcess(command, 0, stdout="3.9.6\n", stderr="")

    monkeypatch.setattr(script, "run_command", fake_run_command)

    try:
        script.check_python_executable("/usr/bin/python3")
    except script.VerificationError as exc:
        assert "Alembic migrations require Python 3.11+" in str(exc)
        assert "Python 3.9.6" in str(exc)
    else:
        raise AssertionError("expected VerificationError")


def test_check_python_executable_accepts_supported_runtime(monkeypatch):
    script = _load_script_module()

    def fake_run_command(command, **_kwargs):
        return subprocess.CompletedProcess(command, 0, stdout="3.12.13\n", stderr="")

    monkeypatch.setattr(script, "run_command", fake_run_command)

    assert script.check_python_executable("python3.12") == "3.12.13"


def test_check_docker_available_returns_server_version(monkeypatch):
    script = _load_script_module()
    calls = []

    def fake_run_command(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, stdout="24.0.7\n", stderr="")

    monkeypatch.setattr(script, "run_command", fake_run_command)

    assert script.check_docker_available() == "24.0.7"
    assert calls == [
        (
            ["docker", "version", "--format", "{{.Server.Version}}"],
            {"check": False},
        )
    ]


def test_check_docker_available_reports_unreachable_daemon(monkeypatch):
    script = _load_script_module()

    def fake_run_command(command, **kwargs):
        return subprocess.CompletedProcess(
            command,
            1,
            stdout="",
            stderr="Cannot connect to the Docker daemon",
        )

    monkeypatch.setattr(script, "run_command", fake_run_command)

    try:
        script.check_docker_available()
    except script.VerificationError as exc:
        assert "Docker daemon is not reachable" in str(exc)
        assert "Cannot connect to the Docker daemon" in str(exc)
    else:
        raise AssertionError("expected VerificationError")


def test_check_docker_available_reports_missing_executable(monkeypatch):
    script = _load_script_module()

    def fake_run_command(_command, **_kwargs):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(script, "run_command", fake_run_command)

    try:
        script.check_docker_available()
    except script.VerificationError as exc:
        assert "Docker executable is missing" in str(exc)
    else:
        raise AssertionError("expected VerificationError")


def test_clean_migration_gate_tracks_enterprise_tables_and_columns():
    script = _load_script_module()

    for table_name in (
        "vector_chunks",
        "document_sources",
        "document_events",
        "document_retention_approvals",
        "gap_comments",
        "strategy_runs",
        "strategy_recommendation_gap_links",
        "notifications",
        "audit_events",
    ):
        assert table_name in script.REQUIRED_TABLES

    expected_columns = {
        "projects": {"billing_mode_override"},
        "pages": {"created_by_user_id", "sitemap_url", "legal_hold"},
        "competitor_domains": {"sitemap_url"},
        "document_sources": {"page_id", "created_by_user_id", "updated_by_user_id", "updated_at"},
        "document_events": {"retry_of_document_event_id", "actor_user_id"},
        "task_runs": {"status", "task_metadata", "error"},
        "strategy_runs": {"llm_provider", "llm_attempts", "sitemap_comparison_snapshot"},
        "strategy_recommendations": {"evidence_items", "evidence_quality"},
        "audit_events": {"org_id", "event_type"},
    }
    for table_name, columns in expected_columns.items():
        assert columns <= script.REQUIRED_COLUMNS[table_name]


def test_required_columns_match_persisted_models():
    from models import (  # noqa: F401
        audit,
        billing,
        competitor,
        gap,
        local_auth,
        marketing,
        ontology,
        strategy,
        task_run,
    )
    from models.domain import Base

    for table, columns in _load_script_module().REQUIRED_COLUMNS.items():
        assert columns <= set(Base.metadata.tables[table].columns.keys()), table
