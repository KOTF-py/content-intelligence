"""Durable storage for retained source document bytes."""

import asyncio
import hashlib
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from config import settings


class DocumentStorageError(RuntimeError):
    """Raised when source document bytes cannot be stored or read."""


_STORAGE_PREFIX_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.=-]{0,127}$")


@dataclass(frozen=True)
class StoredDocument:
    storage_backend: str
    content_bytes: bytes | None = None
    storage_key: str | None = None
    storage_bucket: str | None = None
    storage_etag: str | None = None


@dataclass(frozen=True)
class StoredDocumentObject:
    storage_backend: str
    storage_key: str
    storage_bucket: str | None = None
    byte_size: int | None = None
    last_modified: datetime | None = None


def _safe_segment(value: str, fallback: str = "item") -> str:
    segment = re.sub(r"[^A-Za-z0-9_.=-]+", "_", value.strip())
    segment = re.sub(r"_+", "_", segment.replace("..", "_"))
    return (segment.strip("._-") or fallback)[:128]


def _safe_extension(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,16}", suffix):
        return suffix
    return ".bin"


def _normalize_storage_prefix(prefix: str | None) -> str:
    raw_prefix = (prefix or "").strip()
    if not raw_prefix:
        raise DocumentStorageError("CSIP_DOCUMENT_STORAGE_S3_PREFIX cannot be empty")
    if len(raw_prefix) > 512:
        raise DocumentStorageError("CSIP_DOCUMENT_STORAGE_S3_PREFIX cannot exceed 512 characters")
    if raw_prefix.startswith("/") or raw_prefix.endswith("/") or "\\" in raw_prefix or "//" in raw_prefix:
        raise DocumentStorageError(
            "CSIP_DOCUMENT_STORAGE_S3_PREFIX must be a relative storage namespace without leading, trailing, or repeated slashes"
        )
    segments = raw_prefix.split("/")
    if any(segment in {"", ".", ".."} or not _STORAGE_PREFIX_SEGMENT_RE.fullmatch(segment) for segment in segments):
        raise DocumentStorageError(
            "CSIP_DOCUMENT_STORAGE_S3_PREFIX segments must start with a letter or number and contain only letters, numbers, '.', '_', '=', or '-'"
        )
    return "/".join(segments)


def _storage_prefix() -> str:
    return _normalize_storage_prefix(settings.document_storage_s3_prefix or "document-sources")


def build_project_storage_prefix(project_id: str) -> str:
    project_segment = _safe_segment(project_id, "project")
    return f"{_storage_prefix()}/{project_segment}"


def build_storage_key(project_id: str, document_source_id: str, filename: str) -> str:
    source_segment = _safe_segment(document_source_id, "source")
    return f"{build_project_storage_prefix(project_id)}/{source_segment}{_safe_extension(filename)}"


def _filesystem_root() -> Path:
    return Path(settings.document_storage_path).expanduser().resolve()


def _filesystem_path(storage_key: str) -> Path:
    root = _filesystem_root()
    path = (root / storage_key).resolve()
    if not path.is_relative_to(root):
        raise DocumentStorageError("Document storage key resolved outside storage root")
    return path


def _fsync_directory(path: Path) -> None:
    """Persist directory-entry changes after atomic file replacement."""
    # Windows does not support POSIX directory fsync. File replacement
    # uses the native write-through flag below. Deletion durability still
    # depends on the filesystem's metadata journal on that platform.
    if os.name == "nt":
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _ensure_directory_durable(path: Path) -> None:
    """Create a directory tree and fsync each new directory entry."""
    missing: list[Path] = []
    current = path
    while not current.exists():
        missing.append(current)
        parent = current.parent
        if parent == current:
            break
        current = parent

    path.mkdir(parents=True, exist_ok=True)
    if not path.is_dir():
        raise NotADirectoryError(path)

    for directory in reversed(missing):
        _fsync_directory(directory.parent)


def _replace_file(source: Path, destination: Path) -> None:
    if os.name != "nt":
        source.replace(destination)
        return
    import ctypes
    from ctypes import wintypes

    move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
    move.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    move.restype = wintypes.BOOL
    replace_existing, write_through = 0x1, 0x8
    if not move(str(source), str(destination), replace_existing | write_through):
        raise ctypes.WinError(ctypes.get_last_error())


def _write_file(path: Path, content_bytes: bytes) -> None:
    _ensure_directory_durable(path.parent)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}-{uuid.uuid4().hex}.tmp")
    try:
        with tmp_path.open("wb") as handle:
            handle.write(content_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_file(tmp_path, path)
        _fsync_directory(path.parent)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


def _read_file(path: Path) -> bytes:
    return path.read_bytes()


def _delete_file(path: Path) -> bool:
    try:
        path.unlink()
        _fsync_directory(path.parent)
        return True
    except FileNotFoundError:
        return False


def _verify_filesystem_object(storage_key: str, byte_size: int, sha256: str) -> None:
    try:
        content = _read_file(_filesystem_path(storage_key))
    except FileNotFoundError as exc:
        raise DocumentStorageError("Stored filesystem document verification failed") from exc
    except OSError as exc:
        raise DocumentStorageError("Failed to verify document in filesystem storage") from exc

    if len(content) != byte_size or (sha256 and hashlib.sha256(content).hexdigest() != sha256):
        raise DocumentStorageError("Stored filesystem document verification failed")


def _list_filesystem_objects(prefix: str) -> list[StoredDocumentObject]:
    root = _filesystem_root()
    base_path = _filesystem_path(prefix)
    if not base_path.exists():
        return []
    if not base_path.is_dir():
        raise DocumentStorageError("Document storage prefix is not a directory")

    objects = []
    for path in base_path.rglob("*"):
        if not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError as exc:
            raise DocumentStorageError("Failed to inspect filesystem document storage") from exc
        objects.append(
            StoredDocumentObject(
                storage_backend="filesystem",
                storage_key=path.relative_to(root).as_posix(),
                byte_size=stat.st_size,
                last_modified=datetime.fromtimestamp(stat.st_mtime, UTC),
            )
        )
    return sorted(objects, key=lambda item: item.storage_key)


def _s3_client():
    try:
        import boto3
    except ImportError as exc:
        raise DocumentStorageError("boto3 is required for S3 document storage") from exc

    kwargs = {}
    try:
        from botocore.config import Config

        kwargs["config"] = Config(
            connect_timeout=2,
            read_timeout=2,
            retries={"max_attempts": 1},
        )
    except ImportError:
        logging.getLogger(__name__).debug("Botocore config unavailable")
    if settings.document_storage_s3_endpoint_url:
        kwargs["endpoint_url"] = settings.document_storage_s3_endpoint_url
    if settings.document_storage_s3_region:
        kwargs["region_name"] = settings.document_storage_s3_region
    if settings.document_storage_s3_access_key_id and settings.document_storage_s3_secret_access_key:
        kwargs["aws_access_key_id"] = settings.document_storage_s3_access_key_id
        kwargs["aws_secret_access_key"] = settings.document_storage_s3_secret_access_key
    return boto3.client("s3", **kwargs)


def _put_s3_object(
    storage_key: str,
    content_bytes: bytes,
    content_type: str | None,
    sha256: str,
) -> str | None:
    bucket = settings.document_storage_s3_bucket
    if not bucket:
        raise DocumentStorageError("S3 document storage bucket is not configured")

    try:
        response = _s3_client().put_object(
            Bucket=bucket,
            Key=storage_key,
            Body=content_bytes,
            ContentType=content_type or "application/octet-stream",
            Metadata={"sha256": sha256},
        )
    except Exception as exc:
        raise DocumentStorageError("Failed to store document in S3") from exc
    return (response.get("ETag") or "").strip('"') or None


def _verify_s3_object(storage_bucket: str, storage_key: str, byte_size: int, sha256: str) -> None:
    try:
        client = _s3_client()
        response = client.head_object(Bucket=storage_bucket, Key=storage_key)
    except Exception as exc:
        raise DocumentStorageError("Failed to verify document in S3") from exc

    actual_size = response.get("ContentLength")
    metadata = response.get("Metadata") or {}
    actual_sha256 = metadata.get("sha256")
    if actual_size != byte_size or actual_sha256 != sha256:
        raise DocumentStorageError("Stored S3 document verification failed")

    try:
        body = client.get_object(Bucket=storage_bucket, Key=storage_key)["Body"].read()
    except Exception as exc:
        raise DocumentStorageError("Failed to verify document read-back from S3") from exc
    if len(body) != byte_size or hashlib.sha256(body).hexdigest() != sha256:
        raise DocumentStorageError("Stored S3 document read-back verification failed")


def _get_s3_object(storage_bucket: str, storage_key: str) -> bytes:
    try:
        response = _s3_client().get_object(Bucket=storage_bucket, Key=storage_key)
        return response["Body"].read()
    except Exception as exc:
        raise DocumentStorageError("Failed to read document from S3") from exc


def _delete_s3_object(storage_bucket: str, storage_key: str) -> bool:
    try:
        client = _s3_client()
        client.delete_object(Bucket=storage_bucket, Key=storage_key)
    except Exception as exc:
        raise DocumentStorageError("Failed to delete document from S3") from exc
    _verify_s3_object_absent(client, storage_bucket, storage_key)
    return True


def _is_s3_not_found_error(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    error = response.get("Error") or {}
    metadata = response.get("ResponseMetadata") or {}
    code = str(error.get("Code") or "").strip().lower()
    status = metadata.get("HTTPStatusCode")
    return status == 404 or code in {"404", "notfound", "no such key", "nosuchkey"}


def _verify_s3_object_absent(client, storage_bucket: str, storage_key: str) -> None:
    try:
        client.head_object(Bucket=storage_bucket, Key=storage_key)
    except Exception as exc:
        if _is_s3_not_found_error(exc):
            return
        raise DocumentStorageError("Failed to verify S3 document deletion") from exc
    raise DocumentStorageError("S3 document deletion verification failed")


def _list_s3_objects(prefix: str) -> list[StoredDocumentObject]:
    bucket = settings.document_storage_s3_bucket
    if not bucket:
        raise DocumentStorageError("S3 document storage bucket is not configured")

    try:
        client = _s3_client()
        paginator = client.get_paginator("list_objects_v2")
        pages = paginator.paginate(Bucket=bucket, Prefix=f"{prefix.rstrip('/')}/")
        objects = []
        for page in pages:
            for item in page.get("Contents", []):
                storage_key = item.get("Key")
                if not storage_key:
                    continue
                objects.append(
                    StoredDocumentObject(
                        storage_backend="s3",
                        storage_bucket=bucket,
                        storage_key=storage_key,
                        byte_size=item.get("Size"),
                        last_modified=item.get("LastModified"),
                    )
                )
    except DocumentStorageError:
        raise
    except Exception as exc:
        raise DocumentStorageError("Failed to list S3 document storage") from exc
    return sorted(objects, key=lambda item: item.storage_key)


def _verify_filesystem_storage() -> dict:
    root = _filesystem_root()
    prefix_path: Path | None = None
    readiness_path: Path | None = None
    probe_path: Path | None = None
    try:
        _ensure_directory_durable(root)
        if not root.is_dir():
            raise DocumentStorageError("Document storage path is not a directory")

        probe_key = f"{_storage_prefix()}/.readiness/{os.getpid()}-{uuid.uuid4().hex}.bin"
        probe_path = _filesystem_path(probe_key)
        readiness_path = probe_path.parent
        prefix_path = readiness_path.parent
        prefix_existed = prefix_path.exists()
        readiness_existed = readiness_path.exists()
        content = b"csip document storage readiness"
        sha256 = hashlib.sha256(content).hexdigest()

        try:
            _write_file(probe_path, content)
            _verify_filesystem_object(probe_key, len(content), sha256)
            if not _delete_file(probe_path):
                raise DocumentStorageError("Filesystem document storage readiness probe delete failed")
        finally:
            if probe_path.exists():
                try:
                    _delete_file(probe_path)
                except Exception:  # noqa: BLE001  Keep the original storage error on cleanup failure
                    logging.getLogger(__name__).debug("Keep the original storage error on cleanup failure")
            for path, existed in ((readiness_path, readiness_existed), (prefix_path, prefix_existed)):
                if path is None or existed:
                    continue
                try:
                    path.rmdir()
                    _fsync_directory(path.parent)
                except OSError:
                    pass
    except DocumentStorageError:
        raise
    except Exception as exc:
        raise DocumentStorageError("Filesystem document storage is not writable") from exc
    return {
        "backend": "filesystem",
        "path": str(root),
        "prefix": _storage_prefix(),
        "writable": True,
        "read_verified": True,
        "delete_verified": True,
    }


def _verify_s3_storage() -> dict:
    bucket = settings.document_storage_s3_bucket
    if not bucket:
        raise DocumentStorageError("S3 document storage bucket is not configured")

    client = None
    probe_key = f"{_storage_prefix()}/.readiness/{os.getpid()}-{uuid.uuid4().hex}.bin"
    content = b"csip document storage readiness"
    sha256 = hashlib.sha256(content).hexdigest()
    wrote_probe = False
    deleted_probe = False
    try:
        client = _s3_client()
        client.head_bucket(Bucket=bucket)
        client.put_object(
            Bucket=bucket,
            Key=probe_key,
            Body=content,
            ContentType="application/octet-stream",
            Metadata={"sha256": sha256},
        )
        wrote_probe = True

        head = client.head_object(Bucket=bucket, Key=probe_key)
        metadata = head.get("Metadata") or {}
        if head.get("ContentLength") != len(content) or metadata.get("sha256") != sha256:
            raise DocumentStorageError("S3 document storage readiness verification failed")

        body = client.get_object(Bucket=bucket, Key=probe_key)["Body"].read()
        if len(body) != len(content) or hashlib.sha256(body).hexdigest() != sha256:
            raise DocumentStorageError("S3 document storage readiness read-back failed")

        client.delete_object(Bucket=bucket, Key=probe_key)
        _verify_s3_object_absent(client, bucket, probe_key)
        deleted_probe = True
    except DocumentStorageError:
        raise
    except Exception as exc:
        raise DocumentStorageError("S3 document storage readiness probe failed") from exc
    finally:
        if wrote_probe and not deleted_probe and client is not None:
            try:
                client.delete_object(Bucket=bucket, Key=probe_key)
                _verify_s3_object_absent(client, bucket, probe_key)
            except Exception:  # noqa: BLE001  Keep the original storage error on cleanup failure
                logging.getLogger(__name__).debug("Keep the original storage error on cleanup failure")
    return {
        "backend": "s3",
        "bucket": bucket,
        "prefix": _storage_prefix(),
        "endpoint_url": settings.document_storage_s3_endpoint_url,
        "region": settings.document_storage_s3_region,
        "writable": True,
        "read_verified": True,
        "delete_verified": True,
    }


async def verify_document_storage_ready() -> dict:
    backend = settings.document_storage_backend
    if backend == "postgres":
        return {"backend": "postgres", "covered_by": "database"}

    if backend == "filesystem":
        return await asyncio.to_thread(_verify_filesystem_storage)

    if backend == "s3":
        return await asyncio.wait_for(asyncio.to_thread(_verify_s3_storage), timeout=3)

    raise DocumentStorageError(f"Unsupported document storage backend: {backend}")


async def list_project_document_storage_objects(project_id: str) -> list[StoredDocumentObject]:
    """List external retained-source objects under the project's storage prefix."""
    backend = settings.document_storage_backend
    if backend == "postgres":
        return []

    prefix = build_project_storage_prefix(project_id)
    if backend == "filesystem":
        try:
            return await asyncio.to_thread(_list_filesystem_objects, prefix)
        except OSError as exc:
            raise DocumentStorageError("Failed to list filesystem document storage") from exc

    if backend == "s3":
        return await asyncio.to_thread(_list_s3_objects, prefix)

    raise DocumentStorageError(f"Unsupported document storage backend: {backend}")


async def store_document_bytes(
    *,
    project_id: str,
    document_source_id: str,
    filename: str,
    content_bytes: bytes,
    content_type: str | None,
    sha256: str,
) -> StoredDocument:
    backend = settings.document_storage_backend
    if backend == "postgres":
        return StoredDocument(storage_backend="postgres", content_bytes=content_bytes)

    storage_key = build_storage_key(project_id, document_source_id, filename)
    if backend == "filesystem":
        storage_path = _filesystem_path(storage_key)
        try:
            await asyncio.to_thread(_write_file, storage_path, content_bytes)
        except OSError as exc:
            raise DocumentStorageError("Failed to store document in filesystem storage") from exc
        try:
            await asyncio.to_thread(_verify_filesystem_object, storage_key, len(content_bytes), sha256)
        except DocumentStorageError as verification_exc:
            try:
                await asyncio.to_thread(_delete_file, storage_path)
            except Exception as cleanup_exc:  # noqa: BLE001  Keep the original storage error on cleanup failure
                raise DocumentStorageError(
                    f"Stored filesystem document verification failed and cleanup failed: {cleanup_exc}"
                ) from verification_exc
            raise
        return StoredDocument(storage_backend="filesystem", storage_key=storage_key)

    if backend == "s3":
        bucket = settings.document_storage_s3_bucket
        etag = await asyncio.to_thread(_put_s3_object, storage_key, content_bytes, content_type, sha256)
        if not bucket:
            raise DocumentStorageError("S3 document storage bucket is not configured")
        try:
            await asyncio.to_thread(_verify_s3_object, bucket, storage_key, len(content_bytes), sha256)
        except DocumentStorageError as verification_exc:
            try:
                await asyncio.to_thread(_delete_s3_object, bucket, storage_key)
            except Exception as cleanup_exc:  # noqa: BLE001  Keep the original storage error on cleanup failure
                raise DocumentStorageError(
                    f"Stored S3 document verification failed and cleanup failed: {cleanup_exc}"
                ) from verification_exc
            raise
        return StoredDocument(
            storage_backend="s3",
            storage_key=storage_key,
            storage_bucket=bucket,
            storage_etag=etag,
        )

    raise DocumentStorageError(f"Unsupported document storage backend: {backend}")


async def read_document_bytes(document_source) -> bytes:
    backend = document_source.storage_backend or "postgres"
    if backend == "postgres":
        return document_source.content_bytes or b""

    if not document_source.storage_key:
        raise DocumentStorageError("Document source is missing its storage key")

    if backend == "filesystem":
        try:
            return await asyncio.to_thread(_read_file, _filesystem_path(document_source.storage_key))
        except FileNotFoundError as exc:
            raise DocumentStorageError("Stored document file is missing") from exc
        except OSError as exc:
            raise DocumentStorageError("Failed to read document from filesystem storage") from exc

    if backend == "s3":
        bucket = document_source.storage_bucket or settings.document_storage_s3_bucket
        if not bucket:
            raise DocumentStorageError("Document source is missing its S3 bucket")
        return await asyncio.to_thread(_get_s3_object, bucket, document_source.storage_key)

    raise DocumentStorageError(f"Unsupported document storage backend: {backend}")


async def delete_document_bytes(document_source) -> bool:
    backend = document_source.storage_backend or "postgres"
    if backend == "postgres":
        return bool(document_source.content_bytes)

    if not document_source.storage_key:
        return False

    if backend == "filesystem":
        try:
            return await asyncio.to_thread(_delete_file, _filesystem_path(document_source.storage_key))
        except OSError as exc:
            raise DocumentStorageError("Failed to delete document from filesystem storage") from exc

    if backend == "s3":
        bucket = document_source.storage_bucket or settings.document_storage_s3_bucket
        if not bucket:
            raise DocumentStorageError("Document source is missing its S3 bucket")
        return await asyncio.to_thread(_delete_s3_object, bucket, document_source.storage_key)

    raise DocumentStorageError(f"Unsupported document storage backend: {backend}")
