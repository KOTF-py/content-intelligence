"""Durable background task run registry."""

import uuid

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, String, Text, and_
from sqlalchemy.orm import relationship

from models.domain import Base
from models.types import UUIDString
from utils.time import utc_now


class TaskRun(Base):
    __tablename__ = "task_runs"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    task_id = Column(String(255), nullable=False, unique=True)
    org_id = Column(String(255), nullable=False, index=True)
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="SET NULL"), index=True)
    task_type = Column(String(100), nullable=False, index=True)
    status = Column(String(50), nullable=False, default="PENDING", index=True)
    source_route = Column(String(255))
    celery_name = Column(String(255))
    resource_type = Column(String(100), index=True)
    resource_id = Column(String(255), index=True)
    initiated_by_user_id = Column(String(255), index=True)
    task_metadata = Column(JSON, default=dict)
    error = Column(Text)
    queued_at = Column(DateTime, default=lambda: utc_now(), index=True)
    updated_at = Column(DateTime, default=lambda: utc_now(), onupdate=lambda: utc_now())
    completed_at = Column(DateTime)

    project = relationship("Project", back_populates="task_runs")

    __table_args__ = (
        Index("ix_task_runs_org_status", "org_id", "status"),
        Index("ix_task_runs_project_status", "project_id", "status"),
        Index(
            "uq_task_runs_active_resource",
            "org_id",
            "project_id",
            "task_type",
            "resource_type",
            "resource_id",
            unique=True,
            postgresql_where=and_(
                status.in_(("PENDING", "STARTED", "RETRY")),
                project_id.isnot(None),
                resource_type.isnot(None),
                resource_id.isnot(None),
            ),
        ),
    )
