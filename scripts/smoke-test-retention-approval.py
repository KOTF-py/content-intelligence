#!/usr/bin/env python3
"""Smoke-test the regulated document retention approval workflow.

The script creates a disposable upload, marks it retention-protected, requests
peer approval, approves it as a second actor, deletes it with the approved
reference, and verifies the approval row was consumed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from typing import Any

import httpx


def _headers(api_key: str | None, bearer_token: str | None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if api_key:
        headers["X-API-Key"] = api_key
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    return headers


def requester_headers(args: argparse.Namespace) -> dict[str, str]:
    return _headers(
        args.requester_api_key
        or os.getenv("CSIP_RETENTION_SMOKE_REQUESTER_API_KEY")
        or os.getenv("CSIP_API_TOKEN"),
        args.requester_bearer_token or os.getenv("CSIP_RETENTION_SMOKE_REQUESTER_BEARER_TOKEN"),
    )


def reviewer_headers(args: argparse.Namespace) -> dict[str, str]:
    return _headers(
        args.reviewer_api_key or os.getenv("CSIP_RETENTION_SMOKE_REVIEWER_API_KEY"),
        args.reviewer_bearer_token or os.getenv("CSIP_RETENTION_SMOKE_REVIEWER_BEARER_TOKEN"),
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


def build_document_payload(args: argparse.Namespace) -> bytes:
    content = (
        "# Content Intelligence Retention Approval Smoke Test\n\n"
        "This disposable document validates protected RAG deletion governance, "
        "peer approval, retained source cleanup, and pgvector chunk removal.\n\n"
        f"run={args.run_label}\n"
    )
    return content.encode("utf-8")


async def upload_document(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> dict[str, Any]:
    payload = build_document_payload(args)
    return await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/ingest/upload",
        expected={200, 201},
        operation="upload document",
        headers=headers,
        data={"project_id": args.project_id},
        files={"file": (args.filename, payload, "text/plain")},
    )


async def protect_document(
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
        operation="protect document retention",
        headers=headers,
        json={"retention_policy": "permanent", "legal_hold": True},
    )


async def create_approval(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    page_id: str,
) -> dict[str, Any]:
    return await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/{page_id}/retention-approval-requests",
        expected={201},
        operation="create retention approval request",
        headers=headers,
        json={
            "reason": args.request_reason,
            "approval_reference": args.approval_reference,
        },
    )


async def review_approval(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    approval_id: str,
) -> dict[str, Any]:
    return await checked_request(
        client,
        "PATCH",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/retention-approval-requests/{approval_id}",
        expected={200},
        operation="approve retention request",
        headers=headers,
        json={"status": "approved", "note": args.review_note},
    )


async def delete_with_approval(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    page_id: str,
) -> dict[str, Any]:
    return await checked_request(
        client,
        "DELETE",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/{page_id}",
        expected={200},
        operation="delete protected document with approval",
        headers=headers,
        json={
            "override_retention": True,
            "override_reason": args.override_reason,
            "approval_reference": args.approval_reference,
        },
    )


async def list_approvals(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    page_id: str,
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/retention-approval-requests?page_id={page_id}&limit=20",
        expected={200},
        operation="list retention approvals",
        headers=headers,
    )
    approvals = body.get("approvals") if isinstance(body, dict) else None
    if not isinstance(approvals, list):
        raise RuntimeError("retention approval list response did not include approvals")
    return approvals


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


def find_approval(approvals: list[dict[str, Any]], approval_id: str) -> dict[str, Any] | None:
    return next((approval for approval in approvals if approval.get("id") == approval_id), None)


def validate_final_approval(approval: dict[str, Any] | None, *, expect_consumed: bool) -> list[str]:
    if not approval:
        return ["created approval was not returned by the approval list endpoint"]
    status = approval.get("status")
    if expect_consumed and status != "consumed":
        return [f"expected approval status consumed, got {status!r}"]
    if not expect_consumed and status != "approved":
        return [f"expected approval status approved, got {status!r}"]
    if expect_consumed and not approval.get("consumed_by_user_id"):
        return ["consumed approval is missing consumed_by_user_id"]
    if not approval.get("reviewed_by_user_id"):
        return ["approval is missing reviewed_by_user_id"]
    return []


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    requester = requester_headers(args)
    reviewer = reviewer_headers(args)
    if not requester:
        print("Requester auth missing. Pass --requester-bearer-token or --requester-api-key.", file=sys.stderr)
        return 2
    if not reviewer:
        print("Reviewer auth missing. Pass --reviewer-bearer-token or --reviewer-api-key.", file=sys.stderr)
        return 2

    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        if not args.skip_ready:
            await check_ready(client, args.base_url)

        upload = await upload_document(client, args, requester)
        page_id = upload.get("page_id")
        if not page_id:
            raise RuntimeError(f"upload response did not include page_id: {json.dumps(upload)[:700]}")
        print(f"uploaded_page_id={page_id}")

        await protect_document(client, args, requester, page_id)
        print("document_retention=permanent legal_hold=true")

        approval = await create_approval(client, args, requester, page_id)
        approval_id = approval.get("id")
        if not approval_id:
            raise RuntimeError(f"approval response did not include id: {json.dumps(approval)[:700]}")
        print(f"approval_id={approval_id} reference={args.approval_reference}")

        reviewed = await review_approval(client, args, reviewer, approval_id)
        if reviewed.get("status") != "approved":
            raise RuntimeError(f"approval did not reach approved status: {json.dumps(reviewed)[:700]}")
        print(f"reviewed_by={reviewed.get('reviewed_by_user_id')}")

        if args.keep_document:
            approvals = await list_approvals(client, args, requester, page_id)
            errors = validate_final_approval(find_approval(approvals, approval_id), expect_consumed=False)
            if errors:
                for error in errors:
                    print(f"  - {error}", file=sys.stderr)
                return 1
            print("retention approval smoke test passed without deletion; protected test document was kept")
            print(f"cleanup_page_id={page_id} approval_reference={args.approval_reference}")
            return 0

        deleted = await delete_with_approval(client, args, requester, page_id)
        if not deleted.get("deleted"):
            raise RuntimeError(f"delete response did not confirm deletion: {json.dumps(deleted)[:700]}")
        print(
            "deleted=true "
            f"deleted_chunks={deleted.get('deleted_chunks')} "
            f"source_storage_deleted={deleted.get('source_storage_deleted')}"
        )

        approvals = await list_approvals(client, args, requester, page_id)
        expect_consumed = not args.allow_unconsumed_approval
        errors = validate_final_approval(find_approval(approvals, approval_id), expect_consumed=expect_consumed)
        if await document_exists(client, args, requester, page_id):
            errors.append("deleted smoke-test document is still present in document inventory")

    if errors:
        print("retention approval smoke test failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    print("retention approval smoke test passed")
    return 0


def parse_args() -> argparse.Namespace:
    default_run_label = str(int(time.time()))
    parser = argparse.ArgumentParser(description="Smoke-test regulated Content Intelligence retention approval deletion.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_RETENTION_SMOKE_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--requester-api-key", default=None)
    parser.add_argument("--requester-bearer-token", default=None)
    parser.add_argument("--reviewer-api-key", default=None)
    parser.add_argument("--reviewer-bearer-token", default=None)
    parser.add_argument("--run-label", default=default_run_label)
    parser.add_argument("--filename", default=f"csip-retention-smoke-{default_run_label}.txt")
    parser.add_argument("--approval-reference", default=f"RETENTION-SMOKE-{default_run_label}")
    parser.add_argument("--request-reason", default="Automated retention approval smoke test")
    parser.add_argument("--review-note", default="Automated peer approval smoke test")
    parser.add_argument("--override-reason", default="Automated approved retention deletion smoke test")
    parser.add_argument("--timeout-seconds", type=float, default=60)
    parser.add_argument("--skip-ready", action="store_true")
    parser.add_argument("--keep-document", action="store_true", help="Stop after approval and leave the protected upload in place.")
    parser.add_argument(
        "--allow-unconsumed-approval",
        action="store_true",
        help="Allow delete success without approval consumption for non-regulated environments.",
    )
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
