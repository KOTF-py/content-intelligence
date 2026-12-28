"""Helpers for durable user notifications."""

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.domain import ProjectMember
from models.notification import Notification

NOTIFICATION_TITLE_MAX_LENGTH = 500
NOTIFICATION_DEFAULT_TITLE = "Notification"
_TRUNCATION_SUFFIX = "..."


def _normalize_notification_title(title: str) -> str:
    normalized = str(title or "").strip() or NOTIFICATION_DEFAULT_TITLE
    if len(normalized) <= NOTIFICATION_TITLE_MAX_LENGTH:
        return normalized
    return normalized[: NOTIFICATION_TITLE_MAX_LENGTH - len(_TRUNCATION_SUFFIX)].rstrip() + _TRUNCATION_SUFFIX


def _dedupe_recipients(user_ids: Iterable[str], actor_user_id: str | None) -> list[str]:
    recipients: list[str] = []
    seen = set()
    for user_id in user_ids:
        if not user_id or user_id == actor_user_id or user_id in seen:
            continue
        seen.add(user_id)
        recipients.append(user_id)
    return recipients


def add_notification(
    db: AsyncSession,
    *,
    org_id: str,
    project_id: str,
    user_id: str,
    actor_user_id: str | None,
    notification_type: str,
    title: str,
    body: str | None,
    resource_type: str,
    resource_id: str,
    event_id: str | None = None,
    metadata: dict | None = None,
) -> Notification | None:
    """Create one notification unless it targets the acting user."""
    recipients = _dedupe_recipients([user_id], actor_user_id)
    if not recipients:
        return None

    notification = Notification(
        org_id=org_id,
        project_id=project_id,
        user_id=recipients[0],
        actor_user_id=actor_user_id,
        notification_type=notification_type,
        title=_normalize_notification_title(title),
        body=body,
        resource_type=resource_type,
        resource_id=resource_id,
        event_id=event_id,
        notification_metadata=metadata or {},
    )
    db.add(notification)
    return notification


def add_notifications(
    db: AsyncSession,
    *,
    org_id: str,
    project_id: str,
    user_ids: Iterable[str],
    actor_user_id: str | None,
    notification_type: str,
    title: str,
    body: str | None,
    resource_type: str,
    resource_id: str,
    event_id: str | None = None,
    metadata: dict | None = None,
) -> list[Notification]:
    notifications = []
    for user_id in _dedupe_recipients(user_ids, actor_user_id):
        notification = Notification(
            org_id=org_id,
            project_id=project_id,
            user_id=user_id,
            actor_user_id=actor_user_id,
            notification_type=notification_type,
            title=_normalize_notification_title(title),
            body=body,
            resource_type=resource_type,
            resource_id=resource_id,
            event_id=event_id,
            notification_metadata=metadata or {},
        )
        db.add(notification)
        notifications.append(notification)
    return notifications


async def add_project_role_notifications(
    db: AsyncSession,
    *,
    org_id: str,
    project_id: str,
    roles: Iterable[str],
    actor_user_id: str | None,
    notification_type: str,
    title: str,
    body: str | None,
    resource_type: str,
    resource_id: str,
    event_id: str | None = None,
    metadata: dict | None = None,
) -> list[Notification]:
    """Create notifications for project members whose roster role matches."""
    role_values = sorted({role.strip().lower() for role in roles if role and role.strip()})
    if not role_values:
        return []

    result = await db.execute(
        select(ProjectMember.user_id).where(
            ProjectMember.org_id == org_id,
            ProjectMember.project_id == project_id,
            ProjectMember.role.in_(role_values),
        )
    )
    return add_notifications(
        db,
        org_id=org_id,
        project_id=project_id,
        user_ids=result.scalars().all(),
        actor_user_id=actor_user_id,
        notification_type=notification_type,
        title=title,
        body=body,
        resource_type=resource_type,
        resource_id=resource_id,
        event_id=event_id,
        metadata=metadata,
    )
