"""Content gap models."""

import uuid

from sqlalchemy import JSON, Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from models.domain import Base
from models.types import UUIDString
from utils.time import utc_now


class ContentGap(Base):
    __tablename__ = "content_gaps"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    topic = Column(String(500), nullable=False)
    gap_type = Column(String(50), nullable=False, default="missing")
    severity = Column(Float, default=0.5)
    seo_opportunity = Column(Float, default=0.0)
    priority_score = Column(Float, default=0.0)
    status = Column(String(50), default="open", index=True)
    evidence = Column(JSON, default=dict)
    sample_queries = Column(JSON, default=list)
    suggested_doc_title = Column(String(500))
    frequency = Column(Integer, default=1)
    assigned_to_user_id = Column(String(255), index=True)
    last_activity_at = Column(DateTime, default=lambda: utc_now())
    created_at = Column(DateTime, default=lambda: utc_now())
    updated_at = Column(DateTime, default=lambda: utc_now(), onupdate=lambda: utc_now())

    project = relationship("Project", back_populates="gaps")
    seo_data = relationship("SEOData", back_populates="gap", uselist=False, cascade="all, delete-orphan")
    comments = relationship("GapComment", back_populates="gap", cascade="all, delete-orphan")


class GapComment(Base):
    __tablename__ = "gap_comments"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    gap_id = Column(UUIDString, ForeignKey("content_gaps.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    author_user_id = Column(String(255), nullable=False, index=True)
    body = Column(Text, nullable=False, default="")
    event_type = Column(String(50), nullable=False, default="comment", index=True)
    event_metadata = Column(JSON, default=dict)
    created_at = Column(DateTime, default=lambda: utc_now(), index=True)

    gap = relationship("ContentGap", back_populates="comments")


class SEOData(Base):
    __tablename__ = "seo_data"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    gap_id = Column(UUIDString, ForeignKey("content_gaps.id", ondelete="CASCADE"), nullable=True, index=True)
    keyword = Column(String(500), nullable=False, index=True)
    monthly_volume = Column(Integer, default=0)
    difficulty = Column(Float, nullable=True)
    cpc = Column(Float, default=0.0)
    serp_features = Column(JSON, default=list)
    related_keywords = Column(JSON, default=list)
    search_intent = Column(String(50), index=True)
    intent_confidence = Column(Float, default=0.0)
    intent_signals = Column(JSON, default=dict)
    fetched_at = Column(DateTime, default=lambda: utc_now())

    gap = relationship("ContentGap", back_populates="seo_data")
