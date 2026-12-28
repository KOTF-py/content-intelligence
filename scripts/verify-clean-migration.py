#!/usr/bin/env python3
"""Verify Content Intelligence Alembic migrations against a disposable pgvector database."""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import quote


REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"

DEFAULT_IMAGE = (
    "pgvector/pgvector:pg15@sha256:"
    "bd12d6788a617f4147d5a2ae0b56d07921398adabfe5a033bd3f50c245df55a1"
)
MIN_BACKEND_PYTHON = (3, 11)

REQUIRED_TABLES = (
    "marketing_links",
    "marketing_flows",
    "projects",
    "domains",
    "pages",
    "vector_chunks",
    "content_gaps",
    "gap_comments",
    "seo_data",
    "topic_nodes",
    "competitor_domains",
    "competitor_pages",
    "project_members",
    "subscriptions",
    "usage_records",
    "task_runs",
    "document_sources",
    "document_events",
    "document_retention_approvals",
    "crawl_runs",
    "crawl_run_urls",
    "strategy_runs",
    "strategy_recommendations",
    "strategy_recommendation_gap_links",
    "strategy_recommendation_events",
    "notifications",
    "audit_events",
)

REQUIRED_COLUMNS = {
    "local_accounts": {"id", "email", "org_id", "role", "password_hash"},
    "local_sessions": {"digest", "account_id", "expires"},
    "marketing_links": {"project_id", "provider", "credential", "lease", "snapshot", "next_sync"},
    "marketing_flows": {"id", "project_id", "provider", "actor", "sealed", "expires"},
    "projects": {
        "billing_mode_override",
        "billing_plan_override",
        "billing_override_updated_by_user_id",
    },
    "pages": {
        "source_type",
        "source_label",
        "source_trust_label",
        "created_by_user_id",
        "ingest_job_id",
        "sitemap_url",
        "sitemap_lastmod",
        "retention_policy",
        "legal_hold",
    },
    "competitor_domains": {"sitemap_url"},
    "competitor_pages": {
        "sitemap_url",
        "sitemap_lastmod",
        "created_by_user_id",
        "updated_by_user_id",
    },
    "document_sources": {
        "page_id",
        "storage_backend",
        "storage_key",
        "storage_bucket",
        "storage_etag",
        "extraction_status",
        "created_by_user_id",
        "updated_by_user_id",
        "updated_at",
    },
    "document_events": {
        "document_source_id",
        "retry_of_document_event_id",
        "actor_user_id",
        "event_type",
        "event_metadata",
    },
    "content_gaps": {"assigned_to_user_id", "last_activity_at"},
    "gap_comments": {"event_type", "event_metadata"},
    "usage_records": {"project_id"},
    "task_runs": {"resource_type", "resource_id", "status", "task_metadata", "error"},
    "strategy_runs": {
        "initiated_by_user_id",
        "llm_provider",
        "llm_model",
        "prompt_version",
        "llm_attempts",
        "sitemap_comparison_snapshot",
    },
    "strategy_recommendations": {
        "strategy_run_id",
        "evidence_items",
        "evidence_quality",
        "reasoning",
        "status_updated_by_user_id",
    },
    "strategy_recommendation_gap_links": {"recommendation_id", "gap_id", "project_id"},
    "notifications": {"user_id", "project_id", "resource_type", "read_at"},
    "audit_events": {"org_id", "project_id", "actor_user_id", "event_type"},
}


class VerificationError(RuntimeError):
    """Raised when the clean migration verification cannot be proven."""


def run_command(
    command: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
    )
    if check and result.returncode != 0:
        raise VerificationError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )
    return result


def allocate_local_port() -> int:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])
    except OSError as exc:
        raise VerificationError(
            "Could not allocate a local port for the disposable pgvector container; "
            "run the verifier with permissions to bind 127.0.0.1"
        ) from exc


def async_database_url(*, user: str, password: str, host: str, port: int, database: str) -> str:
    return (
        "postgresql+asyncpg://"
        f"{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/{quote(database, safe='')}"
    )


def sync_database_url(*, user: str, password: str, host: str, port: int, database: str) -> str:
    return (
        "postgresql://"
        f"{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/{quote(database, safe='')}"
    )


def build_alembic_env(database_url: str) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "CSIP_DEBUG": "true",
            "CSIP_DOCS_ENABLED": "false",
            "CSIP_EMBEDDING_MODEL": env.get("CSIP_EMBEDDING_MODEL", "BAAI/bge-m3"),
            "CSIP_EMBEDDING_DIMENSION": env.get("CSIP_EMBEDDING_DIMENSION", "1024"),
            "CSIP_DATABASE_URL": database_url,
        }
    )
    return env


def _version_label(version: tuple[int, ...]) -> str:
    return ".".join(str(part) for part in version)


def parse_python_version(output: str) -> tuple[int, int, int]:
    raw = output.strip().splitlines()[-1] if output.strip() else ""
    parts = raw.split(".")
    if len(parts) < 2:
        raise VerificationError(f"Python executable reported an unparsable version: {raw!r}")
    try:
        major = int(parts[0])
        minor = int(parts[1])
        patch = int(parts[2]) if len(parts) > 2 else 0
    except ValueError as exc:
        raise VerificationError(f"Python executable reported an unparsable version: {raw!r}") from exc
    return (major, minor, patch)


def check_python_executable(python: str) -> str:
    try:
        result = run_command(
            [
                python,
                "-c",
                "import sys; print('.'.join(str(part) for part in sys.version_info[:3]))",
            ],
            check=False,
        )
    except FileNotFoundError as exc:
        raise VerificationError(f"Python executable is missing: {python}") from exc

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "python version check returned a non-zero exit code").strip()
        raise VerificationError(f"Python executable is not runnable: {python}\n{detail}")

    version = parse_python_version(result.stdout)
    if version < MIN_BACKEND_PYTHON:
        raise VerificationError(
            f"Content Intelligence Alembic migrations require Python {_version_label(MIN_BACKEND_PYTHON)}+; "
            f"{python} reported Python {_version_label(version)}. Use the backend Docker image "
            f"or pass --python pointing at a Python {_version_label(MIN_BACKEND_PYTHON)}+ virtualenv."
        )
    return _version_label(version)


def parse_heads(output: str) -> list[str]:
    heads: list[str] = []
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        revision = stripped.split()[0]
        if revision:
            heads.append(revision)
    return heads


def get_single_alembic_head(python: str, env: dict[str, str]) -> str:
    result = run_command([python, "-m", "alembic", "heads"], cwd=BACKEND_DIR, env=env)
    heads = parse_heads(result.stdout)
    if len(heads) != 1:
        raise VerificationError(f"expected exactly one Alembic head, found {heads}")
    return heads[0]


def check_docker_available() -> str:
    try:
        result = run_command(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            check=False,
        )
    except FileNotFoundError as exc:
        raise VerificationError(
            "Docker executable is missing; install Docker or run this verifier on a host with Docker access"
        ) from exc

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "docker version returned a non-zero exit code").strip()
        raise VerificationError(
            "Docker daemon is not reachable; start Docker Desktop or the Docker daemon before "
            f"running the clean migration verifier.\n{detail}"
        )
    version = result.stdout.strip()
    if not version:
        raise VerificationError("Docker daemon did not report a server version")
    return version


def start_postgres_container(args: argparse.Namespace, host_port: int, name: str) -> None:
    command = [
        "docker",
        "run",
        "--detach",
        "--name",
        name,
        "-e",
        f"POSTGRES_DB={args.database}",
        "-e",
        f"POSTGRES_USER={args.user}",
        "-e",
        f"POSTGRES_PASSWORD={args.password}",
        "-p",
        f"127.0.0.1:{host_port}:5432",
    ]
    if not args.keep_container:
        command.append("--rm")
    command.append(args.image)
    run_command(command)


def wait_for_postgres(name: str, *, user: str, database: str, timeout_seconds: float) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        result = run_command(
            ["docker", "exec", name, "pg_isready", "-U", user, "-d", database],
            check=False,
        )
        if result.returncode == 0:
            return
        time.sleep(1)
    logs = run_command(["docker", "logs", name], check=False)
    raise VerificationError(
        f"Postgres container {name} did not become ready within {timeout_seconds:.0f}s\n"
        f"stdout:\n{logs.stdout}\n"
        f"stderr:\n{logs.stderr}"
    )


def stop_container(name: str) -> None:
    try:
        run_command(["docker", "rm", "-f", name], check=False)
    except FileNotFoundError:
        return


def run_alembic_upgrade(python: str, env: dict[str, str]) -> None:
    run_command([python, "-m", "alembic", "upgrade", "head"], cwd=BACKEND_DIR, env=env)


def verify_schema(sync_url: str, *, expected_head: str, expected_dimension: int) -> None:
    try:
        import psycopg
    except ImportError as exc:
        raise VerificationError("psycopg is required to verify migrated schema") from exc

    with psycopg.connect(sync_url) as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            if not cursor.fetchone()[0]:
                raise VerificationError("pgvector extension is missing after migration")

            cursor.execute("SELECT version_num FROM alembic_version")
            versions = [row[0] for row in cursor.fetchall()]
            if versions != [expected_head]:
                raise VerificationError(
                    f"alembic_version mismatch: expected {[expected_head]}, found {versions}"
                )

            for table_name in REQUIRED_TABLES:
                cursor.execute("SELECT to_regclass(%s) IS NOT NULL", (f"public.{table_name}",))
                if not cursor.fetchone()[0]:
                    raise VerificationError(f"required table is missing: public.{table_name}")

            for table_name, required_columns in REQUIRED_COLUMNS.items():
                cursor.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = %s
                    """,
                    (table_name,),
                )
                columns = {row[0] for row in cursor.fetchall()}
                missing = sorted(required_columns - columns)
                if missing:
                    raise VerificationError(
                        f"required columns missing from public.{table_name}: {', '.join(missing)}"
                    )

            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1 FROM pg_constraint fk
                    JOIN pg_attribute src ON src.attrelid = fk.conrelid AND src.attname = 'page_id'
                    JOIN pg_attribute dst ON dst.attrelid = fk.confrelid AND dst.attname = 'id'
                    WHERE fk.contype = 'f' AND fk.convalidated
                      AND fk.conrelid = 'public.document_sources'::regclass
                      AND fk.confrelid = 'public.pages'::regclass
                      AND fk.conkey = ARRAY[src.attnum] AND fk.confkey = ARRAY[dst.attnum]
                      AND fk.confdeltype = 'n'
                )
                """
            )
            if not cursor.fetchone()[0]:
                raise VerificationError("Expected document_sources.page_id to reference pages.id ON DELETE SET NULL")

            cursor.execute(
                """
                SELECT format_type(attribute.atttypid, attribute.atttypmod)
                FROM pg_attribute AS attribute
                JOIN pg_class AS relation ON relation.oid = attribute.attrelid
                JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
                WHERE namespace.nspname = 'public'
                  AND relation.relname = 'vector_chunks'
                  AND attribute.attname = 'embedding'
                  AND NOT attribute.attisdropped
                """
            )
            row = cursor.fetchone()
            expected_vector_type = f"vector({expected_dimension})"
            if not row or row[0] != expected_vector_type:
                actual = row[0] if row else None
                raise VerificationError(
                    f"vector_chunks.embedding type mismatch: expected {expected_vector_type}, found {actual}"
                )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Alembic from base to head against a disposable pgvector container."
    )
    parser.add_argument("--image", default=DEFAULT_IMAGE, help="Postgres/pgvector Docker image to run.")
    parser.add_argument("--database", default="csip", help="Disposable database name.")
    parser.add_argument("--user", default="csip", help="Disposable database user.")
    parser.add_argument("--password", default="csip_clean_migration", help="Disposable database password.")
    parser.add_argument("--timeout", type=float, default=90, help="Seconds to wait for Postgres readiness.")
    parser.add_argument("--python", default=sys.executable, help="Python executable used to run Alembic.")
    parser.add_argument(
        "--keep-container",
        action="store_true",
        help="Leave the disposable container running for debugging.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    container_name = f"csip-clean-migration-{uuid.uuid4().hex[:12]}"
    container_started = False

    try:
        python_version = check_python_executable(args.python)
        print(f"Python runtime: {args.python} ({python_version})", flush=True)
        host_port = allocate_local_port()
        async_url = async_database_url(
            user=args.user,
            password=args.password,
            host="127.0.0.1",
            port=host_port,
            database=args.database,
        )
        sync_url = sync_database_url(
            user=args.user,
            password=args.password,
            host="127.0.0.1",
            port=host_port,
            database=args.database,
        )
        env = build_alembic_env(async_url)
        expected_dimension = int(env["CSIP_EMBEDDING_DIMENSION"])
        docker_version = check_docker_available()
        print(f"Docker server: {docker_version}", flush=True)
        expected_head = get_single_alembic_head(args.python, env)
        print(f"Alembic head: {expected_head}", flush=True)
        print(f"Starting disposable pgvector container: {container_name}", flush=True)
        start_postgres_container(args, host_port, container_name)
        container_started = True
        wait_for_postgres(
            container_name,
            user=args.user,
            database=args.database,
            timeout_seconds=args.timeout,
        )
        print("Running Alembic upgrade head...", flush=True)
        run_alembic_upgrade(args.python, env)
        print("Verifying migrated enterprise schema...", flush=True)
        verify_schema(sync_url, expected_head=expected_head, expected_dimension=expected_dimension)
    except VerificationError as exc:
        print(f"clean migration verification failed: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"clean migration verification failed: missing executable: {exc}", file=sys.stderr)
        return 1
    finally:
        if container_started and not args.keep_container:
            stop_container(container_name)
        elif container_started:
            print(f"Container left running: {container_name}")

    print("Clean migration verification succeeded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
