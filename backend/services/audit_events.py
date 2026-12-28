"""Helpers for durable organization-scoped audit events."""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from models.audit import AuditEvent


def audit_metadata_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: audit_metadata_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [audit_metadata_value(item) for item in value]
    return value


def record_org_audit_event(
    db: AsyncSession,
    *,
    org_id: str,
    actor_user_id: str | None,
    event_type: str,
    metadata: dict,
    project_id: str | None = None,
) -> AuditEvent:
    event = AuditEvent(
        org_id=org_id,
        project_id=project_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        event_metadata=audit_metadata_value(metadata),
    )
    db.add(event)
    return event


def record_project_audit_event(
    db: AsyncSession,
    *,
    org_id: str,
    project_id: str,
    actor_user_id: str | None,
    event_type: str,
    metadata: dict,
) -> AuditEvent:
    return record_org_audit_event(
        db,
        org_id=org_id,
        project_id=project_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        metadata=metadata,
    )
