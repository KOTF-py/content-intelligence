#!/usr/bin/env python3
"""Smoke-test project billing overrides against a live Content Intelligence deployment.

The script captures a project's current billing override, applies a temporary
non-gateway override, verifies `/billing/status?project_id=...`, and restores
the original override unless explicitly told to keep the temporary setting.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from urllib.parse import urlencode
from typing import Any

import httpx


PLAN_LIMITS = {
    "free": {"max_projects": 1, "pages_per_month": 500, "api_calls_per_day": 50},
    "pro": {"max_projects": 5, "pages_per_month": 10_000, "api_calls_per_day": 500},
    "enterprise": {"max_projects": None, "pages_per_month": None, "api_calls_per_day": None},
}


def _headers(api_key: str | None = None, bearer_token: str | None = None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if api_key:
        headers["X-API-Key"] = api_key
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    return headers


def admin_headers(args: argparse.Namespace) -> dict[str, str]:
    return _headers(
        args.admin_api_key
        or os.getenv("CSIP_BILLING_SMOKE_ADMIN_API_KEY")
        or os.getenv("CSIP_API_TOKEN"),
        args.admin_bearer_token or os.getenv("CSIP_BILLING_SMOKE_ADMIN_BEARER_TOKEN"),
    )


def status_headers(args: argparse.Namespace, admin: dict[str, str]) -> dict[str, str]:
    headers = _headers(
        args.status_api_key or os.getenv("CSIP_BILLING_SMOKE_STATUS_API_KEY"),
        args.status_bearer_token or os.getenv("CSIP_BILLING_SMOKE_STATUS_BEARER_TOKEN"),
    )
    return headers or admin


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


async def find_admin_project(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> dict[str, Any]:
    params: dict[str, Any] = {"limit": args.admin_project_list_limit}
    if args.org_id_filter:
        params["org_id_filter"] = args.org_id_filter
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/admin/projects?{urlencode(params)}",
        expected={200},
        operation="list admin projects",
        headers=headers,
    )
    projects = body.get("projects") if isinstance(body, dict) else None
    if not isinstance(projects, list):
        raise RuntimeError("admin projects response did not include projects")
    project = next((item for item in projects if item.get("id") == args.project_id), None)
    if not project:
        raise RuntimeError(
            f"project {args.project_id!r} was not returned by /admin/projects; "
            "increase --admin-project-list-limit or pass --org-id-filter"
        )
    return project


def snapshot_override(project: dict[str, Any]) -> dict[str, Any]:
    return {
        "billing_mode_override": project.get("billing_mode_override"),
        "billing_plan_override": project.get("billing_plan_override"),
        "notes": project.get("billing_override_notes"),
    }


def restore_override_payload(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "billing_mode_override": snapshot.get("billing_mode_override"),
        "billing_plan_override": snapshot.get("billing_plan_override"),
        "notes": snapshot.get("notes"),
    }


def target_override_payload(args: argparse.Namespace) -> dict[str, Any]:
    note = args.override_note or f"Content Intelligence billing override smoke test {args.run_label}"
    if args.target_mode == "disabled":
        return {
            "billing_mode_override": "disabled",
            "billing_plan_override": None,
            "notes": note,
        }
    return {
        "billing_mode_override": "internal_contract",
        "billing_plan_override": args.target_plan,
        "notes": note,
    }


async def patch_project_override(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    payload: dict[str, Any],
    *,
    operation: str,
) -> dict[str, Any]:
    return await checked_request(
        client,
        "PATCH",
        f"{args.base_url}/api/v1/admin/projects/{args.project_id}/billing-override",
        expected={200},
        operation=operation,
        headers=headers,
        json=payload,
    )


async def get_billing_status(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> dict[str, Any]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/billing/status?{urlencode({'project_id': args.project_id})}",
        expected={200},
        operation="get project billing status",
        headers=headers,
    )
    if not isinstance(body, dict):
        raise RuntimeError("billing status response was not an object")
    return body


async def verify_checkout_blocked(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> dict[str, Any]:
    body = await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/billing/checkout",
        expected={400},
        operation="verify project checkout is blocked",
        headers=headers,
        json={
            "plan": "pro",
            "success_url": f"{args.base_url}/settings/billing?billing_smoke=success",
            "cancel_url": f"{args.base_url}/settings/billing?billing_smoke=cancel",
            "project_id": args.project_id,
        },
    )
    if not isinstance(body, dict):
        raise RuntimeError("checkout block response was not an object")
    return body


async def verify_portal_blocked(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> dict[str, Any]:
    body = await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/billing/portal",
        expected={400},
        operation="verify project billing portal is blocked",
        headers=headers,
        json={
            "return_url": f"{args.base_url}/settings/billing?billing_smoke=portal",
            "project_id": args.project_id,
        },
    )
    if not isinstance(body, dict):
        raise RuntimeError("portal block response was not an object")
    return body


async def list_project_billing_override_audit_events(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> dict[str, Any]:
    params = {
        "project_id": args.project_id,
        "event_type": "project_billing_override_updated",
        "limit": args.audit_event_limit,
    }
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/admin/audit-events?{urlencode(params)}",
        expected={200},
        operation="list project billing override audit events",
        headers=headers,
    )
    if not isinstance(body, dict):
        raise RuntimeError("audit events response was not an object")
    return body


def validate_override_response(response: dict[str, Any], target_payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for key in ("billing_mode_override", "billing_plan_override", "notes"):
        if response.get(key) != target_payload.get(key):
            errors.append(f"override response {key} expected {target_payload.get(key)!r}, got {response.get(key)!r}")
    return errors


def validate_billing_status(
    status: dict[str, Any],
    *,
    project_id: str,
    target_mode: str,
    target_plan: str,
    require_global_stripe: bool,
) -> list[str]:
    errors: list[str] = []
    if status.get("project_id") != project_id:
        errors.append(f"billing status project_id expected {project_id!r}, got {status.get('project_id')!r}")
    if status.get("billing_mode") != target_mode:
        errors.append(f"billing_mode expected {target_mode!r}, got {status.get('billing_mode')!r}")
    if status.get("billing_scope") != "project":
        errors.append(f"billing_scope expected 'project', got {status.get('billing_scope')!r}")
    if status.get("usage_scope") != "project":
        errors.append(f"usage_scope expected 'project', got {status.get('usage_scope')!r}")
    if status.get("payment_gateway_enabled") is not False:
        errors.append("payment_gateway_enabled expected false for non-gateway project override")
    if require_global_stripe and status.get("configured_billing_mode") != "stripe":
        errors.append(
            f"configured_billing_mode expected 'stripe', got {status.get('configured_billing_mode')!r}"
        )

    expected_plan = "enterprise" if target_mode == "disabled" else target_plan
    if status.get("plan") != expected_plan:
        errors.append(f"plan expected {expected_plan!r}, got {status.get('plan')!r}")

    expected_limits = PLAN_LIMITS[expected_plan]
    limits = status.get("limits") or {}
    for key, expected in expected_limits.items():
        if limits.get(key) != expected:
            errors.append(f"limit {key} expected {expected!r}, got {limits.get(key)!r}")

    override = status.get("project_override") or {}
    if override.get("billing_mode_override") != target_mode:
        errors.append(
            "project_override.billing_mode_override expected "
            f"{target_mode!r}, got {override.get('billing_mode_override')!r}"
        )
    if target_mode == "internal_contract" and override.get("billing_plan_override") != target_plan:
        errors.append(
            "project_override.billing_plan_override expected "
            f"{target_plan!r}, got {override.get('billing_plan_override')!r}"
        )
    if target_mode == "disabled" and override.get("billing_plan_override") is not None:
        errors.append("disabled project override should not keep a plan override")
    return errors


def validate_checkout_blocked_response(
    body: dict[str, Any],
    *,
    require_project_gateway_detail: bool,
) -> list[str]:
    errors: list[str] = []
    if body.get("checkout_url"):
        errors.append("project checkout response unexpectedly included checkout_url")
    detail = body.get("detail")
    if not detail:
        errors.append("project checkout block response did not include detail")
    if require_project_gateway_detail and detail != "Payment gateway is disabled for this project":
        errors.append(
            "project checkout block detail expected "
            "'Payment gateway is disabled for this project', got "
            f"{detail!r}"
        )
    return errors


def validate_portal_blocked_response(
    body: dict[str, Any],
    *,
    require_project_gateway_detail: bool,
) -> list[str]:
    errors: list[str] = []
    if body.get("portal_url"):
        errors.append("project billing portal response unexpectedly included portal_url")
    detail = body.get("detail")
    if not detail:
        errors.append("project billing portal block response did not include detail")
    if require_project_gateway_detail and detail != "Payment gateway is disabled for this project":
        errors.append(
            "project billing portal block detail expected "
            "'Payment gateway is disabled for this project', got "
            f"{detail!r}"
        )
    return errors


def _metadata_matches_override(metadata: dict[str, Any], payload: dict[str, Any]) -> bool:
    current = metadata.get("current")
    if not isinstance(current, dict):
        return False
    return all(
        current.get(key) == payload.get(key)
        for key in ("billing_mode_override", "billing_plan_override", "notes")
    )


def validate_billing_override_audit_events(
    body: dict[str, Any],
    *,
    project_id: str,
    target_payload: dict[str, Any],
    restore_payload: dict[str, Any] | None,
    require_restore_event: bool,
) -> list[str]:
    errors: list[str] = []
    events = body.get("events")
    if not isinstance(events, list):
        return ["audit events response did not include events"]
    if int(body.get("total") or 0) < len(events):
        errors.append("audit events total was smaller than returned event count")

    matching_events = [
        event
        for event in events
        if isinstance(event, dict)
        and event.get("project_id") == project_id
        and event.get("event_type") == "project_billing_override_updated"
        and isinstance(event.get("event_metadata"), dict)
    ]
    if not matching_events:
        return ["audit events did not include project_billing_override_updated for the project"]

    if not any(_metadata_matches_override(event["event_metadata"], target_payload) for event in matching_events):
        errors.append("audit events did not include the temporary billing override state")
    if require_restore_event:
        if restore_payload is None:
            errors.append("restore audit validation requested without a restore payload")
        elif not any(_metadata_matches_override(event["event_metadata"], restore_payload) for event in matching_events):
            errors.append("audit events did not include the restored billing override state")

    for event in matching_events:
        metadata = event["event_metadata"]
        if "previous" not in metadata or "current" not in metadata:
            errors.append("billing override audit event missing previous/current metadata")
            break
    return errors


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    admin = admin_headers(args)
    status_auth = status_headers(args, admin)
    if not admin:
        print("Admin auth missing. Pass --admin-bearer-token or --admin-api-key.", file=sys.stderr)
        return 2
    if not status_auth:
        print("Status auth missing. Pass --status-bearer-token, --status-api-key, or admin auth.", file=sys.stderr)
        return 2

    errors: list[str] = []
    original_snapshot: dict[str, Any] | None = None
    target_payload: dict[str, Any] | None = None
    restored = False
    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            if not args.skip_ready:
                await check_ready(client, args.base_url)

            project = await find_admin_project(client, args, admin)
            original_snapshot = snapshot_override(project)
            print(
                "original_override="
                + json.dumps(original_snapshot, sort_keys=True)
                + f" project_name={project.get('name')!r}"
            )

            target_payload = target_override_payload(args)
            updated = await patch_project_override(
                client,
                args,
                admin,
                target_payload,
                operation="apply project billing override",
            )
            print("applied_override=" + json.dumps(target_payload, sort_keys=True))
            errors.extend(validate_override_response(updated, target_payload))

            status = await get_billing_status(client, args, status_auth)
            print(
                "billing_status="
                + json.dumps(
                    {
                        "billing_mode": status.get("billing_mode"),
                        "configured_billing_mode": status.get("configured_billing_mode"),
                        "billing_scope": status.get("billing_scope"),
                        "payment_gateway_enabled": status.get("payment_gateway_enabled"),
                        "plan": status.get("plan"),
                    },
                    sort_keys=True,
                )
            )
            errors.extend(
                validate_billing_status(
                    status,
                    project_id=args.project_id,
                    target_mode=args.target_mode,
                    target_plan=args.target_plan,
                    require_global_stripe=args.require_global_stripe,
                )
            )

            if not args.skip_gateway_session_block_check:
                checkout_block = await verify_checkout_blocked(client, args, admin)
                print(
                    "checkout_blocked="
                    + json.dumps(
                        {
                            "detail": checkout_block.get("detail"),
                        },
                        sort_keys=True,
                    )
                )
                errors.extend(
                    validate_checkout_blocked_response(
                        checkout_block,
                        require_project_gateway_detail=args.require_global_stripe,
                    )
                )
                portal_block = await verify_portal_blocked(client, args, admin)
                print(
                    "portal_blocked="
                    + json.dumps(
                        {
                            "detail": portal_block.get("detail"),
                        },
                        sort_keys=True,
                    )
                )
                errors.extend(
                    validate_portal_blocked_response(
                        portal_block,
                        require_project_gateway_detail=args.require_global_stripe,
                    )
                )
        finally:
            if original_snapshot is not None and not args.keep_override:
                try:
                    await patch_project_override(
                        client,
                        args,
                        admin,
                        restore_override_payload(original_snapshot),
                        operation="restore original project billing override",
                    )
                    restored = True
                    print("restored_override=" + json.dumps(original_snapshot, sort_keys=True))
                except Exception as exc:  # noqa: BLE001 - smoke cleanup must report restoration failure.
                    errors.append(f"restore original project billing override failed: {exc}")

        if not args.skip_audit_event_check and target_payload is not None:
            audit_events = await list_project_billing_override_audit_events(client, args, admin)
            print(
                "billing_override_audit_events="
                + json.dumps(
                    {
                        "returned": len(audit_events.get("events") or []),
                        "total": audit_events.get("total"),
                    },
                    sort_keys=True,
                )
            )
            errors.extend(
                validate_billing_override_audit_events(
                    audit_events,
                    project_id=args.project_id,
                    target_payload=target_payload,
                    restore_payload=restore_override_payload(original_snapshot) if original_snapshot else None,
                    require_restore_event=not args.keep_override,
                )
            )

    if args.keep_override:
        print("temporary billing override was kept by request")
    elif original_snapshot is not None and not restored:
        errors.append("original billing override was not restored")

    if errors:
        print("billing override smoke test failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    print("billing override smoke test passed")
    return 0


def parse_args() -> argparse.Namespace:
    default_run_label = str(int(time.time()))
    parser = argparse.ArgumentParser(description="Smoke-test Content Intelligence project billing override behavior.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_BILLING_SMOKE_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--org-id-filter", default=None)
    parser.add_argument("--admin-api-key", default=None)
    parser.add_argument("--admin-bearer-token", default=None)
    parser.add_argument("--status-api-key", default=None)
    parser.add_argument("--status-bearer-token", default=None)
    parser.add_argument("--target-mode", choices=["disabled", "internal_contract"], default="disabled")
    parser.add_argument("--target-plan", choices=["free", "pro", "enterprise"], default="enterprise")
    parser.add_argument("--override-note", default=None)
    parser.add_argument("--run-label", default=default_run_label)
    parser.add_argument("--timeout-seconds", type=float, default=30)
    parser.add_argument("--admin-project-list-limit", type=int, default=200)
    parser.add_argument("--audit-event-limit", type=int, default=25)
    parser.add_argument("--skip-ready", action="store_true")
    parser.add_argument(
        "--skip-gateway-session-block-check",
        "--skip-checkout-block-check",
        dest="skip_gateway_session_block_check",
        action="store_true",
        help="Skip checkout and billing portal block checks.",
    )
    parser.add_argument("--skip-audit-event-check", action="store_true")
    parser.add_argument("--require-global-stripe", action="store_true")
    parser.add_argument("--keep-override", action="store_true")
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    if not (1 <= args.admin_project_list_limit <= 200):
        parser.error("--admin-project-list-limit must be between 1 and 200")
    if not (1 <= args.audit_event_limit <= 200):
        parser.error("--audit-event-limit must be between 1 and 200")
    if args.target_mode == "disabled" and args.target_plan != "enterprise":
        parser.error("--target-plan is only meaningful with --target-mode internal_contract")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
