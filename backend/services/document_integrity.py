"""Integrity checks for retained source document storage."""

import hashlib
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from models.domain import DocumentEvent, DocumentSource
from storage.document_storage import (
    DocumentStorageError,
    list_project_document_storage_objects,
    read_document_bytes,
)
from storage.vector_store import metadata_group_stats

_VECTOR_STALENESS_GRACE = timedelta(seconds=5)
_SOURCE_SCAN_BATCH_SIZE = 500


@dataclass(frozen=True)
class DocumentSourceIntegrityResult:
    document_source_id: str
    page_id: str | None
    filename: str | None
    source_label: str | None
    created_by_user_id: str | None
    source_created_at: datetime | None
    updated_by_user_id: str | None
    source_updated_at: datetime | None
    vector_chunk_count: int
    vector_last_indexed_at: datetime | None
    vector_status: str
    storage_backend: str
    storage_bucket: str | None
    storage_key: str | None
    expected_byte_size: int
    actual_byte_size: int | None
    expected_sha256: str
    actual_sha256: str | None
    status: str
    error: str | None = None
    repairable: bool = False
    repair_action: str | None = None
    repair_endpoint: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class DocumentStorageOrphanResult:
    storage_backend: str
    storage_key: str
    storage_bucket: str | None
    byte_size: int | None
    last_modified: datetime | None
    status: str = "orphaned"

    def to_dict(self) -> dict:
        return asdict(self)


def _orphan_status(storage_key: str) -> str:
    filename = storage_key.rsplit("/", 1)[-1]
    if filename.startswith(".") and filename.endswith(".tmp"):
        return "orphaned_temporary_file"
    return "orphaned"


def _source_identity(source: DocumentSource) -> dict:
    return {
        "document_source_id": source.id,
        "page_id": source.page_id,
        "filename": source.filename,
        "source_label": source.source_label,
        "created_by_user_id": source.created_by_user_id,
        "source_created_at": getattr(source, "created_at", None),
        "updated_by_user_id": getattr(source, "updated_by_user_id", None),
        "source_updated_at": getattr(source, "updated_at", None),
        "storage_backend": source.storage_backend or "postgres",
        "storage_bucket": source.storage_bucket,
        "storage_key": source.storage_key,
        "expected_byte_size": int(source.byte_size or 0),
        "expected_sha256": source.sha256 or "",
    }


def _as_naive_utc(value: datetime | None) -> datetime | None:
    if not value:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _source_vector_state(source: DocumentSource, vector_stats: dict[str, dict]) -> dict:
    page_id = getattr(source, "page_id", None)
    extraction_status = getattr(source, "extraction_status", "completed") or "completed"
    if not page_id:
        return {
            "vector_chunk_count": 0,
            "vector_last_indexed_at": None,
            "vector_status": "missing_page",
        }

    stats = vector_stats.get(page_id) or {}
    chunk_count = int(stats.get("chunk_count") or 0)
    last_indexed_at = stats.get("last_indexed_at")
    indexed_after = _as_naive_utc(last_indexed_at)
    source_created_at = _as_naive_utc(getattr(source, "created_at", None))
    source_updated_at = _as_naive_utc(getattr(source, "updated_at", None))
    source_freshness_at = source_updated_at or source_created_at
    if extraction_status != "completed":
        status = "not_indexable"
    elif chunk_count <= 0:
        status = "missing"
    elif indexed_after and source_freshness_at and indexed_after + _VECTOR_STALENESS_GRACE < source_freshness_at:
        status = "stale"
    else:
        status = "ok"
    return {
        "vector_chunk_count": chunk_count,
        "vector_last_indexed_at": last_indexed_at,
        "vector_status": status,
    }


def _unchecked_vector_state() -> dict:
    return {
        "vector_chunk_count": 0,
        "vector_last_indexed_at": None,
        "vector_status": "not_checked",
    }


def _source_repair_state(source: DocumentSource, *, source_status: str, vector_status: str) -> dict:
    page_id = getattr(source, "page_id", None)
    project_id = getattr(source, "project_id", None)
    if source_status == "ok" and vector_status in {"missing", "stale"} and page_id and project_id:
        return {
            "repairable": True,
            "repair_action": "reindex",
            "repair_endpoint": f"/api/v1/ingest/{project_id}/documents/{page_id}/reindex",
        }
    return {
        "repairable": False,
        "repair_action": None,
        "repair_endpoint": None,
    }


def _document_source_scan_query(project_id: str, *, after_id: str | None = None):
    """Build a keyset-paginated retained-source scan query."""
    query = (
        select(DocumentSource)
        .where(DocumentSource.project_id == project_id)
        .order_by(DocumentSource.id.asc())
        .limit(_SOURCE_SCAN_BATCH_SIZE)
    )
    if after_id:
        query = query.where(DocumentSource.id > after_id)
    return query


async def _unresolved_source_cleanup_failure_count(db: AsyncSession, project_id: str) -> int:
    retry_child = aliased(DocumentEvent)
    superseded_by_retry = (
        select(retry_child.id)
        .where(
            retry_child.project_id == DocumentEvent.project_id,
            retry_child.event_type.in_(("source_storage_delete", "source_storage_delete_failed")),
            retry_child.retry_of_document_event_id == DocumentEvent.id,
        )
        .exists()
    )
    result = await db.execute(
        select(func.count(DocumentEvent.id)).where(
            DocumentEvent.project_id == project_id,
            DocumentEvent.event_type == "source_storage_delete_failed",
            ~superseded_by_retry,
        )
    )
    count = result.scalar_one_or_none()
    return count if isinstance(count, int) else 0


async def verify_document_source_integrity(source: DocumentSource) -> DocumentSourceIntegrityResult:
    """Read one retained source and verify byte size plus SHA-256."""
    identity = _source_identity(source)
    vector_state = _unchecked_vector_state()
    try:
        content = await read_document_bytes(source)
    except DocumentStorageError as exc:
        return DocumentSourceIntegrityResult(
            **identity,
            **vector_state,
            actual_byte_size=None,
            actual_sha256=None,
            status="missing",
            error=str(exc),
            **_source_repair_state(source, source_status="missing", vector_status=vector_state["vector_status"]),
        )
    except Exception as exc:  # noqa: BLE001  Report the failed provider check
        return DocumentSourceIntegrityResult(
            **identity,
            **vector_state,
            actual_byte_size=None,
            actual_sha256=None,
            status="error",
            error=f"{type(exc).__name__}: {str(exc)[:500]}",
            **_source_repair_state(source, source_status="error", vector_status=vector_state["vector_status"]),
        )

    actual_sha256 = hashlib.sha256(content).hexdigest()
    actual_byte_size = len(content)
    expected_sha256 = identity["expected_sha256"]
    expected_byte_size = identity["expected_byte_size"]
    status = "ok"
    error = None
    if expected_sha256 and actual_sha256 != expected_sha256:
        status = "corrupt"
        error = "SHA-256 checksum mismatch"
    elif expected_byte_size and actual_byte_size != expected_byte_size:
        status = "corrupt"
        error = "Byte size mismatch"

    return DocumentSourceIntegrityResult(
        **identity,
        **vector_state,
        actual_byte_size=actual_byte_size,
        actual_sha256=actual_sha256,
        status=status,
        error=error,
        **_source_repair_state(source, source_status=status, vector_status=vector_state["vector_status"]),
    )


async def _verify_document_source_with_vectors(
    source: DocumentSource,
    vector_stats: dict[str, dict],
) -> DocumentSourceIntegrityResult:
    result = await verify_document_source_integrity(source)
    vector_state = _source_vector_state(source, vector_stats)
    return DocumentSourceIntegrityResult(
        **{
            **result.to_dict(),
            **vector_state,
            **_source_repair_state(source, source_status=result.status, vector_status=vector_state["vector_status"]),
        }
    )


async def audit_project_document_sources(
    db: AsyncSession,
    *,
    project_id: str,
    org_id: str | None = None,
    limit: int = 100,
    include_ok: bool = False,
    include_orphans: bool = False,
) -> dict:
    """Verify retained source bytes for a project and return an operator report.

    ``limit`` caps returned source/orphan rows. The integrity scan itself covers
    every retained source so a healthy report is not based on a partial page.
    """
    safe_limit = min(max(limit, 1), 500)
    vector_scan_error = None
    try:
        vector_stats = await metadata_group_stats(
            "csip_content",
            "page_id",
            session=db,
            project_id=project_id,
            org_id=org_id,
        )
    except Exception as exc:  # noqa: BLE001  Report the failed provider check
        vector_stats = None
        vector_scan_error = f"{type(exc).__name__}: {str(exc)[:500]}"

    summary = {
        "checked": 0,
        "ok": 0,
        "missing": 0,
        "corrupt": 0,
        "error": 0,
        "failed_retained_sources": 0,
        "vector_missing": 0,
        "vector_stale": 0,
        "orphaned_storage_objects": 0,
        "orphaned_temporary_files": 0,
        "failed_source_cleanup_events": 0,
    }
    if vector_scan_error:
        summary["error"] += 1
    reported_sources: list[DocumentSourceIntegrityResult] = []
    reportable_source_count = 0
    after_source_id = None
    while True:
        result = await db.execute(_document_source_scan_query(project_id, after_id=after_source_id))
        sources = result.scalars().all()
        if not sources:
            break

        for source in sources:
            if vector_stats is None:
                item = await verify_document_source_integrity(source)
            else:
                item = await _verify_document_source_with_vectors(source, vector_stats)

            summary["checked"] += 1
            if item.status in {"ok", "missing", "corrupt", "error"}:
                summary[item.status] += 1
            else:
                summary["error"] += 1

            if item.vector_status in {"missing", "missing_page"}:
                summary["vector_missing"] += 1
            elif item.vector_status == "stale":
                summary["vector_stale"] += 1

            if item.status != "ok" or item.vector_status in {"missing", "missing_page", "stale"}:
                summary["failed_retained_sources"] += 1

            should_report = include_ok or item.status != "ok" or item.vector_status not in {"ok", "not_indexable"}
            if should_report:
                reportable_source_count += 1
                if len(reported_sources) < safe_limit:
                    reported_sources.append(item)

        after_source_id = sources[-1].id
        if len(sources) < _SOURCE_SCAN_BATCH_SIZE:
            break

    summary["failed_source_cleanup_events"] = await _unresolved_source_cleanup_failure_count(db, project_id)

    orphaned_storage_objects: list[DocumentStorageOrphanResult] = []
    orphan_scan_error = None
    orphaned_storage_objects_truncated = False
    if include_orphans:
        try:
            key_result = await db.execute(
                select(DocumentSource.storage_key).where(
                    DocumentSource.project_id == project_id,
                    DocumentSource.storage_backend != "postgres",
                    DocumentSource.storage_key.is_not(None),
                )
            )
            referenced_keys = {
                storage_key
                for storage_key in key_result.scalars().all()
                if storage_key
            }
            storage_objects = await list_project_document_storage_objects(project_id)
            all_orphaned_storage_objects = [
                DocumentStorageOrphanResult(
                    storage_backend=item.storage_backend,
                    storage_bucket=item.storage_bucket,
                    storage_key=item.storage_key,
                    byte_size=item.byte_size,
                    last_modified=item.last_modified,
                    status=_orphan_status(item.storage_key),
                )
                for item in storage_objects
                if item.storage_key not in referenced_keys
            ]
            summary["orphaned_storage_objects"] = len(all_orphaned_storage_objects)
            summary["orphaned_temporary_files"] = sum(
                1 for item in all_orphaned_storage_objects
                if item.status == "orphaned_temporary_file"
            )
            orphaned_storage_objects = all_orphaned_storage_objects[:safe_limit]
            orphaned_storage_objects_truncated = len(all_orphaned_storage_objects) > safe_limit
        except DocumentStorageError as exc:
            orphan_scan_error = str(exc)
            summary["error"] += 1

    summary["failed"] = (
        summary["missing"]
        + summary["corrupt"]
        + summary["error"]
        + summary["vector_missing"]
        + summary["vector_stale"]
        + summary["orphaned_storage_objects"]
        + summary["failed_source_cleanup_events"]
    )

    return {
        "project_id": project_id,
        "limit": safe_limit,
        "include_ok": include_ok,
        "include_orphans": include_orphans,
        "vector_scan_error": vector_scan_error,
        "summary": summary,
        "orphan_scan_error": orphan_scan_error,
        "sources_truncated": reportable_source_count > safe_limit,
        "orphaned_storage_objects_truncated": orphaned_storage_objects_truncated,
        "orphaned_storage_objects": [
            item.to_dict()
            for item in orphaned_storage_objects
        ],
        "sources": [
            item.to_dict()
            for item in reported_sources
        ],
    }
