import hashlib
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from services import document_integrity
from storage.document_storage import DocumentStorageError


def _source(
    *,
    source_id: str,
    content: bytes,
    sha256: str | None = None,
    byte_size: int | None = None,
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
    project_id: str = "project-1",
):
    source_created_at = created_at or datetime(2026, 6, 5, 10, 0, 0)
    return SimpleNamespace(
        id=source_id,
        project_id=project_id,
        page_id=f"page-{source_id}",
        filename=f"{source_id}.txt",
        source_label=f"{source_id}.txt",
        created_by_user_id="user-editor",
        updated_by_user_id="user-reviewer",
        storage_backend="postgres",
        storage_bucket=None,
        storage_key=None,
        byte_size=len(content) if byte_size is None else byte_size,
        sha256=sha256 or hashlib.sha256(content).hexdigest(),
        content_bytes=content,
        extraction_status="completed",
        created_at=source_created_at,
        updated_at=updated_at or source_created_at,
    )


def _scalar_result(value):
    result = MagicMock()
    result.scalar.return_value = value
    result.scalar_one_or_none.return_value = value
    return result


def test_document_source_scan_query_uses_keyset_pagination():
    initial_query = document_integrity._document_source_scan_query("project-1")
    cursor_query = document_integrity._document_source_scan_query("project-1", after_id="source-1")

    assert initial_query._offset_clause is None
    assert cursor_query._offset_clause is None
    assert str(initial_query.compile()).count("document_sources.id ASC") == 1
    compiled_cursor = str(cursor_query.compile())
    assert "document_sources.id >" in compiled_cursor
    assert "OFFSET" not in compiled_cursor.upper()


@pytest.mark.asyncio
async def test_verify_document_source_integrity_reports_ok():
    source = _source(source_id="source-ok", content=b"durable bytes")

    result = await document_integrity.verify_document_source_integrity(source)

    assert result.status == "ok"
    assert result.actual_byte_size == len(b"durable bytes")
    assert result.actual_sha256 == source.sha256
    assert result.vector_status == "not_checked"
    assert result.repairable is False
    assert result.repair_action is None
    assert result.repair_endpoint is None
    assert result.error is None


@pytest.mark.asyncio
async def test_verify_document_source_integrity_reports_checksum_mismatch():
    source = _source(source_id="source-bad", content=b"changed bytes", sha256="0" * 64)

    result = await document_integrity.verify_document_source_integrity(source)

    assert result.status == "corrupt"
    assert result.error == "SHA-256 checksum mismatch"
    assert result.document_source_id == "source-bad"


@pytest.mark.asyncio
async def test_audit_project_document_sources_summarizes_failures(monkeypatch):
    sources = [
        _source(source_id="source-ok", content=b"ok"),
        _source(source_id="source-missing", content=b"missing"),
    ]

    async def fake_read_document_bytes(source):
        if source.id == "source-missing":
            raise DocumentStorageError("Stored document file is missing")
        return source.content_bytes

    monkeypatch.setattr(document_integrity, "read_document_bytes", fake_read_document_bytes)
    stats_mock = AsyncMock(return_value={
        "page-source-ok": {"chunk_count": 2, "last_indexed_at": None},
        "page-source-missing": {"chunk_count": 1, "last_indexed_at": None},
    })
    monkeypatch.setattr(
        document_integrity,
        "metadata_group_stats",
        stats_mock,
    )

    scalars = MagicMock()
    scalars.all.return_value = sources
    execute_result = MagicMock()
    execute_result.scalars.return_value = scalars
    db = MagicMock()
    db.execute = AsyncMock(return_value=execute_result)

    report = await document_integrity.audit_project_document_sources(
        db,
        project_id="project-1",
        org_id="org-1",
        include_ok=False,
    )

    assert report["summary"] == {
        "checked": 2,
        "ok": 1,
        "missing": 1,
        "corrupt": 0,
        "error": 0,
        "failed_retained_sources": 1,
        "vector_missing": 0,
        "vector_stale": 0,
        "orphaned_storage_objects": 0,
        "orphaned_temporary_files": 0,
        "failed_source_cleanup_events": 0,
        "failed": 1,
    }
    assert [item["document_source_id"] for item in report["sources"]] == ["source-missing"]
    stats_mock.assert_awaited_once_with(
        "csip_content",
        "page_id",
        session=db,
        project_id="project-1",
        org_id="org-1",
    )


@pytest.mark.asyncio
async def test_audit_project_document_sources_scans_past_return_limit(monkeypatch):
    sources_batch_1 = [
        _source(source_id="source-ok-1", content=b"ok 1"),
        _source(source_id="source-ok-2", content=b"ok 2"),
    ]
    sources_batch_2 = [_source(source_id="source-missing-old", content=b"missing old")]

    async def fake_read_document_bytes(source):
        if source.id == "source-missing-old":
            raise DocumentStorageError("Stored document file is missing")
        return source.content_bytes

    monkeypatch.setattr(document_integrity, "_SOURCE_SCAN_BATCH_SIZE", 2)
    monkeypatch.setattr(document_integrity, "read_document_bytes", fake_read_document_bytes)
    monkeypatch.setattr(
        document_integrity,
        "metadata_group_stats",
        AsyncMock(return_value={
            "page-source-ok-1": {"chunk_count": 1, "last_indexed_at": None},
            "page-source-ok-2": {"chunk_count": 1, "last_indexed_at": None},
            "page-source-missing-old": {"chunk_count": 1, "last_indexed_at": None},
        }),
    )

    first_scalars = MagicMock()
    first_scalars.all.return_value = sources_batch_1
    first_result = MagicMock()
    first_result.scalars.return_value = first_scalars

    second_scalars = MagicMock()
    second_scalars.all.return_value = sources_batch_2
    second_result = MagicMock()
    second_result.scalars.return_value = second_scalars

    db = MagicMock()
    db.execute = AsyncMock(side_effect=[first_result, second_result, _scalar_result(0)])

    report = await document_integrity.audit_project_document_sources(
        db,
        project_id="project-1",
        limit=1,
        include_ok=False,
    )

    assert report["summary"]["checked"] == 3
    assert report["summary"]["missing"] == 1
    assert report["summary"]["failed"] == 1
    assert report["summary"]["failed_retained_sources"] == 1
    assert [item["document_source_id"] for item in report["sources"]] == ["source-missing-old"]
    assert report["sources_truncated"] is False


@pytest.mark.asyncio
async def test_audit_project_document_sources_reports_truncated_issue_rows(monkeypatch):
    sources = [
        _source(source_id="source-missing-1", content=b"missing 1"),
        _source(source_id="source-missing-2", content=b"missing 2"),
        _source(source_id="source-missing-3", content=b"missing 3"),
    ]

    async def fake_read_document_bytes(_source):
        raise DocumentStorageError("Stored document file is missing")

    monkeypatch.setattr(document_integrity, "_SOURCE_SCAN_BATCH_SIZE", 10)
    monkeypatch.setattr(document_integrity, "read_document_bytes", fake_read_document_bytes)
    monkeypatch.setattr(document_integrity, "metadata_group_stats", AsyncMock(return_value={}))

    scalars = MagicMock()
    scalars.all.return_value = sources
    execute_result = MagicMock()
    execute_result.scalars.return_value = scalars
    db = MagicMock()
    db.execute = AsyncMock(return_value=execute_result)

    report = await document_integrity.audit_project_document_sources(
        db,
        project_id="project-1",
        limit=2,
        include_ok=False,
    )

    assert report["summary"]["checked"] == 3
    assert report["summary"]["missing"] == 3
    assert report["summary"]["failed"] == 6
    assert report["summary"]["failed_retained_sources"] == 3
    assert [item["document_source_id"] for item in report["sources"]] == [
        "source-missing-1",
        "source-missing-2",
    ]
    assert report["sources_truncated"] is True


@pytest.mark.asyncio
async def test_audit_project_document_sources_counts_unresolved_cleanup_failures(monkeypatch):
    monkeypatch.setattr(document_integrity, "metadata_group_stats", AsyncMock(return_value={}))

    source_scalars = MagicMock()
    source_scalars.all.return_value = []
    source_result = MagicMock()
    source_result.scalars.return_value = source_scalars

    db = MagicMock()
    db.execute = AsyncMock(side_effect=[source_result, _scalar_result(2)])

    report = await document_integrity.audit_project_document_sources(
        db,
        project_id="project-1",
        include_ok=False,
    )

    assert report["summary"]["checked"] == 0
    assert report["summary"]["failed_source_cleanup_events"] == 2
    assert report["summary"]["failed"] == 2
    assert report["summary"]["failed_retained_sources"] == 0
    cleanup_query = str(db.execute.await_args_list[1].args[0].compile(compile_kwargs={"literal_binds": True}))
    assert "source_storage_delete_failed" in cleanup_query
    assert "retry_of_document_event_id" in cleanup_query


@pytest.mark.asyncio
async def test_audit_project_document_sources_reports_missing_vectors(monkeypatch):
    sources = [_source(source_id="source-vectorless", content=b"indexed text")]
    monkeypatch.setattr(document_integrity, "metadata_group_stats", AsyncMock(return_value={}))

    scalars = MagicMock()
    scalars.all.return_value = sources
    execute_result = MagicMock()
    execute_result.scalars.return_value = scalars
    db = MagicMock()
    db.execute = AsyncMock(return_value=execute_result)

    report = await document_integrity.audit_project_document_sources(
        db,
        project_id="project-1",
        include_ok=False,
    )

    assert report["summary"] == {
        "checked": 1,
        "ok": 1,
        "missing": 0,
        "corrupt": 0,
        "error": 0,
        "failed_retained_sources": 1,
        "vector_missing": 1,
        "vector_stale": 0,
        "orphaned_storage_objects": 0,
        "orphaned_temporary_files": 0,
        "failed_source_cleanup_events": 0,
        "failed": 1,
    }
    assert report["vector_scan_error"] is None
    assert report["sources"] == [
        {
            "document_source_id": "source-vectorless",
            "page_id": "page-source-vectorless",
            "filename": "source-vectorless.txt",
            "source_label": "source-vectorless.txt",
            "created_by_user_id": "user-editor",
            "source_created_at": datetime(2026, 6, 5, 10, 0, 0),
            "updated_by_user_id": "user-reviewer",
            "source_updated_at": datetime(2026, 6, 5, 10, 0, 0),
            "vector_chunk_count": 0,
            "vector_last_indexed_at": None,
            "vector_status": "missing",
            "storage_backend": "postgres",
            "storage_bucket": None,
            "storage_key": None,
            "expected_byte_size": len(b"indexed text"),
            "actual_byte_size": len(b"indexed text"),
            "expected_sha256": hashlib.sha256(b"indexed text").hexdigest(),
            "actual_sha256": hashlib.sha256(b"indexed text").hexdigest(),
            "status": "ok",
            "error": None,
            "repairable": True,
            "repair_action": "reindex",
            "repair_endpoint": "/api/v1/ingest/project-1/documents/page-source-vectorless/reindex",
        }
    ]


@pytest.mark.asyncio
async def test_audit_project_document_sources_reports_stale_vectors(monkeypatch):
    source_created_at = datetime(2026, 6, 5, 10, 0, 0)
    sources = [
        _source(
            source_id="source-stale-vector",
            content=b"new retained text",
            created_at=source_created_at,
        )
    ]
    monkeypatch.setattr(
        document_integrity,
        "metadata_group_stats",
        AsyncMock(return_value={
            "page-source-stale-vector": {
                "chunk_count": 2,
                "last_indexed_at": datetime(2026, 6, 5, 9, 59, 0),
            },
        }),
    )

    scalars = MagicMock()
    scalars.all.return_value = sources
    execute_result = MagicMock()
    execute_result.scalars.return_value = scalars
    db = MagicMock()
    db.execute = AsyncMock(return_value=execute_result)

    report = await document_integrity.audit_project_document_sources(
        db,
        project_id="project-1",
        include_ok=False,
    )

    assert report["summary"] == {
        "checked": 1,
        "ok": 1,
        "missing": 0,
        "corrupt": 0,
        "error": 0,
        "failed_retained_sources": 1,
        "vector_missing": 0,
        "vector_stale": 1,
        "orphaned_storage_objects": 0,
        "orphaned_temporary_files": 0,
        "failed_source_cleanup_events": 0,
        "failed": 1,
    }
    assert report["sources"][0]["document_source_id"] == "source-stale-vector"
    assert report["sources"][0]["status"] == "ok"
    assert report["sources"][0]["vector_status"] == "stale"
    assert report["sources"][0]["repairable"] is True
    assert report["sources"][0]["repair_action"] == "reindex"
    assert (
        report["sources"][0]["repair_endpoint"]
        == "/api/v1/ingest/project-1/documents/page-source-stale-vector/reindex"
    )
    assert report["sources"][0]["source_created_at"] == source_created_at
    assert report["sources"][0]["updated_by_user_id"] == "user-reviewer"
    assert report["sources"][0]["source_updated_at"] == source_created_at


@pytest.mark.asyncio
async def test_audit_project_document_sources_uses_source_update_time_for_vector_staleness(monkeypatch):
    source_created_at = datetime(2026, 6, 5, 10, 0, 0)
    source_updated_at = datetime(2026, 6, 5, 10, 30, 0)
    sources = [
        _source(
            source_id="source-replaced-vector",
            content=b"replacement retained text",
            created_at=source_created_at,
            updated_at=source_updated_at,
        )
    ]
    monkeypatch.setattr(
        document_integrity,
        "metadata_group_stats",
        AsyncMock(return_value={
            "page-source-replaced-vector": {
                "chunk_count": 2,
                "last_indexed_at": datetime(2026, 6, 5, 10, 29, 50),
            },
        }),
    )

    scalars = MagicMock()
    scalars.all.return_value = sources
    execute_result = MagicMock()
    execute_result.scalars.return_value = scalars
    db = MagicMock()
    db.execute = AsyncMock(return_value=execute_result)

    report = await document_integrity.audit_project_document_sources(
        db,
        project_id="project-1",
        include_ok=False,
    )

    assert report["summary"]["vector_stale"] == 1
    assert report["summary"]["failed"] == 1
    assert report["sources"][0]["document_source_id"] == "source-replaced-vector"
    assert report["sources"][0]["source_created_at"] == source_created_at
    assert report["sources"][0]["source_updated_at"] == source_updated_at
    assert report["sources"][0]["vector_status"] == "stale"
    assert report["sources"][0]["repairable"] is True
    assert (
        report["sources"][0]["repair_endpoint"]
        == "/api/v1/ingest/project-1/documents/page-source-replaced-vector/reindex"
    )


@pytest.mark.asyncio
async def test_audit_project_document_sources_allows_small_vector_clock_skew(monkeypatch):
    source_created_at = datetime(2026, 6, 5, 10, 0, 0)
    sources = [
        _source(
            source_id="source-fresh-vector",
            content=b"fresh retained text",
            created_at=source_created_at,
        )
    ]
    monkeypatch.setattr(
        document_integrity,
        "metadata_group_stats",
        AsyncMock(return_value={
            "page-source-fresh-vector": {
                "chunk_count": 2,
                "last_indexed_at": datetime(2026, 6, 5, 9, 59, 57),
            },
        }),
    )

    scalars = MagicMock()
    scalars.all.return_value = sources
    execute_result = MagicMock()
    execute_result.scalars.return_value = scalars
    db = MagicMock()
    db.execute = AsyncMock(return_value=execute_result)

    report = await document_integrity.audit_project_document_sources(
        db,
        project_id="project-1",
        include_ok=False,
    )

    assert report["summary"]["failed"] == 0
    assert report["summary"]["vector_stale"] == 0
    assert report["sources"] == []


@pytest.mark.asyncio
async def test_audit_project_document_sources_reports_vector_scan_error(monkeypatch):
    sources = [_source(source_id="source-ok", content=b"durable bytes")]
    monkeypatch.setattr(
        document_integrity,
        "metadata_group_stats",
        AsyncMock(side_effect=RuntimeError("vector table unavailable")),
    )

    scalars = MagicMock()
    scalars.all.return_value = sources
    execute_result = MagicMock()
    execute_result.scalars.return_value = scalars
    db = MagicMock()
    db.execute = AsyncMock(return_value=execute_result)

    report = await document_integrity.audit_project_document_sources(
        db,
        project_id="project-1",
        include_ok=False,
    )

    assert report["summary"] == {
        "checked": 1,
        "ok": 1,
        "missing": 0,
        "corrupt": 0,
        "error": 1,
        "failed_retained_sources": 0,
        "vector_missing": 0,
        "vector_stale": 0,
        "orphaned_storage_objects": 0,
        "orphaned_temporary_files": 0,
        "failed_source_cleanup_events": 0,
        "failed": 1,
    }
    assert report["vector_scan_error"] == "RuntimeError: vector table unavailable"
    assert report["sources"][0]["vector_status"] == "not_checked"


@pytest.mark.asyncio
async def test_audit_project_document_sources_reports_orphaned_external_objects(monkeypatch):
    storage_objects = [
        SimpleNamespace(
            storage_backend="filesystem",
            storage_bucket=None,
            storage_key="uploads/project-1/source-known.txt",
            byte_size=10,
            last_modified=None,
        ),
        SimpleNamespace(
            storage_backend="filesystem",
            storage_bucket=None,
            storage_key="uploads/project-1/.source-orphan.txt.123.tmp",
            byte_size=4,
            last_modified=None,
        ),
    ]

    async def fake_list_project_document_storage_objects(project_id):
        assert project_id == "project-1"
        return storage_objects

    monkeypatch.setattr(
        document_integrity,
        "list_project_document_storage_objects",
        fake_list_project_document_storage_objects,
    )
    monkeypatch.setattr(document_integrity, "metadata_group_stats", AsyncMock(return_value={}))

    source_scalars = MagicMock()
    source_scalars.all.return_value = []
    source_result = MagicMock()
    source_result.scalars.return_value = source_scalars

    key_scalars = MagicMock()
    key_scalars.all.return_value = ["uploads/project-1/source-known.txt"]
    key_result = MagicMock()
    key_result.scalars.return_value = key_scalars

    db = MagicMock()
    db.execute = AsyncMock(side_effect=[source_result, _scalar_result(0), key_result])

    report = await document_integrity.audit_project_document_sources(
        db,
        project_id="project-1",
        include_orphans=True,
    )

    assert report["summary"] == {
        "checked": 0,
        "ok": 0,
        "missing": 0,
        "corrupt": 0,
        "error": 0,
        "failed_retained_sources": 0,
        "vector_missing": 0,
        "vector_stale": 0,
        "orphaned_storage_objects": 1,
        "orphaned_temporary_files": 1,
        "failed_source_cleanup_events": 0,
        "failed": 1,
    }
    assert report["include_orphans"] is True
    assert report["orphan_scan_error"] is None
    assert report["orphaned_storage_objects"] == [
        {
            "storage_backend": "filesystem",
            "storage_bucket": None,
            "storage_key": "uploads/project-1/.source-orphan.txt.123.tmp",
            "byte_size": 4,
            "last_modified": None,
            "status": "orphaned_temporary_file",
        }
    ]
