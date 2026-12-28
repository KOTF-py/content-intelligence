import os
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

os.environ.setdefault("CSIP_OPENAI_API_KEY", "test")

from services import document_retention
from storage.document_storage import DocumentStorageError
from utils.time import utc_now


class RowsResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


def _db():
    db = AsyncMock()
    db.add = MagicMock()
    db.delete = AsyncMock()
    db.commit = AsyncMock()
    return db


def _page(**overrides):
    values = {
        "id": "page-1",
        "url": "https://example.com/old",
        "title": "Old page",
        "source_type": "upload",
        "source_label": "old.pdf",
        "retention_policy": "delete_after_review",
        "retention_expires_at": utc_now() - timedelta(days=1),
        "legal_hold": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _domain(**overrides):
    values = {
        "id": "domain-1",
        "project_id": "project-1",
        "page_count": 3,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _source(**overrides):
    values = {
        "id": "source-1",
        "page_id": "page-1",
        "filename": "old.pdf",
        "content_type": "application/pdf",
        "byte_size": 10,
        "sha256": "abc",
        "storage_backend": "postgres",
        "storage_bucket": None,
        "storage_key": None,
        "extraction_status": "completed",
        "extraction_method": "pypdf",
        "retention_policy": "delete_after_review",
        "retention_expires_at": utc_now() - timedelta(days=1),
        "legal_hold": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.asyncio
async def test_cleanup_expired_documents_dry_run_lists_candidates():
    db = _db()
    page = _page()
    domain = _domain()
    source = _source()
    db.execute = AsyncMock(return_value=RowsResult([(page, domain, source)]))

    result = await document_retention.cleanup_expired_documents(
        db,
        org_id="org-1",
        project_id="project-1",
        dry_run=True,
    )

    assert result["dry_run"] is True
    assert result["matched"] == 1
    assert result["deleted"] == 0
    assert result["candidates"][0]["page_id"] == "page-1"
    db.delete.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_delete_rag_document_removes_vectors_source_and_page(monkeypatch):
    db = _db()
    page = _page()
    domain = _domain()
    source = _source()
    monkeypatch.setattr(document_retention, "delete_by_metadata", AsyncMock(return_value=4))

    outcome = await document_retention.delete_rag_document(
        db,
        project_id="project-1",
        page=page,
        domain=domain,
        document_source=source,
        actor_user_id="admin-1",
        event_type="retention_delete",
        reason="retention_expired_cleanup",
    )

    assert outcome.deleted is True
    assert outcome.deleted_chunks == 4
    assert outcome.document_source_deleted is True
    assert outcome.source_storage_deleted is True
    assert db.delete.await_count == 2
    assert db.add.call_args.args[0].event_type == "retention_delete"
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_delete_rag_document_can_defer_commit(monkeypatch):
    db = _db()
    page = _page()
    domain = _domain()
    source = _source()
    monkeypatch.setattr(document_retention, "delete_by_metadata", AsyncMock(return_value=4))

    outcome = await document_retention.delete_rag_document(
        db,
        project_id="project-1",
        page=page,
        domain=domain,
        document_source=source,
        actor_user_id="admin-1",
        event_type="retention_delete",
        reason="retention_expired_cleanup",
        commit=False,
    )

    assert outcome.deleted is True
    assert outcome.deleted_chunks == 4
    assert db.delete.await_count == 2
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_delete_rag_document_commits_external_source_cleanup_events(monkeypatch):
    db = _db()
    page = _page()
    domain = _domain()
    source = _source(storage_backend="s3", storage_bucket="bucket", storage_key="key")
    monkeypatch.setattr(document_retention, "delete_document_bytes", AsyncMock(return_value=True))
    monkeypatch.setattr(document_retention, "delete_by_metadata", AsyncMock(return_value=4))

    outcome = await document_retention.delete_rag_document(
        db,
        project_id="project-1",
        page=page,
        domain=domain,
        document_source=source,
        actor_user_id="admin-1",
        event_type="retention_delete",
        reason="retention_expired_cleanup",
    )

    assert outcome.deleted is True
    assert outcome.source_storage_deleted is True
    event_types = [call.args[0].event_type for call in db.add.call_args_list]
    assert event_types == [
        "source_storage_delete_started",
        "source_storage_delete",
        "retention_delete",
    ]
    started_event, storage_delete_event, final_event = [call.args[0] for call in db.add.call_args_list]
    assert storage_delete_event.event_metadata["started_event_id"] == started_event.id
    assert storage_delete_event.event_metadata["source_storage_deleted"] is True
    assert final_event.event_metadata["source_storage_delete_started_event_id"] == started_event.id
    assert final_event.event_metadata["source_storage_delete_event_id"] == storage_delete_event.id
    assert db.commit.await_count == 3


@pytest.mark.asyncio
async def test_delete_rag_document_deferred_commit_still_audits_external_cleanup(monkeypatch):
    db = _db()
    page = _page()
    domain = _domain()
    source = _source(storage_backend="filesystem", storage_key="document-sources/project/source.pdf")
    monkeypatch.setattr(document_retention, "delete_document_bytes", AsyncMock(return_value=True))
    monkeypatch.setattr(document_retention, "delete_by_metadata", AsyncMock(return_value=4))

    outcome = await document_retention.delete_rag_document(
        db,
        project_id="project-1",
        page=page,
        domain=domain,
        document_source=source,
        actor_user_id="admin-1",
        event_type="retention_delete",
        reason="retention_expired_cleanup",
        commit=False,
    )

    assert outcome.deleted is True
    assert outcome.source_storage_deleted is True
    event_types = [call.args[0].event_type for call in db.add.call_args_list]
    assert event_types == [
        "source_storage_delete_started",
        "source_storage_delete",
        "retention_delete",
    ]
    assert db.commit.await_count == 2


@pytest.mark.asyncio
async def test_delete_rag_document_keeps_rows_when_external_delete_fails(monkeypatch):
    db = _db()
    page = _page()
    domain = _domain()
    source = _source(storage_backend="s3", storage_bucket="bucket", storage_key="key")

    async def fail_delete(_source):
        raise DocumentStorageError("S3 unavailable")

    monkeypatch.setattr(document_retention, "delete_document_bytes", fail_delete)
    monkeypatch.setattr(document_retention, "delete_by_metadata", AsyncMock(return_value=4))

    outcome = await document_retention.delete_rag_document(
        db,
        project_id="project-1",
        page=page,
        domain=domain,
        document_source=source,
        actor_user_id="admin-1",
        event_type="retention_delete",
        reason="retention_expired_cleanup",
    )

    assert outcome.deleted is False
    assert outcome.error == "S3 unavailable"
    db.delete.assert_not_called()
    document_retention.delete_by_metadata.assert_not_awaited()
    started_event, failed_event = [call.args[0] for call in db.add.call_args_list]
    assert started_event.event_type == "source_storage_delete_started"
    assert failed_event.event_type == "source_storage_delete_failed"
    assert failed_event.event_metadata["started_event_id"] == started_event.id
    assert failed_event.event_metadata["error"] == "S3 unavailable"
    assert db.commit.await_count == 2


def test_retention_delete_block_reason_honors_legal_hold_and_unexpired_policy():
    assert document_retention.retention_delete_block_reason(_page(legal_hold=True)) == "Document is under legal hold"
    assert (
        document_retention.retention_delete_block_reason(_page(retention_policy="permanent"))
        == "Document retention policy is permanent"
    )
    assert document_retention.retention_delete_block_reason(
        _page(retention_expires_at=utc_now() + timedelta(days=1))
    ) == "Document retention period has not expired"


def test_document_source_retention_block_reason_honors_legal_hold_and_unexpired_policy():
    assert (
        document_retention.document_source_retention_block_reason(_source(legal_hold=True))
        == "Document source is under legal hold"
    )
    assert (
        document_retention.document_source_retention_block_reason(_source(retention_policy="permanent"))
        == "Document source retention policy is permanent"
    )
    assert document_retention.document_source_retention_block_reason(
        _source(retention_expires_at=utc_now() + timedelta(days=1))
    ) == "Document source retention period has not expired"


@pytest.mark.asyncio
async def test_find_project_retention_blockers_formats_blocked_documents():
    db = _db()
    page = _page(legal_hold=True)
    source = _source()
    db.execute = AsyncMock(return_value=RowsResult([(page, source)]))

    blockers = await document_retention.find_project_retention_blockers(
        db,
        project_id="project-1",
    )

    assert blockers == [
        {
            "page_id": "page-1",
            "document_source_id": "source-1",
            "url": "https://example.com/old",
            "title": "Old page",
            "reason": "Document is under legal hold",
            "retention_policy": "delete_after_review",
            "retention_expires_at": page.retention_expires_at.isoformat(),
            "legal_hold": True,
        }
    ]


@pytest.mark.asyncio
async def test_delete_project_external_source_bytes_deletes_all_external_sources(monkeypatch):
    db = _db()
    filesystem_source = _source(
        id="source-fs",
        storage_backend="filesystem",
        storage_key="document-sources/project/source-fs.pdf",
    )
    s3_source = _source(
        id="source-s3",
        storage_backend="s3",
        storage_bucket="bucket",
        storage_key="document-sources/project/source-s3.pdf",
    )
    result = MagicMock()
    result.scalars.return_value.all.return_value = [filesystem_source, s3_source]
    db.execute = AsyncMock(return_value=result)
    delete_bytes = AsyncMock(side_effect=[True, False])
    monkeypatch.setattr(document_retention, "delete_document_bytes", delete_bytes)

    summary = await document_retention.delete_project_external_source_bytes(
        db,
        project_id="project-1",
        actor_user_id="admin-1",
    )

    assert summary == {"matched": 2, "deleted": 1, "missing": 1}
    assert delete_bytes.await_count == 2
    event_types = [call.args[0].event_type for call in db.add.call_args_list]
    assert event_types == [
        "source_storage_delete_started",
        "source_storage_delete",
        "source_storage_delete_started",
        "source_storage_delete",
    ]
    first_start, first_success, second_start, second_success = [call.args[0] for call in db.add.call_args_list]
    assert first_start.event_metadata["reason"] == "project_delete"
    assert first_start.event_metadata["storage_key"] == "document-sources/project/source-fs.pdf"
    assert first_success.event_metadata["source_storage_deleted"] is True
    assert first_success.event_metadata["started_event_id"] == first_start.id
    assert second_success.event_metadata["source_storage_deleted"] is False
    assert second_success.event_metadata["started_event_id"] == second_start.id
    assert db.commit.await_count == 4


@pytest.mark.asyncio
async def test_delete_project_external_source_bytes_records_failure_and_aborts(monkeypatch):
    db = _db()
    source = _source(
        storage_backend="s3",
        storage_bucket="bucket",
        storage_key="document-sources/project/source.pdf",
    )
    result = MagicMock()
    result.scalars.return_value.all.return_value = [source]
    db.execute = AsyncMock(return_value=result)

    async def fail_delete(_source):
        raise DocumentStorageError("S3 unavailable")

    monkeypatch.setattr(document_retention, "delete_document_bytes", fail_delete)

    with pytest.raises(DocumentStorageError, match="S3 unavailable"):
        await document_retention.delete_project_external_source_bytes(
            db,
            project_id="project-1",
            actor_user_id="admin-1",
        )

    event = db.add.call_args.args[0]
    assert event.event_type == "source_storage_delete_failed"
    assert event.project_id == "project-1"
    assert event.page_id == "page-1"
    assert event.document_source_id == "source-1"
    assert event.event_metadata["reason"] == "project_delete"
    assert event.event_metadata["error"] == "S3 unavailable"
    started_event = db.add.call_args_list[0].args[0]
    assert started_event.event_type == "source_storage_delete_started"
    assert event.event_metadata["started_event_id"] == started_event.id
    assert db.commit.await_count == 2


@pytest.mark.asyncio
async def test_delete_rag_document_requires_explicit_retention_override(monkeypatch):
    db = _db()
    page = _page(legal_hold=True)
    domain = _domain()
    source = _source()
    monkeypatch.setattr(document_retention, "delete_by_metadata", AsyncMock(return_value=4))

    outcome = await document_retention.delete_rag_document(
        db,
        project_id="project-1",
        page=page,
        domain=domain,
        document_source=source,
        actor_user_id="admin-1",
    )

    assert outcome.deleted is False
    assert outcome.error == "Document is under legal hold"
    assert outcome.retention_block_reason == "Document is under legal hold"
    db.delete.assert_not_called()
    document_retention.delete_by_metadata.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_rag_document_respects_document_source_retention_blocks(monkeypatch):
    db = _db()
    page = _page()
    domain = _domain()
    source = _source(legal_hold=True)
    monkeypatch.setattr(document_retention, "delete_by_metadata", AsyncMock(return_value=4))

    outcome = await document_retention.delete_rag_document(
        db,
        project_id="project-1",
        page=page,
        domain=domain,
        document_source=source,
        actor_user_id="admin-1",
    )

    assert outcome.deleted is False
    assert outcome.error == "Document source is under legal hold"
    assert outcome.retention_block_reason == "Document source is under legal hold"
    db.delete.assert_not_called()
    document_retention.delete_by_metadata.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_rag_document_records_retention_override_metadata(monkeypatch):
    db = _db()
    page = _page(legal_hold=True)
    domain = _domain()
    source = _source()
    monkeypatch.setattr(document_retention, "delete_by_metadata", AsyncMock(return_value=4))

    outcome = await document_retention.delete_rag_document(
        db,
        project_id="project-1",
        page=page,
        domain=domain,
        document_source=source,
        actor_user_id="admin-1",
        override_retention=True,
        retention_override_reason="Approved by legal",
        retention_approval_reference="LEGAL-42",
        retention_override_actor_role="admin",
    )

    assert outcome.deleted is True
    assert outcome.retention_override is True
    assert outcome.retention_block_reason == "Document is under legal hold"
    assert outcome.document_event_id
    event = db.add.call_args.args[0]
    assert event.event_type == "delete"
    assert outcome.document_event_id == event.id
    assert event.event_metadata["retention_override"] is True
    assert event.event_metadata["retention_block_reason"] == "Document is under legal hold"
    assert event.event_metadata["retention_override_reason"] == "Approved by legal"
    assert event.event_metadata["retention_approval_reference"] == "LEGAL-42"
    assert event.event_metadata["retention_override_actor_role"] == "admin"


@pytest.mark.asyncio
async def test_delete_rag_document_can_require_retention_approval_reference(monkeypatch):
    db = _db()
    page = _page(legal_hold=True)
    domain = _domain()
    source = _source()
    monkeypatch.setattr(document_retention, "delete_by_metadata", AsyncMock(return_value=4))

    outcome = await document_retention.delete_rag_document(
        db,
        project_id="project-1",
        page=page,
        domain=domain,
        document_source=source,
        actor_user_id="admin-1",
        override_retention=True,
        retention_override_reason="Approved by legal",
        require_retention_approval_reference=True,
    )

    assert outcome.deleted is False
    assert outcome.retention_override is True
    assert outcome.retention_block_reason == "Document is under legal hold"
    assert outcome.error == "Retention override approval reference is required"
    db.delete.assert_not_called()
    document_retention.delete_by_metadata.assert_not_awaited()


@pytest.mark.asyncio
async def test_cleanup_expired_documents_excludes_source_retention_blocks():
    db = _db()
    db.execute = AsyncMock(return_value=RowsResult([]))

    result = await document_retention.cleanup_expired_documents(
        db,
        org_id="org-1",
        project_id="project-1",
        dry_run=True,
    )

    query_text = str(db.execute.await_args.args[0])
    assert "document_sources.legal_hold IS false" in query_text
    assert "document_sources.retention_policy !=" in query_text
    assert "document_sources.retention_expires_at <=" in query_text
    assert result["matched"] == 0
