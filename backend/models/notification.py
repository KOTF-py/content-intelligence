"""Durable user notifications."""

import uuid

from sqlalchemy import JSON, Column, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import relationship

from models.domain import Base
from models.types import UUIDString
from utils.time import utc_now


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    org_id = Column(String(255), nullable=False, index=True)
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String(255), nullable=False, index=True)
    actor_user_id = Column(String(255), index=True)
    notification_type = Column(String(100), nullable=False, index=True)
    title = Column(String(500), nullable=False)
    body = Column(Text)
    resource_type = Column(String(100), nullable=False, index=True)
    resource_id = Column(String, nullable=False, index=True)
    event_id = Column(String, index=True)
    notification_metadata = Column(JSON, default=dict)
    read_at = Column(DateTime, index=True)
    created_at = Column(DateTime, default=lambda: utc_now(), index=True)

    project = relationship("Project")
