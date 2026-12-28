"""Ingestion routes — trigger crawls, manual upload, URL ingestion."""

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import Literal
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from pydantic import AnyHttpUrl, BaseModel, Field
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from agents.tools.content_parser import ParsedPage, parse_html
from api.deps import get_current_actor
from api.project_access import require_project_access
from api.schemas import (
    CrawlRunOut,
    CrawlStatsResponse,
    DeleteDocumentResponse,
    DocumentEventListResponse,
    DocumentRetentionApprovalListResponse,
    DocumentRetentionApprovalOut,
    DocumentRetentionUpdateResponse,
    DocumentTrustUpdateResponse,
    IngestedDocumentListResponse,
    IngestResponse,
    RAGDocumentSearchResponse,
    RetentionCleanupResponse,
    SourceCleanupRetryResponse,
)
from api.task_registry import queue_tracked_task, reject_duplicate_active_task
from billing.deps import check_quota
from config import settings
from models.domain import (
    CrawlRun,
    CrawlRunUrl,
    DocumentEvent,
    DocumentRetentionApproval,
    DocumentSource,
    Domain,
    Page,
)
from rag.chunker import chunk_by_headings
from rag.embeddings import embed_texts, get_embedder
from rag.service import get_rag_service
from rate_limit import limiter
from services.audit_events import record_project_audit_event
from services.document_retention import (
    cleanup_expired_documents,
    delete_rag_document,
    document_source_retention_block_reason,
    retention_delete_block_reason,
)
from services.notifications import add_notification, add_project_role_notifications
from storage.document_storage import (
    DocumentStorageError,
    build_project_storage_prefix,
    delete_document_bytes,
    read_document_bytes,
    store_document_bytes,
)
from storage.postgres import get_db
from storage.vector_store import (
    add_documents,
    delete_stale_documents,
    metadata_group_stats,
)
from tasks.crawl_tasks import crawl_domain_task
from tasks.retention_tasks import cleanup_expired_documents_task
from utils.time import parse_content_datetime, utc_now

router = APIRouter(prefix="/ingest", tags=["ingestion"])
logger = logging.getLogger(__name__)

ALLOWED_CONTENT_TYPES = {"text/html", "text/plain", "text/csv", "text/markdown", "application/pdf"}
ALLOWED_FILE_EXTENSIONS = {".html", ".htm", ".txt", ".csv", ".md", ".pdf"}
ACTIVE_CRAWL_STATUSES = {"queued", "running"}
RETRYABLE_CRAWL_STATUSES = {"failed", "stale"}
SOURCE_TRUST_LABELS = {"owned_site", "uploaded_doc", "manual_url", "competitor", "untrusted", "third_party"}
RETENTION_POLICIES = {"standard", "extended", "permanent", "delete_after_review"}
DOCUMENT_SOURCE_VERSION_FIELDS = (
    "source_type",
    "source_label",
    "source_trust_label",
    "retention_policy",
    "retention_expires_at",
    "legal_hold",
    "filename",
    "content_type",
    "byte_size",
    "sha256",
    "storage_backend",
    "storage_key",
    "storage_bucket",
    "storage_etag",
    "content_bytes",
    "text_preview",
    "extraction_status",
    "extraction_method",
    "extraction_error",
    "ingest_job_id",
)


@dataclass
class ExtractedUpload:
    parsed: ParsedPage
    text_preview: str
    extraction_method: str


@dataclass
class DocumentSourceStorageSnapshot:
    id: str
    project_id: str
    page_id: str | None
    filename: str | None
    content_type: str | None
    byte_size: int | None
    sha256: str | None
    storage_backend: str | None
    storage_key: str | None
    storage_bucket: str | None
    extraction_status: str | None
    extraction_method: str | None
    content_bytes: bytes | None = None


class CrawlRequest(BaseModel):
    domain_id: str


class UrlIngestRequest(BaseModel):
    project_id: str
    url: AnyHttpUrl


class DocumentTrustUpdate(BaseModel):
    source_trust_label: str


class DocumentRetentionUpdate(BaseModel):
    retention_policy: str | None = None
    retention_expires_at: datetime | None = None
    legal_hold: bool | None = None


class RetentionCleanupRequest(BaseModel):
    dry_run: bool = True
    limit: int = Field(default=100, ge=1, le=1000)


class DocumentDeleteRequest(BaseModel):
    override_retention: bool = False
    override_reason: str | None = Field(default=None, min_length=1, max_length=1000)
    approval_reference: str | None = Field(default=None, max_length=255)


class RetentionApprovalCreateRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=1000)
    approval_reference: str | None = Field(default=None, max_length=255)


class RetentionApprovalReviewRequest(BaseModel):
    status: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=1000)


def _default_source_trust_label(source_type: str | None) -> str:
    if source_type == "upload":
        return "uploaded_doc"
    if source_type == "url":
        return "manual_url"
    if source_type == "competitor":
        return "competitor"
    return "owned_site"


def _normalize_source_trust_label(value: str | None, source_type: str | None = None) -> str:
    label = (value or _default_source_trust_label(source_type)).strip().lower()
    if label not in SOURCE_TRUST_LABELS:
        raise HTTPException(400, "Invalid source trust label")
    return label


def _normalize_retention_policy(value: str | None) -> str:
    policy = (value or "standard").strip().lower()
    if policy not in RETENTION_POLICIES:
        raise HTTPException(400, "Invalid retention policy")
    return policy


def _normalize_datetime(value: datetime | None) -> datetime | None:
    if value and value.tzinfo:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def _page_retention_state(page: Page) -> dict:
    return {
        "retention_policy": page.retention_policy or "standard",
        "retention_expires_at": _normalize_datetime(page.retention_expires_at),
        "legal_hold": bool(page.legal_hold),
    }


def _document_source_retention_state(document_source: DocumentSource | None) -> dict | None:
    if not document_source:
        return None
    return {
        "retention_policy": document_source.retention_policy or "standard",
        "retention_expires_at": _normalize_datetime(document_source.retention_expires_at),
        "legal_hold": bool(document_source.legal_hold),
    }


def _event_metadata_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _event_metadata_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_event_metadata_value(item) for item in value]
    return value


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
    retry_of_document_event_id: str | None = None,
    metadata: dict | None = None,
) -> DocumentEvent:
    event = DocumentEvent(
        id=str(uuid.uuid4()),
        project_id=project_id,
        page_id=page_id or (page.id if page else None),
        document_source_id=document_source_id or (document_source.id if document_source else None),
        retry_of_document_event_id=retry_of_document_event_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        event_metadata=_event_metadata_value(metadata or {}),
    )
    db.add(event)
    return event


def _document_source_event_metadata(
    document_source: DocumentSource | DocumentSourceStorageSnapshot | None,
) -> dict:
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
        "source_created_by_user_id": getattr(document_source, "created_by_user_id", None),
        "source_created_at": getattr(document_source, "created_at", None),
        "source_updated_by_user_id": getattr(document_source, "updated_by_user_id", None),
        "source_updated_at": getattr(document_source, "updated_at", None),
    }


def _document_ingest_audit_metadata(
    *,
    document_event: DocumentEvent,
    page: Page,
    document_source: DocumentSource | None,
    source_type: str,
    source_label: str,
    operation: str,
    chunks: int,
    word_count: int,
    ingest_job_id: str | None,
    previous_content_hash: str | None,
    previous_document_source_id: str | None,
) -> dict:
    return {
        "document_event_id": document_event.id,
        "document_event_type": document_event.event_type,
        "page_id": page.id,
        "document_source_id": document_source.id if document_source else None,
        "url": page.url,
        "title": page.title,
        "source_type": source_type,
        "source_label": source_label,
        "source_trust_label": page.source_trust_label,
        "operation": operation,
        "chunks": chunks,
        "word_count": word_count,
        "ingest_job_id": ingest_job_id,
        "previous_content_hash": previous_content_hash,
        "content_changed": previous_content_hash != page.content_hash,
        "previous_document_source_id": previous_document_source_id,
        **_document_source_event_metadata(document_source),
    }


def _optional_response_string(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    return None


def _document_event_response(event: DocumentEvent) -> dict:
    return {
        "id": event.id,
        "project_id": event.project_id,
        "page_id": _optional_response_string(getattr(event, "page_id", None)),
        "document_source_id": _optional_response_string(getattr(event, "document_source_id", None)),
        "retry_of_document_event_id": _optional_response_string(
            getattr(event, "retry_of_document_event_id", None)
        ),
        "actor_user_id": _optional_response_string(getattr(event, "actor_user_id", None)),
        "event_type": event.event_type,
        "event_metadata": event.event_metadata or {},
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }


def _retention_approval_response(approval: DocumentRetentionApproval) -> dict:
    return {
        "id": approval.id,
        "project_id": approval.project_id,
        "page_id": approval.page_id,
        "document_source_id": approval.document_source_id,
        "status": approval.status,
        "requested_by_user_id": approval.requested_by_user_id,
        "reviewed_by_user_id": approval.reviewed_by_user_id,
        "consumed_by_user_id": approval.consumed_by_user_id,
        "request_reason": approval.request_reason,
        "review_note": approval.review_note,
        "approval_reference": approval.approval_reference,
        "retention_block_reason": approval.retention_block_reason,
        "document_title": approval.document_title,
        "document_url": approval.document_url,
        "request_metadata": approval.request_metadata or {},
        "created_at": approval.created_at,
        "updated_at": approval.updated_at,
        "reviewed_at": approval.reviewed_at,
        "consumed_at": approval.consumed_at,
    }


async def _require_document_row(project_id: str, page_id: str, db: AsyncSession):
    result = await db.execute(
        select(Page, Domain, DocumentSource)
        .join(Domain, Page.domain_id == Domain.id)
        .outerjoin(DocumentSource, DocumentSource.page_id == Page.id)
        .where(Page.id == page_id, Domain.project_id == project_id)
    )
    row = result.first()
    if not row:
        raise HTTPException(404, "Document not found")
    return row


async def _require_approved_retention_request(
    db: AsyncSession,
    *,
    project_id: str,
    page_id: str,
    approval_reference: str,
    actor_user_id: str,
) -> DocumentRetentionApproval:
    reference_filters = [DocumentRetentionApproval.approval_reference == approval_reference]
    try:
        reference_filters.append(DocumentRetentionApproval.id == str(uuid.UUID(approval_reference)))
    except ValueError:
        pass
    result = await db.execute(
        select(DocumentRetentionApproval)
        .where(
            DocumentRetentionApproval.project_id == project_id,
            DocumentRetentionApproval.page_id == page_id,
            DocumentRetentionApproval.status == "approved",
            or_(*reference_filters),
        )
        .with_for_update()
    )
    approval = result.scalar_one_or_none()
    if not approval:
        raise HTTPException(409, "Approved retention override request is required")
    if approval.requested_by_user_id != actor_user_id:
        raise HTTPException(403, "Only the requester can consume an approved retention override request")
    if not approval.reviewed_by_user_id or approval.reviewed_by_user_id == actor_user_id:
        raise HTTPException(409, "Approved retention override request must be reviewed by a different admin")
    return approval


def _manual_ingest_lock_key(project_id: str, source_type: str, source_label: str) -> str:
    return f"manual-ingest:{project_id}:{source_type}:{source_label}"


async def _acquire_manual_ingest_lock(
    db: AsyncSession,
    *,
    project_id: str,
    source_type: str,
    source_label: str,
) -> None:
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": _manual_ingest_lock_key(project_id, source_type, source_label)},
    )


def _document_source_storage_snapshot(
    document_source: DocumentSource,
) -> DocumentSourceStorageSnapshot:
    return DocumentSourceStorageSnapshot(
        id=document_source.id,
        project_id=document_source.project_id,
        page_id=document_source.page_id,
        filename=document_source.filename,
        content_type=document_source.content_type,
        byte_size=document_source.byte_size,
        sha256=document_source.sha256,
        storage_backend=document_source.storage_backend,
        storage_key=document_source.storage_key,
        storage_bucket=document_source.storage_bucket,
        extraction_status=document_source.extraction_status,
        extraction_method=document_source.extraction_method,
        content_bytes=document_source.content_bytes,
    )


def _document_source_storage_snapshot_from_failed_event(
    event: DocumentEvent,
) -> DocumentSourceStorageSnapshot:
    metadata = event.event_metadata or {}
    storage_backend = metadata.get("storage_backend")
    storage_key = metadata.get("storage_key")
    if not storage_backend or storage_backend == "postgres" or not storage_key:
        raise HTTPException(400, "Document event does not include retryable external source storage metadata")
    if "\x00" in storage_key or storage_key.startswith("/") or ".." in storage_key.split("/"):
        raise HTTPException(400, "Invalid source storage key in failed cleanup event")
    expected_prefix = build_project_storage_prefix(event.project_id).rstrip("/")
    if not storage_key.startswith(f"{expected_prefix}/"):
        raise HTTPException(400, "Source storage key is outside this project's retained-source prefix")
    return DocumentSourceStorageSnapshot(
        id=event.document_source_id or metadata.get("document_source_id") or "",
        project_id=event.project_id,
        page_id=event.page_id,
        filename=metadata.get("filename"),
        content_type=metadata.get("content_type"),
        byte_size=metadata.get("byte_size"),
        sha256=metadata.get("sha256"),
        storage_backend=storage_backend,
        storage_key=storage_key,
        storage_bucket=metadata.get("storage_bucket"),
        extraction_status=metadata.get("extraction_status"),
        extraction_method=metadata.get("extraction_method"),
        content_bytes=None,
    )


def _source_cleanup_retry_metadata(
    event: DocumentEvent,
    snapshot: DocumentSourceStorageSnapshot,
) -> dict:
    event_metadata = event.event_metadata or {}
    metadata = {
        "reason": event_metadata.get("reason") or "source_storage_cleanup_retry",
        "retry_of_document_event_id": event.id,
        "original_error": event_metadata.get("error"),
        **_document_source_event_metadata(snapshot),
    }
    if event_metadata.get("current_document_source_id"):
        metadata["current_document_source_id"] = event_metadata["current_document_source_id"]
    return metadata


async def _latest_source_cleanup_retry_child(
    db: AsyncSession,
    *,
    project_id: str,
    event_id: str,
) -> DocumentEvent | None:
    result = await db.execute(
        select(DocumentEvent)
        .where(
            DocumentEvent.project_id == project_id,
            DocumentEvent.retry_of_document_event_id == event_id,
            DocumentEvent.event_type.in_(("source_storage_delete", "source_storage_delete_failed")),
        )
        .order_by(DocumentEvent.created_at.desc().nullslast(), DocumentEvent.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _referenced_document_source_for_storage_key(
    db: AsyncSession,
    *,
    project_id: str,
    storage_key: str,
) -> str | None:
    result = await db.execute(
        select(DocumentSource.id)
        .where(
            DocumentSource.project_id == project_id,
            DocumentSource.storage_backend != "postgres",
            DocumentSource.storage_key == storage_key,
        )
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _cleanup_replaced_source_bytes(
    db: AsyncSession,
    *,
    project_id: str,
    actor_user_id: str | None,
    page: Page,
    current_document_source: DocumentSource | None,
    replaced_source: DocumentSourceStorageSnapshot | None,
) -> None:
    if not replaced_source:
        return
    if (replaced_source.storage_backend or "postgres") == "postgres":
        return
    metadata = {
        "reason": "source_replaced",
        "current_document_source_id": current_document_source.id if current_document_source else None,
        **_document_source_event_metadata(replaced_source),
    }
    try:
        source_storage_deleted = await delete_document_bytes(replaced_source)
    except DocumentStorageError as exc:
        logger.warning(
            "Failed to delete replaced document source bytes",
            extra={
                "project_id": replaced_source.project_id,
                "document_source_id": replaced_source.id,
                "storage_backend": replaced_source.storage_backend,
                "storage_key": replaced_source.storage_key,
            },
            exc_info=True,
        )
        _record_document_event(
            db,
            project_id=project_id,
            actor_user_id=actor_user_id,
            event_type="source_storage_delete_failed",
            page=page,
            document_source_id=replaced_source.id,
            metadata={
                **metadata,
                "error": str(exc),
            },
        )
        await db.commit()
        return

    _record_document_event(
        db,
        project_id=project_id,
        actor_user_id=actor_user_id,
        event_type="source_storage_delete",
        page=page,
        document_source_id=replaced_source.id,
        metadata={
            **metadata,
            "source_storage_deleted": source_storage_deleted,
        },
    )
    await db.commit()


async def _cleanup_uncommitted_upload_source_bytes(
    db: AsyncSession,
    *,
    project_id: str,
    org_id: str,
    actor_user_id: str | None,
    document_source: DocumentSource,
    ingest_error: Exception,
) -> None:
    """Cleanup external bytes from an upload whose page/source transaction failed."""
    if (document_source.storage_backend or "postgres") == "postgres":
        return
    metadata = {
        "reason": "upload_ingest_rollback",
        "failure_stage": "source_storage_cleanup_after_ingest_failure",
        "orphaned_source": True,
        "ingest_error": f"{type(ingest_error).__name__}: {str(ingest_error)[:500]}",
        **_document_source_event_metadata(document_source),
    }
    try:
        await delete_document_bytes(document_source)
    except DocumentStorageError as exc:
        logger.warning(
            "Failed to clean up stored document bytes after upload rollback",
            extra={
                "project_id": project_id,
                "document_source_id": document_source.id,
                "storage_backend": document_source.storage_backend,
                "storage_key": document_source.storage_key,
            },
            exc_info=True,
        )
        cleanup_event = _record_document_event(
            db,
            project_id=project_id,
            actor_user_id=actor_user_id,
            event_type="source_storage_delete_failed",
            document_source_id=document_source.id,
            metadata={
                **metadata,
                "error": str(exc),
            },
        )
        record_project_audit_event(
            db,
            org_id=org_id,
            project_id=project_id,
            actor_user_id=actor_user_id,
            event_type="rag_source_storage_cleanup_failed",
            metadata={
                **metadata,
                "document_event_id": cleanup_event.id,
                "document_event_type": cleanup_event.event_type,
                "document_source_id": document_source.id,
                "error": str(exc),
            },
        )
        try:
            await db.commit()
        except Exception:
            logger.warning(
                "Failed to persist upload rollback source cleanup event",
                extra={
                    "project_id": project_id,
                    "document_source_id": document_source.id,
                },
                exc_info=True,
            )
            try:
                await db.rollback()
            except Exception:  # noqa: BLE001  Keep the original error on rollback failure
                logger.debug("Keep the original error on rollback failure")


def _replace_document_source_version(
    existing: DocumentSource,
    incoming: DocumentSource,
) -> DocumentSource:
    for field in DOCUMENT_SOURCE_VERSION_FIELDS:
        setattr(existing, field, getattr(incoming, field))
    existing.updated_by_user_id = incoming.created_by_user_id
    existing.updated_at = utc_now()
    return existing


def _safe_upload_filename(filename: str | None) -> str:
    value = (filename or "uploaded-file").strip()
    if "\x00" in value or ".." in value:
        raise HTTPException(400, "Invalid filename")
    value = value.replace("\\", "/").split("/")[-1]
    if not value or value in {".", ".."}:
        raise HTTPException(400, "Invalid filename")
    return value


def _file_extension(filename: str) -> str:
    if "." not in filename:
        return ""
    return "." + filename.rsplit(".", 1)[-1].lower()


def _is_allowed_upload(filename: str, content_type: str | None) -> bool:
    extension = _file_extension(filename)
    normalized_type = (content_type or "").split(";", 1)[0].strip().lower()
    if extension in ALLOWED_FILE_EXTENSIONS and normalized_type in {"", "application/octet-stream"}:
        return True
    return extension in ALLOWED_FILE_EXTENSIONS and normalized_type in ALLOWED_CONTENT_TYPES


def _decode_upload_text(content_bytes: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return content_bytes.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return content_bytes.decode("latin-1"), "latin-1"


def _extract_pdf_text_with_pypdf(content_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise HTTPException(500, "PDF extraction dependency is not installed") from exc

    try:
        reader = PdfReader(BytesIO(content_bytes))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise HTTPException(422, "Encrypted PDF cannot be indexed") from exc
        page_text = [page.extract_text() or "" for page in reader.pages]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Failed to extract text from PDF") from exc

    text = "\n\n".join(part.strip() for part in page_text if part.strip())
    return text


def _extract_pdf_text_with_ocr(content_bytes: bytes) -> str:
    if not settings.pdf_ocr_enabled:
        raise HTTPException(
            422,
            "PDF does not contain extractable text; enable CSIP_PDF_OCR_ENABLED=true "
            "and install Tesseract OCR to index scanned PDFs",
        )

    try:
        import pypdfium2 as pdfium
        import pytesseract
        from pytesseract import TesseractError, TesseractNotFoundError
    except ImportError as exc:
        raise HTTPException(
            500,
            "Rebuild with CSIP_PDF_OCR_ENABLED=true or install requirements-ocr.txt and Tesseract",
        ) from exc

    try:
        pdf = pdfium.PdfDocument(content_bytes)
        page_count = min(len(pdf), settings.pdf_ocr_max_pages)
        scale = settings.pdf_ocr_dpi / 72
        page_text = []
        for page_index in range(page_count):
            page = pdf[page_index]
            try:
                image = page.render(scale=scale).to_pil()
                page_text.append(
                    pytesseract.image_to_string(image, lang=settings.pdf_ocr_language) or ""
                )
            finally:
                close = getattr(page, "close", None)
                if callable(close):
                    close()
    except TesseractNotFoundError as exc:
        raise HTTPException(
            500,
            "PDF OCR is enabled but the Tesseract binary is not installed",
        ) from exc
    except TesseractError as exc:
        raise HTTPException(422, "PDF OCR failed") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Failed to render PDF for OCR") from exc

    text = "\n\n".join(part.strip() for part in page_text if part.strip())
    if not text.strip():
        raise HTTPException(422, "PDF OCR did not produce indexable text")
    return text


def _extract_pdf_text(content_bytes: bytes) -> tuple[str, str]:
    text = _extract_pdf_text_with_pypdf(content_bytes)
    if text.strip():
        return text, "pypdf"
    ocr_text = _extract_pdf_text_with_ocr(content_bytes)
    return ocr_text, f"ocr:tesseract:{settings.pdf_ocr_language}"


def _extract_upload(filename: str, content_bytes: bytes, content_type: str | None) -> ExtractedUpload:
    extension = _file_extension(filename)
    normalized_type = (content_type or "").split(";", 1)[0].strip().lower()

    if extension in {".html", ".htm"} or normalized_type == "text/html":
        content_str, encoding = _decode_upload_text(content_bytes)
        parsed = parse_html(content_str, filename)
        method = f"html_parser:{encoding}"
    elif extension == ".pdf" or normalized_type == "application/pdf":
        text, method = _extract_pdf_text(content_bytes)
        parsed = ParsedPage(
            url=filename,
            title=filename,
            content=text,
            headings=[],
            word_count=len(text.split()),
            content_hash=hashlib.sha256(text.encode()).hexdigest(),
        )
    else:
        text, encoding = _decode_upload_text(content_bytes)
        parsed = ParsedPage(
            url=filename,
            title=filename,
            content=text,
            headings=[],
            word_count=len(text.split()),
            content_hash=hashlib.sha256(text.encode()).hexdigest(),
        )
        method = f"text_decode:{encoding}"

    if not (parsed.content or "").strip():
        raise HTTPException(422, "Uploaded file did not contain indexable text")

    return ExtractedUpload(
        parsed=parsed,
        text_preview=(parsed.content or "")[:4000],
        extraction_method=method,
    )


async def _mark_stale_crawl_runs(
    db: AsyncSession,
    project_id: str,
    domain_id: str | None = None,
) -> int:
    minutes = max(settings.crawl_run_stale_after_minutes, 1)
    cutoff = utc_now() - timedelta(minutes=minutes)
    query = select(CrawlRun).where(
        CrawlRun.project_id == project_id,
        CrawlRun.status.in_(ACTIVE_CRAWL_STATUSES),
        CrawlRun.updated_at < cutoff,
    )
    if domain_id:
        query = query.where(CrawlRun.domain_id == domain_id)

    result = await db.execute(query)
    stale_runs = result.scalars().all()
    if not stale_runs:
        return 0

    now = utc_now()
    stale_domain_ids = {run.domain_id for run in stale_runs}
    for run in stale_runs:
        run.status = "stale"
        run.stale_at = now
        run.completed_at = run.completed_at or now
        run.updated_at = now
        run.last_error = (
            run.last_error
            or f"No crawl progress recorded for more than {minutes} minutes; marked stale for retry."
        )

    url_result = await db.execute(
        select(CrawlRunUrl).where(
            CrawlRunUrl.crawl_run_id.in_([run.id for run in stale_runs]),
            CrawlRunUrl.status == "running",
        )
    )
    for url_record in url_result.scalars().all():
        url_record.status = "failed"
        url_record.completed_at = now
        url_record.updated_at = now
        url_record.last_error = url_record.last_error or "Parent crawl run was marked stale."

    domains = await db.execute(select(Domain).where(Domain.id.in_(stale_domain_ids)))
    for domain in domains.scalars().all():
        if domain.crawl_status == "crawling":
            domain.crawl_status = "failed"

    await db.commit()
    return len(stale_runs)


async def _latest_active_crawl_run(
    db: AsyncSession,
    domain_id: str,
) -> CrawlRun | None:
    result = await db.execute(
        select(CrawlRun)
        .where(CrawlRun.domain_id == domain_id, CrawlRun.status.in_(ACTIVE_CRAWL_STATUSES))
        .order_by(CrawlRun.updated_at.desc().nullslast(), CrawlRun.queued_at.desc().nullslast())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _queue_crawl_run(
    domain: Domain,
    user_id: str,
    db: AsyncSession,
    org_id: str,
    retry_of_run_id: str | None = None,
) -> dict:
    ingest_job_id = str(uuid.uuid4())
    crawl_run = CrawlRun(
        id=ingest_job_id,
        project_id=domain.project_id,
        domain_id=domain.id,
        ingest_job_id=ingest_job_id,
        status="queued",
        initiated_by_user_id=user_id,
        retry_of_run_id=retry_of_run_id,
    )
    db.add(crawl_run)
    await db.commit()

    try:
        task_run = await queue_tracked_task(
            db,
            crawl_domain_task,
            org_id=org_id,
            project_id=domain.project_id,
            initiated_by_user_id=user_id,
            task_type="crawl_domain",
            source_route="POST /api/v1/ingest/crawl",
            args=[domain.id, user_id, ingest_job_id],
            resource_type="domain",
            resource_id=domain.id,
            metadata={"ingest_job_id": ingest_job_id, "retry_of_run_id": retry_of_run_id},
        )
    except HTTPException:
        crawl_run.status = "failed"
        crawl_run.completed_at = utc_now()
        crawl_run.last_error = "Failed to queue crawl task"
        domain.crawl_status = "failed"
        await db.commit()
        raise

    crawl_run.task_id = task_run.task_id
    await db.commit()
    return {
        "task_id": task_run.task_id,
        "crawl_run_id": crawl_run.id,
        "ingest_job_id": ingest_job_id,
        "retry_of_run_id": retry_of_run_id,
        "status": "queued",
        "pages_crawled": 0,
        "pages_skipped": 0,
        "chunks_created": 0,
    }


@router.post("/crawl", response_model=CrawlStatsResponse)
@limiter.limit("3/minute")
async def trigger_crawl(
    request: Request,
    body: CrawlRequest,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Trigger a full crawl for a domain."""
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    result = await db.execute(select(Domain).where(Domain.id == body.domain_id))
    domain = result.scalar_one_or_none()
    if not domain:
        raise HTTPException(404, "Domain not found")

    await require_project_access(domain.project_id, actor, db, minimum_role="editor")

    await check_quota(db, org_id, "pages_per_month", project_id=domain.project_id)

    await _mark_stale_crawl_runs(db, domain.project_id, domain.id)
    active_run = await _latest_active_crawl_run(db, domain.id)
    if active_run:
        raise HTTPException(409, f"Crawl already {active_run.status} for run {active_run.id}")

    return await _queue_crawl_run(domain, user_id, db, org_id)


@router.post("/url", response_model=IngestResponse)
@limiter.limit("10/minute")
async def ingest_url(
    request: Request,
    body: UrlIngestRequest,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Ingest a single URL into a project."""
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    await require_project_access(body.project_id, actor, db, minimum_role="editor")

    from agents.tools.web_scrape import fetch_page
    url = str(body.url)
    html = await fetch_page(url, timeout=15)
    if not html:
        raise HTTPException(400, "Failed to fetch URL (empty response, timeout, or non-HTML content)")

    parsed = parse_html(html, url)
    return await _store_parsed_page(
        parsed,
        body.project_id,
        org_id,
        user_id,
        "url",
        url,
        db,
    )


@router.post("/upload", response_model=IngestResponse)
@limiter.limit("10/minute")
async def upload_content(
    request: Request,
    project_id: str = Form(...),
    file: UploadFile = File(...),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Upload HTML, text, Markdown, CSV, or PDF content for ingestion."""
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    await require_project_access(project_id, actor, db, minimum_role="editor")

    filename = _safe_upload_filename(file.filename)
    if not _is_allowed_upload(filename, file.content_type):
        raise HTTPException(415, "Unsupported upload type")

    content_bytes = await file.read()

    if len(content_bytes) > settings.max_upload_bytes:
        max_mb = max(settings.max_upload_bytes // (1024 * 1024), 1)
        raise HTTPException(413, f"File too large (max {max_mb} MB)")

    source_sha256 = hashlib.sha256(content_bytes).hexdigest()
    extracted = _extract_upload(filename, content_bytes, file.content_type)
    parsed = extracted.parsed

    document_source_id = str(uuid.uuid4())
    try:
        stored_document = await store_document_bytes(
            project_id=project_id,
            document_source_id=document_source_id,
            filename=filename,
            content_bytes=content_bytes,
            content_type=file.content_type,
            sha256=source_sha256,
        )
    except DocumentStorageError as exc:
        raise HTTPException(503, str(exc)) from exc

    document_source = DocumentSource(
        id=document_source_id,
        project_id=project_id,
        source_type="upload",
        source_label=filename,
        source_trust_label=_default_source_trust_label("upload"),
        retention_policy="standard",
        legal_hold=False,
        filename=filename,
        content_type=file.content_type,
        byte_size=len(content_bytes),
        sha256=source_sha256,
        storage_backend=stored_document.storage_backend,
        storage_key=stored_document.storage_key,
        storage_bucket=stored_document.storage_bucket,
        storage_etag=stored_document.storage_etag,
        content_bytes=stored_document.content_bytes,
        text_preview=extracted.text_preview,
        extraction_status="completed",
        extraction_method=extracted.extraction_method,
        extraction_error=None,
        created_by_user_id=user_id,
        updated_by_user_id=user_id,
    )

    try:
        return await _store_parsed_page(
            parsed,
            project_id,
            org_id,
            user_id,
            "upload",
            filename,
            db,
            document_source=document_source,
        )
    except Exception as exc:
        await db.rollback()
        await _cleanup_uncommitted_upload_source_bytes(
            db,
            project_id=project_id,
            org_id=org_id,
            actor_user_id=user_id,
            document_source=document_source,
            ingest_error=exc,
        )
        raise


@router.get("/{project_id}/documents", response_model=IngestedDocumentListResponse)
async def list_ingested_documents(
    project_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """List pages that have been ingested into the project's RAG corpus."""
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    result = await db.execute(
        select(Page, Domain, DocumentSource)
        .join(Domain, Page.domain_id == Domain.id)
        .outerjoin(DocumentSource, DocumentSource.page_id == Page.id)
        .where(Domain.project_id == project_id)
        .order_by(Page.crawled_at.desc().nullslast(), Page.url)
        .offset(skip)
        .limit(limit)
    )
    rows = result.all()
    page_ids = [page.id for page, _domain, _document_source in rows]
    vector_stats = (
        await metadata_group_stats(
            "csip_content",
            "page_id",
            session=db,
            group_values=page_ids,
            project_id=project_id,
            org_id=actor["org_id"],
        )
        if page_ids
        else {}
    )
    total_result = await db.execute(
        select(func.count(Page.id))
        .join(Domain, Page.domain_id == Domain.id)
        .where(Domain.project_id == project_id)
    )
    return {
        "documents": [
            {
                "page_id": page.id,
                "domain_id": domain.id,
                "domain_url": domain.url,
                "url": page.url,
                "title": page.title,
                "word_count": page.word_count,
                "source_type": page.source_type or "crawl",
                "source_label": page.source_label,
                "source_trust_label": page.source_trust_label or _default_source_trust_label(page.source_type),
                "retention_policy": page.retention_policy or "standard",
                "retention_expires_at": page.retention_expires_at.isoformat() if page.retention_expires_at else None,
                "legal_hold": bool(page.legal_hold),
                "created_by_user_id": page.created_by_user_id,
                "updated_by_user_id": page.updated_by_user_id,
                "rag_added_at": page.crawled_at.isoformat() if page.crawled_at else None,
                "ingest_job_id": page.ingest_job_id,
                "document_source_id": document_source.id if document_source else None,
                "source_filename": document_source.filename if document_source else None,
                "source_content_type": document_source.content_type if document_source else None,
                "source_byte_size": document_source.byte_size if document_source else None,
                "source_sha256": document_source.sha256 if document_source else None,
                "source_storage_backend": document_source.storage_backend if document_source else None,
                "source_created_by_user_id": document_source.created_by_user_id if document_source else None,
                "source_created_at": document_source.created_at.isoformat() if document_source and document_source.created_at else None,
                "source_updated_by_user_id": document_source.updated_by_user_id if document_source else None,
                "source_updated_at": document_source.updated_at.isoformat() if document_source and document_source.updated_at else None,
                "source_extraction_status": document_source.extraction_status if document_source else None,
                "source_extraction_method": document_source.extraction_method if document_source else None,
                "source_extraction_error": document_source.extraction_error if document_source else None,
                "chunk_count": vector_stats.get(page.id, {}).get("chunk_count", 0),
                "last_indexed_at": (
                    vector_stats.get(page.id, {}).get("last_indexed_at").isoformat()
                    if vector_stats.get(page.id, {}).get("last_indexed_at")
                    else None
                ),
                "sitemap_url": page.sitemap_url,
                "sitemap_lastmod": page.sitemap_lastmod.isoformat() if page.sitemap_lastmod else None,
                "sitemap_changefreq": page.sitemap_changefreq,
                "sitemap_priority": page.sitemap_priority,
                "crawled_at": page.crawled_at.isoformat() if page.crawled_at else None,
                "published_at": page.published_at.isoformat() if page.published_at else None,
            }
            for page, domain, document_source in rows
        ],
        "total": int(total_result.scalar() or 0),
    }


@router.get("/{project_id}/documents/search", response_model=RAGDocumentSearchResponse)
async def search_ingested_documents(
    project_id: str,
    q: str = Query(..., min_length=1, max_length=1000),
    limit: int = Query(default=5, ge=1, le=20),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Search ingested RAG documents and expose source provenance for each citation."""
    await require_project_access(project_id, actor, db, minimum_role="viewer")
    rag = get_rag_service()
    context = await rag.get_context(
        q,
        n_results=limit,
        project_id=project_id,
        org_id=actor["org_id"],
    )
    return {
        "query": q,
        "context": context["context"],
        "sources": context["sources"],
        "result_count": context["result_count"],
    }


@router.get("/{project_id}/documents/{page_id}/events", response_model=DocumentEventListResponse)
async def list_document_events(
    project_id: str,
    page_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """List durable activity events for one RAG document."""
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    filters = (DocumentEvent.project_id == project_id, DocumentEvent.page_id == page_id)
    total_result = await db.execute(select(func.count(DocumentEvent.id)).where(*filters))
    result = await db.execute(
        select(DocumentEvent)
        .where(*filters)
        .order_by(DocumentEvent.created_at.desc().nullslast())
        .offset(skip)
        .limit(limit)
    )
    events = result.scalars().all()
    return {
        "events": [_document_event_response(event) for event in events],
        "total": int(total_result.scalar() or 0),
    }


@router.get("/{project_id}/documents/events/failed-source-cleanups", response_model=DocumentEventListResponse)
async def list_failed_source_cleanup_events(
    project_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """List retryable external source-storage cleanup failures for a project."""
    await require_project_access(project_id, actor, db, minimum_role="admin")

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
    filters = (
        DocumentEvent.project_id == project_id,
        DocumentEvent.event_type == "source_storage_delete_failed",
        ~superseded_by_retry,
    )
    total_result = await db.execute(select(func.count(DocumentEvent.id)).where(*filters))
    result = await db.execute(
        select(DocumentEvent)
        .where(*filters)
        .order_by(DocumentEvent.created_at.desc().nullslast())
        .offset(skip)
        .limit(limit)
    )
    events = result.scalars().all()
    return {
        "events": [_document_event_response(event) for event in events],
        "total": int(total_result.scalar() or 0),
    }


@router.get("/{project_id}/documents/retention-approval-requests", response_model=DocumentRetentionApprovalListResponse)
async def list_retention_approval_requests(
    project_id: str,
    status: Literal["pending", "approved", "rejected", "consumed"] | None = None,
    page_id: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """List the protected-document deletion approval queue for one project."""
    await require_project_access(project_id, actor, db, minimum_role="admin")
    query = select(DocumentRetentionApproval).where(DocumentRetentionApproval.project_id == project_id)
    if status:
        query = query.where(DocumentRetentionApproval.status == status)
    if page_id:
        query = query.where(DocumentRetentionApproval.page_id == page_id)
    result = await db.execute(
        query.order_by(DocumentRetentionApproval.created_at.desc().nullslast()).limit(limit)
    )
    approvals = result.scalars().all()
    return {
        "approvals": [_retention_approval_response(approval) for approval in approvals],
        "total": len(approvals),
    }


@router.post(
    "/{project_id}/documents/{page_id}/retention-approval-requests",
    response_model=DocumentRetentionApprovalOut,
    status_code=201,
)
async def create_retention_approval_request(
    project_id: str,
    page_id: str,
    body: RetentionApprovalCreateRequest,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Request peer approval before deleting a retention-protected document."""
    user_id = actor["user_id"]
    await require_project_access(project_id, actor, db, minimum_role="admin")
    page, _domain, document_source = await _require_document_row(project_id, page_id, db)
    block_reason = retention_delete_block_reason(page) or document_source_retention_block_reason(document_source)
    if not block_reason:
        raise HTTPException(400, "Document is not retention-protected")

    now = utc_now()
    approval = DocumentRetentionApproval(
        id=str(uuid.uuid4()),
        project_id=project_id,
        page_id=page_id,
        document_source_id=document_source.id if document_source else None,
        status="pending",
        requested_by_user_id=user_id,
        request_reason=body.reason.strip(),
        approval_reference=(body.approval_reference or "").strip() or None,
        retention_block_reason=block_reason,
        document_title=page.title,
        document_url=page.url,
        request_metadata={
            "source_type": page.source_type or "crawl",
            "source_label": page.source_label,
            "retention_policy": page.retention_policy or "standard",
            "retention_expires_at": page.retention_expires_at.isoformat() if page.retention_expires_at else None,
            "legal_hold": bool(page.legal_hold),
            **_document_source_event_metadata(document_source),
        },
        created_at=now,
        updated_at=now,
    )
    db.add(approval)
    await add_project_role_notifications(
        db,
        org_id=actor["org_id"],
        project_id=project_id,
        roles=["admin"],
        actor_user_id=user_id,
        notification_type="document_retention_approval_requested",
        title="Retention override approval requested",
        body=f"{user_id} requested approval to delete a protected document: {page.title or page.url}",
        resource_type="document_retention_approval",
        resource_id=approval.id,
        event_id=approval.id,
        metadata={
            "approval_id": approval.id,
            "page_id": page_id,
            "url": page.url,
            "title": page.title,
            "retention_block_reason": block_reason,
            "approval_reference": approval.approval_reference,
        },
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Retention approval reference already exists for this project") from exc
    return _retention_approval_response(approval)


@router.patch(
    "/{project_id}/documents/retention-approval-requests/{approval_id}",
    response_model=DocumentRetentionApprovalOut,
)
async def review_retention_approval_request(
    project_id: str,
    approval_id: str,
    body: RetentionApprovalReviewRequest,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Approve or reject a protected-document deletion request."""
    user_id = actor["user_id"]
    await require_project_access(project_id, actor, db, minimum_role="admin")
    result = await db.execute(
        select(DocumentRetentionApproval).where(
            DocumentRetentionApproval.project_id == project_id,
            DocumentRetentionApproval.id == approval_id,
        )
    )
    approval = result.scalar_one_or_none()
    if not approval:
        raise HTTPException(404, "Retention approval request not found")
    if approval.status != "pending":
        raise HTTPException(409, "Retention approval request is not pending")
    if body.status == "approved" and approval.requested_by_user_id == user_id:
        raise HTTPException(400, "Requester cannot approve their own retention override request")

    now = utc_now()
    approval.status = body.status
    approval.reviewed_by_user_id = user_id
    approval.review_note = (body.note or "").strip() or None
    approval.reviewed_at = now
    approval.updated_at = now
    add_notification(
        db,
        org_id=actor["org_id"],
        project_id=project_id,
        user_id=approval.requested_by_user_id,
        actor_user_id=user_id,
        notification_type=f"document_retention_approval_{body.status}",
        title=f"Retention override request {body.status}",
        body=approval.review_note,
        resource_type="document_retention_approval",
        resource_id=approval.id,
        event_id=approval.id,
        metadata={
            "approval_id": approval.id,
            "page_id": approval.page_id,
            "url": approval.document_url,
            "title": approval.document_title,
            "retention_block_reason": approval.retention_block_reason,
            "approval_reference": approval.approval_reference,
        },
    )
    await db.commit()
    return _retention_approval_response(approval)


@router.post(
    "/{project_id}/documents/events/{event_id}/retry-source-cleanup",
    response_model=SourceCleanupRetryResponse,
)
async def retry_document_source_cleanup_event(
    project_id: str,
    event_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Retry deleting external source bytes recorded by a failed cleanup event."""
    await require_project_access(project_id, actor, db, minimum_role="admin")

    result = await db.execute(
        select(DocumentEvent).where(DocumentEvent.id == event_id, DocumentEvent.project_id == project_id)
    )
    event = result.scalar_one_or_none()
    if not event:
        raise HTTPException(404, "Document event not found")
    if event.event_type != "source_storage_delete_failed":
        raise HTTPException(400, "Only failed source storage cleanup events can be retried")

    retry_child = await _latest_source_cleanup_retry_child(db, project_id=project_id, event_id=event.id)
    if retry_child:
        raise HTTPException(
            409,
            {
                "message": "Failed source storage cleanup event has already been retried",
                "event": _document_event_response(retry_child),
            },
        )

    snapshot = _document_source_storage_snapshot_from_failed_event(event)
    referenced_document_source_id = await _referenced_document_source_for_storage_key(
        db,
        project_id=project_id,
        storage_key=snapshot.storage_key or "",
    )
    if referenced_document_source_id:
        raise HTTPException(
            409,
            {
                "message": "Source storage key is still referenced by a retained document source",
                "document_source_id": referenced_document_source_id,
            },
        )

    metadata = _source_cleanup_retry_metadata(event, snapshot)
    try:
        source_storage_deleted = await delete_document_bytes(snapshot)
    except DocumentStorageError as exc:
        retry_event = _record_document_event(
            db,
            project_id=project_id,
            actor_user_id=actor["user_id"],
            event_type="source_storage_delete_failed",
            page_id=event.page_id,
            document_source_id=event.document_source_id,
            retry_of_document_event_id=event.id,
            metadata={
                **metadata,
                "error": str(exc),
            },
        )
        await db.commit()
        raise HTTPException(
            503,
            {
                "error": str(exc),
                "retry_of_document_event_id": event.id,
                "event": _document_event_response(retry_event),
            },
        ) from exc

    cleanup_event = _record_document_event(
        db,
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="source_storage_delete",
        page_id=event.page_id,
        document_source_id=event.document_source_id,
        retry_of_document_event_id=event.id,
        metadata={
            **metadata,
            "source_storage_deleted": source_storage_deleted,
        },
    )
    await db.commit()
    return {
        "status": "retried",
        "source_storage_deleted": source_storage_deleted,
        "retry_of_document_event_id": event.id,
        "event": _document_event_response(cleanup_event),
    }


@router.get("/{project_id}/documents/{page_id}/source")
async def download_document_source(
    project_id: str,
    page_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Download the retained original bytes for one manual upload document."""
    actor["org_id"]
    await require_project_access(project_id, actor, db, minimum_role="editor")

    result = await db.execute(
        select(Page, Domain, DocumentSource)
        .join(Domain, Page.domain_id == Domain.id)
        .join(DocumentSource, DocumentSource.page_id == Page.id)
        .where(Page.id == page_id, Domain.project_id == project_id)
    )
    row = result.first()
    if not row:
        raise HTTPException(404, "Document source not found")

    page, _domain, document_source = row
    try:
        content = await read_document_bytes(document_source)
    except DocumentStorageError as exc:
        _record_document_event(
            db,
            project_id=project_id,
            actor_user_id=actor["user_id"],
            event_type="source_download_failed",
            page=page,
            document_source=document_source,
            metadata={
                **_document_source_event_metadata(document_source),
                "error": str(exc),
                "failure_stage": "read",
            },
        )
        await db.commit()
        raise HTTPException(503, str(exc)) from exc

    actual_sha256 = hashlib.sha256(content).hexdigest()
    if actual_sha256 != document_source.sha256:
        _record_document_event(
            db,
            project_id=project_id,
            actor_user_id=actor["user_id"],
            event_type="source_download_failed",
            page=page,
            document_source=document_source,
            metadata={
                **_document_source_event_metadata(document_source),
                "error": "Stored document checksum mismatch",
                "failure_stage": "checksum",
                "expected_sha256": document_source.sha256,
                "actual_sha256": actual_sha256,
                "actual_byte_size": len(content),
            },
        )
        await db.commit()
        raise HTTPException(500, "Stored document checksum mismatch")

    _record_document_event(
        db,
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="download",
        page=page,
        document_source=document_source,
        metadata=_document_source_event_metadata(document_source),
    )
    await db.commit()

    filename = quote(document_source.filename or "document-source", safe="")
    return Response(
        content=content,
        media_type=document_source.content_type or "application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "X-CSIP-Source-SHA256": document_source.sha256,
            "X-CSIP-Source-Storage-Backend": document_source.storage_backend or "postgres",
        },
    )


@router.post("/{project_id}/documents/{page_id}/reindex", response_model=IngestResponse)
async def reindex_ingested_document(
    project_id: str,
    page_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Rebuild pgvector chunks for one retained document from stored page content."""
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    await require_project_access(project_id, actor, db, minimum_role="editor")

    result = await db.execute(
        select(Page, Domain, DocumentSource)
        .join(Domain, Page.domain_id == Domain.id)
        .outerjoin(DocumentSource, DocumentSource.page_id == Page.id)
        .where(Page.id == page_id, Domain.project_id == project_id)
    )
    row = result.first()
    if not row:
        raise HTTPException(404, "Document not found")

    page, domain, document_source = row
    if not page.content:
        raise HTTPException(400, "Document has no retained text content to reindex")

    response = await _index_page_chunks(
        page,
        domain,
        project_id,
        org_id,
        user_id,
        db,
        document_source=document_source,
    )
    _record_document_event(
        db,
        project_id=project_id,
        actor_user_id=user_id,
        event_type="reindex",
        page=page,
        document_source=document_source,
        metadata={
            "chunks": response["chunks"],
            "word_count": response["word_count"],
            "ingest_job_id": response["ingest_job_id"],
            **_document_source_event_metadata(document_source),
        },
    )
    await db.commit()
    return response


@router.patch("/{project_id}/documents/{page_id}/trust", response_model=DocumentTrustUpdateResponse)
async def update_document_trust_label(
    project_id: str,
    page_id: str,
    body: DocumentTrustUpdate,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Update one document's source trust label and refresh vector metadata."""
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    label = _normalize_source_trust_label(body.source_trust_label)
    await require_project_access(project_id, actor, db, minimum_role="admin")

    result = await db.execute(
        select(Page, Domain, DocumentSource)
        .join(Domain, Page.domain_id == Domain.id)
        .outerjoin(DocumentSource, DocumentSource.page_id == Page.id)
        .where(Page.id == page_id, Domain.project_id == project_id)
    )
    row = result.first()
    if not row:
        raise HTTPException(404, "Document not found")

    page, domain, document_source = row
    previous_label = page.source_trust_label or _default_source_trust_label(page.source_type)
    source_label = (
        document_source.source_trust_label
        if document_source and document_source.source_trust_label
        else previous_label
    )
    if previous_label == label and source_label == label:
        return {
            "page_id": page_id,
            "source_trust_label": label,
            "chunks": 0,
            "updated_by_user_id": page.updated_by_user_id,
        }

    page.source_trust_label = label
    page.updated_by_user_id = user_id
    if document_source:
        document_source.source_trust_label = label

    response = {"chunks": 0}
    if page.content:
        response = await _index_page_chunks(
            page,
            domain,
            project_id,
            org_id,
            user_id,
            db,
            document_source=document_source,
        )
    _record_document_event(
        db,
        project_id=project_id,
        actor_user_id=user_id,
        event_type="trust_update",
        page=page,
        document_source=document_source,
        metadata={
            "previous_source_trust_label": previous_label,
            "source_trust_label": label,
            "chunks": response["chunks"],
        },
    )
    await db.commit()
    return {
        "page_id": page_id,
        "source_trust_label": label,
        "chunks": response["chunks"],
        "updated_by_user_id": user_id,
    }


@router.patch("/{project_id}/documents/{page_id}/retention", response_model=DocumentRetentionUpdateResponse)
async def update_document_retention(
    project_id: str,
    page_id: str,
    body: DocumentRetentionUpdate,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Update one document's retention controls and refresh vector metadata."""
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    await require_project_access(project_id, actor, db, minimum_role="admin")

    result = await db.execute(
        select(Page, Domain, DocumentSource)
        .join(Domain, Page.domain_id == Domain.id)
        .outerjoin(DocumentSource, DocumentSource.page_id == Page.id)
        .where(Page.id == page_id, Domain.project_id == project_id)
    )
    row = result.first()
    if not row:
        raise HTTPException(404, "Document not found")

    page, domain, document_source = row
    previous_retention = _page_retention_state(page)
    current_retention = dict(previous_retention)
    if "retention_policy" in body.model_fields_set:
        current_retention["retention_policy"] = _normalize_retention_policy(body.retention_policy)
    if "retention_expires_at" in body.model_fields_set:
        current_retention["retention_expires_at"] = _normalize_datetime(body.retention_expires_at)
    if "legal_hold" in body.model_fields_set:
        current_retention["legal_hold"] = bool(body.legal_hold)

    source_retention = _document_source_retention_state(document_source)
    if previous_retention == current_retention and (
        document_source is None or source_retention == current_retention
    ):
        return {
            "page_id": page_id,
            "retention_policy": current_retention["retention_policy"],
            "retention_expires_at": (
                current_retention["retention_expires_at"].isoformat()
                if current_retention["retention_expires_at"]
                else None
            ),
            "legal_hold": current_retention["legal_hold"],
            "chunks": 0,
            "updated_by_user_id": page.updated_by_user_id,
        }

    page.retention_policy = current_retention["retention_policy"]
    page.retention_expires_at = current_retention["retention_expires_at"]
    page.legal_hold = current_retention["legal_hold"]
    page.updated_by_user_id = user_id
    if document_source:
        document_source.retention_policy = current_retention["retention_policy"]
        document_source.retention_expires_at = current_retention["retention_expires_at"]
        document_source.legal_hold = current_retention["legal_hold"]

    response = {"chunks": 0}
    if page.content:
        response = await _index_page_chunks(
            page,
            domain,
            project_id,
            org_id,
            user_id,
            db,
            document_source=document_source,
        )
    _record_document_event(
        db,
        project_id=project_id,
        actor_user_id=user_id,
        event_type="retention_update",
        page=page,
        document_source=document_source,
        metadata={
            "previous": previous_retention,
            "current": current_retention,
            "fields_changed": sorted(body.model_fields_set),
            "chunks": response["chunks"],
        },
    )
    await db.commit()
    return {
        "page_id": page_id,
        "retention_policy": page.retention_policy or "standard",
        "retention_expires_at": page.retention_expires_at.isoformat() if page.retention_expires_at else None,
        "legal_hold": bool(page.legal_hold),
        "chunks": response["chunks"],
        "updated_by_user_id": user_id,
    }


@router.delete("/{project_id}/documents/{page_id}", response_model=DeleteDocumentResponse)
async def delete_ingested_document(
    project_id: str,
    page_id: str,
    body: DocumentDeleteRequest | None = Body(default=None),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Remove one ingested document, its retained source bytes, and pgvector chunks."""
    user_id = actor["user_id"]
    access = await require_project_access(project_id, actor, db, minimum_role="admin")
    delete_request = body or DocumentDeleteRequest()

    page, domain, document_source = await _require_document_row(project_id, page_id, db)
    document_title = page.title or page.url
    document_url = page.url
    block_reason = retention_delete_block_reason(page) or document_source_retention_block_reason(document_source)
    if block_reason and not delete_request.override_retention:
        raise HTTPException(409, block_reason)
    override_reason = (delete_request.override_reason or "").strip()
    approval_reference = (delete_request.approval_reference or "").strip()
    approved_request = None
    if delete_request.override_retention and not override_reason:
        raise HTTPException(400, "Retention override reason is required")
    if (
        delete_request.override_retention
        and block_reason
        and settings.require_retention_override_approval_reference
        and not approval_reference
    ):
        raise HTTPException(400, "Retention override approval reference is required")
    if delete_request.override_retention and block_reason and settings.require_retention_override_approved_request:
        if not approval_reference:
            raise HTTPException(400, "Approved retention override request is required")
        approved_request = await _require_approved_retention_request(
            db,
            project_id=project_id,
            page_id=page_id,
            approval_reference=approval_reference,
            actor_user_id=user_id,
        )

    try:
        outcome = await delete_rag_document(
            db,
            project_id=project_id,
            page=page,
            domain=domain,
            document_source=document_source,
            actor_user_id=user_id,
            event_type="delete",
            reason="manual_delete",
            raise_on_storage_error=True,
            override_retention=delete_request.override_retention,
            retention_override_reason=override_reason or None,
            retention_approval_reference=approval_reference or None,
            retention_override_actor_role=access.role,
            require_retention_approval_reference=settings.require_retention_override_approval_reference,
            commit=approved_request is None,
        )
    except DocumentStorageError as exc:
        raise HTTPException(503, str(exc)) from exc
    if not outcome.deleted:
        status_code = 400 if outcome.error in {
            "Retention override reason is required",
            "Retention override approval reference is required",
        } else 409
        raise HTTPException(status_code, outcome.error or "Document could not be deleted")

    needs_post_delete_commit = False
    if outcome.retention_override:
        notifications = await add_project_role_notifications(
            db,
            org_id=actor["org_id"],
            project_id=project_id,
            roles=["admin"],
            actor_user_id=user_id,
            notification_type="document_retention_override",
            title="Retention override used",
            body=f"{user_id} deleted a protected document: {document_title}",
            resource_type="document",
            resource_id=page_id,
            event_id=getattr(outcome, "document_event_id", None),
            metadata={
                "page_id": page_id,
                "url": document_url,
                "title": document_title,
                "retention_block_reason": outcome.retention_block_reason,
                "override_reason": override_reason or None,
                "approval_reference": approval_reference or None,
            },
        )
        if notifications:
            needs_post_delete_commit = True
    if approved_request:
        now = utc_now()
        approved_request.status = "consumed"
        approved_request.consumed_by_user_id = user_id
        approved_request.consumed_at = now
        approved_request.updated_at = now
        needs_post_delete_commit = True
    if needs_post_delete_commit:
        await db.commit()

    return {
        "page_id": page_id,
        "deleted": True,
        "deleted_chunks": outcome.deleted_chunks,
        "document_source_deleted": outcome.document_source_deleted,
        "source_storage_deleted": outcome.source_storage_deleted,
        "retention_override": outcome.retention_override,
        "retention_block_reason": outcome.retention_block_reason,
        "deleted_by_user_id": user_id,
    }


@router.post("/{project_id}/documents/retention-cleanup", response_model=RetentionCleanupResponse)
async def cleanup_project_retention(
    project_id: str,
    body: RetentionCleanupRequest,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Dry-run or queue cleanup for expired delete-after-review documents."""
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    await require_project_access(project_id, actor, db, minimum_role="admin")

    if body.dry_run:
        result = await cleanup_expired_documents(
            db,
            org_id=org_id,
            project_id=project_id,
            actor_user_id=user_id,
            limit=body.limit,
            dry_run=True,
        )
        return {"status": "dry_run", "task_id": None, **result}

    await reject_duplicate_active_task(
        db,
        org_id=org_id,
        project_id=project_id,
        task_type="retention_cleanup",
        resource_type="project",
        resource_id=project_id,
        display_name="Retention cleanup",
    )

    task_run = await queue_tracked_task(
        db,
        cleanup_expired_documents_task,
        org_id=org_id,
        project_id=project_id,
        initiated_by_user_id=user_id,
        task_type="retention_cleanup",
        source_route=f"POST /api/v1/ingest/{project_id}/documents/retention-cleanup",
        args=[project_id, org_id, user_id, body.limit],
        resource_type="project",
        resource_id=project_id,
        metadata={"dry_run": False, "limit": body.limit},
    )
    return {
        "status": "queued",
        "task_id": task_run.task_id,
        "dry_run": False,
        "limit": body.limit,
    }


@router.get("/{project_id}/crawl-runs", response_model=list[CrawlRunOut])
async def list_crawl_runs(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """List recent durable crawl runs for a project."""
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    await _mark_stale_crawl_runs(db, project_id)

    result = await db.execute(
        select(CrawlRun)
        .where(CrawlRun.project_id == project_id)
        .order_by(CrawlRun.queued_at.desc().nullslast())
        .limit(limit)
    )
    runs = result.scalars().all()
    run_ids = [run.id for run in runs]
    status_counts: dict[str, dict[str, int]] = {}
    if run_ids:
        count_result = await db.execute(
            select(CrawlRunUrl.crawl_run_id, CrawlRunUrl.status, func.count(CrawlRunUrl.id))
            .where(CrawlRunUrl.crawl_run_id.in_(run_ids))
            .group_by(CrawlRunUrl.crawl_run_id, CrawlRunUrl.status)
        )
        for run_id, status, count in count_result.all():
            status_counts.setdefault(run_id, {})[status] = int(count or 0)

    return [
        CrawlRunOut(
            id=run.id,
            domain_id=run.domain_id,
            ingest_job_id=run.ingest_job_id,
            task_id=run.task_id,
            status=run.status,
            initiated_by_user_id=run.initiated_by_user_id,
            retry_of_run_id=run.retry_of_run_id,
            scheduled_url_count=run.scheduled_url_count or 0,
            processed_url_count=run.processed_url_count or 0,
            pending_url_count=status_counts.get(run.id, {}).get("pending", 0),
            running_url_count=status_counts.get(run.id, {}).get("running", 0),
            skipped_url_count=run.skipped_url_count or 0,
            failed_url_count=run.failed_url_count or 0,
            pages_crawled=run.pages_crawled or 0,
            chunks_created=run.chunks_created or 0,
            last_url=run.last_url,
            last_error=run.last_error,
            queued_at=run.queued_at,
            started_at=run.started_at,
            completed_at=run.completed_at,
            stale_at=run.stale_at,
            updated_at=run.updated_at,
        )
        for run in runs
    ]


@router.post("/{project_id}/crawl-runs/{crawl_run_id}/retry", response_model=CrawlStatsResponse)
@limiter.limit("3/minute")
async def retry_crawl_run(
    request: Request,
    project_id: str,
    crawl_run_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Retry a failed or stale crawl run while preserving the original run audit record."""
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    await require_project_access(project_id, actor, db, minimum_role="editor")
    await check_quota(db, org_id, "pages_per_month", project_id=project_id)

    await _mark_stale_crawl_runs(db, project_id)

    run_result = await db.execute(
        select(CrawlRun).where(CrawlRun.id == crawl_run_id, CrawlRun.project_id == project_id)
    )
    run = run_result.scalar_one_or_none()
    if not run:
        raise HTTPException(404, "Crawl run not found")
    if run.status in ACTIVE_CRAWL_STATUSES:
        raise HTTPException(409, f"Crawl run is still {run.status}")
    if run.status not in RETRYABLE_CRAWL_STATUSES:
        raise HTTPException(400, "Only failed or stale crawl runs can be retried")

    domain_result = await db.execute(
        select(Domain).where(Domain.id == run.domain_id, Domain.project_id == project_id)
    )
    domain = domain_result.scalar_one_or_none()
    if not domain:
        raise HTTPException(404, "Domain for crawl run not found")

    active_run = await _latest_active_crawl_run(db, domain.id)
    if active_run:
        raise HTTPException(409, f"Crawl already {active_run.status} for run {active_run.id}")

    return await _queue_crawl_run(domain, user_id, db, org_id, retry_of_run_id=run.id)


async def _store_parsed_page(
    parsed: ParsedPage,
    project_id: str,
    org_id: str,
    user_id: str,
    source_type: str,
    source_label: str,
    db: AsyncSession,
    document_source: DocumentSource | None = None,
) -> dict:
    """Common logic to store a parsed page and its chunks."""
    domains = await db.execute(select(Domain).where(Domain.project_id == project_id))
    domain = domains.scalars().first()
    if not domain:
        domain = Domain(project_id=project_id, url=parsed.url)
        db.add(domain)
        await db.flush()

    await _acquire_manual_ingest_lock(
        db,
        project_id=project_id,
        source_type=source_type,
        source_label=source_label,
    )

    pub_dt = parse_content_datetime(parsed.published_at)

    existing_result = await db.execute(
        select(Page, DocumentSource)
        .outerjoin(DocumentSource, DocumentSource.page_id == Page.id)
        .where(
            Page.domain_id == domain.id,
            Page.url == parsed.url,
            Page.source_type == source_type,
            Page.source_label == source_label,
        )
        .order_by(Page.crawled_at.desc().nullslast(), Page.id)
        .limit(1)
    )
    existing_row = existing_result.first()
    operation = "created"
    previous_content_hash = None
    previous_document_source_id = None
    replaced_source_cleanup: DocumentSourceStorageSnapshot | None = None

    if existing_row:
        page, existing_document_source = existing_row
        operation = "updated"
        previous_content_hash = page.content_hash
        previous_document_source_id = existing_document_source.id if existing_document_source else None
        page.title = parsed.title
        page.content = parsed.content
        page.content_hash = parsed.content_hash
        page.word_count = parsed.word_count
        page.headings_json = parsed.headings
        page.published_at = pub_dt or page.published_at
        page.crawled_at = utc_now()
        page.source_type = source_type
        page.source_label = source_label
        page.source_trust_label = page.source_trust_label or _default_source_trust_label(source_type)
        page.retention_policy = page.retention_policy or "standard"
        page.legal_hold = bool(page.legal_hold)
        page.updated_by_user_id = user_id

        if document_source:
            if existing_document_source:
                replaced_source_cleanup = _document_source_storage_snapshot(existing_document_source)
                document_source = _replace_document_source_version(existing_document_source, document_source)
            else:
                document_source.page_id = page.id
                db.add(document_source)
    else:
        page = Page(
            domain_id=domain.id, url=parsed.url, title=parsed.title,
            content=parsed.content, content_hash=parsed.content_hash,
            word_count=parsed.word_count, headings_json=parsed.headings,
            published_at=pub_dt,
            source_type=source_type,
            source_label=source_label,
            source_trust_label=_default_source_trust_label(source_type),
            retention_policy="standard",
            legal_hold=False,
            created_by_user_id=user_id,
            updated_by_user_id=user_id,
        )
        db.add(page)
        await db.flush()

        if document_source:
            document_source.page_id = page.id
            db.add(document_source)

    await db.flush()

    response = await _index_page_chunks(
        page,
        domain,
        project_id,
        org_id,
        user_id,
        db,
        document_source=document_source,
    )
    response["operation"] = operation
    response.update(_ingest_response_provenance(page, document_source))
    document_event = _record_document_event(
        db,
        project_id=project_id,
        actor_user_id=user_id,
        event_type="upload" if source_type == "upload" else "manual_url_ingest",
        page=page,
        document_source=document_source,
        metadata={
            "url": page.url,
            "title": page.title,
            "source_type": source_type,
            "source_label": source_label,
            "operation": operation,
            "previous_content_hash": previous_content_hash,
            "content_changed": previous_content_hash != parsed.content_hash,
            "previous_document_source_id": previous_document_source_id,
            "chunks": response["chunks"],
            "word_count": response["word_count"],
            "ingest_job_id": response["ingest_job_id"],
            **_document_source_event_metadata(document_source),
        },
    )
    record_project_audit_event(
        db,
        org_id=org_id,
        project_id=project_id,
        actor_user_id=user_id,
        event_type="rag_document_ingested",
        metadata=_document_ingest_audit_metadata(
            document_event=document_event,
            page=page,
            document_source=document_source,
            source_type=source_type,
            source_label=source_label,
            operation=operation,
            chunks=response["chunks"],
            word_count=response["word_count"],
            ingest_job_id=response["ingest_job_id"],
            previous_content_hash=previous_content_hash,
            previous_document_source_id=previous_document_source_id,
        ),
    )
    await db.commit()
    await _cleanup_replaced_source_bytes(
        db,
        project_id=project_id,
        actor_user_id=user_id,
        page=page,
        current_document_source=document_source,
        replaced_source=replaced_source_cleanup,
    )
    return response


def _ingest_response_provenance(page: Page, document_source: DocumentSource | None) -> dict:
    return {
        "rag_added_at": page.crawled_at.isoformat() if page.crawled_at else None,
        "created_by_user_id": page.created_by_user_id,
        "updated_by_user_id": page.updated_by_user_id,
        "source_created_by_user_id": document_source.created_by_user_id if document_source else None,
        "source_created_at": (
            document_source.created_at.isoformat()
            if document_source and document_source.created_at
            else None
        ),
        "source_updated_by_user_id": document_source.updated_by_user_id if document_source else None,
        "source_updated_at": (
            document_source.updated_at.isoformat()
            if document_source and document_source.updated_at
            else None
        ),
        "source_storage_backend": document_source.storage_backend if document_source else None,
        "source_sha256": document_source.sha256 if document_source else None,
        "source_byte_size": document_source.byte_size if document_source else None,
        "source_extraction_status": document_source.extraction_status if document_source else None,
        "source_extraction_method": document_source.extraction_method if document_source else None,
    }


async def _index_page_chunks(
    page: Page,
    domain: Domain,
    project_id: str,
    org_id: str,
    user_id: str,
    db: AsyncSession,
    document_source: DocumentSource | None = None,
) -> dict:
    """Chunk one retained page, upsert pgvector rows, and prune stale chunks."""
    ingest_job_id = str(uuid.uuid4())
    page.updated_by_user_id = user_id
    page.ingest_job_id = ingest_job_id
    page.source_trust_label = _normalize_source_trust_label(page.source_trust_label, page.source_type)
    page.retention_policy = _normalize_retention_policy(page.retention_policy)
    if document_source:
        document_source.ingest_job_id = ingest_job_id
        document_source.source_trust_label = page.source_trust_label
        document_source.retention_policy = page.retention_policy
        document_source.retention_expires_at = page.retention_expires_at
        document_source.legal_hold = bool(page.legal_hold)

    chunks = chunk_by_headings(page.content or "", page.headings_json or [], page.url)
    ids = [f"{page.id}:{idx}" for idx, _ in enumerate(chunks)]
    if chunks:
        embedder = get_embedder()
        docs = [c["content"] for c in chunks]
        embeddings = await embed_texts(docs, embedder=embedder)
        metadatas = [
            {
                "domain_id": domain.id,
                "page_id": page.id,
                "url": c["url"],
                "heading_path": c["heading_path"],
                "position": c["position"],
                "org_id": org_id,
                "source_type": page.source_type or "crawl",
                "source_label": page.source_label,
                "source_trust_label": page.source_trust_label,
                "retention_policy": page.retention_policy,
                "retention_expires_at": page.retention_expires_at.isoformat() if page.retention_expires_at else None,
                "legal_hold": bool(page.legal_hold),
                "created_by_user_id": page.created_by_user_id,
                "updated_by_user_id": user_id,
                "ingest_job_id": ingest_job_id,
                "document_source_id": document_source.id if document_source else None,
                "source_sha256": document_source.sha256 if document_source else None,
                "source_storage_backend": document_source.storage_backend if document_source else None,
                "source_created_by_user_id": document_source.created_by_user_id if document_source else None,
                "source_created_at": document_source.created_at.isoformat() if document_source and document_source.created_at else None,
                "source_updated_by_user_id": document_source.updated_by_user_id if document_source else None,
                "source_updated_at": document_source.updated_at.isoformat() if document_source and document_source.updated_at else None,
                "source_extraction_status": document_source.extraction_status if document_source else None,
                "source_extraction_method": document_source.extraction_method if document_source else None,
            }
            for c in chunks
        ]
        await add_documents(
            "csip_content",
            ids,
            docs,
            embeddings,
            metadatas,
            project_id=project_id,
            org_id=org_id,
            session=db,
        )

    stale_chunks_deleted = await delete_stale_documents(
        "csip_content",
        {"page_id": page.id},
        ids,
        session=db,
        project_id=project_id,
        org_id=org_id,
    )
    return {
        "page_id": page.id,
        "chunks": len(chunks),
        "word_count": page.word_count or 0,
        "ingest_job_id": ingest_job_id,
        "document_source_id": document_source.id if document_source else None,
        "stale_chunks_deleted": stale_chunks_deleted,
        **_ingest_response_provenance(page, document_source),
    }
