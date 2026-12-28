"""Billing models: Subscription and UsageRecord."""

import uuid

from sqlalchemy import Boolean, Column, DateTime, Index, Integer, String, Text

from models.domain import Base
from models.types import UUIDString
from utils.time import utc_now


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    org_id = Column(String(255), nullable=False, unique=True, index=True)
    stripe_customer_id = Column(String(255), unique=True)
    stripe_subscription_id = Column(String(255), unique=True)
    billing_source = Column(String(50), nullable=False, default="stripe")
    contract_label = Column(String(255))
    notes = Column(Text)
    plan = Column(String(50), nullable=False, default="free")
    status = Column(String(50), nullable=False, default="active")
    current_period_start = Column(DateTime)
    current_period_end = Column(DateTime)
    cancel_at_period_end = Column(Boolean, default=False)
    created_at = Column(DateTime, default=lambda: utc_now())
    updated_at = Column(DateTime, default=lambda: utc_now(),
                        onupdate=lambda: utc_now())


class UsageRecord(Base):
    __tablename__ = "usage_records"

    id = Column(UUIDString, primary_key=True, default=lambda: str(uuid.uuid4()))
    org_id = Column(String(255), nullable=False)
    project_id = Column(UUIDString, index=True)
    metric = Column(String(50), nullable=False)
    period = Column(String(10), nullable=False)
    count = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime, default=lambda: utc_now())

    __table_args__ = (
        Index("ix_usage_org_period", "org_id", "period"),
        Index("ix_usage_project_period", "project_id", "period"),
        Index(
            "uq_usage_org_metric_period",
            "org_id",
            "metric",
            "period",
            unique=True,
            postgresql_where=project_id.is_(None),
        ),
        Index(
            "uq_usage_org_project_metric_period",
            "org_id",
            "project_id",
            "metric",
            "period",
            unique=True,
            postgresql_where=project_id.isnot(None),
        ),
    )
