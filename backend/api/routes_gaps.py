"""Gap backlog routes — CRUD for content gaps."""

import re
import uuid
from enum import Enum
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from agents.gap_detection_agent import get_gap_tracker
from api.deps import get_current_actor
from api.project_access import require_project_access, role_allows
from api.schemas import (
    GapActionResponse,
    GapCommentListResponse,
    GapCommentOut,
    GapListResponse,
    GapStatsResponse,
)
from models.domain import ProjectMember
from models.gap import ContentGap, GapComment
from services.audit_events import record_project_audit_event
from services.notifications import add_notification, add_notifications
from storage.postgres import get_db
from utils.time import utc_now

router = APIRouter(prefix="/gaps", tags=["gaps"])

GAP_COMMENT_MAX_LENGTH = 4000
GAP_SUGGESTED_TITLE_MAX_LENGTH = 500
GAP_ASSIGNEE_MAX_LENGTH = 255


class GapStatus(str, Enum):
    open = "open"
    acknowledged = "acknowledged"
    resolved = "resolved"
    dismissed = "dismissed"


class GapUpdate(BaseModel):
    status: GapStatus | None = None
    severity: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    suggested_doc_title: str | None = Field(default=None, max_length=GAP_SUGGESTED_TITLE_MAX_LENGTH)
    assigned_to_user_id: str | None = Field(default=None, max_length=GAP_ASSIGNEE_MAX_LENGTH)

    @field_validator("suggested_doc_title")
    @classmethod
    def normalize_suggested_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.strip().split())
        if not normalized:
            return None
        if len(normalized) > GAP_SUGGESTED_TITLE_MAX_LENGTH:
            raise ValueError("Suggested title is too long")
        if any(ord(char) < 32 for char in normalized):
            raise ValueError("Suggested title cannot contain control characters")
        return normalized

    @field_validator("assigned_to_user_id")
    @classmethod
    def blank_assignee_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if len(value) > GAP_ASSIGNEE_MAX_LENGTH:
            raise ValueError("Assignee user id is too long")
        if any(ord(char) < 32 for char in value):
            raise ValueError("Assignee user id cannot contain control characters")
        return value or None


class GapCommentCreate(BaseModel):
    body: str = Field(..., min_length=1)

    @field_validator("body")
    @classmethod
    def normalize_body(cls, value: str) -> str:
        body = value.strip()
        if not body:
            raise ValueError("Comment body cannot be empty")
        if len(body) > GAP_COMMENT_MAX_LENGTH:
            raise ValueError(f"Comment body must be {GAP_COMMENT_MAX_LENGTH} characters or fewer")
        if any(ord(char) < 32 and char not in "\n\r\t" for char in body):
            raise ValueError("Comment body cannot contain control characters")
        return body


MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z0-9][A-Za-z0-9._-]{0,79})")


def _mention_slug(value: str | None) -> str | None:
    if not value:
        return None
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or None


def _member_aliases(member: ProjectMember) -> set[str]:
    aliases = {
        member.user_id,
        _mention_slug(member.user_id),
        _mention_slug(member.display_name),
    }
    if member.email:
        aliases.add(member.email.lower())
        aliases.add(_mention_slug(member.email.split("@", 1)[0]))
    return {alias.lower() for alias in aliases if alias}


def _mention_member_payload(member: ProjectMember, token: str) -> dict[str, Any]:
    return {
        "token": token,
        "user_id": member.user_id,
        "email": member.email,
        "display_name": member.display_name,
        "role": member.role,
    }


def _ambiguous_mention_payload(token: str, members: list[ProjectMember]) -> dict[str, Any]:
    return {
        "token": token,
        "candidates": [
            {
                "user_id": member.user_id,
                "email": member.email,
                "display_name": member.display_name,
                "role": member.role,
            }
            for member in members
        ],
    }


async def _resolve_comment_mentions(
    project_id: str,
    org_id: str,
    body: str,
    db: AsyncSession,
) -> dict[str, Any]:
    tokens = list(dict.fromkeys(match.group(1) for match in MENTION_RE.finditer(body)))
    if not tokens:
        return {}

    result = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.org_id == org_id,
        )
    )
    members = [
        member
        for member in result.scalars().all()
        if member.project_id == project_id and member.org_id == org_id
    ]
    alias_index: dict[str, list[ProjectMember]] = {}
    for member in members:
        for alias in _member_aliases(member):
            matched_members = alias_index.setdefault(alias, [])
            if member not in matched_members:
                matched_members.append(member)

    mentions = []
    unresolved = []
    ambiguous = []
    seen_users = set()
    for token in tokens:
        matched_members = alias_index.get(token.lower(), [])
        if not matched_members:
            unresolved.append(token)
            continue
        if len(matched_members) > 1:
            ambiguous.append(_ambiguous_mention_payload(token, matched_members))
            continue
        member = matched_members[0]
        if member.user_id in seen_users:
            continue
        seen_users.add(member.user_id)
        mentions.append(_mention_member_payload(member, token))

    metadata: dict[str, Any] = {}
    if mentions:
        metadata["mentions"] = mentions
        metadata["mentioned_user_ids"] = [mention["user_id"] for mention in mentions]
    if unresolved:
        metadata["unresolved_mentions"] = unresolved
    if ambiguous:
        metadata["ambiguous_mentions"] = ambiguous
    return metadata


def _comment_response(comment: GapComment) -> dict:
    metadata = comment.event_metadata or {}
    mentions = metadata.get("mentions") or []
    return {
        "id": comment.id,
        "gap_id": comment.gap_id,
        "author_user_id": comment.author_user_id,
        "actor_user_id": comment.author_user_id,
        "body": comment.body,
        "event_type": comment.event_type,
        "event_metadata": metadata,
        "mentioned_user_ids": metadata.get("mentioned_user_ids") or [
            mention.get("user_id") for mention in mentions if mention.get("user_id")
        ],
        "mentions": mentions,
        "unresolved_mentions": metadata.get("unresolved_mentions") or [],
        "ambiguous_mentions": metadata.get("ambiguous_mentions") or [],
        "created_at": comment.created_at.isoformat() if comment.created_at else None,
    }


async def _require_gap(project_id: str, gap_id: str, db: AsyncSession) -> ContentGap:
    result = await db.execute(
        select(ContentGap).where(ContentGap.id == gap_id, ContentGap.project_id == project_id)
    )
    gap = result.scalar_one_or_none()
    if not gap:
        raise HTTPException(404, "Gap not found")
    return gap


async def _validate_assignee(
    project_id: str,
    org_id: str,
    user_id: str | None,
    db: AsyncSession,
) -> None:
    if not user_id:
        return

    count_result = await db.execute(
        select(func.count(ProjectMember.id)).where(
            ProjectMember.project_id == project_id,
            ProjectMember.org_id == org_id,
        )
    )
    member_count = int(count_result.scalar() or 0)
    if member_count == 0:
        return

    member_result = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.org_id == org_id,
            ProjectMember.user_id == user_id,
        )
    )
    member = member_result.scalar_one_or_none()
    if not member:
        raise HTTPException(400, "Assignee must be a project member")
    if not role_allows(member.role, "contributor"):
        raise HTTPException(400, "Assignee must have at least contributor project role")


def _audit_comment(
    gap: ContentGap,
    user_id: str,
    event_type: str,
    body: str,
    metadata: dict | None = None,
) -> GapComment:
    return GapComment(
        id=str(uuid.uuid4()),
        gap_id=gap.id,
        project_id=gap.project_id,
        author_user_id=user_id,
        body=body,
        event_type=event_type,
        event_metadata=metadata or {},
    )


def _gap_audit_metadata(
    gap: ContentGap,
    *,
    project_name: str | None = None,
    gap_event: GapComment | None = None,
    changes: dict | None = None,
    mentioned_user_ids: list[str] | None = None,
    unresolved_mentions: list[str] | None = None,
    ambiguous_mentions: list[dict] | None = None,
) -> dict:
    metadata = {
        "project_name": project_name,
        "gap_id": gap.id,
        "gap_topic": gap.topic,
        "gap_status": gap.status,
        "gap_severity": gap.severity,
        "assigned_to_user_id": gap.assigned_to_user_id,
    }
    if gap_event is not None:
        metadata["gap_event_id"] = gap_event.id
        metadata["gap_event_type"] = gap_event.event_type
    if changes is not None:
        metadata["changes"] = changes
    if mentioned_user_ids:
        metadata["mentioned_user_ids"] = mentioned_user_ids
    if unresolved_mentions:
        metadata["unresolved_mentions"] = unresolved_mentions
    if ambiguous_mentions:
        metadata["ambiguous_mentions"] = ambiguous_mentions
    return metadata


def _notify_gap_assignee_status_change(
    db: AsyncSession,
    *,
    org_id: str,
    project_id: str,
    gap: ContentGap,
    actor_user_id: str,
    previous_status: str,
    next_status: str,
    event_id: str,
) -> None:
    if not gap.assigned_to_user_id:
        return
    add_notification(
        db,
        org_id=org_id,
        project_id=project_id,
        user_id=gap.assigned_to_user_id,
        actor_user_id=actor_user_id,
        notification_type="gap_status_changed",
        title=f"Gap {next_status}: {gap.topic}",
        body=f"Gap status changed from {previous_status} to {next_status}.",
        resource_type="gap",
        resource_id=gap.id,
        event_id=event_id,
        metadata={
            "gap_id": gap.id,
            "comment_id": event_id,
            "topic": gap.topic,
            "from": previous_status,
            "to": next_status,
            "assigned_to_user_id": gap.assigned_to_user_id,
        },
    )


@router.get("/{project_id}", response_model=GapListResponse)
async def list_gaps(
    project_id: str,
    status: str | None = None,
    assigned_to_user_id: str | None = None,
    gap_id: str | None = Query(default=None, max_length=255),
    unassigned: bool = False,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="viewer")
    gap_id = gap_id.strip() if gap_id else None
    assigned_to_user_id = assigned_to_user_id.strip() if assigned_to_user_id else None
    if assigned_to_user_id and unassigned:
        raise HTTPException(400, "Use either assigned_to_user_id or unassigned, not both")

    filters = [ContentGap.project_id == project_id]
    if gap_id:
        filters.append(ContentGap.id == gap_id)
    if status:
        filters.append(ContentGap.status == status)
    if assigned_to_user_id:
        filters.append(ContentGap.assigned_to_user_id == assigned_to_user_id)
    elif unassigned:
        filters.append(ContentGap.assigned_to_user_id.is_(None))

    total_result = await db.execute(
        select(func.count(ContentGap.id)).where(*filters)
    )
    total = int(total_result.scalar() or 0)

    tracker = get_gap_tracker()
    tracker_filters = {
        "status": status,
        "skip": skip,
        "limit": limit,
        "assigned_to_user_id": assigned_to_user_id,
        "unassigned": unassigned,
    }
    if gap_id:
        tracker_filters["gap_id"] = gap_id
    gaps = await tracker.get_gaps(project_id, db, **tracker_filters)
    return {"gaps": gaps, "total": total}


@router.patch("/{project_id}/{gap_id}", response_model=GapActionResponse)
async def update_gap(
    project_id: str,
    gap_id: str,
    body: GapUpdate,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    access = await require_project_access(project_id, actor, db, minimum_role="editor")
    gap = await _require_gap(project_id, gap_id, db)

    changes = {}
    assignment_to_notify: str | None = None
    status_change_to_notify: tuple[str, str] | None = None
    if body.status is not None:
        previous_status = gap.status
        next_status = body.status.value
        if previous_status != next_status:
            changes["status"] = {"from": previous_status, "to": next_status}
            status_change_to_notify = (previous_status, next_status)
            gap.status = next_status
    if body.severity is not None and gap.severity != body.severity:
        changes["severity"] = {"from": gap.severity, "to": body.severity}
        gap.severity = body.severity
    if "suggested_doc_title" in body.model_fields_set and (gap.suggested_doc_title != body.suggested_doc_title):
        changes["suggested_doc_title"] = {
            "from": gap.suggested_doc_title,
            "to": body.suggested_doc_title,
        }
        gap.suggested_doc_title = body.suggested_doc_title
    if "assigned_to_user_id" in body.model_fields_set and (gap.assigned_to_user_id != body.assigned_to_user_id):
        await _validate_assignee(
            project_id,
            access.project.org_id,
            body.assigned_to_user_id,
            db,
        )
        changes["assigned_to_user_id"] = {
            "from": gap.assigned_to_user_id,
            "to": body.assigned_to_user_id,
        }
        if body.assigned_to_user_id:
            assignment_to_notify = body.assigned_to_user_id
        gap.assigned_to_user_id = body.assigned_to_user_id

    if changes:
        gap.last_activity_at = utc_now()
        audit = _audit_comment(gap, user_id, "update", "Gap updated", {"changes": changes})
        db.add(audit)
        record_project_audit_event(
            db,
            org_id=access.project.org_id,
            project_id=project_id,
            actor_user_id=user_id,
            event_type="gap_updated",
            metadata=_gap_audit_metadata(
                gap,
                project_name=access.project.name,
                gap_event=audit,
                changes=changes,
            ),
        )
        if assignment_to_notify:
            add_notification(
                db,
                org_id=org_id,
                project_id=project_id,
                user_id=assignment_to_notify,
                actor_user_id=user_id,
                notification_type="gap_assigned",
                title=f"Gap assigned: {gap.topic}",
                body=f"You were assigned to the gap: {gap.topic}",
                resource_type="gap",
                resource_id=gap.id,
                event_id=audit.id,
                metadata={
                    "gap_id": gap.id,
                    "comment_id": audit.id,
                    "topic": gap.topic,
                    "assigned_to_user_id": assignment_to_notify,
                    "previous_assignee_user_id": changes["assigned_to_user_id"]["from"],
                },
            )
        if status_change_to_notify:
            previous_status, next_status = status_change_to_notify
            status_audit = _audit_comment(
                gap,
                user_id,
                "status_change",
                f"Gap {next_status}",
                {"from": previous_status, "to": next_status},
            )
            db.add(status_audit)
            record_project_audit_event(
                db,
                org_id=access.project.org_id,
                project_id=project_id,
                actor_user_id=user_id,
                event_type="gap_status_changed",
                metadata=_gap_audit_metadata(
                    gap,
                    project_name=access.project.name,
                    gap_event=status_audit,
                    changes={"status": {"from": previous_status, "to": next_status}},
                ),
            )
            _notify_gap_assignee_status_change(
                db,
                org_id=org_id,
                project_id=project_id,
                gap=gap,
                actor_user_id=user_id,
                previous_status=previous_status,
                next_status=next_status,
                event_id=status_audit.id,
            )
        await db.commit()
    return {
        "id": gap.id,
        "status": gap.status,
        "severity": gap.severity,
        "assigned_to_user_id": gap.assigned_to_user_id,
    }


@router.post("/{project_id}/{gap_id}/acknowledge", response_model=GapActionResponse)
async def acknowledge_gap(
    project_id: str, gap_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    access = await require_project_access(project_id, actor, db, minimum_role="contributor")
    gap = await _require_gap(project_id, gap_id, db)
    previous = gap.status
    if previous == "acknowledged":
        return {"id": gap.id, "status": gap.status, "assigned_to_user_id": gap.assigned_to_user_id}
    gap.status = "acknowledged"
    gap.last_activity_at = utc_now()
    audit = _audit_comment(
        gap,
        user_id,
        "status_change",
        "Gap acknowledged",
        {"from": previous, "to": "acknowledged"},
    )
    db.add(audit)
    record_project_audit_event(
        db,
        org_id=access.project.org_id,
        project_id=project_id,
        actor_user_id=user_id,
        event_type="gap_status_changed",
        metadata=_gap_audit_metadata(
            gap,
            project_name=access.project.name,
            gap_event=audit,
            changes={"status": {"from": previous, "to": "acknowledged"}},
        ),
    )
    _notify_gap_assignee_status_change(
        db,
        org_id=org_id,
        project_id=project_id,
        gap=gap,
        actor_user_id=user_id,
        previous_status=previous,
        next_status="acknowledged",
        event_id=audit.id,
    )
    await db.commit()
    return {"id": gap.id, "status": "acknowledged"}


@router.post("/{project_id}/{gap_id}/resolve", response_model=GapActionResponse)
async def resolve_gap(
    project_id: str, gap_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    access = await require_project_access(project_id, actor, db, minimum_role="editor")
    gap = await _require_gap(project_id, gap_id, db)
    previous = gap.status
    if previous == "resolved":
        return {"id": gap.id, "status": gap.status, "assigned_to_user_id": gap.assigned_to_user_id}
    gap.status = "resolved"
    gap.last_activity_at = utc_now()
    audit = _audit_comment(
        gap,
        user_id,
        "status_change",
        "Gap resolved",
        {"from": previous, "to": "resolved"},
    )
    db.add(audit)
    record_project_audit_event(
        db,
        org_id=access.project.org_id,
        project_id=project_id,
        actor_user_id=user_id,
        event_type="gap_status_changed",
        metadata=_gap_audit_metadata(
            gap,
            project_name=access.project.name,
            gap_event=audit,
            changes={"status": {"from": previous, "to": "resolved"}},
        ),
    )
    _notify_gap_assignee_status_change(
        db,
        org_id=org_id,
        project_id=project_id,
        gap=gap,
        actor_user_id=user_id,
        previous_status=previous,
        next_status="resolved",
        event_id=audit.id,
    )
    await db.commit()
    return {"id": gap.id, "status": "resolved"}


@router.get("/{project_id}/{gap_id}/comments", response_model=GapCommentListResponse)
async def list_gap_comments(
    project_id: str,
    gap_id: str,
    comment_id: str | None = Query(default=None, max_length=255),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="viewer")
    await _require_gap(project_id, gap_id, db)

    comment_id = comment_id.strip() if comment_id else None
    filters = [GapComment.project_id == project_id, GapComment.gap_id == gap_id]
    if comment_id:
        filters.append(GapComment.id == comment_id)
    total_result = await db.execute(select(func.count(GapComment.id)).where(*filters))
    result = await db.execute(
        select(GapComment)
        .where(*filters)
        .order_by(GapComment.created_at.desc().nullslast())
        .offset(skip)
        .limit(limit)
    )
    comments = result.scalars().all()
    return {
        "comments": [_comment_response(comment) for comment in comments],
        "total": int(total_result.scalar() or 0),
    }


@router.post("/{project_id}/{gap_id}/comments", response_model=GapCommentOut)
async def add_gap_comment(
    project_id: str,
    gap_id: str,
    body: GapCommentCreate,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    access = await require_project_access(project_id, actor, db, minimum_role="contributor")
    gap = await _require_gap(project_id, gap_id, db)

    comment_body = body.body

    mention_metadata = await _resolve_comment_mentions(
        project_id,
        access.project.org_id,
        comment_body,
        db,
    )
    comment = GapComment(
        id=str(uuid.uuid4()),
        gap_id=gap.id,
        project_id=project_id,
        author_user_id=user_id,
        body=comment_body,
        event_type="comment",
        event_metadata=mention_metadata,
    )
    gap.last_activity_at = utc_now()
    db.add(comment)
    mentioned_user_ids = mention_metadata.get("mentioned_user_ids") or []
    record_project_audit_event(
        db,
        org_id=access.project.org_id,
        project_id=project_id,
        actor_user_id=user_id,
        event_type="gap_comment_added",
        metadata=_gap_audit_metadata(
            gap,
            project_name=access.project.name,
            gap_event=comment,
            mentioned_user_ids=mentioned_user_ids,
            unresolved_mentions=mention_metadata.get("unresolved_mentions") or [],
            ambiguous_mentions=mention_metadata.get("ambiguous_mentions") or [],
        ),
    )
    if mentioned_user_ids:
        add_notifications(
            db,
            org_id=org_id,
            project_id=project_id,
            user_ids=mentioned_user_ids,
            actor_user_id=user_id,
            notification_type="gap_mention",
            title=f"Mentioned in gap: {gap.topic}",
            body=comment_body,
            resource_type="gap",
            resource_id=gap.id,
            event_id=comment.id,
            metadata={
                "gap_id": gap.id,
                "comment_id": comment.id,
                "topic": gap.topic,
                "mentions": mention_metadata.get("mentions") or [],
            },
        )
    await db.commit()
    return _comment_response(comment)


@router.get("/{project_id}/stats", response_model=GapStatsResponse)
async def gap_stats(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    result = await db.execute(
        select(
            func.count().label("total"),
            func.sum(case((ContentGap.status == "open", 1), else_=0)).label("open"),
            func.sum(case((ContentGap.status == "acknowledged", 1), else_=0)).label("acknowledged"),
            func.sum(case((ContentGap.status == "resolved", 1), else_=0)).label("resolved"),
        ).where(ContentGap.project_id == project_id)
    )
    row = result.one()
    return {
        "total": row.total or 0,
        "open": row.open or 0,
        "acknowledged": row.acknowledged or 0,
        "resolved": row.resolved or 0,
    }
