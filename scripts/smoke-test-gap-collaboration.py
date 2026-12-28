#!/usr/bin/env python3
"""Smoke-test gap collaboration against a live Content Intelligence deployment.

The script creates temporary project roster entries for a commenter and a
mentioned user, adds a clearly labeled smoke comment to an existing gap, verifies
mention metadata, verifies the mentioned user's notification, then cleans up the
members it created. With --verify-assignment-notifications it also temporarily
assigns and acknowledges the gap to verify assignee notification workflows, then
restores the original gap status and assignee.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from typing import Any

import httpx


def _headers(api_key: str | None = None, bearer_token: str | None = None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if api_key:
        headers["X-API-Key"] = api_key
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    return headers


def _bearer_headers(token: str | None) -> dict[str, str]:
    return _headers(bearer_token=token)


def admin_headers(args: argparse.Namespace) -> dict[str, str]:
    return _headers(
        args.admin_api_key
        or os.getenv("CSIP_GAP_SMOKE_ADMIN_API_KEY")
        or os.getenv("CSIP_API_TOKEN"),
        args.admin_bearer_token or os.getenv("CSIP_GAP_SMOKE_ADMIN_BEARER_TOKEN"),
    )


def commenter_headers(args: argparse.Namespace) -> dict[str, str]:
    return _bearer_headers(args.commenter_bearer_token or os.getenv("CSIP_GAP_SMOKE_COMMENTER_BEARER_TOKEN"))


def mention_headers(args: argparse.Namespace) -> dict[str, str]:
    return _bearer_headers(args.mention_bearer_token or os.getenv("CSIP_GAP_SMOKE_MENTION_BEARER_TOKEN"))


def _json_body(response: httpx.Response) -> Any:
    if response.headers.get("content-type", "").startswith("application/json"):
        return response.json()
    return {}


def _short_body(response: httpx.Response) -> str:
    body = _json_body(response)
    if body:
        return json.dumps(body, sort_keys=True)[:700]
    return response.text[:700]


def _is_iso_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


async def checked_request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    expected: set[int],
    operation: str,
    **kwargs: Any,
) -> Any:
    response = await client.request(method, url, **kwargs)
    if response.status_code not in expected:
        raise RuntimeError(f"{operation} failed {response.status_code}: {_short_body(response)}")
    return _json_body(response)


async def check_ready(client: httpx.AsyncClient, base_url: str) -> None:
    for path in ("/health", "/health/ready"):
        response = await client.get(f"{base_url}{path}")
        response.raise_for_status()


def member_payload(
    *,
    user_id: str,
    role: str,
    email: str | None = None,
    display_name: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"user_id": user_id.strip(), "role": role}
    if email and email.strip():
        payload["email"] = email.strip()
    if display_name and display_name.strip():
        payload["display_name"] = display_name.strip()
    return payload


def find_member(members: list[dict[str, Any]], user_id: str) -> dict[str, Any] | None:
    return next((member for member in members if member.get("user_id") == user_id), None)


def restore_payload(member: dict[str, Any]) -> dict[str, Any]:
    return {
        "email": member.get("email"),
        "display_name": member.get("display_name"),
        "role": member.get("role"),
    }


def member_update_payload(existing: dict[str, Any], desired: dict[str, Any]) -> dict[str, Any]:
    update: dict[str, Any] = {}
    for field in ("email", "display_name", "role"):
        if field in desired and existing.get(field) != desired[field]:
            update[field] = desired[field]
    return update


async def list_project_members(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/projects/{args.project_id}/members",
        expected={200},
        operation="list project members",
        headers=headers,
    )
    if not isinstance(body, list):
        raise RuntimeError("project members response was not a list")
    return body


async def ensure_project_member(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    user_id: str,
    role: str,
    email: str | None,
    display_name: str | None,
) -> tuple[dict[str, Any], bool, dict[str, Any] | None]:
    desired = member_payload(user_id=user_id, role=role, email=email, display_name=display_name)
    response = await client.post(
        f"{args.base_url}/api/v1/projects/{args.project_id}/members",
        headers=headers,
        json=desired,
    )
    if response.status_code == 201:
        return _json_body(response), True, None
    if response.status_code != 409:
        raise RuntimeError(f"create {role} project member failed {response.status_code}: {_short_body(response)}")
    if not args.reuse_existing_members:
        raise RuntimeError(
            f"project member {user_id!r} already exists; pass --reuse-existing-members only for disposable smoke users"
        )

    members = await list_project_members(client, args, headers)
    existing = find_member(members, user_id)
    if not existing:
        raise RuntimeError(f"project member {user_id!r} conflicted but was not returned by list endpoint")
    existing_role = str(existing.get("role") or "").lower()
    if existing_role in {"admin", "owner"} and existing_role != role:
        raise RuntimeError(f"refusing to downgrade existing {existing_role} project member {user_id!r}")

    original = restore_payload(existing)
    update = member_update_payload(existing, desired)
    if not update:
        return existing, False, None

    member_id = existing.get("id")
    body = await checked_request(
        client,
        "PATCH",
        f"{args.base_url}/api/v1/projects/{args.project_id}/members/{member_id}",
        expected={200},
        operation=f"update existing {role} project member",
        headers=headers,
        json=update,
    )
    return body, False, {"id": member_id, **original}


async def delete_project_member(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    member_id: str,
) -> None:
    await checked_request(
        client,
        "DELETE",
        f"{args.base_url}/api/v1/projects/{args.project_id}/members/{member_id}",
        expected={204},
        operation=f"delete project member {member_id}",
        headers=headers,
    )


async def restore_project_member(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    snapshot: dict[str, Any],
) -> None:
    member_id = snapshot["id"]
    await checked_request(
        client,
        "PATCH",
        f"{args.base_url}/api/v1/projects/{args.project_id}/members/{member_id}",
        expected={200},
        operation=f"restore project member {member_id}",
        headers=headers,
        json=restore_payload(snapshot),
    )


async def list_gaps(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/gaps/{args.project_id}?limit=100",
        expected={200},
        operation="list gaps",
        headers=headers,
    )
    gaps = body.get("gaps") if isinstance(body, dict) else None
    if not isinstance(gaps, list):
        raise RuntimeError("gap list response did not include gaps")
    return gaps


def choose_gap(gaps: list[dict[str, Any]], requested_gap_id: str | None = None) -> dict[str, Any] | None:
    if requested_gap_id:
        return next((gap for gap in gaps if gap.get("id") == requested_gap_id), {"id": requested_gap_id})
    return next((gap for gap in gaps if gap.get("id")), None)


def build_comment_body(args: argparse.Namespace) -> str:
    if args.comment_body:
        return args.comment_body
    return (
        f"Content Intelligence gap collaboration smoke test {args.run_label}: "
        f"please review @{args.mention_user_id}"
    )


def mention_member_role(args: argparse.Namespace) -> str:
    return "contributor" if args.verify_assignment_notifications else "viewer"


async def add_gap_comment(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    gap_id: str,
    body: str,
) -> dict[str, Any]:
    return await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/gaps/{args.project_id}/{gap_id}/comments",
        expected={200},
        operation="add gap comment",
        headers=headers,
        json={"body": body},
    )


async def list_gap_comments(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    gap_id: str,
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/gaps/{args.project_id}/{gap_id}/comments",
        expected={200},
        operation="list gap comments",
        headers=headers,
    )
    comments = body.get("comments") if isinstance(body, dict) else None
    if not isinstance(comments, list):
        raise RuntimeError("gap comments response did not include comments")
    return comments


def validate_comment_response(
    comment: dict[str, Any],
    *,
    expected_body: str,
    gap_id: str,
    commenter_user_id: str,
    mention_user_id: str,
) -> list[str]:
    errors: list[str] = []
    if comment.get("gap_id") != gap_id:
        errors.append(f"comment gap_id expected {gap_id!r}, got {comment.get('gap_id')!r}")
    if comment.get("body") != expected_body:
        errors.append("comment body did not round-trip")
    if comment.get("event_type") != "comment":
        errors.append(f"comment event_type expected 'comment', got {comment.get('event_type')!r}")
    if comment.get("actor_user_id") != commenter_user_id:
        errors.append("comment actor_user_id did not match commenter user")
    if not _is_iso_timestamp(comment.get("created_at")):
        errors.append("comment did not expose a valid created_at timestamp")
    mentioned_user_ids = comment.get("mentioned_user_ids") or []
    if mention_user_id not in mentioned_user_ids:
        errors.append(f"comment did not mention user {mention_user_id!r}")
    mentions = comment.get("mentions") or []
    if not any(mention.get("user_id") == mention_user_id for mention in mentions):
        errors.append(f"comment mentions payload is missing user {mention_user_id!r}")
    return errors


def find_gap_mention_notification(
    notifications: list[dict[str, Any]],
    *,
    gap_id: str,
    comment_id: str,
    mention_user_id: str,
) -> dict[str, Any] | None:
    for notification in notifications:
        if (
            notification.get("notification_type") == "gap_mention"
            and notification.get("user_id") == mention_user_id
            and notification.get("resource_type") == "gap"
            and notification.get("resource_id") == gap_id
            and notification.get("event_id") == comment_id
        ):
            return notification
    return None


def find_gap_notification(
    notifications: list[dict[str, Any]],
    *,
    notification_type: str,
    gap_id: str,
    user_id: str,
    exclude_ids: set[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    excluded = exclude_ids or set()
    for notification in notifications:
        notification_id = str(notification.get("id") or "")
        notification_metadata = notification.get("notification_metadata") or {}
        if (
            notification_id not in excluded
            and notification.get("notification_type") == notification_type
            and notification.get("user_id") == user_id
            and notification.get("resource_type") == "gap"
            and notification.get("resource_id") == gap_id
            and all(notification_metadata.get(key) == value for key, value in (metadata or {}).items())
        ):
            return notification
    return None


def _notification_metadata(notification: dict[str, Any]) -> dict[str, Any]:
    metadata = notification.get("notification_metadata") or {}
    return metadata if isinstance(metadata, dict) else {}


def validate_gap_notification_base(
    notification: dict[str, Any],
    *,
    notification_type: str,
    project_id: str,
    gap_id: str,
    user_id: str,
    expected_actor_user_id: str | None,
    event_id: str | None,
) -> list[str]:
    errors: list[str] = []
    if notification.get("project_id") != project_id:
        errors.append(f"{notification_type} notification project_id did not match the smoke project")
    if notification.get("notification_type") != notification_type:
        errors.append(
            f"notification_type expected {notification_type!r}, got {notification.get('notification_type')!r}"
        )
    if notification.get("user_id") != user_id:
        errors.append(f"{notification_type} notification user_id did not match the expected recipient")
    actor_user_id = notification.get("actor_user_id")
    if expected_actor_user_id and actor_user_id != expected_actor_user_id:
        errors.append(f"{notification_type} notification actor_user_id did not match the expected actor")
    elif not actor_user_id:
        errors.append(f"{notification_type} notification did not expose actor_user_id")
    elif actor_user_id == user_id:
        errors.append(f"{notification_type} notification actor_user_id matched the recipient user")
    if notification.get("resource_type") != "gap":
        errors.append(f"{notification_type} notification resource_type expected 'gap'")
    if notification.get("resource_id") != gap_id:
        errors.append(f"{notification_type} notification resource_id did not match the smoke gap")
    if event_id and notification.get("event_id") != event_id:
        errors.append(f"{notification_type} notification event_id did not match the triggering event")
    elif not notification.get("event_id"):
        errors.append(f"{notification_type} notification did not expose event_id")
    if not _is_iso_timestamp(notification.get("created_at")):
        errors.append(f"{notification_type} notification did not expose a valid created_at timestamp")
    metadata = _notification_metadata(notification)
    if metadata.get("gap_id") != gap_id:
        errors.append(f"{notification_type} notification metadata did not include the smoke gap_id")
    if event_id and metadata.get("comment_id") != event_id:
        errors.append(f"{notification_type} notification metadata comment_id did not match the triggering event")
    return errors


def validate_gap_mention_notification(
    notification: dict[str, Any],
    *,
    project_id: str,
    gap_id: str,
    comment_id: str,
    commenter_user_id: str,
    mention_user_id: str,
) -> list[str]:
    errors = validate_gap_notification_base(
        notification,
        notification_type="gap_mention",
        project_id=project_id,
        gap_id=gap_id,
        user_id=mention_user_id,
        expected_actor_user_id=commenter_user_id,
        event_id=comment_id,
    )
    mentions = _notification_metadata(notification).get("mentions") or []
    if not any(isinstance(mention, dict) and mention.get("user_id") == mention_user_id for mention in mentions):
        errors.append("gap_mention notification metadata did not include the mentioned user")
    return errors


def validate_gap_assignment_notification(
    notification: dict[str, Any],
    *,
    project_id: str,
    gap_id: str,
    mention_user_id: str,
) -> list[str]:
    errors = validate_gap_notification_base(
        notification,
        notification_type="gap_assigned",
        project_id=project_id,
        gap_id=gap_id,
        user_id=mention_user_id,
        expected_actor_user_id=None,
        event_id=None,
    )
    metadata = _notification_metadata(notification)
    if metadata.get("assigned_to_user_id") != mention_user_id:
        errors.append("gap_assigned notification metadata did not include the assigned user")
    if metadata.get("comment_id") != notification.get("event_id"):
        errors.append("gap_assigned notification metadata comment_id did not match event_id")
    if "previous_assignee_user_id" not in metadata:
        errors.append("gap_assigned notification metadata did not include previous_assignee_user_id")
    return errors


def validate_gap_status_notification(
    notification: dict[str, Any],
    *,
    project_id: str,
    gap_id: str,
    commenter_user_id: str,
    mention_user_id: str,
    target_status: str,
) -> list[str]:
    errors = validate_gap_notification_base(
        notification,
        notification_type="gap_status_changed",
        project_id=project_id,
        gap_id=gap_id,
        user_id=mention_user_id,
        expected_actor_user_id=commenter_user_id,
        event_id=None,
    )
    metadata = _notification_metadata(notification)
    if metadata.get("assigned_to_user_id") != mention_user_id:
        errors.append("gap_status_changed notification metadata did not include the assigned user")
    if metadata.get("to") != target_status:
        errors.append(f"gap_status_changed notification metadata did not include to={target_status!r}")
    if metadata.get("comment_id") != notification.get("event_id"):
        errors.append("gap_status_changed notification metadata comment_id did not match event_id")
    return errors


async def list_notifications(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/notifications?project_id={args.project_id}&include_read=true&limit=100",
        expected={200},
        operation="list mentioned user's notifications",
        headers=headers,
    )
    notifications = body.get("notifications") if isinstance(body, dict) else None
    if not isinstance(notifications, list):
        raise RuntimeError("notifications response did not include notifications")
    return notifications


async def list_project_audit_events(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    event_type: str,
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/admin/audit-events",
        expected={200},
        operation=f"list {event_type} audit events",
        headers=headers,
        params={
            "project_id": args.project_id,
            "event_type": event_type,
            "limit": args.audit_event_limit,
        },
    )
    events = body.get("events") if isinstance(body, dict) else None
    if not isinstance(events, list):
        raise RuntimeError("audit events response did not include events")
    return events


def _audit_metadata(event: dict[str, Any]) -> dict[str, Any]:
    metadata = event.get("event_metadata") or {}
    return metadata if isinstance(metadata, dict) else {}


def _metadata_change_to(metadata: dict[str, Any], field: str, expected: Any) -> bool:
    changes = metadata.get("changes") or {}
    field_change = changes.get(field) or {}
    return isinstance(field_change, dict) and field_change.get("to") == expected


def _matches_base_gap_audit_event(
    event: dict[str, Any],
    *,
    project_id: str,
    gap_id: str,
    event_type: str,
    actor_user_id: str | None = None,
    gap_event_id: str | None = None,
    gap_event_type: str | None = None,
) -> bool:
    metadata = _audit_metadata(event)
    if event.get("project_id") != project_id:
        return False
    if event.get("event_type") != event_type:
        return False
    if actor_user_id is not None and event.get("actor_user_id") != actor_user_id:
        return False
    if metadata.get("gap_id") != gap_id:
        return False
    if gap_event_id is not None and metadata.get("gap_event_id") != gap_event_id:
        return False
    if gap_event_type is not None and metadata.get("gap_event_type") != gap_event_type:
        return False
    return True


def _validate_gap_audit_event_record(
    event: dict[str, Any],
    *,
    label: str,
    expected_actor_user_id: str | None = None,
    disallowed_actor_user_id: str | None = None,
) -> list[str]:
    errors: list[str] = []
    actor_user_id = event.get("actor_user_id")
    if expected_actor_user_id and actor_user_id != expected_actor_user_id:
        errors.append(f"{label} audit event actor_user_id did not match the expected actor")
    elif not actor_user_id:
        errors.append(f"{label} audit event did not expose actor_user_id")
    elif disallowed_actor_user_id and actor_user_id == disallowed_actor_user_id:
        errors.append(f"{label} audit event actor_user_id matched the recipient user")
    if not _is_iso_timestamp(event.get("created_at")):
        errors.append(f"{label} audit event did not expose a valid created_at timestamp")
    return errors


def validate_gap_audit_events(
    *,
    comment_events: list[dict[str, Any]],
    update_events: list[dict[str, Any]],
    status_events: list[dict[str, Any]],
    project_id: str,
    gap_id: str,
    comment_id: str,
    commenter_user_id: str,
    mention_user_id: str,
    verify_assignment_notifications: bool,
    assignment_event_id: str | None = None,
    status_event_id: str | None = None,
) -> list[str]:
    errors: list[str] = []
    comment_event = next(
        (
            event
            for event in comment_events
            if _matches_base_gap_audit_event(
                event,
                project_id=project_id,
                gap_id=gap_id,
                event_type="gap_comment_added",
                actor_user_id=commenter_user_id,
                gap_event_id=comment_id,
                gap_event_type="comment",
            )
        ),
        None,
    )
    if not comment_event:
        errors.append("admin audit log is missing the gap_comment_added event for the smoke comment")
    else:
        errors.extend(
            _validate_gap_audit_event_record(
                comment_event,
                label="gap_comment_added",
                expected_actor_user_id=commenter_user_id,
            )
        )
        mentioned_user_ids = _audit_metadata(comment_event).get("mentioned_user_ids") or []
        if mention_user_id not in mentioned_user_ids:
            errors.append("gap_comment_added audit event did not include the mentioned user")

    if verify_assignment_notifications:
        assignment_event = next(
            (
                event
                for event in update_events
                if _matches_base_gap_audit_event(
                    event,
                    project_id=project_id,
                    gap_id=gap_id,
                    event_type="gap_updated",
                    gap_event_id=assignment_event_id,
                    gap_event_type="update",
                )
                and _metadata_change_to(_audit_metadata(event), "assigned_to_user_id", mention_user_id)
            ),
            None,
        )
        if not assignment_event:
            if assignment_event_id:
                errors.append("admin audit log is missing the gap_updated event linked to the assignment notification")
            else:
                errors.append("admin audit log is missing the gap_updated assignee change for the smoke assignment")
        else:
            errors.extend(
                _validate_gap_audit_event_record(
                    assignment_event,
                    label="gap_updated",
                    disallowed_actor_user_id=mention_user_id,
                )
            )

        status_event = next(
            (
                event
                for event in status_events
                if _matches_base_gap_audit_event(
                    event,
                    project_id=project_id,
                    gap_id=gap_id,
                    event_type="gap_status_changed",
                    actor_user_id=commenter_user_id,
                    gap_event_id=status_event_id,
                    gap_event_type="status_change",
                )
                and _metadata_change_to(_audit_metadata(event), "status", "acknowledged")
            ),
            None,
        )
        if not status_event:
            if status_event_id:
                errors.append("admin audit log is missing the gap_status_changed event linked to the status notification")
            else:
                errors.append("admin audit log is missing the gap_status_changed event for the smoke acknowledgement")
        else:
            errors.extend(
                _validate_gap_audit_event_record(
                    status_event,
                    label="gap_status_changed",
                    expected_actor_user_id=commenter_user_id,
                )
            )

    return errors


async def wait_for_gap_mention_notification(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    gap_id: str,
    comment_id: str,
) -> dict[str, Any] | None:
    deadline = time.monotonic() + args.notification_wait_seconds
    while True:
        notifications = await list_notifications(client, args, headers)
        match = find_gap_mention_notification(
            notifications,
            gap_id=gap_id,
            comment_id=comment_id,
            mention_user_id=args.mention_user_id,
        )
        if match or time.monotonic() >= deadline:
            return match
        await asyncio.sleep(args.notification_poll_interval_seconds)


async def wait_for_gap_notification(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    notification_type: str,
    gap_id: str,
    user_id: str,
    exclude_ids: set[str],
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    deadline = time.monotonic() + args.notification_wait_seconds
    while True:
        notifications = await list_notifications(client, args, headers)
        match = find_gap_notification(
            notifications,
            notification_type=notification_type,
            gap_id=gap_id,
            user_id=user_id,
            exclude_ids=exclude_ids,
            metadata=metadata,
        )
        if match or time.monotonic() >= deadline:
            return match
        await asyncio.sleep(args.notification_poll_interval_seconds)


async def mark_notification_read(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    notification_id: str,
) -> None:
    await checked_request(
        client,
        "PATCH",
        f"{args.base_url}/api/v1/notifications/{notification_id}/read",
        expected={200},
        operation="mark smoke notification read",
        headers=headers,
    )


async def update_gap(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    gap_id: str,
    payload: dict[str, Any],
    operation: str,
) -> dict[str, Any]:
    body = await checked_request(
        client,
        "PATCH",
        f"{args.base_url}/api/v1/gaps/{args.project_id}/{gap_id}",
        expected={200},
        operation=operation,
        headers=headers,
        json=payload,
    )
    if not isinstance(body, dict):
        raise RuntimeError(f"{operation} response was not an object")
    return body


async def acknowledge_gap(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    gap_id: str,
) -> dict[str, Any]:
    body = await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/gaps/{args.project_id}/{gap_id}/acknowledge",
        expected={200},
        operation="acknowledge assigned gap",
        headers=headers,
    )
    if not isinstance(body, dict):
        raise RuntimeError("acknowledge gap response was not an object")
    return body


async def cleanup_members(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    created_member_ids: list[str],
    restore_snapshots: list[dict[str, Any]],
) -> list[str]:
    errors: list[str] = []
    if args.keep_members:
        return errors

    for snapshot in reversed(restore_snapshots):
        try:
            await restore_project_member(client, args, headers, snapshot)
            print(f"restored_member_id={snapshot['id']}")
        except Exception as exc:  # noqa: BLE001 - best-effort smoke cleanup must continue.
            errors.append(f"restore project member {snapshot.get('id')} failed: {exc}")

    for member_id in reversed(created_member_ids):
        try:
            await delete_project_member(client, args, headers, member_id)
            print(f"deleted_member_id={member_id}")
        except Exception as exc:  # noqa: BLE001 - best-effort smoke cleanup must continue.
            errors.append(f"delete project member {member_id} failed: {exc}")
    return errors


async def restore_gap_state(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    gap_id: str,
    original_status: str | None,
    original_assignee_user_id: str | None,
) -> list[str]:
    if not args.verify_assignment_notifications:
        return []
    payload = {
        "status": original_status or "open",
        "assigned_to_user_id": original_assignee_user_id,
    }
    try:
        await update_gap(
            client,
            args,
            headers,
            gap_id=gap_id,
            payload=payload,
            operation="restore original gap state",
        )
        print(f"restored_gap_id={gap_id}")
        return []
    except Exception as exc:  # noqa: BLE001 - best-effort smoke cleanup must continue.
        return [f"restore gap {gap_id} state failed: {exc}"]


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    admin = admin_headers(args)
    commenter = commenter_headers(args)
    mention = mention_headers(args)
    if not admin:
        print("Admin auth missing. Pass --admin-bearer-token or --admin-api-key.", file=sys.stderr)
        return 2
    if not commenter:
        print("Commenter Clerk session missing. Pass --commenter-bearer-token.", file=sys.stderr)
        return 2
    if not mention:
        print("Mentioned-user Clerk session missing. Pass --mention-bearer-token.", file=sys.stderr)
        return 2
    if commenter.get("Authorization") == mention.get("Authorization"):
        print("Commenter and mentioned-user bearer tokens must be different Clerk sessions.", file=sys.stderr)
        return 2

    created_member_ids: list[str] = []
    restore_snapshots: list[dict[str, Any]] = []
    cleanup_errors: list[str] = []
    errors: list[str] = []
    selected_gap_id: str | None = None
    original_gap_status: str | None = None
    original_gap_assignee_user_id: str | None = None
    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            if not args.skip_ready:
                await check_ready(client, args.base_url)

            await checked_request(
                client,
                "GET",
                f"{args.base_url}/api/v1/projects/{args.project_id}",
                expected={200},
                operation="admin get project",
                headers=admin,
            )

            commenter_member, commenter_created, commenter_snapshot = await ensure_project_member(
                client,
                args,
                admin,
                user_id=args.commenter_user_id,
                role="contributor",
                email=args.commenter_email,
                display_name=args.commenter_display_name or f"Content Intelligence smoke commenter {args.run_label}",
            )
            if commenter_created:
                created_member_ids.append(commenter_member["id"])
            if commenter_snapshot:
                restore_snapshots.append(commenter_snapshot)
            print(f"commenter_member_id={commenter_member.get('id')} created={commenter_created}")

            mention_member, mention_created, mention_snapshot = await ensure_project_member(
                client,
                args,
                admin,
                user_id=args.mention_user_id,
                role=mention_member_role(args),
                email=args.mention_email,
                display_name=args.mention_display_name or f"Content Intelligence smoke mentioned user {args.run_label}",
            )
            if mention_created:
                created_member_ids.append(mention_member["id"])
            if mention_snapshot:
                restore_snapshots.append(mention_snapshot)
            print(f"mention_member_id={mention_member.get('id')} created={mention_created}")

            gap = choose_gap(await list_gaps(client, args, commenter), args.gap_id)
            if not gap:
                raise RuntimeError("no gaps found; pass --gap-id or run gap analysis before this smoke test")
            gap_id = str(gap["id"])
            selected_gap_id = gap_id
            original_gap_status = gap.get("status")
            original_gap_assignee_user_id = gap.get("assigned_to_user_id")
            print(f"gap_id={gap_id} gap_topic={gap.get('topic')!r}")

            comment_body = build_comment_body(args)
            comment = await add_gap_comment(client, args, commenter, gap_id=gap_id, body=comment_body)
            comment_id = comment.get("id")
            if not comment_id:
                raise RuntimeError(f"comment response did not include id: {json.dumps(comment)[:700]}")
            print(f"comment_id={comment_id}")
            assignment_event_id: str | None = None
            status_event_id: str | None = None
            errors.extend(
                validate_comment_response(
                    comment,
                    expected_body=comment_body,
                    gap_id=gap_id,
                    commenter_user_id=args.commenter_user_id,
                    mention_user_id=args.mention_user_id,
                )
            )

            comments = await list_gap_comments(client, args, commenter, gap_id=gap_id)
            if not any(item.get("id") == comment_id for item in comments):
                errors.append("created comment was not returned by the comment list endpoint")

            notification = await wait_for_gap_mention_notification(
                client,
                args,
                mention,
                gap_id=gap_id,
                comment_id=comment_id,
            )
            if not notification:
                errors.append("mentioned user did not receive a matching gap_mention notification")
            else:
                print(f"notification_id={notification.get('id')}")
                errors.extend(
                    validate_gap_mention_notification(
                        notification,
                        project_id=args.project_id,
                        gap_id=gap_id,
                        comment_id=str(comment_id),
                        commenter_user_id=args.commenter_user_id,
                        mention_user_id=args.mention_user_id,
                    )
                )
                if not args.keep_notification_unread:
                    await mark_notification_read(client, args, mention, notification["id"])
                    print(f"notification_read_id={notification.get('id')}")

            if args.verify_assignment_notifications:
                if original_gap_assignee_user_id == args.mention_user_id:
                    await update_gap(
                        client,
                        args,
                        admin,
                        gap_id=gap_id,
                        payload={"assigned_to_user_id": None},
                        operation="prepare smoke gap reassignment",
                    )
                baseline_notifications = await list_notifications(client, args, mention)
                baseline_ids = {
                    str(item.get("id"))
                    for item in baseline_notifications
                    if item.get("id")
                }
                await update_gap(
                    client,
                    args,
                    admin,
                    gap_id=gap_id,
                    payload={"assigned_to_user_id": args.mention_user_id},
                    operation="assign smoke gap",
                )
                assignment_notification = await wait_for_gap_notification(
                    client,
                    args,
                    mention,
                    notification_type="gap_assigned",
                    gap_id=gap_id,
                    user_id=args.mention_user_id,
                    exclude_ids=baseline_ids,
                    metadata={"assigned_to_user_id": args.mention_user_id},
                )
                if not assignment_notification:
                    errors.append("assigned user did not receive a fresh gap_assigned notification")
                else:
                    print(f"assignment_notification_id={assignment_notification.get('id')}")
                    assignment_event_id = str(assignment_notification.get("event_id") or "") or None
                    errors.extend(
                        validate_gap_assignment_notification(
                            assignment_notification,
                            project_id=args.project_id,
                            gap_id=gap_id,
                            mention_user_id=args.mention_user_id,
                        )
                    )
                    if not args.keep_notification_unread:
                        await mark_notification_read(client, args, mention, assignment_notification["id"])
                        print(f"assignment_notification_read_id={assignment_notification.get('id')}")

                status_baseline_ids = {
                    str(item.get("id"))
                    for item in await list_notifications(client, args, mention)
                    if item.get("id")
                }
                await acknowledge_gap(client, args, commenter, gap_id=gap_id)
                status_notification = await wait_for_gap_notification(
                    client,
                    args,
                    mention,
                    notification_type="gap_status_changed",
                    gap_id=gap_id,
                    user_id=args.mention_user_id,
                    exclude_ids=status_baseline_ids,
                    metadata={"to": "acknowledged"},
                )
                if not status_notification:
                    errors.append("assigned user did not receive a fresh gap_status_changed notification")
                else:
                    print(f"status_notification_id={status_notification.get('id')}")
                    status_event_id = str(status_notification.get("event_id") or "") or None
                    errors.extend(
                        validate_gap_status_notification(
                            status_notification,
                            project_id=args.project_id,
                            gap_id=gap_id,
                            commenter_user_id=args.commenter_user_id,
                            mention_user_id=args.mention_user_id,
                            target_status="acknowledged",
                        )
                    )
                    if not args.keep_notification_unread:
                        await mark_notification_read(client, args, mention, status_notification["id"])
                        print(f"status_notification_read_id={status_notification.get('id')}")

            if not args.skip_audit_event_check:
                comment_audit_events = await list_project_audit_events(
                    client,
                    args,
                    admin,
                    event_type="gap_comment_added",
                )
                update_audit_events = (
                    await list_project_audit_events(client, args, admin, event_type="gap_updated")
                    if args.verify_assignment_notifications
                    else []
                )
                status_audit_events = (
                    await list_project_audit_events(client, args, admin, event_type="gap_status_changed")
                    if args.verify_assignment_notifications
                    else []
                )
                errors.extend(
                    validate_gap_audit_events(
                        comment_events=comment_audit_events,
                        update_events=update_audit_events,
                        status_events=status_audit_events,
                        project_id=args.project_id,
                        gap_id=gap_id,
                        comment_id=str(comment_id),
                        commenter_user_id=args.commenter_user_id,
                        mention_user_id=args.mention_user_id,
                        verify_assignment_notifications=args.verify_assignment_notifications,
                        assignment_event_id=assignment_event_id,
                        status_event_id=status_event_id,
                    )
                )
        finally:
            if selected_gap_id:
                cleanup_errors.extend(
                    await restore_gap_state(
                        client,
                        args,
                        admin,
                        gap_id=selected_gap_id,
                        original_status=original_gap_status,
                        original_assignee_user_id=original_gap_assignee_user_id,
                    )
                )
            cleanup_errors.extend(
                await cleanup_members(
                    client,
                    args,
                    admin,
                    created_member_ids=created_member_ids,
                    restore_snapshots=restore_snapshots,
                )
            )

    errors.extend(cleanup_errors)
    if errors:
        print("gap collaboration smoke test failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    if args.keep_members and created_member_ids:
        print("created project members were kept for manual review: " + ", ".join(created_member_ids))
    print("gap collaboration smoke test passed")
    return 0


def parse_args() -> argparse.Namespace:
    default_run_label = str(int(time.time()))
    parser = argparse.ArgumentParser(description="Smoke-test Content Intelligence gap collaboration with real Clerk sessions.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_GAP_SMOKE_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--gap-id", default=None)
    parser.add_argument("--admin-api-key", default=None)
    parser.add_argument("--admin-bearer-token", default=None)
    parser.add_argument("--commenter-user-id", required=True)
    parser.add_argument("--commenter-bearer-token", default=None)
    parser.add_argument("--commenter-email", default=None)
    parser.add_argument("--commenter-display-name", default=None)
    parser.add_argument("--mention-user-id", required=True)
    parser.add_argument("--mention-bearer-token", default=None)
    parser.add_argument("--mention-email", default=None)
    parser.add_argument("--mention-display-name", default=None)
    parser.add_argument("--comment-body", default=None)
    parser.add_argument("--run-label", default=default_run_label)
    parser.add_argument("--timeout-seconds", type=float, default=30)
    parser.add_argument("--notification-wait-seconds", type=float, default=5)
    parser.add_argument("--notification-poll-interval-seconds", type=float, default=0.5)
    parser.add_argument("--audit-event-limit", type=int, default=25)
    parser.add_argument(
        "--skip-audit-event-check",
        action="store_true",
        help="Do not verify the durable org audit events created by gap collaboration actions.",
    )
    parser.add_argument("--skip-ready", action="store_true")
    parser.add_argument(
        "--reuse-existing-members",
        action="store_true",
        help="Patch existing disposable commenter/mentioned test members instead of failing on conflict.",
    )
    parser.add_argument(
        "--keep-members",
        action="store_true",
        help="Do not remove project members created by this run.",
    )
    parser.add_argument("--keep-notification-unread", action="store_true")
    parser.add_argument(
        "--verify-assignment-notifications",
        action="store_true",
        help=(
            "Temporarily assign and acknowledge the selected gap to verify "
            "assignee notifications, then restore state."
        ),
    )
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    if args.notification_wait_seconds <= 0:
        parser.error("--notification-wait-seconds must be greater than zero")
    if args.notification_poll_interval_seconds <= 0:
        parser.error("--notification-poll-interval-seconds must be greater than zero")
    if args.audit_event_limit <= 0 or args.audit_event_limit > 200:
        parser.error("--audit-event-limit must be between 1 and 200")
    if args.commenter_user_id == args.mention_user_id:
        parser.error("--commenter-user-id and --mention-user-id must be different users")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
