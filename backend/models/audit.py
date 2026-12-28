"""Organization-scoped audit events that survive project deletion."""

import uuid

from sqlalchemy import JSON, Column, DateTime, String

from models.domain import Base
from models.types import UUIDString
from utils.time import utc_now


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    org_id = Column(String(255), nullable=False, index=True)
    project_id = Column(UUIDString, nullable=True, index=True)
    actor_user_id = Column(String(255), index=True)
    event_type = Column(String(100), nullable=False, index=True)
    event_metadata = Column(JSON, default=dict)
    created_at = Column(DateTime, default=lambda: utc_now(), index=True)
