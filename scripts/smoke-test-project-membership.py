#!/usr/bin/env python3
"""Smoke-test project membership roles against a live Content Intelligence deployment.

The script creates temporary viewer/editor project roster entries for supplied
Clerk users, verifies their real bearer sessions against viewer and editor-only
project routes, and then removes the entries it created.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from typing import Any
from urllib.parse import urlencode

import httpx


EXPECTED_ACCESS_STATUSES = {
    "viewer_project": 200,
    "viewer_members": 200,
    "viewer_editor_endpoint": 403,
    "editor_project": 200,
    "editor_members": 200,
    "editor_source_missing": 404,
    "editor_admin_endpoint": 403,
}
OPTIONAL_ACCESS_STATUSES = {
    "project_admin_project": 200,
    "project_admin_members": 200,
    "project_admin_create_member": 201,
    "project_admin_delete_member": 204,
}
PROJECT_MEMBER_AUDIT_EVENT_TYPES = (
    "project_member_added",
    "project_member_updated",
    "project_member_removed",
)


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
        or os.getenv("CSIP_MEMBERSHIP_SMOKE_ADMIN_API_KEY")
        or os.getenv("CSIP_API_TOKEN"),
        args.admin_bearer_token or os.getenv("CSIP_MEMBERSHIP_SMOKE_ADMIN_BEARER_TOKEN"),
    )


def viewer_headers(args: argparse.Namespace) -> dict[str, str]:
    return _bearer_headers(args.viewer_bearer_token or os.getenv("CSIP_MEMBERSHIP_SMOKE_VIEWER_BEARER_TOKEN"))


def editor_headers(args: argparse.Namespace) -> dict[str, str]:
    return _bearer_headers(args.editor_bearer_token or os.getenv("CSIP_MEMBERSHIP_SMOKE_EDITOR_BEARER_TOKEN"))


def project_admin_headers(args: argparse.Namespace) -> dict[str, str]:
    return _bearer_headers(
        args.project_admin_bearer_token or os.getenv("CSIP_MEMBERSHIP_SMOKE_PROJECT_ADMIN_BEARER_TOKEN")
    )


def outsider_headers(args: argparse.Namespace) -> dict[str, str]:
    return _bearer_headers(args.outsider_bearer_token or os.getenv("CSIP_MEMBERSHIP_SMOKE_OUTSIDER_BEARER_TOKEN"))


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


async def request_status(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    operation: str,
    **kwargs: Any,
) -> int:
    response = await client.request(method, url, **kwargs)
    if response.status_code >= 500:
        raise RuntimeError(f"{operation} failed {response.status_code}: {_short_body(response)}")
    return response.status_code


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
    return body, False, {"id": member_id, "user_id": existing.get("user_id"), **original}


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


def validate_access_results(statuses: dict[str, int]) -> list[str]:
    errors: list[str] = []
    for key, expected in EXPECTED_ACCESS_STATUSES.items():
        actual = statuses.get(key)
        if actual is None:
            errors.append(f"{key} was not checked")
        elif actual != expected:
            errors.append(f"{key} expected HTTP {expected}, got {actual}")

    for key, expected in OPTIONAL_ACCESS_STATUSES.items():
        if key not in statuses:
            continue
        actual = statuses[key]
        if actual != expected:
            errors.append(f"{key} expected HTTP {expected}, got {actual}")
    if "project_admin_create_member" in statuses and "project_admin_delete_member" not in statuses:
        errors.append("project_admin_delete_member was not checked after project-admin create probe")

    if "outsider_project" in statuses and statuses["outsider_project"] != 403:
        errors.append(f"outsider_project expected HTTP 403, got {statuses['outsider_project']}")
    return errors


async def list_project_member_audit_events(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for event_type in PROJECT_MEMBER_AUDIT_EVENT_TYPES:
        params = {
            "project_id": args.project_id,
            "event_type": event_type,
            "limit": args.audit_event_limit,
        }
        body = await checked_request(
            client,
            "GET",
            f"{args.base_url}/api/v1/admin/audit-events?{urlencode(params)}",
            expected={200},
            operation=f"list {event_type} audit events",
            headers=headers,
        )
        if not isinstance(body, dict):
            raise RuntimeError("audit events response was not an object")
        response_events = body.get("events")
        if not isinstance(response_events, list):
            raise RuntimeError("audit events response did not include events")
        if int(body.get("total") or 0) < len(response_events):
            raise RuntimeError("audit events total was smaller than returned event count")
        events.extend(event for event in response_events if isinstance(event, dict))
    return events


def _member_event_matches(event: dict[str, Any], expected: dict[str, Any]) -> bool:
    if event.get("event_type") != expected["event_type"]:
        return False
    if event.get("project_id") != expected["project_id"]:
        return False
    metadata = event.get("event_metadata")
    if not isinstance(metadata, dict):
        return False
    if metadata.get("member_id") != expected["member_id"]:
        return False
    if expected.get("target_user_id") is not None and metadata.get("target_user_id") != expected["target_user_id"]:
        return False
    if expected.get("role") is not None and metadata.get("role") != expected["role"]:
        return False
    expected_current = expected.get("current")
    if expected_current is not None:
        current = metadata.get("current")
        if not isinstance(current, dict):
            return False
        for key, value in expected_current.items():
            if current.get(key) != value:
                return False
    return True


def _expected_update_current(member: dict[str, Any]) -> dict[str, Any]:
    return {
        "email": member.get("email"),
        "display_name": member.get("display_name"),
        "role": member.get("role"),
    }


def validate_existing_project_admin_member(members: list[dict[str, Any]], user_id: str) -> list[str]:
    member = find_member(members, user_id)
    if not member:
        return [f"project admin user {user_id!r} is not in the project member roster"]
    role = str(member.get("role") or "").lower()
    if role != "admin":
        return [f"project admin user {user_id!r} has project role {role!r}, expected 'admin'"]
    return []


def _expected_create_remove_events(
    *,
    label: str,
    project_id: str,
    member: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    if not member:
        return []
    return [
        {
            "label": f"{label} add",
            "event_type": "project_member_added",
            "project_id": project_id,
            "member_id": member.get("id"),
            "target_user_id": member.get("user_id"),
            "role": member.get("role"),
        },
        {
            "label": f"{label} removal",
            "event_type": "project_member_removed",
            "project_id": project_id,
            "member_id": member.get("id"),
            "target_user_id": member.get("user_id"),
            "role": member.get("role"),
        },
    ]


def validate_membership_audit_events(
    events: list[dict[str, Any]],
    *,
    project_id: str,
    viewer_member: dict[str, Any] | None,
    editor_member: dict[str, Any] | None,
    viewer_created: bool,
    editor_created: bool,
    restore_snapshots: list[dict[str, Any]],
    cleanup_expected: bool,
    project_admin_probe_member: dict[str, Any] | None = None,
) -> list[str]:
    expected_events: list[dict[str, Any]] = []
    updated_member_ids = {snapshot.get("id") for snapshot in restore_snapshots}
    for label, member, created in (
        ("viewer", viewer_member, viewer_created),
        ("editor", editor_member, editor_created),
    ):
        if not member:
            continue
        if created:
            if cleanup_expected:
                expected_events.extend(
                    _expected_create_remove_events(
                        label=label,
                        project_id=project_id,
                        member=member,
                    )
                )
            else:
                expected_events.append(
                    {
                        "label": f"{label} add",
                        "event_type": "project_member_added",
                        "project_id": project_id,
                        "member_id": member.get("id"),
                        "target_user_id": member.get("user_id"),
                        "role": member.get("role"),
                    }
                )
        elif member.get("id") in updated_member_ids:
            expected_events.append(
                {
                    "label": f"{label} update",
                    "event_type": "project_member_updated",
                    "project_id": project_id,
                    "member_id": member.get("id"),
                    "target_user_id": member.get("user_id"),
                    "role": member.get("role"),
                    "current": _expected_update_current(member),
                }
            )

    expected_events.extend(
        _expected_create_remove_events(
            label="project-admin probe",
            project_id=project_id,
            member=project_admin_probe_member,
        )
    )

    if cleanup_expected:
        for snapshot in restore_snapshots:
            expected_events.append(
                {
                    "label": f"restore {snapshot.get('id')}",
                    "event_type": "project_member_updated",
                    "project_id": project_id,
                    "member_id": snapshot.get("id"),
                    "target_user_id": snapshot.get("user_id"),
                    "role": snapshot.get("role"),
                    "current": _expected_update_current(snapshot),
                }
            )

    errors: list[str] = []
    for expected in expected_events:
        if not expected.get("member_id"):
            errors.append(f"{expected['label']} audit expectation had no member_id")
            continue
        if not any(_member_event_matches(event, expected) for event in events):
            errors.append(
                "audit events did not include "
                f"{expected['event_type']} for {expected['label']} member_id={expected['member_id']!r}"
            )
    return errors


async def collect_access_statuses(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    *,
    viewer: dict[str, str],
    editor: dict[str, str],
    project_admin: dict[str, str],
    outsider: dict[str, str],
) -> tuple[dict[str, int], dict[str, Any] | None]:
    random_page_id = str(uuid.uuid4())
    editor_denied_user_id = f"csip-smoke-editor-denied-{args.run_label}-{uuid.uuid4()}"
    project_url = f"{args.base_url}/api/v1/projects/{args.project_id}"
    members_url = f"{project_url}/members"
    editor_only_url = f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/{random_page_id}/source"

    statuses = {
        "viewer_project": await request_status(
            client,
            "GET",
            project_url,
            operation="viewer get project",
            headers=viewer,
        ),
        "viewer_members": await request_status(
            client,
            "GET",
            members_url,
            operation="viewer list project members",
            headers=viewer,
        ),
        "viewer_editor_endpoint": await request_status(
            client,
            "GET",
            editor_only_url,
            operation="viewer editor-only source download",
            headers=viewer,
        ),
        "editor_project": await request_status(
            client,
            "GET",
            project_url,
            operation="editor get project",
            headers=editor,
        ),
        "editor_members": await request_status(
            client,
            "GET",
            members_url,
            operation="editor list project members",
            headers=editor,
        ),
        "editor_source_missing": await request_status(
            client,
            "GET",
            editor_only_url,
            operation="editor source download missing document",
            headers=editor,
        ),
        "editor_admin_endpoint": await request_status(
            client,
            "POST",
            members_url,
            operation="editor create project member",
            headers=editor,
            json={
                "user_id": editor_denied_user_id,
                "role": "viewer",
                "display_name": f"Content Intelligence denied editor probe {args.run_label}",
            },
        ),
    }

    project_admin_probe_member: dict[str, Any] | None = None
    if project_admin:
        probe_user_id = f"csip-smoke-project-admin-probe-{args.run_label}-{uuid.uuid4()}"
        statuses["project_admin_project"] = await request_status(
            client,
            "GET",
            project_url,
            operation="project admin get project",
            headers=project_admin,
        )
        statuses["project_admin_members"] = await request_status(
            client,
            "GET",
            members_url,
            operation="project admin list project members",
            headers=project_admin,
        )
        create_response = await client.post(
            members_url,
            headers=project_admin,
            json={
                "user_id": probe_user_id,
                "role": "viewer",
                "display_name": f"Content Intelligence project-admin probe {args.run_label}",
            },
        )
        statuses["project_admin_create_member"] = create_response.status_code
        if create_response.status_code < 500:
            created_body = _json_body(create_response)
            if create_response.status_code == 201 and isinstance(created_body, dict):
                project_admin_probe_member = created_body
                member_id = created_body.get("id")
                if member_id:
                    statuses["project_admin_delete_member"] = await request_status(
                        client,
                        "DELETE",
                        f"{members_url}/{member_id}",
                        operation="project admin delete probe member",
                        headers=project_admin,
                    )
        else:
            raise RuntimeError(f"project admin create member failed {create_response.status_code}: {_short_body(create_response)}")

    if outsider:
        statuses["outsider_project"] = await request_status(
            client,
            "GET",
            project_url,
            operation="outsider get project",
            headers=outsider,
        )
    return statuses, project_admin_probe_member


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


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    admin = admin_headers(args)
    viewer = viewer_headers(args)
    editor = editor_headers(args)
    project_admin = project_admin_headers(args)
    outsider = outsider_headers(args)
    if not admin:
        print("Admin auth missing. Pass --admin-bearer-token or --admin-api-key.", file=sys.stderr)
        return 2
    if not viewer:
        print("Viewer Clerk session missing. Pass --viewer-bearer-token.", file=sys.stderr)
        return 2
    if not editor:
        print("Editor Clerk session missing. Pass --editor-bearer-token.", file=sys.stderr)
        return 2
    if viewer.get("Authorization") == editor.get("Authorization"):
        print("Viewer and editor bearer tokens must be different Clerk sessions.", file=sys.stderr)
        return 2
    if project_admin and not args.project_admin_user_id:
        print("Project-admin user ID missing. Pass --project-admin-user-id with --project-admin-bearer-token.", file=sys.stderr)
        return 2
    if args.project_admin_user_id and not project_admin:
        print("Project-admin Clerk session missing. Pass --project-admin-bearer-token.", file=sys.stderr)
        return 2
    if project_admin and project_admin.get("Authorization") in {
        viewer.get("Authorization"),
        editor.get("Authorization"),
        outsider.get("Authorization"),
    }:
        print("Project-admin bearer token must be distinct from viewer, editor, and outsider sessions.", file=sys.stderr)
        return 2

    created_member_ids: list[str] = []
    restore_snapshots: list[dict[str, Any]] = []
    cleanup_errors: list[str] = []
    viewer_member: dict[str, Any] | None = None
    editor_member: dict[str, Any] | None = None
    project_admin_probe_member: dict[str, Any] | None = None
    viewer_created = False
    editor_created = False
    errors: list[str] = []
    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            if not args.skip_ready:
                await check_ready(client, args.base_url)

            project = await checked_request(
                client,
                "GET",
                f"{args.base_url}/api/v1/projects/{args.project_id}",
                expected={200},
                operation="admin get project",
                headers=admin,
            )
            print(f"project_id={args.project_id} project_name={project.get('name')!r}")

            if project_admin:
                members = await list_project_members(client, args, admin)
                admin_member_errors = validate_existing_project_admin_member(members, args.project_admin_user_id)
                if admin_member_errors:
                    errors.extend(admin_member_errors)
                    project_admin = {}
                else:
                    print(f"project_admin_user_id={args.project_admin_user_id} verified=true")

            viewer_member, viewer_created, viewer_snapshot = await ensure_project_member(
                client,
                args,
                admin,
                user_id=args.viewer_user_id,
                role="viewer",
                email=args.viewer_email,
                display_name=args.viewer_display_name or f"Content Intelligence smoke viewer {args.run_label}",
            )
            if viewer_created:
                created_member_ids.append(viewer_member["id"])
            if viewer_snapshot:
                restore_snapshots.append(viewer_snapshot)
            print(f"viewer_member_id={viewer_member.get('id')} created={viewer_created}")

            editor_member, editor_created, editor_snapshot = await ensure_project_member(
                client,
                args,
                admin,
                user_id=args.editor_user_id,
                role="editor",
                email=args.editor_email,
                display_name=args.editor_display_name or f"Content Intelligence smoke editor {args.run_label}",
            )
            if editor_created:
                created_member_ids.append(editor_member["id"])
            if editor_snapshot:
                restore_snapshots.append(editor_snapshot)
            print(f"editor_member_id={editor_member.get('id')} created={editor_created}")

            statuses, project_admin_probe_member = await collect_access_statuses(
                client,
                args,
                viewer=viewer,
                editor=editor,
                project_admin=project_admin,
                outsider=outsider,
            )
            errors.extend(validate_access_results(statuses))
            print("access_statuses=" + json.dumps(statuses, sort_keys=True))
        finally:
            cleanup_errors = await cleanup_members(
                client,
                args,
                admin,
                created_member_ids=created_member_ids,
                restore_snapshots=restore_snapshots,
            )

        if not args.skip_audit_event_check:
            audit_events = await list_project_member_audit_events(client, args, admin)
            errors.extend(
                validate_membership_audit_events(
                    audit_events,
                    project_id=args.project_id,
                    viewer_member=viewer_member,
                    editor_member=editor_member,
                    project_admin_probe_member=project_admin_probe_member,
                    viewer_created=viewer_created,
                    editor_created=editor_created,
                    restore_snapshots=restore_snapshots,
                    cleanup_expected=not args.keep_members,
                )
            )

    errors.extend(cleanup_errors)
    if errors:
        print("project membership smoke test failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    if args.keep_members and created_member_ids:
        print("created project members were kept for manual review: " + ", ".join(created_member_ids))
    print("project membership smoke test passed")
    return 0


def parse_args() -> argparse.Namespace:
    default_run_label = str(int(time.time()))
    parser = argparse.ArgumentParser(description="Smoke-test Content Intelligence project membership roles with real Clerk sessions.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_MEMBERSHIP_SMOKE_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--admin-api-key", default=None)
    parser.add_argument("--admin-bearer-token", default=None)
    parser.add_argument("--viewer-user-id", required=True)
    parser.add_argument("--viewer-bearer-token", default=None)
    parser.add_argument("--viewer-email", default=None)
    parser.add_argument("--viewer-display-name", default=None)
    parser.add_argument("--editor-user-id", required=True)
    parser.add_argument("--editor-bearer-token", default=None)
    parser.add_argument("--editor-email", default=None)
    parser.add_argument("--editor-display-name", default=None)
    parser.add_argument("--project-admin-user-id", default=None)
    parser.add_argument("--project-admin-bearer-token", default=None)
    parser.add_argument("--outsider-bearer-token", default=None)
    parser.add_argument("--run-label", default=default_run_label)
    parser.add_argument("--timeout-seconds", type=float, default=30)
    parser.add_argument("--audit-event-limit", type=int, default=50)
    parser.add_argument(
        "--skip-audit-event-check",
        action="store_true",
        help="Do not verify durable project member audit events.",
    )
    parser.add_argument("--skip-ready", action="store_true")
    parser.add_argument(
        "--reuse-existing-members",
        action="store_true",
        help="Patch existing disposable viewer/editor test members instead of failing on conflict.",
    )
    parser.add_argument("--keep-members", action="store_true", help="Do not remove project members created by this run.")
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    if args.audit_event_limit <= 0 or args.audit_event_limit > 200:
        parser.error("--audit-event-limit must be between 1 and 200")
    if args.viewer_user_id == args.editor_user_id:
        parser.error("--viewer-user-id and --editor-user-id must be different users")
    if args.project_admin_user_id and args.project_admin_user_id in {args.viewer_user_id, args.editor_user_id}:
        parser.error("--project-admin-user-id must be different from viewer and editor users")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
