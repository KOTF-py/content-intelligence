import asyncio
import hashlib
import uuid
from types import SimpleNamespace
from typing import ClassVar

import pytest

from storage import document_storage


class FakeS3NotFound(Exception):
    response: ClassVar[dict] = {
        "Error": {"Code": "NoSuchKey"},
        "ResponseMetadata": {"HTTPStatusCode": 404},
    }


def test_postgres_document_storage_keeps_bytes(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "postgres")

    stored = asyncio.run(document_storage.store_document_bytes(
        project_id="project-1",
        document_source_id="source-1",
        filename="source.txt",
        content_bytes=b"hello",
        content_type="text/plain",
        sha256="unused",
    ))

    assert stored.storage_backend == "postgres"
    assert stored.content_bytes == b"hello"
    assert stored.storage_key is None


def test_filesystem_document_storage_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
    monkeypatch.setattr(document_storage.settings, "document_storage_path", str(tmp_path))
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")
    content = b"durable bytes"
    fsynced_directories = []
    monkeypatch.setattr(
        document_storage,
        "_fsync_directory",
        lambda path: fsynced_directories.append(path),
    )

    stored = asyncio.run(document_storage.store_document_bytes(
        project_id="project/../one",
        document_source_id="source-1",
        filename="../source.txt",
        content_bytes=content,
        content_type="text/plain",
        sha256=hashlib.sha256(content).hexdigest(),
    ))

    assert stored.storage_backend == "filesystem"
    assert stored.content_bytes is None
    assert stored.storage_key == "uploads/project_one/source-1.txt"
    assert fsynced_directories == [
        tmp_path,
        tmp_path / "uploads",
        tmp_path / "uploads" / "project_one",
    ]

    source = SimpleNamespace(
        storage_backend=stored.storage_backend,
        storage_key=stored.storage_key,
        storage_bucket=None,
        content_bytes=None,
    )
    assert asyncio.run(document_storage.read_document_bytes(source)) == b"durable bytes"
    assert asyncio.run(document_storage.delete_document_bytes(source)) is True
    assert fsynced_directories == [
        tmp_path,
        tmp_path / "uploads",
        tmp_path / "uploads" / "project_one",
        tmp_path / "uploads" / "project_one",
    ]
    assert asyncio.run(document_storage.delete_document_bytes(source)) is False


def test_document_storage_preserves_nested_safe_prefix(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "prod/document-sources")

    assert (
        document_storage.build_storage_key("project-1", "source-1", "source.txt")
        == "prod/document-sources/project-1/source-1.txt"
    )


def test_document_storage_rejects_unsafe_configured_prefix(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "/document-sources")

    with pytest.raises(document_storage.DocumentStorageError, match="CSIP_DOCUMENT_STORAGE_S3_PREFIX"):
        document_storage.build_project_storage_prefix("project-1")

    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "document-sources/../other")

    with pytest.raises(document_storage.DocumentStorageError, match="CSIP_DOCUMENT_STORAGE_S3_PREFIX"):
        document_storage.build_project_storage_prefix("project-1")


def test_filesystem_document_storage_fsyncs_new_directory_chain(tmp_path, monkeypatch):
    content_path = tmp_path / "uploads" / "project-1" / "source-1.txt"
    fsynced_directories = []
    monkeypatch.setattr(
        document_storage,
        "_fsync_directory",
        lambda path: fsynced_directories.append(path),
    )

    document_storage._write_file(content_path, b"durable")

    assert fsynced_directories == [
        tmp_path,
        tmp_path / "uploads",
        tmp_path / "uploads" / "project-1",
    ]
    assert content_path.read_bytes() == b"durable"


def test_filesystem_document_storage_does_not_recreate_existing_directory_chain(tmp_path, monkeypatch):
    content_dir = tmp_path / "uploads" / "project-1"
    content_dir.mkdir(parents=True)
    fsynced_directories = []
    monkeypatch.setattr(
        document_storage,
        "_fsync_directory",
        lambda path: fsynced_directories.append(path),
    )

    document_storage._write_file(content_dir / "source-1.txt", b"durable")

    assert fsynced_directories == [content_dir]


def test_filesystem_document_storage_uses_unique_temp_paths(tmp_path, monkeypatch):
    content_path = tmp_path / "uploads" / "project-1" / "source-1.txt"
    seen_temp_paths = []
    uuid_values = iter([
        uuid.UUID("00000000-0000-0000-0000-000000000001"),
        uuid.UUID("00000000-0000-0000-0000-000000000002"),
    ])

    original_replace = document_storage._replace_file

    def record_replace(self, target):
        seen_temp_paths.append(self)
        return original_replace(self, target)

    monkeypatch.setattr(document_storage.uuid, "uuid4", lambda: next(uuid_values))
    monkeypatch.setattr(document_storage, "_replace_file", record_replace)
    monkeypatch.setattr(document_storage, "_fsync_directory", lambda _path: None)

    document_storage._write_file(content_path, b"first")
    document_storage._write_file(content_path, b"second")

    assert [path.name for path in seen_temp_paths] == [
        f".source-1.txt.{document_storage.os.getpid()}-00000000000000000000000000000001.tmp",
        f".source-1.txt.{document_storage.os.getpid()}-00000000000000000000000000000002.tmp",
    ]
    assert content_path.read_bytes() == b"second"
    assert list(content_path.parent.glob(".*.tmp")) == []


def test_filesystem_document_storage_write_errors_are_storage_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
    monkeypatch.setattr(document_storage.settings, "document_storage_path", str(tmp_path))

    def fail_write(_path, _content):
        raise OSError("disk full")

    monkeypatch.setattr(document_storage, "_write_file", fail_write)

    with pytest.raises(document_storage.DocumentStorageError, match="filesystem storage"):
        asyncio.run(document_storage.store_document_bytes(
            project_id="project-1",
            document_source_id="source-1",
            filename="source.txt",
            content_bytes=b"hello",
            content_type="text/plain",
            sha256="unused",
        ))


def test_filesystem_document_storage_verifies_written_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
    monkeypatch.setattr(document_storage.settings, "document_storage_path", str(tmp_path))
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")
    content = b"durable bytes"

    def corrupt_write(path, _content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"corrupt")

    monkeypatch.setattr(document_storage, "_write_file", corrupt_write)

    with pytest.raises(document_storage.DocumentStorageError, match="verification failed"):
        asyncio.run(document_storage.store_document_bytes(
            project_id="project-1",
            document_source_id="source-1",
            filename="source.txt",
            content_bytes=content,
            content_type="text/plain",
            sha256=hashlib.sha256(content).hexdigest(),
        ))

    assert not list(tmp_path.rglob("*.*"))


def test_filesystem_document_storage_surfaces_cleanup_failure_after_verification_error(tmp_path, monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
    monkeypatch.setattr(document_storage.settings, "document_storage_path", str(tmp_path))
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")
    content = b"durable bytes"

    def corrupt_write(path, _content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"corrupt")

    def fail_delete(_path):
        raise OSError("stale mount")

    monkeypatch.setattr(document_storage, "_write_file", corrupt_write)
    monkeypatch.setattr(document_storage, "_delete_file", fail_delete)

    with pytest.raises(document_storage.DocumentStorageError, match="cleanup failed: stale mount") as exc_info:
        asyncio.run(document_storage.store_document_bytes(
            project_id="project-1",
            document_source_id="source-1",
            filename="source.txt",
            content_bytes=content,
            content_type="text/plain",
            sha256=hashlib.sha256(content).hexdigest(),
        ))

    assert isinstance(exc_info.value.__cause__, document_storage.DocumentStorageError)
    assert "verification failed" in str(exc_info.value.__cause__)
    assert list(tmp_path.rglob("*.txt"))


def test_filesystem_document_storage_delete_errors_are_storage_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
    monkeypatch.setattr(document_storage.settings, "document_storage_path", str(tmp_path))

    def fail_delete(_path):
        raise OSError("stale mount")

    monkeypatch.setattr(document_storage, "_delete_file", fail_delete)

    source = SimpleNamespace(
        storage_backend="filesystem",
        storage_key="uploads/project-1/source-1.txt",
        storage_bucket=None,
        content_bytes=None,
    )

    with pytest.raises(document_storage.DocumentStorageError, match="filesystem storage"):
        asyncio.run(document_storage.delete_document_bytes(source))


def test_filesystem_document_storage_lists_project_objects(tmp_path, monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
    monkeypatch.setattr(document_storage.settings, "document_storage_path", str(tmp_path))
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")

    project_dir = tmp_path / "uploads" / "project-1"
    project_dir.mkdir(parents=True)
    (project_dir / "source-1.txt").write_bytes(b"one")
    (project_dir / ".source-2.txt.123.tmp").write_bytes(b"partial")
    other_dir = tmp_path / "uploads" / "project-2"
    other_dir.mkdir(parents=True)
    (other_dir / "source-3.txt").write_bytes(b"other")

    objects = asyncio.run(document_storage.list_project_document_storage_objects("project-1"))

    assert [item.storage_key for item in objects] == [
        "uploads/project-1/.source-2.txt.123.tmp",
        "uploads/project-1/source-1.txt",
    ]
    assert [item.storage_backend for item in objects] == ["filesystem", "filesystem"]
    assert [item.byte_size for item in objects] == [7, 3]


def test_filesystem_document_storage_readiness_probe(tmp_path, monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
    monkeypatch.setattr(document_storage.settings, "document_storage_path", str(tmp_path))
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")

    result = asyncio.run(document_storage.verify_document_storage_ready())

    assert result == {
        "backend": "filesystem",
        "path": str(tmp_path.resolve()),
        "prefix": "uploads",
        "writable": True,
        "read_verified": True,
        "delete_verified": True,
    }
    assert list(tmp_path.iterdir()) == []


def test_filesystem_document_storage_readiness_fsyncs_new_storage_root(tmp_path, monkeypatch):
    storage_root = tmp_path / "retained-sources"
    fsynced_directories = []
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
    monkeypatch.setattr(document_storage.settings, "document_storage_path", str(storage_root))
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")
    monkeypatch.setattr(
        document_storage,
        "_fsync_directory",
        lambda path: fsynced_directories.append(path),
    )

    result = asyncio.run(document_storage.verify_document_storage_ready())

    assert result["backend"] == "filesystem"
    assert result["path"] == str(storage_root.resolve())
    assert tmp_path in fsynced_directories
    assert storage_root.exists()
    assert list(storage_root.iterdir()) == []


def test_filesystem_document_storage_readiness_detects_corrupt_write(tmp_path, monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "filesystem")
    monkeypatch.setattr(document_storage.settings, "document_storage_path", str(tmp_path))
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")

    def corrupt_write(path, _content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"corrupt")

    monkeypatch.setattr(document_storage, "_write_file", corrupt_write)

    with pytest.raises(document_storage.DocumentStorageError, match="verification failed"):
        asyncio.run(document_storage.verify_document_storage_ready())

    assert not list(tmp_path.rglob("*.*"))


def test_s3_document_storage_readiness_requires_bucket(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "s3")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_bucket", None)

    with pytest.raises(document_storage.DocumentStorageError, match="bucket is not configured"):
        asyncio.run(document_storage.verify_document_storage_ready())


def test_s3_document_storage_readiness_probe(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "s3")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_bucket", "source-bucket")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_endpoint_url", "https://objects.test")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_region", "hel1")
    content = b"csip document storage readiness"
    sha256 = hashlib.sha256(content).hexdigest()
    calls = []

    class FakeBody:
        def read(self):
            return content

    class FakeS3Client:
        def __init__(self):
            self.deleted = False

        def head_bucket(self, **kwargs):
            calls.append(("head_bucket", kwargs))
            return {}

        def put_object(self, **kwargs):
            calls.append(("put", kwargs))
            return {"ETag": '"readiness-etag"'}

        def head_object(self, **kwargs):
            calls.append(("head", kwargs))
            if self.deleted:
                raise FakeS3NotFound()
            return {"ContentLength": len(content), "Metadata": {"sha256": sha256}}

        def get_object(self, **kwargs):
            calls.append(("get", kwargs))
            return {"Body": FakeBody()}

        def delete_object(self, **kwargs):
            calls.append(("delete", kwargs))
            self.deleted = True
            return {}

    monkeypatch.setattr(document_storage, "_s3_client", lambda: FakeS3Client())

    result = asyncio.run(document_storage.verify_document_storage_ready())

    assert result == {
        "backend": "s3",
        "bucket": "source-bucket",
        "prefix": "uploads",
        "endpoint_url": "https://objects.test",
        "region": "hel1",
        "writable": True,
        "read_verified": True,
        "delete_verified": True,
    }
    probe_key = calls[1][1]["Key"]
    assert probe_key.startswith("uploads/.readiness/")
    assert probe_key.endswith(".bin")
    assert [call[0] for call in calls] == ["head_bucket", "put", "head", "get", "delete", "head"]
    assert calls[1][1] == {
        "Bucket": "source-bucket",
        "Key": probe_key,
        "Body": content,
        "ContentType": "application/octet-stream",
        "Metadata": {"sha256": sha256},
    }
    assert calls[2][1] == {"Bucket": "source-bucket", "Key": probe_key}
    assert calls[3][1] == {"Bucket": "source-bucket", "Key": probe_key}
    assert calls[4][1] == {"Bucket": "source-bucket", "Key": probe_key}
    assert calls[5][1] == {"Bucket": "source-bucket", "Key": probe_key}


def test_s3_document_storage_readiness_deletes_probe_when_readback_fails(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "s3")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_bucket", "source-bucket")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")
    content = b"csip document storage readiness"
    sha256 = hashlib.sha256(content).hexdigest()
    calls = []

    class FakeBody:
        def read(self):
            return b"corrupt"

    class FakeS3Client:
        def __init__(self):
            self.deleted = False

        def head_bucket(self, **kwargs):
            calls.append(("head_bucket", kwargs))
            return {}

        def put_object(self, **kwargs):
            calls.append(("put", kwargs))
            return {"ETag": '"readiness-etag"'}

        def head_object(self, **kwargs):
            calls.append(("head", kwargs))
            if self.deleted:
                raise FakeS3NotFound()
            return {"ContentLength": len(content), "Metadata": {"sha256": sha256}}

        def get_object(self, **kwargs):
            calls.append(("get", kwargs))
            return {"Body": FakeBody()}

        def delete_object(self, **kwargs):
            calls.append(("delete", kwargs))
            self.deleted = True
            return {}

    monkeypatch.setattr(document_storage, "_s3_client", lambda: FakeS3Client())

    with pytest.raises(document_storage.DocumentStorageError, match="read-back failed"):
        asyncio.run(document_storage.verify_document_storage_ready())

    probe_key = calls[1][1]["Key"]
    assert [call[0] for call in calls] == ["head_bucket", "put", "head", "get", "delete", "head"]
    assert calls[-1][1] == {"Bucket": "source-bucket", "Key": probe_key}


def test_s3_document_storage_verifies_written_object(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "s3")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_bucket", "source-bucket")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")
    content = b"durable object bytes"
    sha256 = hashlib.sha256(content).hexdigest()
    calls = []

    class FakeBody:
        def read(self):
            return content

    class FakeS3Client:
        def put_object(self, **kwargs):
            calls.append(("put", kwargs))
            return {"ETag": '"etag-1"'}

        def head_object(self, **kwargs):
            calls.append(("head", kwargs))
            return {
                "ContentLength": len(content),
                "Metadata": {"sha256": sha256},
            }

        def get_object(self, **kwargs):
            calls.append(("get", kwargs))
            return {"Body": FakeBody()}

    monkeypatch.setattr(document_storage, "_s3_client", lambda: FakeS3Client())

    stored = asyncio.run(document_storage.store_document_bytes(
        project_id="project-1",
        document_source_id="source-1",
        filename="source.pdf",
        content_bytes=content,
        content_type="application/pdf",
        sha256=sha256,
    ))

    assert stored.storage_backend == "s3"
    assert stored.storage_bucket == "source-bucket"
    assert stored.storage_key == "uploads/project-1/source-1.pdf"
    assert stored.storage_etag == "etag-1"
    assert calls == [
        (
            "put",
            {
                "Bucket": "source-bucket",
                "Key": "uploads/project-1/source-1.pdf",
                "Body": content,
                "ContentType": "application/pdf",
                "Metadata": {"sha256": sha256},
            },
        ),
        (
            "head",
            {
                "Bucket": "source-bucket",
                "Key": "uploads/project-1/source-1.pdf",
            },
        ),
        (
            "get",
            {
                "Bucket": "source-bucket",
                "Key": "uploads/project-1/source-1.pdf",
            },
        ),
    ]


def test_s3_document_storage_deletes_object_when_verification_fails(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "s3")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_bucket", "source-bucket")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")
    content = b"durable object bytes"
    sha256 = hashlib.sha256(content).hexdigest()
    calls = []

    class FakeS3Client:
        def __init__(self):
            self.deleted = False

        def put_object(self, **kwargs):
            calls.append(("put", kwargs))
            return {"ETag": '"etag-1"'}

        def head_object(self, **kwargs):
            calls.append(("head", kwargs))
            if self.deleted:
                raise FakeS3NotFound()
            return {
                "ContentLength": len(content) - 1,
                "Metadata": {"sha256": sha256},
            }

        def delete_object(self, **kwargs):
            calls.append(("delete", kwargs))
            self.deleted = True
            return {}

    monkeypatch.setattr(document_storage, "_s3_client", lambda: FakeS3Client())

    with pytest.raises(document_storage.DocumentStorageError, match="verification failed"):
        asyncio.run(document_storage.store_document_bytes(
            project_id="project-1",
            document_source_id="source-1",
            filename="source.pdf",
            content_bytes=content,
            content_type="application/pdf",
            sha256=sha256,
        ))

    assert [call[0] for call in calls] == ["put", "head", "delete", "head"]
    assert calls[-2] == (
        "delete",
        {
            "Bucket": "source-bucket",
            "Key": "uploads/project-1/source-1.pdf",
        },
    )
    assert calls[-1] == (
        "head",
        {
            "Bucket": "source-bucket",
            "Key": "uploads/project-1/source-1.pdf",
        },
    )


def test_s3_document_storage_deletes_object_when_readback_verification_fails(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "s3")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_bucket", "source-bucket")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")
    content = b"durable object bytes"
    sha256 = hashlib.sha256(content).hexdigest()
    calls = []

    class FakeBody:
        def read(self):
            return b"corrupt object bytes"

    class FakeS3Client:
        def __init__(self):
            self.deleted = False

        def put_object(self, **kwargs):
            calls.append(("put", kwargs))
            return {"ETag": '"etag-1"'}

        def head_object(self, **kwargs):
            calls.append(("head", kwargs))
            if self.deleted:
                raise FakeS3NotFound()
            return {
                "ContentLength": len(content),
                "Metadata": {"sha256": sha256},
            }

        def get_object(self, **kwargs):
            calls.append(("get", kwargs))
            return {"Body": FakeBody()}

        def delete_object(self, **kwargs):
            calls.append(("delete", kwargs))
            self.deleted = True
            return {}

    monkeypatch.setattr(document_storage, "_s3_client", lambda: FakeS3Client())

    with pytest.raises(document_storage.DocumentStorageError, match="read-back verification failed"):
        asyncio.run(document_storage.store_document_bytes(
            project_id="project-1",
            document_source_id="source-1",
            filename="source.pdf",
            content_bytes=content,
            content_type="application/pdf",
            sha256=sha256,
        ))

    assert [call[0] for call in calls] == ["put", "head", "get", "delete", "head"]
    assert calls[-2] == (
        "delete",
        {
            "Bucket": "source-bucket",
            "Key": "uploads/project-1/source-1.pdf",
        },
    )
    assert calls[-1] == (
        "head",
        {
            "Bucket": "source-bucket",
            "Key": "uploads/project-1/source-1.pdf",
        },
    )


def test_s3_document_storage_surfaces_cleanup_failure_after_verification_error(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_backend", "s3")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_bucket", "source-bucket")
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_prefix", "uploads")
    content = b"durable object bytes"
    sha256 = hashlib.sha256(content).hexdigest()
    calls = []

    class FakeS3Client:
        def put_object(self, **kwargs):
            calls.append(("put", kwargs))
            return {"ETag": '"etag-1"'}

        def head_object(self, **kwargs):
            calls.append(("head", kwargs))
            return {
                "ContentLength": len(content) - 1,
                "Metadata": {"sha256": sha256},
            }

        def delete_object(self, **kwargs):
            calls.append(("delete", kwargs))
            raise RuntimeError("delete denied")

    monkeypatch.setattr(document_storage, "_s3_client", lambda: FakeS3Client())

    with pytest.raises(document_storage.DocumentStorageError, match="cleanup failed: Failed to delete document from S3") as exc_info:
        asyncio.run(document_storage.store_document_bytes(
            project_id="project-1",
            document_source_id="source-1",
            filename="source.pdf",
            content_bytes=content,
            content_type="application/pdf",
            sha256=sha256,
        ))

    assert isinstance(exc_info.value.__cause__, document_storage.DocumentStorageError)
    assert "verification failed" in str(exc_info.value.__cause__)
    assert [call[0] for call in calls] == ["put", "head", "delete"]


def test_s3_document_storage_delete_verifies_object_is_gone(monkeypatch):
    monkeypatch.setattr(document_storage.settings, "document_storage_s3_bucket", "source-bucket")
    calls = []

    class FakeS3Client:
        def __init__(self):
            self.deleted = False

        def delete_object(self, **kwargs):
            calls.append(("delete", kwargs))
            self.deleted = True
            return {}

        def head_object(self, **kwargs):
            calls.append(("head", kwargs))
            if self.deleted:
                raise FakeS3NotFound()
            return {"ContentLength": 12, "Metadata": {}}

    monkeypatch.setattr(document_storage, "_s3_client", lambda: FakeS3Client())

    assert document_storage._delete_s3_object("source-bucket", "uploads/project-1/source-1.pdf") is True
    assert calls == [
        ("delete", {"Bucket": "source-bucket", "Key": "uploads/project-1/source-1.pdf"}),
        ("head", {"Bucket": "source-bucket", "Key": "uploads/project-1/source-1.pdf"}),
    ]


def test_s3_document_storage_delete_fails_when_object_remains(monkeypatch):
    calls = []

    class FakeS3Client:
        def delete_object(self, **kwargs):
            calls.append(("delete", kwargs))
            return {}

        def head_object(self, **kwargs):
            calls.append(("head", kwargs))
            return {"ContentLength": 12, "Metadata": {}}

    monkeypatch.setattr(document_storage, "_s3_client", lambda: FakeS3Client())

    with pytest.raises(document_storage.DocumentStorageError, match="deletion verification failed"):
        document_storage._delete_s3_object("source-bucket", "uploads/project-1/source-1.pdf")

    assert [call[0] for call in calls] == ["delete", "head"]
