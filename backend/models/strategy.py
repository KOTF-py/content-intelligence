"""Strategy recommendation models."""

import uuid

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from models.domain import Base
from models.types import UUIDString
from utils.time import utc_now


class StrategyRun(Base):
    __tablename__ = "strategy_runs"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id = Column(String(255), index=True)
    status = Column(String(50), nullable=False, default="queued", index=True)
    initiated_by_user_id = Column(String(255), index=True)
    llm_provider = Column(String(50))
    llm_model = Column(String(100))
    prompt_version = Column(String(100), nullable=False, default="strategy-v8")
    input_counts = Column(JSON, default=dict)
    source_timestamps = Column(JSON, default=dict)
    llm_attempts = Column(JSON, default=list)
    sitemap_comparison_snapshot = Column(JSON, default=dict)
    recommendation_count = Column(Integer, default=0)
    summary = Column(Text)
    error = Column(Text)
    queued_at = Column(DateTime, default=lambda: utc_now(), index=True)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    updated_at = Column(DateTime, default=lambda: utc_now(), onupdate=lambda: utc_now())

    project = relationship("Project", back_populates="strategy_runs")
    recommendations = relationship("StrategyRecommendation", back_populates="strategy_run")


class StrategyRecommendation(Base):
    __tablename__ = "strategy_recommendations"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    strategy_run_id = Column(UUIDString, ForeignKey("strategy_runs.id", ondelete="SET NULL"), index=True)
    title = Column(String(500), nullable=False)
    description = Column(Text)
    priority = Column(Float, default=0.0)
    category = Column(String(100))
    evidence_items = Column(JSON, default=list)
    evidence_quality = Column(JSON, default=dict)
    reasoning = Column(Text)
    effort_estimate = Column(String(50))
    impact_estimate = Column(String(50))
    status = Column(String(50), default="proposed")
    status_updated_by_user_id = Column(String(255), index=True)
    status_updated_at = Column(DateTime)
    created_at = Column(DateTime, default=lambda: utc_now())

    strategy_run = relationship("StrategyRun", back_populates="recommendations")
    gap_links = relationship(
        "StrategyRecommendationGapLink",
        back_populates="recommendation",
        cascade="all, delete-orphan",
    )
    events = relationship(
        "StrategyRecommendationEvent",
        back_populates="recommendation",
        cascade="all, delete-orphan",
    )


class StrategyRecommendationGapLink(Base):
    __tablename__ = "strategy_recommendation_gap_links"
    __table_args__ = (
        UniqueConstraint("recommendation_id", "gap_id", name="uq_strategy_rec_gap_link"),
        Index("ix_strategy_rec_gap_project_gap", "project_id", "gap_id"),
    )

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    recommendation_id = Column(
        UUIDString,
        ForeignKey("strategy_recommendations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    gap_id = Column(UUIDString, ForeignKey("content_gaps.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime, default=lambda: utc_now(), index=True)

    recommendation = relationship("StrategyRecommendation", back_populates="gap_links")


class StrategyRecommendationEvent(Base):
    __tablename__ = "strategy_recommendation_events"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    recommendation_id = Column(
        UUIDString,
        ForeignKey("strategy_recommendations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_user_id = Column(String(255), index=True)
    event_type = Column(String(50), nullable=False, default="comment", index=True)
    body = Column(Text, nullable=False, default="")
    event_metadata = Column(JSON, default=dict)
    created_at = Column(DateTime, default=lambda: utc_now(), index=True)

    recommendation = relationship("StrategyRecommendation", back_populates="events")
