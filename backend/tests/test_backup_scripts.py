import gzip
import hashlib
import os
import subprocess
import tarfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _shell_path(path: Path) -> str:
    # Git Bash tar interprets a drive letter followed by a colon as a remote host.
    if os.name == "nt":
        return subprocess.check_output(["cygpath", "-u", str(path)], text=True).strip()
    return str(path)


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, newline="\n")
    path.chmod(0o755)


def test_backup_script_archives_filesystem_document_sources(tmp_path):
    backup_dir = tmp_path / "backups"
    document_dir = tmp_path / "document_sources"
    fake_bin = tmp_path / "bin"
    document_dir.mkdir()
    fake_bin.mkdir()
    (document_dir / "project").mkdir()
    (document_dir / "project" / "source.txt").write_text("retained bytes")
    _write_executable(
        fake_bin / "pg_dump",
        "#!/usr/bin/env sh\nprintf 'CREATE TABLE projects(id text);\\n'\n",
    )

    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "CSIP_BACKUP_DIR": _shell_path(backup_dir),
        "CSIP_BACKUP_RETAIN_DAYS": "7",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "filesystem",
        "CSIP_DOCUMENT_STORAGE_PATH": _shell_path(document_dir),
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "paired-document-archive",
        "CSIP_DB_HOST": "unused",
        "CSIP_DB_PORT": "5432",
        "CSIP_DB_USER": "csip",
        "CSIP_DB_NAME": "csip",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "backup-postgres.sh")],
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )

    sql_backups = list(backup_dir.glob("csip_*.sql.gz"))
    document_backups = list(backup_dir.glob("csip_document_sources_*.tar.gz"))
    assert len(sql_backups) == 1
    assert len(document_backups) == 1
    sql_checksum = sql_backups[0].with_suffix(sql_backups[0].suffix + ".sha256")
    document_checksum = document_backups[0].with_suffix(document_backups[0].suffix + ".sha256")
    assert sql_checksum.exists()
    assert document_checksum.exists()
    assert sql_backups[0].name in sql_checksum.read_text()
    assert document_backups[0].name in document_checksum.read_text()
    assert ".tmp" not in sql_checksum.read_text()
    assert ".tmp" not in document_checksum.read_text()
    assert not list(backup_dir.glob(".csip_*.tmp*"))
    assert not (backup_dir / ".csip-backup.lock").exists()
    assert "Retained source backup complete" in result.stdout

    with gzip.open(sql_backups[0], "rt") as handle:
        assert "CREATE TABLE projects" in handle.read()
    with tarfile.open(document_backups[0], "r:gz") as archive:
        names = archive.getnames()
        assert any(name.endswith("project/source.txt") for name in names)


def test_backup_script_excludes_filesystem_temporary_write_remnants(tmp_path):
    backup_dir = tmp_path / "backups"
    document_dir = tmp_path / "document_sources"
    fake_bin = tmp_path / "bin"
    retained_dir = document_dir / "document-sources" / "project"
    readiness_dir = document_dir / "document-sources" / ".readiness"
    retained_dir.mkdir(parents=True)
    readiness_dir.mkdir(parents=True)
    fake_bin.mkdir()
    (retained_dir / "source.txt").write_text("retained bytes")
    (retained_dir / ".source.txt.123-deadbeef.tmp").write_text("partial retained bytes")
    (readiness_dir / "probe.bin").write_text("readiness probe")
    _write_executable(
        fake_bin / "pg_dump",
        "#!/usr/bin/env sh\nprintf 'CREATE TABLE projects(id text);\\n'",
    )

    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "CSIP_BACKUP_DIR": _shell_path(backup_dir),
        "CSIP_BACKUP_RETAIN_DAYS": "7",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "filesystem",
        "CSIP_DOCUMENT_STORAGE_PATH": _shell_path(document_dir),
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "paired-document-archive",
        "CSIP_DB_HOST": "unused",
        "CSIP_DB_PORT": "5432",
        "CSIP_DB_USER": "csip",
        "CSIP_DB_NAME": "csip",
    }

    subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "backup-postgres.sh")],
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )

    [document_backup] = list(backup_dir.glob("csip_document_sources_*.tar.gz"))
    with tarfile.open(document_backup, "r:gz") as archive:
        names = archive.getnames()

    assert any(name.endswith("document-sources/project/source.txt") for name in names)
    assert not any(name.endswith(".tmp") for name in names)
    assert not any("/.readiness" in name for name in names)


def test_backup_script_does_not_promote_partial_pg_dump(tmp_path):
    backup_dir = tmp_path / "backups"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_executable(
        fake_bin / "pg_dump",
        "#!/usr/bin/env sh\nprintf 'partial dump\\n'\nexit 7\n",
    )

    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "CSIP_BACKUP_DIR": _shell_path(backup_dir),
        "CSIP_BACKUP_RETAIN_DAYS": "7",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "postgres",
        "CSIP_DB_HOST": "unused",
        "CSIP_DB_PORT": "5432",
        "CSIP_DB_USER": "csip",
        "CSIP_DB_NAME": "csip",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "backup-postgres.sh")],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode != 0
    assert not list(backup_dir.glob("csip_*.sql.gz"))
    assert not list(backup_dir.glob("csip_*.sql.gz.sha256"))
    assert not list(backup_dir.glob(".csip_*.tmp*"))


def test_backup_script_rejects_concurrent_backup_lock_before_dump(tmp_path):
    backup_dir = tmp_path / "backups"
    fake_bin = tmp_path / "bin"
    pg_dump_log = tmp_path / "pg-dump-called.log"
    backup_dir.mkdir()
    fake_bin.mkdir()
    (backup_dir / ".csip-backup.lock").mkdir()
    (backup_dir / ".csip-backup.lock" / "owner").write_text("pid=123\n")
    _write_executable(
        fake_bin / "pg_dump",
        "#!/usr/bin/env sh\nprintf 'called\\n' > \"${PG_DUMP_LOG}\"\nprintf 'CREATE TABLE projects(id text);\\n'\n",
    )

    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "PG_DUMP_LOG": _shell_path(pg_dump_log),
        "CSIP_BACKUP_DIR": _shell_path(backup_dir),
        "CSIP_BACKUP_RETAIN_DAYS": "7",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "postgres",
        "CSIP_DB_HOST": "unused",
        "CSIP_DB_PORT": "5432",
        "CSIP_DB_USER": "csip",
        "CSIP_DB_NAME": "csip",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "backup-postgres.sh")],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert "stale backup lock exists" in result.stderr
    assert (backup_dir / ".csip-backup.lock" / "owner").exists()
    assert not pg_dump_log.exists()
    assert not list(backup_dir.glob("csip_*.sql.gz"))


def test_backup_script_does_not_promote_sql_when_document_archive_fails(tmp_path):
    backup_dir = tmp_path / "backups"
    document_dir = tmp_path / "document_sources"
    fake_bin = tmp_path / "bin"
    document_dir.mkdir()
    fake_bin.mkdir()
    (document_dir / "source.txt").write_text("retained bytes")
    _write_executable(
        fake_bin / "pg_dump",
        "#!/usr/bin/env sh\nprintf 'CREATE TABLE projects(id text);\\n'\n",
    )
    _write_executable(
        fake_bin / "tar",
        "#!/usr/bin/env sh\nwhile [ \"$#\" -gt 0 ] && [ \"$1\" != '-czf' ]; do shift; done\n[ \"$#\" -ge 2 ] || exit 8\nprintf 'partial archive' > \"$2\"\necho 'tar failed' >&2\nexit 9\n",
    )

    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "CSIP_BACKUP_DIR": _shell_path(backup_dir),
        "CSIP_BACKUP_RETAIN_DAYS": "7",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "filesystem",
        "CSIP_DOCUMENT_STORAGE_PATH": _shell_path(document_dir),
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "paired-document-archive",
        "CSIP_DB_HOST": "unused",
        "CSIP_DB_PORT": "5432",
        "CSIP_DB_USER": "csip",
        "CSIP_DB_NAME": "csip",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "backup-postgres.sh")],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 9
    assert "tar failed" in result.stderr
    assert not list(backup_dir.glob("csip_*.sql.gz"))
    assert not list(backup_dir.glob("csip_*.sql.gz.sha256"))
    assert not list(backup_dir.glob("csip_document_sources_*.tar.gz"))
    assert not list(backup_dir.glob("csip_document_sources_*.tar.gz.sha256"))
    assert not list(backup_dir.glob(".csip_*.tmp*"))


def test_backup_script_promotes_document_archive_before_sql_restore_point(tmp_path):
    backup_dir = tmp_path / "backups"
    document_dir = tmp_path / "document_sources"
    fake_bin = tmp_path / "bin"
    mv_log = tmp_path / "mv-calls.log"
    document_dir.mkdir()
    fake_bin.mkdir()
    (document_dir / "source.txt").write_text("retained bytes")
    _write_executable(
        fake_bin / "pg_dump",
        "#!/usr/bin/env sh\nprintf 'CREATE TABLE projects(id text);\\n'\n",
    )
    _write_executable(
        fake_bin / "mv",
        "#!/usr/bin/env sh\nprintf '%s -> %s\\n' \"$1\" \"$2\" >> \"${MV_LOG}\"\n/bin/mv \"$@\"\n",
    )

    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "MV_LOG": _shell_path(mv_log),
        "CSIP_BACKUP_DIR": _shell_path(backup_dir),
        "CSIP_BACKUP_RETAIN_DAYS": "7",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "filesystem",
        "CSIP_DOCUMENT_STORAGE_PATH": _shell_path(document_dir),
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "paired-document-archive",
        "CSIP_DB_HOST": "unused",
        "CSIP_DB_PORT": "5432",
        "CSIP_DB_USER": "csip",
        "CSIP_DB_NAME": "csip",
    }

    subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "backup-postgres.sh")],
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )

    moves = mv_log.read_text().splitlines()

    def first_move_index(suffix: str, *, excludes: tuple[str, ...] = ()) -> int:
        for index, move in enumerate(moves):
            if move.endswith(suffix) and not any(exclude in move for exclude in excludes):
                return index
        raise AssertionError(f"move ending with {suffix!r} not found in {moves!r}")

    document_archive_index = first_move_index(".tar.gz")
    document_checksum_index = first_move_index(".tar.gz.sha256")
    sql_archive_index = first_move_index(".sql.gz", excludes=("document_sources",))
    sql_checksum_index = first_move_index(".sql.gz.sha256", excludes=("document_sources",))

    assert document_archive_index < document_checksum_index < sql_archive_index < sql_checksum_index


def test_backup_script_uploads_document_archive_before_remote_sql_dump(tmp_path):
    backup_dir = tmp_path / "backups"
    document_dir = tmp_path / "document_sources"
    fake_bin = tmp_path / "bin"
    aws_log = tmp_path / "aws-calls.log"
    document_dir.mkdir()
    fake_bin.mkdir()
    (document_dir / "source.txt").write_text("retained bytes")
    _write_executable(
        fake_bin / "pg_dump",
        "#!/usr/bin/env sh\nprintf 'CREATE TABLE projects(id text);\\n'\n",
    )
    _write_executable(
        fake_bin / "aws",
        "#!/usr/bin/env sh\nprintf '%s\\n' \"$*\" >> \"${AWS_LOG}\"\n",
    )

    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "AWS_LOG": _shell_path(aws_log),
        "CSIP_BACKUP_DIR": _shell_path(backup_dir),
        "CSIP_BACKUP_RETAIN_DAYS": "7",
        "CSIP_BACKUP_S3_BUCKET": "backup-bucket",
        "CSIP_DOCUMENT_STORAGE_BACKEND": "filesystem",
        "CSIP_DOCUMENT_STORAGE_PATH": _shell_path(document_dir),
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "paired-document-archive",
        "CSIP_DB_HOST": "unused",
        "CSIP_DB_PORT": "5432",
        "CSIP_DB_USER": "csip",
        "CSIP_DB_NAME": "csip",
    }

    subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "backup-postgres.sh")],
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )

    calls = aws_log.read_text().splitlines()
    assert len(calls) == 4
    assert all(call.startswith("s3 cp ") for call in calls)
    assert "csip_document_sources_" in calls[0]
    assert "csip_document_sources_" in calls[1]
    assert "tar.gz.sha256" in calls[1]
    assert "csip_document_sources_" not in calls[2]
    assert "csip_" in calls[2]
    assert "sql.gz" in calls[2]
    assert "csip_document_sources_" not in calls[3]
    assert "sql.gz.sha256" in calls[3]


def test_backup_script_rejects_filesystem_without_paired_recovery_strategy(tmp_path):
    backup_dir = tmp_path / "backups"
    document_dir = tmp_path / "document_sources"
    document_dir.mkdir()

    env = {
        **os.environ,
        "CSIP_BACKUP_DIR": _shell_path(backup_dir),
        "CSIP_DOCUMENT_STORAGE_BACKEND": "filesystem",
        "CSIP_DOCUMENT_STORAGE_PATH": _shell_path(document_dir),
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "backup-postgres.sh")],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert "paired-document-archive is required" in result.stderr
    assert not list(backup_dir.glob("csip_*.sql.gz"))


def test_backup_script_rejects_s3_without_bucket_recovery_strategy(tmp_path):
    backup_dir = tmp_path / "backups"

    env = {
        **os.environ,
        "CSIP_BACKUP_DIR": _shell_path(backup_dir),
        "CSIP_DOCUMENT_STORAGE_BACKEND": "s3",
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "backup-postgres.sh")],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert "bucket-versioning" in result.stderr
    assert not list(backup_dir.glob("csip_*.sql.gz"))


def test_restore_validator_requires_document_archive_when_configured(tmp_path):
    backup_file = tmp_path / "csip_20260605_010203.sql.gz"
    backup_file.write_bytes(gzip.compress(b"SELECT 1;\n"))
    checksum = hashlib.sha256(backup_file.read_bytes()).hexdigest()
    backup_file.with_suffix(backup_file.suffix + ".sha256").write_text(
        f"{checksum}  {backup_file.name}\n", newline="\n"
    )

    env = {
        **os.environ,
        "CSIP_RESTORE_REQUIRE_CHECKSUM": "1",
        "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP": "1",
        "CSIP_RESTORE_VALIDATE_DB": "csip_restore_validate_test",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "restore-validate-postgres.sh"), _shell_path(backup_file)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert "Retained-source archive is required" in result.stderr


def test_restore_validator_requires_document_archive_for_paired_recovery_strategy(tmp_path):
    backup_file = tmp_path / "csip_20260605_010203.sql.gz"
    backup_file.write_bytes(gzip.compress(b"SELECT 1;\n"))
    checksum = hashlib.sha256(backup_file.read_bytes()).hexdigest()
    backup_file.with_suffix(backup_file.suffix + ".sha256").write_text(
        f"{checksum}  {backup_file.name}\n", newline="\n"
    )

    env = {
        **os.environ,
        "CSIP_RESTORE_REQUIRE_CHECKSUM": "1",
        "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP": "0",
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "paired-document-archive",
        "CSIP_RESTORE_VALIDATE_DB": "csip_restore_validate_test",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "restore-validate-postgres.sh"), _shell_path(backup_file)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert "Retained-source archive is required" in result.stderr
    assert "requires paired document archive validation" in result.stdout


def test_restore_validator_rejects_mismatched_explicit_document_archive(tmp_path):
    backup_file = tmp_path / "csip_20260605_010203.sql.gz"
    backup_file.write_bytes(gzip.compress(b"SELECT 1;\n"))
    checksum = hashlib.sha256(backup_file.read_bytes()).hexdigest()
    backup_file.with_suffix(backup_file.suffix + ".sha256").write_text(
        f"{checksum}  {backup_file.name}\n", newline="\n"
    )

    document_archive = tmp_path / "csip_document_sources_20260605_040506.tar.gz"
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "retained.txt").write_text("retained bytes")
    with tarfile.open(document_archive, "w:gz") as archive:
        archive.add(source_dir / "retained.txt", arcname="retained.txt")
    document_checksum = hashlib.sha256(document_archive.read_bytes()).hexdigest()
    document_archive.with_suffix(document_archive.suffix + ".sha256").write_text(
        f"{document_checksum}  {document_archive.name}\n", newline="\n"
    )

    env = {
        **os.environ,
        "CSIP_RESTORE_REQUIRE_CHECKSUM": "1",
        "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP": "1",
        "CSIP_RESTORE_DOCUMENT_BACKUP_FILE": _shell_path(document_archive),
        "CSIP_RESTORE_VALIDATE_DB": "csip_restore_validate_test",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "restore-validate-postgres.sh"), _shell_path(backup_file)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert "does not match SQL backup" in result.stderr
    assert "expected csip_document_sources_20260605_010203.tar.gz" in result.stderr


def test_restore_validator_requires_document_archive_checksum_when_sql_checksum_required(tmp_path):
    backup_file = tmp_path / "csip_20260605_010203.sql.gz"
    backup_file.write_bytes(gzip.compress(b"SELECT 1;\n"))
    backup_checksum = hashlib.sha256(backup_file.read_bytes()).hexdigest()
    backup_file.with_suffix(backup_file.suffix + ".sha256").write_text(
        f"{backup_checksum}  {backup_file.name}\n", newline="\n"
    )

    document_archive = tmp_path / "csip_document_sources_20260605_010203.tar.gz"
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "retained.txt").write_text("retained bytes")
    with tarfile.open(document_archive, "w:gz") as archive:
        archive.add(source_dir / "retained.txt", arcname="retained.txt")

    env = {
        **os.environ,
        "CSIP_RESTORE_REQUIRE_CHECKSUM": "1",
        "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP": "0",
        "CSIP_RESTORE_DOCUMENT_BACKUP_FILE": _shell_path(document_archive),
        "CSIP_RESTORE_VALIDATE_DB": "csip_restore_validate_test",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "restore-validate-postgres.sh"), _shell_path(backup_file)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert f"Checksum sidecar {_shell_path(document_archive)}.sha256 is required but missing" in result.stderr


def test_restore_validator_allows_optional_document_archive_without_checksum_in_non_strict_mode(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("dropdb", "createdb"):
        _write_executable(fake_bin / command, "#!/usr/bin/env sh\nexit 0\n")
    _write_executable(fake_bin / "psql", "#!/usr/bin/env sh\ncat >/dev/null\nexit 0\n")

    backup_file = tmp_path / "csip_20260605_010203.sql.gz"
    backup_file.write_bytes(gzip.compress(b"SELECT 1;\n"))

    document_archive = tmp_path / "csip_document_sources_20260605_010203.tar.gz"
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "retained.txt").write_text("retained bytes")
    with tarfile.open(document_archive, "w:gz") as archive:
        archive.add(source_dir / "retained.txt", arcname="retained.txt")

    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "CSIP_RESTORE_REQUIRE_CHECKSUM": "0",
        "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP": "0",
        "CSIP_RESTORE_DOCUMENT_BACKUP_FILE": _shell_path(document_archive),
        "CSIP_RESTORE_VALIDATE_DB": "csip_restore_validate_test",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "restore-validate-postgres.sh"), _shell_path(backup_file)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0
    assert f"No checksum sidecar found for {_shell_path(document_archive)}" in result.stdout
    assert "Retained-source archive validated" in result.stdout


def test_restore_validator_rejects_invalid_document_recovery_strategy(tmp_path):
    backup_file = tmp_path / "csip_20260605_010203.sql.gz"
    backup_file.write_bytes(gzip.compress(b"SELECT 1;\n"))

    env = {
        **os.environ,
        "CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY": "manual",
        "CSIP_RESTORE_VALIDATE_DB": "csip_restore_validate_test",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "restore-validate-postgres.sh"), _shell_path(backup_file)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert "Unsupported CSIP_DOCUMENT_STORAGE_RECOVERY_STRATEGY" in result.stderr


def test_restore_validator_rejects_invalid_embedding_dimension_env(tmp_path):
    backup_file = tmp_path / "csip_20260605_010203.sql.gz"
    backup_file.write_bytes(gzip.compress(b"SELECT 1;\n"))

    env = {
        **os.environ,
        "CSIP_EMBEDDING_DIMENSION": "1536px",
        "CSIP_RESTORE_VALIDATE_DB": "csip_restore_validate_test",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "restore-validate-postgres.sh"), _shell_path(backup_file)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1
    assert "CSIP_EMBEDDING_DIMENSION must be a positive integer" in result.stderr


def test_restore_validator_accepts_matching_document_archive(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("dropdb", "createdb"):
        _write_executable(fake_bin / command, "#!/usr/bin/env sh\nexit 0\n")
    _write_executable(fake_bin / "psql", "#!/usr/bin/env sh\ncat >/dev/null\nexit 0\n")

    backup_file = tmp_path / "csip_20260605_010203.sql.gz"
    backup_file.write_bytes(gzip.compress(b"SELECT 1;\n"))
    backup_checksum = hashlib.sha256(backup_file.read_bytes()).hexdigest()
    backup_file.with_suffix(backup_file.suffix + ".sha256").write_text(
        f"{backup_checksum}  {backup_file.name}\n", newline="\n"
    )

    document_archive = tmp_path / "csip_document_sources_20260605_010203.tar.gz"
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "retained.txt").write_text("retained bytes")
    with tarfile.open(document_archive, "w:gz") as archive:
        archive.add(source_dir / "retained.txt", arcname="retained.txt")
    document_checksum = hashlib.sha256(document_archive.read_bytes()).hexdigest()
    document_archive.with_suffix(document_archive.suffix + ".sha256").write_text(
        f"{document_checksum}  {document_archive.name}\n", newline="\n"
    )

    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "CSIP_RESTORE_REQUIRE_CHECKSUM": "1",
        "CSIP_RESTORE_REQUIRE_DOCUMENT_BACKUP": "1",
        "CSIP_RESTORE_VALIDATE_DB": "csip_restore_validate_test",
    }

    result = subprocess.run(
        ["sh", str(REPO_ROOT / "scripts" / "restore-validate-postgres.sh"), _shell_path(backup_file)],
        check=False,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0
    assert "Retained-source archive validated" in result.stdout
    assert "Restore validation succeeded" in result.stdout


def test_restore_validator_reports_enterprise_table_counts():
    script = (REPO_ROOT / "scripts" / "restore-validate-postgres.sh").read_text()

    for table_name in (
        "projects",
        "domains",
        "pages",
        "content_gaps",
        "seo_data",
        "topic_nodes",
        "competitor_domains",
        "competitor_pages",
        "document_sources",
        "document_events",
        "document_retention_approvals",
        "project_members",
        "gap_comments",
        "subscriptions",
        "usage_records",
        "crawl_runs",
        "crawl_run_urls",
        "strategy_runs",
        "strategy_recommendations",
        "strategy_recommendation_gap_links",
        "strategy_recommendation_events",
        "notifications",
        "audit_events",
    ):
        assert f"IF to_regclass('public.{table_name}')" in script

    for count_alias in (
        "project_count",
        "domain_count",
        "page_count",
        "content_gap_count",
        "seo_data_count",
        "topic_node_count",
        "competitor_domain_count",
        "competitor_page_count",
        "document_source_count",
        "document_event_count",
        "document_retention_approval_count",
        "project_member_count",
        "gap_comment_count",
        "subscription_count",
        "usage_record_count",
        "crawl_run_count",
        "crawl_run_url_count",
        "strategy_run_count",
        "strategy_recommendation_count",
        "strategy_recommendation_gap_link_count",
        "strategy_recommendation_event_count",
        "notification_count",
        "audit_event_count",
    ):
        assert count_alias in script

    for column_name in (
        "billing_mode_override",
        "billing_plan_override",
        "billing_override_notes",
        "billing_override_updated_by_user_id",
        "billing_override_updated_at",
        "project_id",
        "sitemap_url",
        "sitemap_lastmod",
        "sitemap_changefreq",
        "sitemap_priority",
        "source_type",
        "source_label",
        "source_trust_label",
        "created_by_user_id",
        "updated_by_user_id",
        "ingest_job_id",
        "storage_backend",
        "storage_key",
        "storage_bucket",
        "storage_etag",
        "extraction_status",
        "extraction_method",
        "document_source_id",
        "actor_user_id",
        "event_type",
        "event_metadata",
        "assigned_to_user_id",
        "last_activity_at",
        "initiated_by_user_id",
        "llm_provider",
        "llm_model",
        "prompt_version",
        "input_counts",
        "source_timestamps",
        "llm_attempts",
        "sitemap_comparison_snapshot",
        "recommendation_count",
        "strategy_run_id",
        "evidence_items",
        "reasoning",
        "status_updated_by_user_id",
        "status_updated_at",
        "recommendation_id",
        "gap_id",
    ):
        assert column_name in script
    assert "missing_enterprise_columns text" in script
    assert "string_agg(" in script
    assert "expected.table_name || '.' || expected.column_name" in script
    assert "critical enterprise feature columns are missing after restore: %" in script


def test_restore_validator_checks_pgvector_embedding_dimension():
    script = (REPO_ROOT / "scripts" / "restore-validate-postgres.sh").read_text()

    assert 'EXPECTED_EMBEDDING_DIMENSION="${CSIP_EMBEDDING_DIMENSION:-1024}"' in script
    assert "format_type(a.atttypid, a.atttypmod)" in script
    assert "vector_embedding_column_type" in script
    assert "vector_chunks.embedding is % but CSIP_EMBEDDING_DIMENSION=%" in script
