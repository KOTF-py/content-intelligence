"""Core domain models: Project, Domain, Page, ContentChunk."""

import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, relationship

from models.types import UUIDString
from utils.time import utc_now


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(255), nullable=False)
    org_id = Column(String(255), nullable=False, index=True)
    description = Column(Text, default="")
    created_at = Column(DateTime, default=lambda: utc_now())
    updated_at = Column(DateTime, default=lambda: utc_now(), onupdate=lambda: utc_now())
    billing_mode_override = Column(String(50), index=True)
    billing_plan_override = Column(String(50))
    billing_override_notes = Column(Text)
    billing_override_updated_by_user_id = Column(String(255), index=True)
    billing_override_updated_at = Column(DateTime)

    domains = relationship("Domain", back_populates="project", cascade="all, delete-orphan")
    competitors = relationship("CompetitorDomain", back_populates="project", cascade="all, delete-orphan")
    topic_nodes = relationship("TopicNode", back_populates="project", cascade="all, delete-orphan")
    gaps = relationship("ContentGap", back_populates="project", cascade="all, delete-orphan")
    crawl_runs = relationship("CrawlRun", back_populates="project", cascade="all, delete-orphan")
    strategy_runs = relationship("StrategyRun", back_populates="project", cascade="all, delete-orphan")
    document_sources = relationship("DocumentSource", back_populates="project", cascade="all, delete-orphan")
    document_events = relationship("DocumentEvent", back_populates="project", cascade="all, delete-orphan")
    document_retention_approvals = relationship(
        "DocumentRetentionApproval",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    task_runs = relationship("TaskRun", back_populates="project")
    members = relationship("ProjectMember", back_populates="project", cascade="all, delete-orphan")


class ProjectMember(Base):
    __tablename__ = "project_members"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    org_id = Column(String(255), nullable=False, index=True)
    user_id = Column(String(255), nullable=False, index=True)
    email = Column(String(320))
    display_name = Column(String(255))
    role = Column(String(50), nullable=False, default="contributor", index=True)
    created_by_user_id = Column(String(255), index=True)
    updated_by_user_id = Column(String(255), index=True)
    created_at = Column(DateTime, default=lambda: utc_now(), index=True)
    updated_at = Column(DateTime, default=lambda: utc_now(), onupdate=lambda: utc_now())

    project = relationship("Project", back_populates="members")

    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_project_members_project_user"),
    )


class Domain(Base):
    __tablename__ = "domains"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    url = Column(String(2048), nullable=False)
    sitemap_url = Column(String(2048))
    crawl_delay_seconds = Column(Float)
    crawl_robots_policy = Column(String(50), nullable=False, default="respect", index=True)
    crawl_max_concurrency = Column(Integer, nullable=False, default=1)
    page_count = Column(Integer, default=0)
    last_crawl = Column(DateTime)
    crawl_status = Column(String(50), default="pending")
    created_at = Column(DateTime, default=lambda: utc_now())

    project = relationship("Project", back_populates="domains")
    pages = relationship("Page", back_populates="domain", cascade="all, delete-orphan")
    crawl_runs = relationship("CrawlRun", back_populates="domain", cascade="all, delete-orphan")


class Page(Base):
    __tablename__ = "pages"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    domain_id = Column(UUIDString, ForeignKey("domains.id", ondelete="CASCADE"), nullable=False, index=True)
    url = Column(String(2048), nullable=False, index=True)
    title = Column(String(500))
    content = Column(Text)
    content_hash = Column(String(64))
    word_count = Column(Integer, default=0)
    coverage_score = Column(Float, default=0.0)
    published_at = Column(DateTime)
    crawled_at = Column(DateTime, default=lambda: utc_now())
    headings_json = Column(JSON, default=list)
    sitemap_url = Column(String(2048))
    sitemap_lastmod = Column(DateTime, index=True)
    sitemap_changefreq = Column(String(50))
    sitemap_priority = Column(Float)
    source_type = Column(String(50), default="crawl", index=True)
    source_label = Column(String(500))
    source_trust_label = Column(String(50), default="owned_site", index=True)
    retention_policy = Column(String(50), nullable=False, default="standard", index=True)
    retention_expires_at = Column(DateTime, index=True)
    legal_hold = Column(Boolean, nullable=False, default=False, index=True)
    created_by_user_id = Column(String(255), index=True)
    updated_by_user_id = Column(String(255), index=True)
    ingest_job_id = Column(String(255), index=True)

    domain = relationship("Domain", back_populates="pages")
    document_source = relationship("DocumentSource", back_populates="page", uselist=False)


class DocumentSource(Base):
    __tablename__ = "document_sources"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    page_id = Column(UUIDString, ForeignKey("pages.id", ondelete="SET NULL"), unique=True, index=True)
    source_type = Column(String(50), nullable=False, default="upload", index=True)
    source_label = Column(String(500))
    source_trust_label = Column(String(50), nullable=False, default="uploaded_doc", index=True)
    retention_policy = Column(String(50), nullable=False, default="standard", index=True)
    retention_expires_at = Column(DateTime, index=True)
    legal_hold = Column(Boolean, nullable=False, default=False, index=True)
    filename = Column(String(500))
    content_type = Column(String(255))
    byte_size = Column(Integer, default=0)
    sha256 = Column(String(64), nullable=False, index=True)
    storage_backend = Column(String(50), nullable=False, default="postgres")
    storage_key = Column(String(1024))
    storage_bucket = Column(String(255))
    storage_etag = Column(String(255))
    content_bytes = Column(LargeBinary)
    text_preview = Column(Text)
    extraction_status = Column(String(50), nullable=False, default="completed", index=True)
    extraction_method = Column(String(100))
    extraction_error = Column(Text)
    ingest_job_id = Column(String(255), index=True)
    created_by_user_id = Column(String(255), index=True)
    created_at = Column(DateTime, default=lambda: utc_now(), index=True)
    updated_by_user_id = Column(String(255), index=True)
    updated_at = Column(DateTime, default=lambda: utc_now(), onupdate=lambda: utc_now(), index=True)

    project = relationship("Project", back_populates="document_sources")
    page = relationship("Page", back_populates="document_source")


class DocumentEvent(Base):
    __tablename__ = "document_events"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    page_id = Column(UUIDString, index=True)
    document_source_id = Column(UUIDString, index=True)
    retry_of_document_event_id = Column(UUIDString, index=True)
    actor_user_id = Column(String(255), index=True)
    event_type = Column(String(50), nullable=False, index=True)
    event_metadata = Column(JSON, default=dict)
    created_at = Column(DateTime, default=lambda: utc_now(), index=True)

    project = relationship("Project", back_populates="document_events")


class DocumentRetentionApproval(Base):
    __tablename__ = "document_retention_approvals"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    page_id = Column(UUIDString, index=True)
    document_source_id = Column(UUIDString, index=True)
    status = Column(String(50), nullable=False, default="pending", index=True)
    requested_by_user_id = Column(String(255), nullable=False, index=True)
    reviewed_by_user_id = Column(String(255), index=True)
    consumed_by_user_id = Column(String(255), index=True)
    request_reason = Column(Text, nullable=False)
    review_note = Column(Text)
    approval_reference = Column(String(255), index=True)
    retention_block_reason = Column(Text)
    document_title = Column(String(500))
    document_url = Column(String(2048))
    request_metadata = Column(JSON, default=dict)
    created_at = Column(DateTime, default=lambda: utc_now(), index=True)
    updated_at = Column(DateTime, default=lambda: utc_now(), onupdate=lambda: utc_now())
    reviewed_at = Column(DateTime, index=True)
    consumed_at = Column(DateTime, index=True)

    project = relationship("Project", back_populates="document_retention_approvals")

    __table_args__ = (
        UniqueConstraint("project_id", "approval_reference", name="uq_doc_retention_approvals_project_reference"),
    )


class CrawlRun(Base):
    __tablename__ = "crawl_runs"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    domain_id = Column(UUIDString, ForeignKey("domains.id", ondelete="CASCADE"), nullable=False, index=True)
    ingest_job_id = Column(String(255), nullable=False, index=True)
    task_id = Column(String(255), index=True)
    status = Column(String(50), nullable=False, default="queued", index=True)
    initiated_by_user_id = Column(String(255), index=True)
    retry_of_run_id = Column(UUIDString, ForeignKey("crawl_runs.id", ondelete="SET NULL"), index=True)
    scheduled_url_count = Column(Integer, default=0)
    processed_url_count = Column(Integer, default=0)
    skipped_url_count = Column(Integer, default=0)
    failed_url_count = Column(Integer, default=0)
    pages_crawled = Column(Integer, default=0)
    chunks_created = Column(Integer, default=0)
    last_url = Column(String(2048))
    last_error = Column(Text)
    queued_at = Column(DateTime, default=lambda: utc_now(), index=True)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    stale_at = Column(DateTime)
    updated_at = Column(DateTime, default=lambda: utc_now(), onupdate=lambda: utc_now())

    project = relationship("Project", back_populates="crawl_runs")
    domain = relationship("Domain", back_populates="crawl_runs")
    urls = relationship("CrawlRunUrl", back_populates="crawl_run", cascade="all, delete-orphan")


class CrawlRunUrl(Base):
    __tablename__ = "crawl_run_urls"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    crawl_run_id = Column(UUIDString, ForeignKey("crawl_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    page_id = Column(UUIDString, ForeignKey("pages.id", ondelete="SET NULL"), index=True)
    url = Column(String(2048), nullable=False)
    position = Column(Integer, default=0)
    status = Column(String(50), nullable=False, default="pending", index=True)
    attempts = Column(Integer, default=0)
    word_count = Column(Integer, default=0)
    chunks_created = Column(Integer, default=0)
    sitemap_url = Column(String(2048))
    sitemap_lastmod = Column(DateTime, index=True)
    sitemap_changefreq = Column(String(50))
    sitemap_priority = Column(Float)
    last_error = Column(Text)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    updated_at = Column(DateTime, default=lambda: utc_now(), onupdate=lambda: utc_now())

    crawl_run = relationship("CrawlRun", back_populates="urls")

    __table_args__ = (
        UniqueConstraint("crawl_run_id", "url", name="uq_crawl_run_urls_run_url"),
    )
