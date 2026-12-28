"""One active account per project and source. Pending OAuth flows expire independently."""

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)

from models.domain import Base
from models.types import UUIDString


class MarketingLink(Base):
    __tablename__ = "marketing_links"
    project_id = Column(
        UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), index=True, primary_key=True
    )
    provider = Column(String(16), primary_key=True)
    target = Column(String(1024), nullable=False)
    site = Column(String(512), nullable=False)
    credential = Column(Text, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    next_sync = Column(DateTime, nullable=False, index=True)
    synced_at = Column(DateTime)
    lease = Column(String(64))
    failures = Column(Integer, nullable=False, default=0)
    error = Column(String(160))
    snapshot = Column(JSON)


class MarketingFlow(Base):
    __tablename__ = "marketing_flows"
    id = Column(String(64), primary_key=True)
    project_id = Column(
        UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    provider = Column(String(16), nullable=False)
    actor = Column(String(255), nullable=False)
    expires = Column(DateTime, nullable=False, index=True)
    sealed = Column(Text, nullable=False)
