"""Topic ontology models."""

import uuid

from sqlalchemy import JSON, Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from models.domain import Base
from models.types import UUIDString
from utils.time import utc_now


class TopicNode(Base):
    __tablename__ = "topic_nodes"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(UUIDString, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(500), nullable=False)
    parent_id = Column(UUIDString, ForeignKey("topic_nodes.id", ondelete="SET NULL"), nullable=True, index=True)
    depth = Column(Integer, default=0)
    coverage_score = Column(Float, default=0.0)
    content_count = Column(Integer, default=0)
    extra_data = Column(JSON, default=dict)
    created_at = Column(DateTime, default=lambda: utc_now())

    project = relationship("Project", back_populates="topic_nodes")
    children = relationship("TopicNode", backref="parent", remote_side="TopicNode.id",
                            cascade="all, delete-orphan", single_parent=True)
