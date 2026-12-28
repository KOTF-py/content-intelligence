"""Shared SQLAlchemy column types."""

from sqlalchemy import Uuid

UUIDString = Uuid(as_uuid=False)
