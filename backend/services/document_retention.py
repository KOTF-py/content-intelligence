"""Document retention cleanup and deletion helpers."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.domain import DocumentEvent, DocumentSource, Domain, Page, Project
from storage.document_storage import DocumentStorageError, delete_document_bytes
from storage.vector_store import delete_by_metadata
from utils.time import utc_now


@dataclass
class DocumentDeleteOutcome:
    page_id: str
    project_id: str
    deleted: bool
    deleted_chunks: int = 0
    document_source_deleted: bool = False
    source_storage_deleted: bool = False
    retention_override: bool = False
    retention_block_reason: str | None = None
    document_event_id: str | None = None
    error: str | None = None


def retention_delete_block_reason(page: Page, *, now: datetime | None = None) -> str | None:
    effective_now = now or utc_now()
    if page.legal_hold:
        return "Document is under legal hold"
    if (page.retention_policy or "standard") == "permanent":
        return "Document retention policy is permanent"
    if page.retention_expires_at and page.retention_expires_at > effective_now:
        return "Document retention period has not expired"
    return None


def document_source_retention_block_reason(
    document_source: DocumentSource | None,
    *,
    now: datetime | None = None,
) -> str | None:
    if not document_source:
        return None
    effective_now = now or utc_now()
    if document_source.legal_hold:
        return "Document source is under legal hold"
    if (document_source.retention_policy or "standard") == "permanent":
        return "Document source retention policy is permanent"
    if document_source.retention_expires_at and document_source.retention_expires_at > effective_now:
        return "Document source retention period has not expired"
    return None


def _event_metadata_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _event_metadata_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_event_metadata_value(item) for item in value]
    return value


def _document_source_event_metadata(document_source: DocumentSource | None) -> dict:
    if not document_source:
        return {}
    return {
        "filename": document_source.filename,
        "content_type": document_source.content_type,
        "byte_size": document_source.byte_size,
        "sha256": document_source.sha256,
        "storage_backend": document_source.storage_backend,
        "storage_bucket": document_source.storage_bucket,
        "storage_key": document_source.storage_key,
        "extraction_status": document_source.extraction_status,
        "extraction_method": document_source.extraction_method,
    }


def _retention_override_metadata(
    *,
    retention_override: bool,
    block_reason: str | None,
    override_reason: str | None,
    approval_reference: str | None,
    actor_role: str | None,
) -> dict:
    if not retention_override:
        return {}
    return {
        "retention_override": True,
        "retention_block_reason": block_reason,
        "retention_override_reason": override_reason,
        "retention_approval_reference": approval_reference,
        "retention_override_actor_role": actor_role,
    }


def _record_document_event(
    db: AsyncSession,
    *,
    project_id: str,
    actor_user_id: str | None,
    event_type: str,
    page: Page | None = None,
    document_source: DocumentSource | None = None,
    page_id: str | None = None,
    document_source_id: str | None = None,
    metadata: dict | None = None,
) -> DocumentEvent:
    event = DocumentEvent(
        id=str(uuid.uuid4()),
        project_id=project_id,
        page_id=page_id or (page.id if page else None),
        document_source_id=document_source_id or (document_source.id if document_source else None),
        actor_user_id=actor_user_id,
        event_type=event_type,
        event_metadata=_event_metadata_value(metadata or {}),
    )
    db.add(event)
    return event


async def find_project_retention_blockers(
    db: AsyncSession,
    *,
    project_id: str,
    now: datetime | None = None,
    limit: int = 20,
) -> list[dict]:
    """Return retention-protected pages or source records that block project deletion."""
    effective_now = now or utc_now()
    safe_limit = min(max(limit, 1), 100)
    result = await db.execute(
        select(Page, DocumentSource)
        .join(Domain, Page.domain_id == Domain.id)
        .outerjoin(DocumentSource, DocumentSource.page_id == Page.id)
        .where(Domain.project_id == project_id)
        .where(
            or_(
                Page.legal_hold.is_(True),
                Page.retention_policy == "permanent",
                Page.retention_expires_at > effective_now,
                DocumentSource.legal_hold.is_(True),
                DocumentSource.retention_policy == "permanent",
                DocumentSource.retention_expires_at > effective_now,
            )
        )
        .order_by(Page.retention_expires_at.asc().nullslast(), Page.id.asc())
        .limit(safe_limit)
    )
    blockers = []
    for page, document_source in result.all():
        reason = (
            retention_delete_block_reason(page, now=effective_now)
            or document_source_retention_block_reason(document_source, now=effective_now)
            or "Document retention prevents project deletion"
        )
        blockers.append(
            {
                "page_id": page.id,
                "document_source_id": document_source.id if document_source else None,
                "url": page.url,
                "title": page.title,
                "reason": reason,
                "retention_policy": page.retention_policy or "standard",
                "retention_expires_at": page.retention_expires_at.isoformat() if page.retention_expires_at else None,
                "legal_hold": bool(page.legal_hold),
            }
        )
    return blockers


async def delete_project_external_source_bytes(
    db: AsyncSession,
    *,
    project_id: str,
    actor_user_id: str | None,
) -> dict:
    """Delete non-Postgres retained source bytes before project SQL deletion."""
    result = await db.execute(
        select(DocumentSource).where(
            DocumentSource.project_id == project_id,
            DocumentSource.storage_backend != "postgres",
            DocumentSource.storage_key.is_not(None),
        )
    )
    sources = list(result.scalars().all())
    deleted = 0
    missing = 0
    for document_source in sources:
        metadata = {
            "reason": "project_delete",
            **_document_source_event_metadata(document_source),
        }
        started_event = _record_document_event(
            db,
            project_id=project_id,
            actor_user_id=actor_user_id,
            event_type="source_storage_delete_started",
            page_id=document_source.page_id,
            document_source=document_source,
            metadata=metadata,
        )
        await db.commit()
        try:
            source_storage_deleted = await delete_document_bytes(document_source)
        except DocumentStorageError as exc:
            _record_document_event(
                db,
                project_id=project_id,
                actor_user_id=actor_user_id,
                event_type="source_storage_delete_failed",
                page_id=document_source.page_id,
                document_source=document_source,
                metadata={
                    **metadata,
                    "error": str(exc),
                    "started_event_id": started_event.id,
                },
            )
            await db.commit()
            raise
        _record_document_event(
            db,
            project_id=project_id,
            actor_user_id=actor_user_id,
            event_type="source_storage_delete",
            page_id=document_source.page_id,
            document_source=document_source,
            metadata={
                **metadata,
                "source_storage_deleted": source_storage_deleted,
                "started_event_id": started_event.id,
            },
        )
        await db.commit()
        if source_storage_deleted:
            deleted += 1
        else:
            missing += 1
    return {"matched": len(sources), "deleted": deleted, "missing": missing}


def _candidate_response(page: Page, domain: Domain, document_source: DocumentSource | None) -> dict:
    return {
        "page_id": page.id,
        "project_id": domain.project_id,
        "domain_id": domain.id,
        "url": page.url,
        "title": page.title,
        "source_type": page.source_type or "crawl",
        "retention_policy": page.retention_policy or "standard",
        "retention_expires_at": page.retention_expires_at.isoformat() if page.retention_expires_at else None,
        "document_source_id": document_source.id if document_source else None,
        "storage_backend": document_source.storage_backend if document_source else None,
    }


async def delete_rag_document(
    db: AsyncSession,
    *,
    project_id: str,
    page: Page,
    domain: Domain,
    document_source: DocumentSource | None,
    actor_user_id: str | None,
    event_type: str = "delete",
    reason: str = "manual_delete",
    now: datetime | None = None,
    raise_on_storage_error: bool = False,
    override_retention: bool = False,
    retention_override_reason: str | None = None,
    retention_approval_reference: str | None = None,
    retention_override_actor_role: str | None = None,
    require_retention_approval_reference: bool = False,
    commit: bool = True,
) -> DocumentDeleteOutcome:
    """Delete one RAG document, vector chunks, and retained source bytes."""
    block_reason = retention_delete_block_reason(page, now=now) or document_source_retention_block_reason(
        document_source,
        now=now,
    )
    retention_override_requested = bool(override_retention and block_reason)
    normalized_override_reason = (retention_override_reason or "").strip() or None
    normalized_approval_reference = (retention_approval_reference or "").strip() or None
    if block_reason and not override_retention:
        return DocumentDeleteOutcome(
            page_id=page.id,
            project_id=project_id,
            deleted=False,
            retention_block_reason=block_reason,
            error=block_reason,
        )
    if retention_override_requested and not normalized_override_reason:
        return DocumentDeleteOutcome(
            page_id=page.id,
            project_id=project_id,
            deleted=False,
            retention_override=True,
            retention_block_reason=block_reason,
            error="Retention override reason is required",
        )
    if retention_override_requested and require_retention_approval_reference and not normalized_approval_reference:
        return DocumentDeleteOutcome(
            page_id=page.id,
            project_id=project_id,
            deleted=False,
            retention_override=True,
            retention_block_reason=block_reason,
            error="Retention override approval reference is required",
        )
    retention_override_event_metadata = _retention_override_metadata(
        retention_override=retention_override_requested,
        block_reason=block_reason,
        override_reason=normalized_override_reason,
        approval_reference=normalized_approval_reference,
        actor_role=retention_override_actor_role,
    )

    source_storage_deleted = bool(document_source and (document_source.storage_backend or "postgres") == "postgres")
    source_storage_started_event_id = None
    source_storage_delete_event_id = None
    if document_source and (document_source.storage_backend or "postgres") != "postgres":
        source_storage_metadata = {
            "reason": reason,
            **retention_override_event_metadata,
            **_document_source_event_metadata(document_source),
        }
        started_event = _record_document_event(
            db,
            project_id=project_id,
            actor_user_id=actor_user_id,
            event_type="source_storage_delete_started",
            page=page,
            document_source=document_source,
            metadata=source_storage_metadata,
        )
        source_storage_started_event_id = started_event.id
        await db.commit()
        try:
            source_storage_deleted = await delete_document_bytes(document_source)
        except DocumentStorageError as exc:
            _record_document_event(
                db,
                project_id=project_id,
                actor_user_id=actor_user_id,
                event_type="source_storage_delete_failed",
                page=page,
                document_source=document_source,
                metadata={
                    **source_storage_metadata,
                    "error": str(exc),
                    "started_event_id": started_event.id,
                },
            )
            await db.commit()
            if raise_on_storage_error:
                raise
            return DocumentDeleteOutcome(
                page_id=page.id,
                project_id=project_id,
                deleted=False,
                retention_override=retention_override_requested,
                retention_block_reason=block_reason,
                error=str(exc),
            )

        source_storage_delete_event = _record_document_event(
            db,
            project_id=project_id,
            actor_user_id=actor_user_id,
            event_type="source_storage_delete",
            page=page,
            document_source=document_source,
            metadata={
                **source_storage_metadata,
                "source_storage_deleted": source_storage_deleted,
                "started_event_id": started_event.id,
            },
        )
        source_storage_delete_event_id = source_storage_delete_event.id
        await db.commit()

    deleted_chunks = await delete_by_metadata(
        "csip_content",
        {"$and": [{"project_id": project_id}, {"page_id": page.id}]},
        session=db,
    )

    delete_event = _record_document_event(
        db,
        project_id=project_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        page=page,
        document_source=document_source,
        metadata={
            "reason": reason,
            "url": page.url,
            "title": page.title,
            "source_type": page.source_type or "crawl",
            "source_label": page.source_label,
            "retention_policy": page.retention_policy or "standard",
            "retention_expires_at": page.retention_expires_at,
            "deleted_chunks": deleted_chunks,
            "source_storage_deleted": source_storage_deleted,
            "source_storage_delete_started_event_id": source_storage_started_event_id,
            "source_storage_delete_event_id": source_storage_delete_event_id,
            **retention_override_event_metadata,
            **_document_source_event_metadata(document_source),
        },
    )

    if document_source:
        await db.delete(document_source)
    await db.delete(page)
    if page.source_type == "crawl" and domain.page_count:
        domain.page_count = max(domain.page_count - 1, 0)

    if commit:
        await db.commit()
    return DocumentDeleteOutcome(
        page_id=page.id,
        project_id=project_id,
        deleted=True,
        deleted_chunks=deleted_chunks,
        document_source_deleted=bool(document_source),
        source_storage_deleted=source_storage_deleted,
        retention_override=retention_override_requested,
        retention_block_reason=block_reason,
        document_event_id=delete_event.id,
    )


async def cleanup_expired_documents(
    db: AsyncSession,
    *,
    org_id: str | None = None,
    project_id: str | None = None,
    actor_user_id: str | None = None,
    now: datetime | None = None,
    limit: int = 100,
    dry_run: bool = False,
) -> dict:
    """Delete expired delete-after-review documents for one project or org."""
    effective_now = now or utc_now()
    safe_limit = min(max(limit, 1), 1000)
    query = (
        select(Page, Domain, DocumentSource)
        .join(Domain, Page.domain_id == Domain.id)
        .join(Project, Domain.project_id == Project.id)
        .outerjoin(DocumentSource, DocumentSource.page_id == Page.id)
        .where(
            Page.retention_policy == "delete_after_review",
            Page.retention_expires_at.is_not(None),
            Page.retention_expires_at <= effective_now,
            Page.legal_hold.is_(False),
            or_(
                DocumentSource.id.is_(None),
                and_(
                    DocumentSource.legal_hold.is_(False),
                    DocumentSource.retention_policy != "permanent",
                    or_(
                        DocumentSource.retention_expires_at.is_(None),
                        DocumentSource.retention_expires_at <= effective_now,
                    ),
                ),
            ),
        )
        .order_by(Page.retention_expires_at.asc(), Page.id.asc())
        .limit(safe_limit)
    )
    if org_id:
        query = query.where(Project.org_id == org_id)
    if project_id:
        query = query.where(Domain.project_id == project_id)

    result = await db.execute(query)
    rows = list(result.all())
    candidates = [_candidate_response(page, domain, source) for page, domain, source in rows]
    if dry_run:
        return {
            "dry_run": True,
            "matched": len(candidates),
            "deleted": 0,
            "failed": 0,
            "candidates": candidates,
            "errors": [],
        }

    deleted = 0
    failed = 0
    errors: list[dict] = []
    outcomes: list[dict] = []
    for page, domain, source in rows:
        outcome = await delete_rag_document(
            db,
            project_id=domain.project_id,
            page=page,
            domain=domain,
            document_source=source,
            actor_user_id=actor_user_id,
            event_type="retention_delete",
            reason="retention_expired_cleanup",
            now=effective_now,
        )
        outcomes.append(outcome.__dict__)
        if outcome.deleted:
            deleted += 1
        else:
            failed += 1
            errors.append({"page_id": outcome.page_id, "error": outcome.error})

    return {
        "dry_run": False,
        "matched": len(candidates),
        "deleted": deleted,
        "failed": failed,
        "candidates": candidates,
        "outcomes": outcomes,
        "errors": errors,
    }
