#!/usr/bin/env python3
"""Smoke-test retained source and pgvector integrity for one Content Intelligence project."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from typing import Any
from urllib.parse import urlencode

import httpx


def auth_headers(args: argparse.Namespace) -> dict[str, str]:
    headers: dict[str, str] = {}
    api_key = args.api_key or os.getenv("CSIP_DOCUMENT_INTEGRITY_SMOKE_API_KEY") or os.getenv("CSIP_API_TOKEN")
    bearer = args.bearer_token or os.getenv("CSIP_DOCUMENT_INTEGRITY_SMOKE_BEARER_TOKEN")
    if api_key:
        headers["X-API-Key"] = api_key
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    return headers


def _json_body(response: httpx.Response) -> Any:
    if response.headers.get("content-type", "").startswith("application/json"):
        return response.json()
    return {}


def _short_body(response: httpx.Response) -> str:
    body = _json_body(response)
    if body:
        return json.dumps(body, sort_keys=True)[:700]
    return response.text[:700]


async def check_ready(client: httpx.AsyncClient, base_url: str) -> None:
    for path in ("/health", "/health/ready"):
        response = await client.get(f"{base_url}{path}")
        response.raise_for_status()


def _bool_param(value: bool) -> str:
    return "true" if value else "false"


def _vector_drift_sources(report: dict[str, Any]) -> list[dict[str, Any]]:
    sources = report.get("sources") or []
    return [
        source
        for source in sources
        if source.get("status") == "ok"
        and source.get("vector_status") in {"missing", "stale"}
    ]


def _repairable_vector_drift_sources(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        source
        for source in _vector_drift_sources(report)
        if source.get("repairable") is True and source.get("repair_action") == "reindex"
    ]


def _storage_orphan_objects(report: dict[str, Any]) -> list[dict[str, Any]]:
    objects = report.get("orphaned_storage_objects") or []
    return [item for item in objects if isinstance(item, dict)]


def _temporary_storage_orphan_objects(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for item in _storage_orphan_objects(report)
        if item.get("status") == "orphaned_temporary_file"
    ]


def _final_storage_orphan_objects(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for item in _storage_orphan_objects(report)
        if item.get("status") != "orphaned_temporary_file"
    ]


def _repair_endpoint_url(base_url: str, source: dict[str, Any]) -> str:
    document_source_id = source.get("document_source_id") or "<unknown>"
    endpoint = source.get("repair_endpoint")
    if not isinstance(endpoint, str) or not endpoint:
        raise RuntimeError(f"source {document_source_id} is missing a repair endpoint")
    if "://" in endpoint or not endpoint.startswith("/api/v1/ingest/") or not endpoint.endswith("/reindex"):
        raise RuntimeError(f"source {document_source_id} has an unsafe repair endpoint: {endpoint!r}")
    page_id = source.get("page_id")
    if not page_id or f"/documents/{page_id}/reindex" not in endpoint:
        raise RuntimeError(f"source {document_source_id} repair endpoint does not target its page reindex route")
    return f"{base_url}{endpoint}"


async def fetch_integrity_report(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> dict[str, Any]:
    query = urlencode(
        {
            "limit": args.limit,
            "include_ok": _bool_param(args.include_ok),
            "include_orphans": _bool_param(args.include_orphans),
        }
    )
    response = await client.get(
        f"{args.base_url}/api/v1/admin/projects/{args.project_id}/documents/integrity?{query}",
        headers=headers,
    )
    body = _json_body(response)
    if response.status_code >= 400:
        raise RuntimeError(f"document integrity check failed {response.status_code}: {_short_body(response)}")
    if not isinstance(body, dict):
        raise RuntimeError("document integrity response was not an object")
    return body


async def repair_vector_drift(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    report: dict[str, Any],
) -> list[dict[str, Any]]:
    repair_sources = _repairable_vector_drift_sources(report)
    if len(repair_sources) > args.max_vector_repairs:
        raise RuntimeError(
            f"refusing to repair {len(repair_sources)} vector drift rows; "
            f"--max-vector-repairs is {args.max_vector_repairs}"
        )

    repaired: list[dict[str, Any]] = []
    for source in repair_sources:
        repair_url = _repair_endpoint_url(args.base_url, source)
        response = await client.post(repair_url, headers=headers)
        if response.status_code >= 400:
            document_source_id = source.get("document_source_id") or "<unknown>"
            raise RuntimeError(
                f"repair failed for source {document_source_id} "
                f"with {response.status_code}: {_short_body(response)}"
            )
        repaired.append({
            "document_source_id": source.get("document_source_id"),
            "page_id": source.get("page_id"),
            "repair_endpoint": source.get("repair_endpoint"),
            "status_code": response.status_code,
        })
    return repaired


async def cleanup_storage_orphans(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    report: dict[str, Any],
) -> list[dict[str, Any]]:
    if report.get("include_orphans") is not True:
        raise RuntimeError("storage orphan cleanup requires include_orphans=true")
    if report.get("orphan_scan_error"):
        raise RuntimeError(f"refusing orphan cleanup because orphan scan failed: {report['orphan_scan_error']}")

    temporary_orphans = _temporary_storage_orphan_objects(report)
    if temporary_orphans:
        raise RuntimeError(
            "storage orphan cleanup found temporary write remnants; "
            "rerun with --cleanup-temporary-storage-orphans before --cleanup-storage-orphans"
        )

    orphaned = _final_storage_orphan_objects(report)
    if len(orphaned) > args.max_storage_orphan_cleanups:
        raise RuntimeError(
            f"refusing to clean up {len(orphaned)} storage orphan rows; "
            f"--max-storage-orphan-cleanups is {args.max_storage_orphan_cleanups}"
        )

    cleanup_url = (
        f"{args.base_url}/api/v1/admin/projects/"
        f"{args.project_id}/documents/storage-orphans/delete"
    )
    cleaned: list[dict[str, Any]] = []
    for item in orphaned:
        storage_key = item.get("storage_key")
        storage_backend = item.get("storage_backend")
        if not isinstance(storage_key, str) or not storage_key:
            raise RuntimeError("orphan cleanup row is missing storage_key")
        if storage_backend not in {"filesystem", "s3"}:
            raise RuntimeError(f"orphan cleanup row has unsupported backend: {storage_backend!r}")
        response = await client.post(
            cleanup_url,
            headers=headers,
            json={
                "storage_backend": storage_backend,
                "storage_bucket": item.get("storage_bucket"),
                "storage_key": storage_key,
            },
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"storage orphan cleanup failed for {storage_key} "
                f"with {response.status_code}: {_short_body(response)}"
            )
        body = _json_body(response)
        cleaned.append({
            "storage_backend": storage_backend,
            "storage_bucket": item.get("storage_bucket"),
            "storage_key": storage_key,
            "status_code": response.status_code,
            "source_storage_deleted": body.get("source_storage_deleted") if isinstance(body, dict) else None,
            "audit_event_id": body.get("audit_event_id") if isinstance(body, dict) else None,
        })
    return cleaned


async def cleanup_temporary_storage_orphans(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    report: dict[str, Any],
) -> dict[str, Any] | None:
    if report.get("include_orphans") is not True:
        raise RuntimeError("temporary storage orphan cleanup requires include_orphans=true")
    if report.get("orphan_scan_error"):
        raise RuntimeError(f"refusing temporary orphan cleanup because orphan scan failed: {report['orphan_scan_error']}")

    temporary_orphans = _temporary_storage_orphan_objects(report)
    if not temporary_orphans:
        return None
    if len(temporary_orphans) > args.max_temporary_storage_orphan_cleanups:
        raise RuntimeError(
            f"refusing to clean up {len(temporary_orphans)} temporary storage orphan rows; "
            f"--max-temporary-storage-orphan-cleanups is {args.max_temporary_storage_orphan_cleanups}"
        )

    cleanup_url = (
        f"{args.base_url}/api/v1/admin/projects/"
        f"{args.project_id}/documents/storage-temporary-orphans/cleanup"
    )
    response = await client.post(
        cleanup_url,
        headers=headers,
        json={
            "min_age_seconds": args.temporary_storage_orphan_min_age_seconds,
            "limit": args.max_temporary_storage_orphan_cleanups,
        },
    )
    if response.status_code >= 400:
        raise RuntimeError(
            f"temporary storage orphan cleanup failed with "
            f"{response.status_code}: {_short_body(response)}"
        )
    body = _json_body(response)
    if not isinstance(body, dict):
        raise RuntimeError("temporary storage orphan cleanup response was not an object")
    return body


def validate_integrity_report(report: dict[str, Any], args: argparse.Namespace) -> list[str]:
    errors: list[str] = []
    summary = report.get("summary")
    if not isinstance(summary, dict):
        return ["document integrity response did not include a summary object"]

    checked = int(summary.get("checked") or 0)
    failed = int(summary.get("failed") or 0)
    if checked < args.min_checked:
        errors.append(f"checked {checked} retained sources; expected at least {args.min_checked}")
    if report.get("healthy") is not True:
        errors.append(f"expected healthy=true, got {report.get('healthy')!r}")
    if report.get("include_orphans") is not args.include_orphans:
        errors.append(
            f"include_orphans expected {args.include_orphans!r}, got {report.get('include_orphans')!r}"
        )
    if failed:
        errors.append(f"summary.failed expected 0, got {failed}")

    failure_fields = [
        "missing",
        "corrupt",
        "error",
        "vector_missing",
        "vector_stale",
        "failed_retained_sources",
        "orphaned_storage_objects",
        "orphaned_temporary_files",
        "failed_source_cleanup_events",
    ]
    for field in failure_fields:
        value = int(summary.get(field) or 0)
        if value:
            errors.append(f"summary.{field} expected 0, got {value}")

    if report.get("vector_scan_error"):
        errors.append(f"vector scan error: {report['vector_scan_error']}")
    if report.get("orphan_scan_error"):
        errors.append(f"orphan scan error: {report['orphan_scan_error']}")
    if report.get("sources_truncated") and not args.allow_truncated_report_rows:
        errors.append("integrity report source rows were truncated; increase --limit or inspect the admin report")
    if report.get("orphaned_storage_objects_truncated") and not args.allow_truncated_report_rows:
        errors.append("integrity report orphan rows were truncated; increase --limit or inspect the admin report")

    sources = report.get("sources") or []
    if getattr(args, "require_vector_repair_actions", True):
        vector_drift_count = int(summary.get("vector_missing") or 0) + int(summary.get("vector_stale") or 0)
        drift_sources = _vector_drift_sources(report)
        if vector_drift_count and not drift_sources:
            errors.append("vector drift summary did not include repairable source rows")
        for source in sources:
            vector_status = source.get("vector_status")
            source_status = source.get("status")
            if vector_status not in {"missing", "stale"} or source_status != "ok":
                continue
            document_source_id = source.get("document_source_id") or "<unknown>"
            page_id = source.get("page_id")
            repair_endpoint = source.get("repair_endpoint") or ""
            if source.get("repairable") is not True or source.get("repair_action") != "reindex":
                errors.append(
                    f"source {document_source_id} has {vector_status} vectors without a reindex repair action"
                )
                continue
            if not page_id or f"/documents/{page_id}/reindex" not in repair_endpoint:
                errors.append(
                    f"source {document_source_id} repair endpoint does not target its page reindex route"
                )

    if sources and not args.include_ok and not args.allow_reported_sources:
        errors.append(f"expected no reported source issues, got {len(sources)}")

    orphaned = report.get("orphaned_storage_objects") or []
    if orphaned and not args.allow_reported_sources:
        errors.append(f"expected no orphaned storage objects, got {len(orphaned)}")

    return errors


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    headers = auth_headers(args)
    if not headers:
        print(
            "No auth configured. Pass --api-key, --bearer-token, or set CSIP_DOCUMENT_INTEGRITY_SMOKE_API_KEY.",
            file=sys.stderr,
        )
        return 2

    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        if not args.skip_ready:
            await check_ready(client, args.base_url)
        report = await fetch_integrity_report(client, args, headers)
        repaired: list[dict[str, Any]] = []
        temporary_cleanup: dict[str, Any] | None = None
        cleaned_orphans: list[dict[str, Any]] = []
        if args.repair_vector_drift:
            repaired = await repair_vector_drift(client, args, headers, report)
            if repaired:
                report = await fetch_integrity_report(client, args, headers)
        if args.cleanup_temporary_storage_orphans:
            temporary_cleanup = await cleanup_temporary_storage_orphans(client, args, headers, report)
            if temporary_cleanup:
                report = await fetch_integrity_report(client, args, headers)
        if args.cleanup_storage_orphans:
            cleaned_orphans = await cleanup_storage_orphans(client, args, headers, report)
            if cleaned_orphans:
                report = await fetch_integrity_report(client, args, headers)

    errors = validate_integrity_report(report, args)
    summary = report.get("summary") or {}
    print(
        f"project_id={report.get('project_id') or args.project_id} "
        f"checked={summary.get('checked')} failed={summary.get('failed')} "
        f"affected_sources={summary.get('failed_retained_sources', 0)} "
        f"vector_missing={summary.get('vector_missing', 0)} "
        f"vector_stale={summary.get('vector_stale', 0)} "
        f"orphans={summary.get('orphaned_storage_objects', 0)} "
        f"cleanup_failures={summary.get('failed_source_cleanup_events', 0)} "
        f"repairs={len(repaired)} "
        f"temporary_orphan_cleanups={int((temporary_cleanup or {}).get('deleted') or 0)} "
        f"orphan_cleanups={len(cleaned_orphans)} "
        f"healthy={report.get('healthy')}"
    )
    if args.print_report:
        print(json.dumps(report, indent=2, sort_keys=True, default=str))

    if errors:
        print("document integrity smoke test failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    print("document integrity smoke test passed")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke-test Content Intelligence retained source and pgvector integrity.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_DOCUMENT_INTEGRITY_SMOKE_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--bearer-token", default=None)
    parser.add_argument("--timeout-seconds", type=float, default=30)
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--min-checked", type=int, default=1)
    parser.add_argument("--include-ok", action="store_true")
    parser.add_argument(
        "--skip-orphan-scan",
        action="store_true",
        help="Do not ask the admin integrity endpoint to scan external filesystem/S3 orphans.",
    )
    parser.add_argument(
        "--allow-reported-sources",
        action="store_true",
        help="Allow non-empty sources/orphaned_storage_objects arrays while still requiring failed counts to be zero.",
    )
    parser.add_argument(
        "--allow-truncated-report-rows",
        action="store_true",
        help="Allow the endpoint to truncate returned source/orphan rows after the full integrity scan.",
    )
    parser.add_argument(
        "--skip-vector-repair-action-check",
        action="store_true",
        help="Do not require vector drift rows to include a reindex repair action.",
    )
    parser.add_argument(
        "--repair-vector-drift",
        action="store_true",
        help="Run repairable vector-missing/stale reindex actions, then fetch and validate the integrity report again.",
    )
    parser.add_argument(
        "--max-vector-repairs",
        type=int,
        default=25,
        help="Maximum number of vector drift reindex repairs to run in one smoke-test invocation.",
    )
    parser.add_argument(
        "--cleanup-temporary-storage-orphans",
        action="store_true",
        help="Delete stale temporary retained-source write remnants through the temp-only admin cleanup endpoint, then re-check integrity.",
    )
    parser.add_argument(
        "--temporary-storage-orphan-min-age-seconds",
        type=int,
        default=3600,
        help="Minimum age for temporary retained-source write remnants before cleanup.",
    )
    parser.add_argument(
        "--max-temporary-storage-orphan-cleanups",
        type=int,
        default=50,
        help="Maximum number of temporary storage orphan cleanup actions to allow in one smoke-test invocation.",
    )
    parser.add_argument(
        "--cleanup-storage-orphans",
        action="store_true",
        help="Delete investigated final-name external storage orphans through the audited admin cleanup endpoint, then re-check integrity.",
    )
    parser.add_argument(
        "--max-storage-orphan-cleanups",
        type=int,
        default=10,
        help="Maximum number of storage orphan cleanup actions to run in one smoke-test invocation.",
    )
    parser.add_argument("--skip-ready", action="store_true")
    parser.add_argument("--print-report", action="store_true")
    args = parser.parse_args()
    args.include_orphans = not args.skip_orphan_scan
    args.require_vector_repair_actions = not args.skip_vector_repair_action_check
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    if args.limit <= 0:
        parser.error("--limit must be greater than zero")
    if args.min_checked < 0:
        parser.error("--min-checked must be zero or greater")
    if args.max_vector_repairs < 1:
        parser.error("--max-vector-repairs must be greater than zero")
    if args.temporary_storage_orphan_min_age_seconds < 60:
        parser.error("--temporary-storage-orphan-min-age-seconds must be at least 60")
    if args.max_temporary_storage_orphan_cleanups < 1:
        parser.error("--max-temporary-storage-orphan-cleanups must be greater than zero")
    if args.max_storage_orphan_cleanups < 1:
        parser.error("--max-storage-orphan-cleanups must be greater than zero")
    if args.cleanup_temporary_storage_orphans and not args.include_orphans:
        parser.error("--cleanup-temporary-storage-orphans requires orphan scanning; remove --skip-orphan-scan")
    if args.cleanup_storage_orphans and not args.include_orphans:
        parser.error("--cleanup-storage-orphans requires orphan scanning; remove --skip-orphan-scan")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
