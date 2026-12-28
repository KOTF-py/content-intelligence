"""Competitor domain models."""

import uuid

from sqlalchemy import JSON, Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from models.domain import Base
from models.types import UUIDString
from utils.time import utc_now


class CompetitorDomain(Base):
    __tablename__ = "competitor_domains"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    url = Column(String(2048), nullable=False)
    name = Column(String(255))
    sitemap_url = Column(String(2048))
    last_analyzed = Column(DateTime)
    page_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=lambda: utc_now())

    project = relationship("Project", back_populates="competitors")
    pages = relationship("CompetitorPage", back_populates="competitor_domain", cascade="all, delete-orphan")


class CompetitorPage(Base):
    __tablename__ = "competitor_pages"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    competitor_domain_id = Column(UUIDString, ForeignKey("competitor_domains.id", ondelete="CASCADE"), nullable=False, index=True)
    url = Column(String(2048), nullable=False)
    title = Column(String(500))
    content = Column(Text)
    word_count = Column(Integer, default=0)
    relevance_to_gap = Column(Float, default=0.0)
    topics_covered = Column(JSON, default=list)
    sitemap_url = Column(String(2048))
    sitemap_lastmod = Column(DateTime, index=True)
    sitemap_changefreq = Column(String(50))
    sitemap_priority = Column(Float)
    created_by_user_id = Column(String(255), index=True)
    updated_by_user_id = Column(String(255), index=True)
    crawled_at = Column(DateTime, default=lambda: utc_now())

    competitor_domain = relationship("CompetitorDomain", back_populates="pages")
