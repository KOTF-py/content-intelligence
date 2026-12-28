#!/usr/bin/env python3
"""Smoke-test strategy recommendation review evidence against a live Content Intelligence deployment."""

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


RECOMMENDATION_STATUSES = ("proposed", "accepted", "in_progress", "completed", "dismissed")


def _headers(api_key: str | None = None, bearer_token: str | None = None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if api_key:
        headers["X-API-Key"] = api_key
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    return headers


def reviewer_headers(args: argparse.Namespace) -> dict[str, str]:
    bearer = args.reviewer_bearer_token or os.getenv("CSIP_STRATEGY_REVIEW_SMOKE_REVIEWER_BEARER_TOKEN")
    api_key = args.reviewer_api_key or os.getenv("CSIP_STRATEGY_REVIEW_SMOKE_REVIEWER_API_KEY")
    if not bearer:
        api_key = api_key or os.getenv("CSIP_API_TOKEN")
    return _headers(api_key=None if bearer else api_key, bearer_token=bearer)


def admin_headers(args: argparse.Namespace) -> dict[str, str]:
    return _headers(
        args.admin_api_key
        or os.getenv("CSIP_STRATEGY_REVIEW_SMOKE_ADMIN_API_KEY")
        or os.getenv("CSIP_API_TOKEN"),
        args.admin_bearer_token or os.getenv("CSIP_STRATEGY_REVIEW_SMOKE_ADMIN_BEARER_TOKEN"),
    )


def initiator_headers(args: argparse.Namespace) -> dict[str, str]:
    return _headers(
        bearer_token=args.initiator_bearer_token
        or os.getenv("CSIP_STRATEGY_REVIEW_SMOKE_INITIATOR_BEARER_TOKEN")
    )


def _json_body(response: httpx.Response) -> Any:
    if response.headers.get("content-type", "").startswith("application/json"):
        return response.json()
    return {}


def _short_body(response: httpx.Response) -> str:
    body = _json_body(response)
    if body:
        return json.dumps(body, sort_keys=True)[:700]
    return response.text[:700]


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


def _is_iso_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def build_comment_body(args: argparse.Namespace) -> str:
    if args.comment_body:
        return args.comment_body
    return f"Content Intelligence strategy review smoke test {args.run_label}: reviewer note"


def build_status_note(args: argparse.Namespace, *, original_status: str, target_status: str) -> str:
    if args.status_note:
        return args.status_note
    return f"Content Intelligence strategy review smoke test {args.run_label}: {original_status} -> {target_status}"


def choose_target_status(original_status: str, preferred: str) -> str:
    original = original_status if original_status in RECOMMENDATION_STATUSES else "proposed"
    if preferred != original:
        return preferred
    for status in ("accepted", "in_progress", "completed", "dismissed", "proposed"):
        if status != original:
            return status
    return preferred


async def list_recommendations(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    params: dict[str, str] = {}
    if args.strategy_run_id:
        params["strategy_run_id"] = args.strategy_run_id
    else:
        params["scope"] = "latest"
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/strategy/{args.project_id}/recommendations",
        expected={200},
        operation="list strategy recommendations",
        headers=headers,
        params=params,
    )
    if not isinstance(body, list):
        raise RuntimeError("recommendations response was not a list")
    return body


def choose_recommendation(
    recommendations: list[dict[str, Any]],
    requested_recommendation_id: str | None = None,
) -> dict[str, Any] | None:
    if requested_recommendation_id:
        return next(
            (rec for rec in recommendations if rec.get("id") == requested_recommendation_id),
            {"id": requested_recommendation_id},
        )
    return next((rec for rec in recommendations if rec.get("id")), None)


async def list_strategy_runs(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/strategy/{args.project_id}/runs",
        expected={200},
        operation="list strategy runs",
        headers=headers,
        params={"limit": args.strategy_run_limit},
    )
    if not isinstance(body, list):
        raise RuntimeError("strategy runs response was not a list")
    return body


async def add_review_comment(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    recommendation_id: str,
    body: str,
) -> dict[str, Any]:
    response = await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/strategy/{args.project_id}/recommendations/{recommendation_id}/comments",
        expected={200},
        operation="add strategy recommendation review comment",
        headers=headers,
        json={"body": body},
    )
    if not isinstance(response, dict):
        raise RuntimeError("review comment response was not an object")
    return response


async def update_recommendation_status(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    recommendation_id: str,
    status: str,
    note: str,
    operation: str,
) -> dict[str, Any]:
    response = await checked_request(
        client,
        "PATCH",
        f"{args.base_url}/api/v1/strategy/{args.project_id}/recommendations/{recommendation_id}",
        expected={200},
        operation=operation,
        headers=headers,
        params={"status": status, "note": note},
    )
    if not isinstance(response, dict):
        raise RuntimeError(f"{operation} response was not an object")
    return response


async def list_recommendation_events(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    recommendation_id: str,
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/strategy/{args.project_id}/recommendations/{recommendation_id}/events",
        expected={200},
        operation="list recommendation review events",
        headers=headers,
        params={"limit": args.event_limit},
    )
    events = body.get("events") if isinstance(body, dict) else None
    if not isinstance(events, list):
        raise RuntimeError("recommendation events response did not include events")
    return events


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


async def list_notifications(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/notifications",
        expected={200},
        operation="list strategy run initiator notifications",
        headers=headers,
        params={"project_id": args.project_id, "include_read": "true", "limit": 100},
    )
    notifications = body.get("notifications") if isinstance(body, dict) else None
    if not isinstance(notifications, list):
        raise RuntimeError("notifications response did not include notifications")
    return notifications


def find_review_notification(
    notifications: list[dict[str, Any]],
    *,
    notification_type: str,
    user_id: str,
    recommendation_id: str,
    event_id: str,
    exclude_ids: set[str],
) -> dict[str, Any] | None:
    for notification in notifications:
        metadata = notification.get("notification_metadata") or {}
        notification_id = str(notification.get("id") or "")
        if (
            notification_id not in exclude_ids
            and notification.get("notification_type") == notification_type
            and notification.get("user_id") == user_id
            and notification.get("resource_type") == "strategy_recommendation"
            and notification.get("resource_id") == recommendation_id
            and notification.get("event_id") == event_id
            and metadata.get("recommendation_id") == recommendation_id
        ):
            return notification
    return None


async def wait_for_review_notification(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    notification_type: str,
    user_id: str,
    recommendation_id: str,
    event_id: str,
    exclude_ids: set[str],
) -> dict[str, Any] | None:
    deadline = time.monotonic() + args.notification_wait_seconds
    while True:
        notifications = await list_notifications(client, args, headers)
        match = find_review_notification(
            notifications,
            notification_type=notification_type,
            user_id=user_id,
            recommendation_id=recommendation_id,
            event_id=event_id,
            exclude_ids=exclude_ids,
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
        operation="mark strategy review smoke notification read",
        headers=headers,
    )


def validate_comment_event(
    event: dict[str, Any],
    *,
    recommendation_id: str,
    expected_body: str,
    expected_actor_user_id: str | None,
) -> list[str]:
    errors: list[str] = []
    if event.get("recommendation_id") != recommendation_id:
        errors.append("comment event recommendation_id did not match")
    if event.get("event_type") != "comment":
        errors.append(f"comment event_type expected 'comment', got {event.get('event_type')!r}")
    if event.get("body") != expected_body:
        errors.append("comment body did not round-trip")
    actor_user_id = event.get("actor_user_id")
    if expected_actor_user_id and actor_user_id != expected_actor_user_id:
        errors.append("comment actor_user_id did not match expected reviewer")
    elif not actor_user_id:
        errors.append("comment event did not expose actor_user_id")
    if not _is_iso_timestamp(event.get("created_at")):
        errors.append("comment event did not expose a valid created_at timestamp")
    return errors


def validate_status_response(
    response: dict[str, Any],
    *,
    recommendation_id: str,
    target_status: str,
    expected_actor_user_id: str | None,
) -> list[str]:
    errors: list[str] = []
    if response.get("id") != recommendation_id:
        errors.append("status response recommendation id did not match")
    if response.get("status") != target_status:
        errors.append(f"status response expected {target_status!r}, got {response.get('status')!r}")
    actor_user_id = response.get("status_updated_by_user_id")
    if expected_actor_user_id and actor_user_id != expected_actor_user_id:
        errors.append("status_updated_by_user_id did not match expected reviewer")
    elif not actor_user_id:
        errors.append("status response did not expose status_updated_by_user_id")
    if not _is_iso_timestamp(response.get("status_updated_at")):
        errors.append("status response did not expose a valid status_updated_at timestamp")
    return errors


def find_status_event(
    events: list[dict[str, Any]],
    *,
    recommendation_id: str,
    target_status: str,
    note: str,
) -> dict[str, Any] | None:
    for event in events:
        metadata = event.get("event_metadata") or {}
        if (
            event.get("recommendation_id") == recommendation_id
            and event.get("event_type") == "status_change"
            and event.get("body") == note
            and metadata.get("to") == target_status
        ):
            return event
    return None


def validate_status_event(
    event: dict[str, Any] | None,
    *,
    expected_actor_user_id: str | None,
    original_status: str,
    target_status: str,
) -> list[str]:
    if not event:
        return ["recommendation review history is missing the status_change event"]
    errors: list[str] = []
    metadata = event.get("event_metadata") or {}
    if metadata.get("from") != original_status or metadata.get("to") != target_status:
        errors.append("status_change event metadata did not preserve previous/current status")
    actor_user_id = event.get("actor_user_id")
    if expected_actor_user_id and actor_user_id != expected_actor_user_id:
        errors.append("status_change actor_user_id did not match expected reviewer")
    elif not actor_user_id:
        errors.append("status_change event did not expose actor_user_id")
    if not _is_iso_timestamp(event.get("created_at")):
        errors.append("status_change event did not expose a valid created_at timestamp")
    return errors


def _audit_metadata(event: dict[str, Any]) -> dict[str, Any]:
    metadata = event.get("event_metadata") or {}
    return metadata if isinstance(metadata, dict) else {}


def find_review_audit_event(
    events: list[dict[str, Any]],
    *,
    project_id: str,
    recommendation_id: str,
    event_type: str,
    review_event_id: str,
    review_event_type: str,
    expected_actor_user_id: str | None,
) -> dict[str, Any] | None:
    for event in events:
        metadata = _audit_metadata(event)
        if (
            event.get("project_id") == project_id
            and event.get("event_type") == event_type
            and metadata.get("recommendation_id") == recommendation_id
            and metadata.get("review_event_id") == review_event_id
            and metadata.get("review_event_type") == review_event_type
            and (expected_actor_user_id is None or event.get("actor_user_id") == expected_actor_user_id)
        ):
            return event
    return None


def validate_status_audit_event(
    event: dict[str, Any] | None,
    *,
    original_status: str,
    target_status: str,
    expected_actor_user_id: str | None,
) -> list[str]:
    if not event:
        return ["admin audit log is missing strategy_recommendation_status_changed"]
    errors: list[str] = []
    metadata = _audit_metadata(event)
    previous = metadata.get("previous") or {}
    current = metadata.get("current") or {}
    if previous.get("status") != original_status or current.get("status") != target_status:
        errors.append("status audit event did not preserve previous/current status")
    actor_user_id = event.get("actor_user_id")
    if expected_actor_user_id and actor_user_id != expected_actor_user_id:
        errors.append("status audit actor_user_id did not match expected reviewer")
    elif not actor_user_id:
        errors.append("status audit event did not expose actor_user_id")
    if not _is_iso_timestamp(event.get("created_at")):
        errors.append("status audit event did not expose a valid created_at timestamp")
    return errors


def validate_comment_audit_event(
    event: dict[str, Any] | None,
    *,
    expected_actor_user_id: str | None,
) -> list[str]:
    if not event:
        return ["admin audit log is missing strategy_recommendation_review_comment"]
    errors: list[str] = []
    actor_user_id = event.get("actor_user_id")
    if expected_actor_user_id and actor_user_id != expected_actor_user_id:
        errors.append("comment audit actor_user_id did not match expected reviewer")
    elif not actor_user_id:
        errors.append("comment audit event did not expose actor_user_id")
    if not _is_iso_timestamp(event.get("created_at")):
        errors.append("comment audit event did not expose a valid created_at timestamp")
    return errors


async def verify_review_notifications(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    baseline_ids: set[str],
    initiator_user_id: str,
    recommendation_id: str,
    comment_event_id: str,
    status_event_id: str,
) -> list[str]:
    errors: list[str] = []
    comment_notification = await wait_for_review_notification(
        client,
        args,
        headers,
        notification_type="strategy_recommendation_comment",
        user_id=initiator_user_id,
        recommendation_id=recommendation_id,
        event_id=comment_event_id,
        exclude_ids=baseline_ids,
    )
    if not comment_notification:
        errors.append("strategy run initiator did not receive a fresh review comment notification")
    else:
        print(f"comment_notification_id={comment_notification.get('id')}")
        if not args.keep_notification_unread:
            await mark_notification_read(client, args, headers, comment_notification["id"])

    status_notification = await wait_for_review_notification(
        client,
        args,
        headers,
        notification_type="strategy_recommendation_status_changed",
        user_id=initiator_user_id,
        recommendation_id=recommendation_id,
        event_id=status_event_id,
        exclude_ids=baseline_ids,
    )
    if not status_notification:
        errors.append("strategy run initiator did not receive a fresh status change notification")
    else:
        print(f"status_notification_id={status_notification.get('id')}")
        if not args.keep_notification_unread:
            await mark_notification_read(client, args, headers, status_notification["id"])
    return errors


async def restore_recommendation_status(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    recommendation_id: str,
    original_status: str,
    changed_status: bool,
) -> list[str]:
    if args.keep_status or not changed_status:
        return []
    try:
        note = f"Content Intelligence strategy review smoke test {args.run_label}: restore {original_status}"
        await update_recommendation_status(
            client,
            args,
            headers,
            recommendation_id=recommendation_id,
            status=original_status,
            note=note,
            operation="restore original recommendation status",
        )
        print(f"restored_recommendation_id={recommendation_id} status={original_status}")
        return []
    except Exception as exc:  # noqa: BLE001 - best-effort smoke cleanup must continue.
        return [f"restore recommendation {recommendation_id} status failed: {exc}"]


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    reviewer = reviewer_headers(args)
    admin = admin_headers(args)
    initiator = initiator_headers(args)
    if not reviewer:
        print(
            "Reviewer auth missing. Pass --reviewer-bearer-token or set CSIP_STRATEGY_REVIEW_SMOKE_REVIEWER_BEARER_TOKEN for core review actor proof; use --reviewer-api-key only for manual API-token drills.",
            file=sys.stderr,
        )
        return 2
    if not args.skip_audit_event_check and not admin:
        print("Admin auth missing. Pass --admin-api-key or --admin-bearer-token.", file=sys.stderr)
        return 2
    if args.expect_notifications and not initiator:
        print("Initiator auth missing. Pass --initiator-bearer-token for notification checks.", file=sys.stderr)
        return 2

    errors: list[str] = []
    recommendation_id: str | None = None
    original_status = "proposed"
    changed_status = False

    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            if not args.skip_ready:
                await check_ready(client, args.base_url)

            recommendations = await list_recommendations(client, args, reviewer)
            recommendation = choose_recommendation(recommendations, args.recommendation_id)
            if not recommendation:
                raise RuntimeError(
                    "no strategy recommendations found; run strategy generation or pass --recommendation-id"
                )
            recommendation_id = str(recommendation["id"])
            original_status = str(recommendation.get("status") or "proposed")
            target_status = choose_target_status(original_status, args.target_status)
            comment_body = build_comment_body(args)
            status_note = build_status_note(
                args,
                original_status=original_status,
                target_status=target_status,
            )
            print(
                f"recommendation_id={recommendation_id} "
                f"original_status={original_status} target_status={target_status}"
            )

            initiator_user_id = args.initiator_user_id
            if args.expect_notifications and not initiator_user_id:
                run_id = str(recommendation.get("strategy_run_id") or "")
                runs = await list_strategy_runs(client, args, reviewer)
                run = next((item for item in runs if item.get("id") == run_id), None)
                initiator_user_id = str((run or {}).get("initiated_by_user_id") or "")
            if args.expect_notifications and not initiator_user_id:
                raise RuntimeError("could not resolve strategy run initiator user id for notification checks")
            if (
                args.expect_notifications
                and args.expected_reviewer_user_id
                and initiator_user_id == args.expected_reviewer_user_id
            ):
                raise RuntimeError(
                    "notification checks require reviewer and strategy run initiator to be different users"
                )
            baseline_notification_ids: set[str] = set()
            if args.expect_notifications:
                baseline_notification_ids = {
                    str(item.get("id"))
                    for item in await list_notifications(client, args, initiator)
                    if item.get("id")
                }

            comment_event = await add_review_comment(
                client,
                args,
                reviewer,
                recommendation_id=recommendation_id,
                body=comment_body,
            )
            comment_event_id = str(comment_event.get("id") or "")
            if not comment_event_id:
                raise RuntimeError(f"comment response missing id: {json.dumps(comment_event)[:700]}")
            errors.extend(
                validate_comment_event(
                    comment_event,
                    recommendation_id=recommendation_id,
                    expected_body=comment_body,
                    expected_actor_user_id=args.expected_reviewer_user_id,
                )
            )

            status_response = await update_recommendation_status(
                client,
                args,
                reviewer,
                recommendation_id=recommendation_id,
                status=target_status,
                note=status_note,
                operation="update recommendation status",
            )
            changed_status = True
            errors.extend(
                validate_status_response(
                    status_response,
                    recommendation_id=recommendation_id,
                    target_status=target_status,
                    expected_actor_user_id=args.expected_reviewer_user_id,
                )
            )

            events = await list_recommendation_events(
                client,
                args,
                reviewer,
                recommendation_id=recommendation_id,
            )
            status_event = find_status_event(
                events,
                recommendation_id=recommendation_id,
                target_status=target_status,
                note=status_note,
            )
            errors.extend(
                validate_status_event(
                    status_event,
                    expected_actor_user_id=args.expected_reviewer_user_id,
                    original_status=original_status,
                    target_status=target_status,
                )
            )
            status_event_id = str((status_event or {}).get("id") or "")

            if not args.skip_audit_event_check:
                comment_audit_events = await list_project_audit_events(
                    client,
                    args,
                    admin,
                    event_type="strategy_recommendation_review_comment",
                )
                comment_audit = find_review_audit_event(
                    comment_audit_events,
                    project_id=args.project_id,
                    recommendation_id=recommendation_id,
                    event_type="strategy_recommendation_review_comment",
                    review_event_id=comment_event_id,
                    review_event_type="comment",
                    expected_actor_user_id=args.expected_reviewer_user_id,
                )
                errors.extend(
                    validate_comment_audit_event(
                        comment_audit,
                        expected_actor_user_id=args.expected_reviewer_user_id,
                    )
                )

                status_audit_events = await list_project_audit_events(
                    client,
                    args,
                    admin,
                    event_type="strategy_recommendation_status_changed",
                )
                status_audit = find_review_audit_event(
                    status_audit_events,
                    project_id=args.project_id,
                    recommendation_id=recommendation_id,
                    event_type="strategy_recommendation_status_changed",
                    review_event_id=status_event_id,
                    review_event_type="status_change",
                    expected_actor_user_id=args.expected_reviewer_user_id,
                )
                errors.extend(
                    validate_status_audit_event(
                        status_audit,
                        original_status=original_status,
                        target_status=target_status,
                        expected_actor_user_id=args.expected_reviewer_user_id,
                    )
                )

            if args.expect_notifications and status_event_id:
                errors.extend(
                    await verify_review_notifications(
                        client,
                        args,
                        initiator,
                        baseline_ids=baseline_notification_ids,
                        initiator_user_id=str(initiator_user_id),
                        recommendation_id=recommendation_id,
                        comment_event_id=comment_event_id,
                        status_event_id=status_event_id,
                    )
                )
        finally:
            if recommendation_id:
                errors.extend(
                    await restore_recommendation_status(
                        client,
                        args,
                        reviewer,
                        recommendation_id=recommendation_id,
                        original_status=original_status,
                        changed_status=changed_status,
                    )
                )

    if errors:
        print("strategy review smoke test failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    print("strategy review smoke test passed")
    return 0


def parse_args() -> argparse.Namespace:
    default_run_label = str(int(time.time()))
    parser = argparse.ArgumentParser(description="Smoke-test Content Intelligence strategy recommendation review evidence.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_STRATEGY_REVIEW_SMOKE_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--strategy-run-id", default=None)
    parser.add_argument("--recommendation-id", default=None)
    parser.add_argument("--reviewer-api-key", default=None)
    parser.add_argument("--reviewer-bearer-token", default=None)
    parser.add_argument("--admin-api-key", default=None)
    parser.add_argument("--admin-bearer-token", default=None)
    parser.add_argument("--initiator-bearer-token", default=None)
    parser.add_argument("--initiator-user-id", default=os.getenv("CSIP_STRATEGY_REVIEW_SMOKE_INITIATOR_USER_ID"))
    parser.add_argument(
        "--expected-reviewer-user-id",
        default=os.getenv("CSIP_STRATEGY_REVIEW_SMOKE_EXPECTED_REVIEWER_USER_ID")
        or os.getenv("CSIP_API_TOKEN_USER_ID"),
    )
    parser.add_argument("--target-status", choices=RECOMMENDATION_STATUSES, default="accepted")
    parser.add_argument("--comment-body", default=None)
    parser.add_argument("--status-note", default=None)
    parser.add_argument("--run-label", default=default_run_label)
    parser.add_argument("--timeout-seconds", type=float, default=30)
    parser.add_argument("--event-limit", type=int, default=50)
    parser.add_argument("--audit-event-limit", type=int, default=25)
    parser.add_argument("--strategy-run-limit", type=int, default=50)
    parser.add_argument("--notification-wait-seconds", type=float, default=5)
    parser.add_argument("--notification-poll-interval-seconds", type=float, default=0.5)
    parser.add_argument("--expect-notifications", action="store_true")
    parser.add_argument("--keep-notification-unread", action="store_true")
    parser.add_argument("--keep-status", action="store_true")
    parser.add_argument("--skip-audit-event-check", action="store_true")
    parser.add_argument("--skip-ready", action="store_true")
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    if args.event_limit <= 0 or args.event_limit > 200:
        parser.error("--event-limit must be between 1 and 200")
    if args.audit_event_limit <= 0 or args.audit_event_limit > 200:
        parser.error("--audit-event-limit must be between 1 and 200")
    if args.strategy_run_limit <= 0 or args.strategy_run_limit > 100:
        parser.error("--strategy-run-limit must be between 1 and 100")
    if args.notification_wait_seconds <= 0:
        parser.error("--notification-wait-seconds must be greater than zero")
    if args.notification_poll_interval_seconds <= 0:
        parser.error("--notification-poll-interval-seconds must be greater than zero")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
