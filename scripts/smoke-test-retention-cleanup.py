#!/usr/bin/env python3
"""Smoke-test expired retention cleanup against a live Content Intelligence deployment.

The script creates a disposable retained upload, marks it as expired
delete-after-review, verifies the cleanup dry-run candidate list, queues the
retention cleanup task, waits for completion, and verifies the document is gone
from inventory while its audit trail records the deletion.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx


SUCCESS_STATUSES = {"SUCCESS", "completed", "COMPLETED"}
FAILURE_STATUSES = {"FAILURE", "REVOKED", "failed", "FAILED", "stale", "STALE"}


def auth_headers(args: argparse.Namespace) -> dict[str, str]:
    headers: dict[str, str] = {}
    api_key = args.api_key or os.getenv("CSIP_RETENTION_CLEANUP_SMOKE_API_KEY") or os.getenv("CSIP_API_TOKEN")
    bearer = args.bearer_token or os.getenv("CSIP_RETENTION_CLEANUP_SMOKE_BEARER_TOKEN")
    if api_key:
        headers["X-API-Key"] = api_key
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    return headers


def expired_timestamp() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=1)).isoformat().replace("+00:00", "Z")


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


def build_document_payload(args: argparse.Namespace) -> bytes:
    content = (
        "# Content Intelligence Retention Cleanup Smoke Test\n\n"
        "This disposable document validates expired retention cleanup, retained "
        "source deletion, pgvector chunk pruning, and durable document events.\n\n"
        f"run={args.run_label}\n"
    )
    return content.encode("utf-8")


async def upload_document(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> dict[str, Any]:
    return await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/ingest/upload",
        expected={200, 201},
        operation="upload document",
        headers=headers,
        data={"project_id": args.project_id},
        files={"file": (args.filename, build_document_payload(args), "text/plain")},
    )


async def expire_document_retention(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    page_id: str,
) -> dict[str, Any]:
    return await checked_request(
        client,
        "PATCH",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/{page_id}/retention",
        expected={200},
        operation="mark document retention expired",
        headers=headers,
        json={
            "retention_policy": "delete_after_review",
            "retention_expires_at": args.retention_expires_at,
            "legal_hold": False,
        },
    )


async def run_retention_cleanup(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    dry_run: bool,
) -> dict[str, Any]:
    body = await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/retention-cleanup",
        expected={200},
        operation="retention cleanup dry-run" if dry_run else "queue retention cleanup",
        headers=headers,
        json={"dry_run": dry_run, "limit": args.limit},
    )
    if not isinstance(body, dict):
        raise RuntimeError("retention cleanup response was not an object")
    return body


def cleanup_candidates(body: dict[str, Any]) -> list[dict[str, Any]]:
    candidates = body.get("candidates") or []
    if not isinstance(candidates, list):
        return []
    return [candidate for candidate in candidates if isinstance(candidate, dict)]


def find_candidate(candidates: list[dict[str, Any]], page_id: str) -> dict[str, Any] | None:
    return next((candidate for candidate in candidates if candidate.get("page_id") == page_id), None)


def validate_dry_run_candidate(body: dict[str, Any], page_id: str) -> list[str]:
    errors: list[str] = []
    if body.get("status") != "dry_run":
        errors.append(f"expected dry-run status, got {body.get('status')!r}")
    if int(body.get("matched") or 0) < 1:
        errors.append("dry-run did not match any expired retention documents")
    if not find_candidate(cleanup_candidates(body), page_id):
        errors.append("dry-run candidates did not include the disposable smoke-test document")
    return errors


async def get_task_status(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    task_id: str,
) -> dict[str, Any]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/tasks/{task_id}",
        expected={200},
        operation=f"get task {task_id}",
        headers=headers,
    )
    if not isinstance(body, dict):
        raise RuntimeError("task status response was not an object")
    return body


async def wait_for_task_completion(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    task_id: str,
) -> dict[str, Any]:
    deadline = time.monotonic() + args.max_wait_seconds
    last_status = "unknown"
    while time.monotonic() < deadline:
        task = await get_task_status(client, args, headers, task_id)
        status = str(task.get("status") or "")
        last_status = status or "unknown"
        if status in FAILURE_STATUSES:
            raise RuntimeError(f"retention cleanup task failed: {task.get('error') or task.get('result') or status}")
        if status in SUCCESS_STATUSES:
            return task
        await asyncio.sleep(args.poll_interval_seconds)
    raise TimeoutError(
        f"retention cleanup task {task_id} did not complete within "
        f"{args.max_wait_seconds}s; last_status={last_status}"
    )


async def document_exists(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    page_id: str,
) -> bool:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents?limit=200",
        expected={200},
        operation="list project documents",
        headers=headers,
    )
    documents = body.get("documents") if isinstance(body, dict) else None
    if not isinstance(documents, list):
        raise RuntimeError("document inventory response did not include documents")
    return any(document.get("page_id") == page_id for document in documents)


async def list_document_events(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    page_id: str,
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/{page_id}/events?limit=50",
        expected={200},
        operation="list document events",
        headers=headers,
    )
    events = body.get("events") if isinstance(body, dict) else None
    if not isinstance(events, list):
        raise RuntimeError("document events response did not include events")
    return [event for event in events if isinstance(event, dict)]


async def fetch_post_cleanup_integrity_report(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> dict[str, Any]:
    query = urlencode(
        {
            "limit": args.integrity_limit,
            "include_ok": "false",
            "include_orphans": "true",
        }
    )
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/admin/projects/{args.project_id}/documents/integrity?{query}",
        expected={200},
        operation="post-cleanup document integrity orphan scan",
        headers=headers,
    )
    if not isinstance(body, dict):
        raise RuntimeError("post-cleanup document integrity response was not an object")
    return body


def validate_cleanup_result(task_result: Any, page_id: str, *, require_task_result: bool) -> list[str]:
    if task_result is None:
        return ["cleanup task did not expose a result payload"] if require_task_result else []
    if not isinstance(task_result, dict):
        return ["cleanup task result was not an object"]

    errors: list[str] = []
    if int(task_result.get("deleted") or 0) < 1:
        errors.append("cleanup task result did not report at least one deleted document")
    if int(task_result.get("failed") or 0) != 0:
        errors.append(f"cleanup task result reported failures: {task_result.get('errors')}")
    outcomes = task_result.get("outcomes") or []
    if isinstance(outcomes, list):
        matching = [outcome for outcome in outcomes if isinstance(outcome, dict) and outcome.get("page_id") == page_id]
        if not matching:
            errors.append("cleanup task result did not include the smoke-test page outcome")
    return errors


def find_retention_delete_event(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((event for event in events if event.get("event_type") == "retention_delete"), None)


def validate_cleanup_events(events: list[dict[str, Any]]) -> list[str]:
    event = find_retention_delete_event(events)
    if not event:
        return ["document event trail does not include retention_delete"]

    metadata = event.get("event_metadata") or {}
    errors: list[str] = []
    if metadata.get("reason") != "retention_expired_cleanup":
        errors.append(f"retention_delete reason was {metadata.get('reason')!r}")
    if int(metadata.get("deleted_chunks") or 0) < 1:
        errors.append("retention_delete event did not report deleted pgvector chunks")
    if metadata.get("source_storage_deleted") is not True:
        errors.append("retention_delete event did not confirm retained source cleanup")
    return errors


def validate_post_cleanup_integrity(
    report: dict[str, Any],
    delete_event: dict[str, Any] | None,
    *,
    require_project_clean: bool,
) -> list[str]:
    errors: list[str] = []
    summary = report.get("summary")
    if not isinstance(summary, dict):
        return ["post-cleanup integrity response did not include a summary object"]
    if report.get("include_orphans") is not True:
        errors.append(f"post-cleanup integrity include_orphans expected True, got {report.get('include_orphans')!r}")
    if report.get("orphan_scan_error"):
        errors.append(f"post-cleanup orphan scan error: {report['orphan_scan_error']}")
    if report.get("sources_truncated"):
        errors.append("post-cleanup integrity source rows were truncated; increase --integrity-limit or inspect the admin report")
    if report.get("orphaned_storage_objects_truncated"):
        errors.append("post-cleanup integrity orphan rows were truncated; increase --integrity-limit or inspect the admin report")

    orphaned = report.get("orphaned_storage_objects") or []
    orphaned_keys = {
        item.get("storage_key")
        for item in orphaned
        if isinstance(item, dict) and isinstance(item.get("storage_key"), str)
    }
    metadata = (delete_event or {}).get("event_metadata") or {}
    deleted_storage_backend = metadata.get("storage_backend")
    deleted_storage_key = metadata.get("storage_key")
    if (
        deleted_storage_backend
        and deleted_storage_backend != "postgres"
        and deleted_storage_key
        and deleted_storage_key in orphaned_keys
    ):
        errors.append(
            "post-cleanup integrity scan found the deleted retained source "
            f"storage key as an orphan: {deleted_storage_key}"
        )

    if require_project_clean:
        orphan_count = int(summary.get("orphaned_storage_objects") or 0)
        temp_count = int(summary.get("orphaned_temporary_files") or 0)
        if orphan_count:
            errors.append(f"post-cleanup summary.orphaned_storage_objects expected 0, got {orphan_count}")
        if temp_count:
            errors.append(f"post-cleanup summary.orphaned_temporary_files expected 0, got {temp_count}")
        if orphaned:
            errors.append(f"post-cleanup integrity reported {len(orphaned)} orphaned storage objects")
    return errors


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    args.retention_expires_at = args.retention_expires_at or expired_timestamp()
    headers = auth_headers(args)
    if not headers:
        print(
            "No auth configured. Pass --api-key, --bearer-token, "
            "or set CSIP_RETENTION_CLEANUP_SMOKE_API_KEY.",
            file=sys.stderr,
        )
        return 2

    timeout = httpx.Timeout(args.timeout_seconds)
    errors: list[str] = []
    async with httpx.AsyncClient(timeout=timeout) as client:
        if not args.skip_ready:
            await check_ready(client, args.base_url)

        upload = await upload_document(client, args, headers)
        page_id = upload.get("page_id")
        if not page_id:
            raise RuntimeError(f"upload response did not include page_id: {json.dumps(upload)[:700]}")
        print(f"uploaded_page_id={page_id}")

        await expire_document_retention(client, args, headers, page_id)
        print(f"retention_policy=delete_after_review retention_expires_at={args.retention_expires_at}")

        dry_run = await run_retention_cleanup(client, args, headers, dry_run=True)
        errors.extend(validate_dry_run_candidate(dry_run, page_id))
        print(f"dry_run_matched={dry_run.get('matched')} candidates={len(cleanup_candidates(dry_run))}")

        if args.dry_run_only:
            if errors:
                print("retention cleanup dry-run smoke test failed:", file=sys.stderr)
                for error in errors:
                    print(f"  - {error}", file=sys.stderr)
                return 1
            print("retention cleanup dry-run smoke test passed; disposable document was kept")
            print(f"cleanup_page_id={page_id}")
            return 0

        queued = await run_retention_cleanup(client, args, headers, dry_run=False)
        task_id = queued.get("task_id")
        if not task_id:
            raise RuntimeError(f"retention cleanup response did not include task_id: {json.dumps(queued)[:700]}")
        print(f"retention_cleanup_task_id={task_id}")

        task = await wait_for_task_completion(client, args, headers, str(task_id))
        print(f"retention_cleanup_task_status={task.get('status')}")
        errors.extend(
            validate_cleanup_result(
                task.get("result"),
                page_id,
                require_task_result=not args.allow_missing_task_result,
            )
        )

        if await document_exists(client, args, headers, page_id):
            errors.append("expired smoke-test document is still present in document inventory")

        events = await list_document_events(client, args, headers, page_id)
        errors.extend(validate_cleanup_events(events))
        print(f"document_event_count={len(events)}")
        delete_event = find_retention_delete_event(events)

        if not args.skip_post_cleanup_integrity:
            integrity = await fetch_post_cleanup_integrity_report(client, args, headers)
            integrity_summary = integrity.get("summary") or {}
            errors.extend(
                validate_post_cleanup_integrity(
                    integrity,
                    delete_event,
                    require_project_clean=not args.allow_existing_storage_orphans,
                )
            )
            print(
                "post_cleanup_integrity="
                + json.dumps(
                    {
                        "checked": integrity_summary.get("checked"),
                        "orphaned_storage_objects": integrity_summary.get("orphaned_storage_objects"),
                        "orphaned_temporary_files": integrity_summary.get("orphaned_temporary_files"),
                        "include_orphans": integrity.get("include_orphans"),
                    },
                    sort_keys=True,
                )
            )

    if errors:
        print("retention cleanup smoke test failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    print("retention cleanup smoke test passed")
    return 0


def parse_args() -> argparse.Namespace:
    default_run_label = str(int(time.time()))
    parser = argparse.ArgumentParser(description="Smoke-test Content Intelligence expired retention cleanup.")
    parser.add_argument(
        "--base-url",
        default=os.getenv("CSIP_RETENTION_CLEANUP_SMOKE_BASE_URL", "http://localhost:8001"),
    )
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--bearer-token", default=None)
    parser.add_argument("--run-label", default=default_run_label)
    parser.add_argument("--filename", default=f"csip-retention-cleanup-smoke-{default_run_label}.txt")
    parser.add_argument("--retention-expires-at", default=None)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--timeout-seconds", type=float, default=60)
    parser.add_argument("--max-wait-seconds", type=float, default=180)
    parser.add_argument("--poll-interval-seconds", type=float, default=2)
    parser.add_argument("--integrity-limit", type=int, default=500)
    parser.add_argument("--skip-ready", action="store_true")
    parser.add_argument(
        "--dry-run-only",
        action="store_true",
        help="Stop after verifying the cleanup dry-run candidate list.",
    )
    parser.add_argument(
        "--skip-post-cleanup-integrity",
        action="store_true",
        help="Do not run the admin document-integrity orphan scan after cleanup.",
    )
    parser.add_argument(
        "--allow-existing-storage-orphans",
        action="store_true",
        help="Allow unrelated project-level storage orphans, while still rejecting the deleted source key.",
    )
    parser.add_argument(
        "--allow-missing-task-result",
        action="store_true",
        help="Allow older deployments whose task status endpoint does not expose a cleanup result payload.",
    )
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    if args.max_wait_seconds <= 0:
        parser.error("--max-wait-seconds must be greater than zero")
    if args.poll_interval_seconds <= 0:
        parser.error("--poll-interval-seconds must be greater than zero")
    if args.limit <= 0:
        parser.error("--limit must be greater than zero")
    if args.integrity_limit <= 0 or args.integrity_limit > 500:
        parser.error("--integrity-limit must be between 1 and 500")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
