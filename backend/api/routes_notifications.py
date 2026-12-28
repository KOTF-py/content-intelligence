"""User notification routes."""


from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_actor
from api.project_access import require_project_access
from api.schemas import (
    NotificationListResponse,
    NotificationMarkAllReadResponse,
    NotificationOut,
)
from models.notification import Notification
from storage.postgres import get_db
from utils.time import utc_now

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _notification_payload(notification: Notification) -> dict:
    return {
        "id": notification.id,
        "org_id": notification.org_id,
        "project_id": notification.project_id,
        "user_id": notification.user_id,
        "actor_user_id": notification.actor_user_id,
        "notification_type": notification.notification_type,
        "title": notification.title,
        "body": notification.body,
        "resource_type": notification.resource_type,
        "resource_id": notification.resource_id,
        "event_id": notification.event_id,
        "notification_metadata": notification.notification_metadata or {},
        "read_at": notification.read_at,
        "created_at": notification.created_at,
    }


@router.get("", response_model=NotificationListResponse)
async def list_notifications(
    project_id: str | None = None,
    include_read: bool = False,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """List current user's notifications, optionally scoped to one project."""
    org_id = actor["org_id"]
    user_id = actor["user_id"]

    if project_id:
        await require_project_access(project_id, actor, db, minimum_role="viewer")

    base_filters = [
        Notification.org_id == org_id,
        Notification.user_id == user_id,
    ]
    if project_id:
        base_filters.append(Notification.project_id == project_id)

    visibility_filters = list(base_filters)
    if not include_read:
        visibility_filters.append(Notification.read_at.is_(None))

    total_result = await db.execute(select(func.count(Notification.id)).where(*visibility_filters))
    unread_result = await db.execute(
        select(func.count(Notification.id)).where(*base_filters, Notification.read_at.is_(None))
    )
    result = await db.execute(
        select(Notification)
        .where(*visibility_filters)
        .order_by(Notification.created_at.desc().nullslast())
        .offset(skip)
        .limit(limit)
    )
    notifications = result.scalars().all()
    return {
        "notifications": [_notification_payload(notification) for notification in notifications],
        "total": int(total_result.scalar() or 0),
        "unread": int(unread_result.scalar() or 0),
    }


@router.patch("/{notification_id}/read", response_model=NotificationOut)
async def mark_notification_read(
    notification_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Mark one notification as read for the current user."""
    result = await db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.org_id == actor["org_id"],
            Notification.user_id == actor["user_id"],
        )
    )
    notification = result.scalar_one_or_none()
    if not notification:
        raise HTTPException(404, "Notification not found")

    if not notification.read_at:
        notification.read_at = utc_now()
        await db.commit()
    return _notification_payload(notification)


@router.post("/mark-all-read", response_model=NotificationMarkAllReadResponse)
async def mark_all_notifications_read(
    project_id: str | None = None,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Mark all current-user notifications read, optionally scoped to one project."""
    if project_id:
        await require_project_access(project_id, actor, db, minimum_role="viewer")

    filters = [
        Notification.org_id == actor["org_id"],
        Notification.user_id == actor["user_id"],
        Notification.read_at.is_(None),
    ]
    if project_id:
        filters.append(Notification.project_id == project_id)

    now = utc_now()
    result = await db.execute(update(Notification).where(*filters).values(read_at=now))
    await db.commit()
    return {"updated": int(result.rowcount or 0)}
