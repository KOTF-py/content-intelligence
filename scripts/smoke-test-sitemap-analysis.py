#!/usr/bin/env python3
"""Smoke-test owner and competitor sitemap analysis against a live Content Intelligence deployment.

The script can optionally trigger owner-domain and competitor crawls, then
verifies durable owner page sitemap metadata, RAG-added provenance, and
competitor comparison sitemap summaries through public project APIs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

import httpx


SUCCESS_STATUSES = {"SUCCESS", "completed", "COMPLETED"}
FAILURE_STATUSES = {"FAILURE", "REVOKED", "failed", "FAILED", "stale", "STALE"}


def auth_headers(args: argparse.Namespace) -> dict[str, str]:
    headers: dict[str, str] = {}
    api_key = args.api_key or os.getenv("CSIP_SITEMAP_SMOKE_API_KEY") or os.getenv("CSIP_API_TOKEN")
    bearer = args.bearer_token or os.getenv("CSIP_SITEMAP_SMOKE_BEARER_TOKEN")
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


def _choose_resource(
    resources: list[dict[str, Any]],
    *,
    requested_id: str | None,
    id_key: str = "id",
) -> dict[str, Any] | None:
    if requested_id:
        return next((item for item in resources if item.get(id_key) == requested_id), None)
    return next((item for item in resources if item.get(id_key)), None)


def choose_domain(domains: list[dict[str, Any]], requested_domain_id: str | None = None) -> dict[str, Any] | None:
    return _choose_resource(domains, requested_id=requested_domain_id)


def choose_competitor(
    competitors: list[dict[str, Any]],
    requested_competitor_id: str | None = None,
) -> dict[str, Any] | None:
    return _choose_resource(competitors, requested_id=requested_competitor_id)


async def list_domains(client: httpx.AsyncClient, args: argparse.Namespace, headers: dict[str, str]) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/projects/{args.project_id}/domains",
        expected={200},
        operation="list project domains",
        headers=headers,
    )
    if not isinstance(body, list):
        raise RuntimeError("domains response was not a list")
    return body


async def list_competitors(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/competitors/{args.project_id}",
        expected={200},
        operation="list competitors",
        headers=headers,
    )
    if not isinstance(body, list):
        raise RuntimeError("competitors response was not a list")
    return body


async def trigger_owned_crawl(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    domain_id: str,
) -> dict[str, Any]:
    return await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/ingest/crawl",
        expected={200},
        operation="trigger owner domain crawl",
        headers=headers,
        json={"domain_id": domain_id},
    )


async def trigger_competitor_analysis(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    competitor_id: str,
) -> dict[str, Any]:
    return await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/competitors/{args.project_id}/{competitor_id}/analyze",
        expected={200},
        operation="trigger competitor analysis",
        headers=headers,
    )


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


async def list_crawl_runs(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/crawl-runs?{urlencode({'limit': 50})}",
        expected={200},
        operation="list crawl runs",
        headers=headers,
    )
    if not isinstance(body, list):
        raise RuntimeError("crawl-runs response was not a list")
    return body


def find_crawl_run(runs: list[dict[str, Any]], crawl_run_id: str) -> dict[str, Any] | None:
    return next((run for run in runs if run.get("id") == crawl_run_id), None)


async def wait_for_task_completion(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    task_id: str,
    label: str,
) -> dict[str, Any]:
    deadline = time.monotonic() + args.max_wait_seconds
    last_status = "unknown"
    while time.monotonic() < deadline:
        task = await get_task_status(client, args, headers, task_id)
        status = str(task.get("status") or "")
        last_status = status or "unknown"
        if status in FAILURE_STATUSES:
            raise RuntimeError(f"{label} task failed: {task.get('error') or task.get('result') or status}")
        if status in SUCCESS_STATUSES:
            return task
        await asyncio.sleep(args.poll_interval_seconds)
    raise TimeoutError(f"{label} task {task_id} did not complete within {args.max_wait_seconds}s; last_status={last_status}")


async def wait_for_crawl_run_completion(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    crawl_run_id: str,
) -> dict[str, Any]:
    deadline = time.monotonic() + args.max_wait_seconds
    last_status = "unknown"
    while time.monotonic() < deadline:
        run = find_crawl_run(await list_crawl_runs(client, args, headers), crawl_run_id)
        if run:
            status = str(run.get("status") or "")
            last_status = status or "unknown"
            if status in FAILURE_STATUSES:
                raise RuntimeError(f"owner crawl run failed: {run.get('last_error') or status}")
            if status in SUCCESS_STATUSES:
                return run
        await asyncio.sleep(args.poll_interval_seconds)
    raise TimeoutError(f"crawl run {crawl_run_id} did not complete within {args.max_wait_seconds}s; last_status={last_status}")


async def list_documents(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents?{urlencode({'limit': args.document_limit})}",
        expected={200},
        operation="list ingested documents",
        headers=headers,
    )
    documents = body.get("documents") if isinstance(body, dict) else None
    if not isinstance(documents, list):
        raise RuntimeError("document inventory response did not include documents")
    return documents


def is_owned_sitemap_document(document: dict[str, Any], *, domain_id: str) -> bool:
    if document.get("domain_id") != domain_id:
        return False
    if document.get("source_type") != "crawl":
        return False
    return bool(
        document.get("sitemap_url")
        or document.get("sitemap_lastmod")
        or document.get("sitemap_changefreq")
        or document.get("sitemap_priority") is not None
    )


def _is_iso_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _latest_iso_timestamp(values: list[Any]) -> str | None:
    parsed: list[tuple[datetime, str]] = []
    for value in values:
        if not _is_iso_timestamp(value):
            continue
        text = str(value).strip()
        parsed.append((datetime.fromisoformat(text.replace("Z", "+00:00")), text))
    if not parsed:
        return None
    return max(parsed, key=lambda item: item[0])[1]


def require_response_id(response: dict[str, Any], key: str, operation: str) -> str:
    value = response.get(key) if isinstance(response, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"{operation} response did not include {key}")
    return value.strip()


def validate_owned_sitemap_documents(
    documents: list[dict[str, Any]],
    *,
    domain_id: str,
    min_pages: int,
    min_sitemap_url_pages: int,
    min_chunked_pages: int,
    min_lastmod_pages: int,
) -> list[str]:
    errors: list[str] = []
    matching = [document for document in documents if is_owned_sitemap_document(document, domain_id=domain_id)]
    if len(matching) < min_pages:
        errors.append(f"expected at least {min_pages} owned sitemap documents, got {len(matching)}")

    sitemap_url_pages = [document for document in matching if document.get("sitemap_url")]
    if len(sitemap_url_pages) < min_sitemap_url_pages:
        errors.append(
            f"expected at least {min_sitemap_url_pages} owned sitemap documents with sitemap_url, "
            f"got {len(sitemap_url_pages)}"
        )

    chunked = [document for document in matching if int(document.get("chunk_count") or 0) > 0]
    if len(chunked) < min_chunked_pages:
        errors.append(f"expected at least {min_chunked_pages} owned sitemap documents with chunks, got {len(chunked)}")

    lastmod_pages = [document for document in matching if _is_iso_timestamp(document.get("sitemap_lastmod"))]
    if len(lastmod_pages) < min_lastmod_pages:
        errors.append(
            f"expected at least {min_lastmod_pages} owned sitemap documents with sitemap_lastmod, got {len(lastmod_pages)}"
        )

    if any(not document.get("created_by_user_id") for document in matching):
        errors.append("one or more owned sitemap documents are missing created_by_user_id provenance")
    if any(not _is_iso_timestamp(document.get("rag_added_at")) for document in matching):
        errors.append("one or more owned sitemap documents are missing valid rag_added_at timestamps")
    return errors


async def get_comparison_summary(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> dict[str, Any]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/competitors/{args.project_id}/comparison",
        expected={200},
        operation="get competitor comparison summary",
        headers=headers,
    )
    if not isinstance(body, dict):
        raise RuntimeError("comparison summary response was not an object")
    return body


def find_competitor_summary(summary: dict[str, Any], competitor_id: str) -> dict[str, Any] | None:
    competitors = summary.get("competitors")
    if not isinstance(competitors, list):
        return None
    return next((item for item in competitors if item.get("competitor_id") == competitor_id), None)


def validate_competitor_sitemap_summary(
    summary: dict[str, Any] | None,
    *,
    competitor_id: str,
    min_pages_indexed: int,
    min_sitemap_metadata_pages: int,
    min_sitemap_url_pages: int,
    min_sitemap_lastmod_pages: int,
) -> list[str]:
    if not summary:
        return [f"competitor summary missing for {competitor_id!r}"]
    errors: list[str] = []
    pages_indexed = int(summary.get("pages_indexed") or 0)
    if pages_indexed < min_pages_indexed:
        errors.append(f"expected competitor pages_indexed >= {min_pages_indexed}, got {pages_indexed}")

    sitemap_summary = summary.get("sitemap_summary") or {}
    metadata_pages = int(sitemap_summary.get("pages_with_sitemap_metadata") or 0)
    if metadata_pages < min_sitemap_metadata_pages:
        errors.append(
            f"expected competitor pages_with_sitemap_metadata >= {min_sitemap_metadata_pages}, got {metadata_pages}"
        )

    sitemap_url_pages = int(sitemap_summary.get("pages_with_sitemap_url") or 0)
    if sitemap_url_pages < min_sitemap_url_pages:
        errors.append(f"expected competitor pages_with_sitemap_url >= {min_sitemap_url_pages}, got {sitemap_url_pages}")

    sitemap_urls = sitemap_summary.get("sitemap_urls")
    has_page_sitemap_url = (
        isinstance(sitemap_urls, list)
        and any(isinstance(item, str) and item.strip() for item in sitemap_urls)
    )
    if min_sitemap_url_pages > 0 and not has_page_sitemap_url:
        errors.append("competitor sitemap summary is missing page-level sitemap_urls")
    if min_sitemap_url_pages > 0 and not summary.get("sitemap_url"):
        errors.append("competitor summary is missing configured or discovered sitemap_url")

    lastmod_pages = int(sitemap_summary.get("pages_with_sitemap_lastmod") or 0)
    if lastmod_pages < min_sitemap_lastmod_pages:
        errors.append(
            f"expected competitor pages_with_sitemap_lastmod >= {min_sitemap_lastmod_pages}, got {lastmod_pages}"
        )
    latest_lastmod = sitemap_summary.get("latest_sitemap_lastmod")
    if min_sitemap_lastmod_pages > 0 and not latest_lastmod:
        errors.append("competitor sitemap summary is missing latest_sitemap_lastmod")
    elif latest_lastmod and not _is_iso_timestamp(latest_lastmod):
        errors.append("competitor sitemap summary has invalid latest_sitemap_lastmod")
    return errors


async def list_strategy_runs(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/strategy/{args.project_id}/runs?{urlencode({'limit': args.strategy_run_limit})}",
        expected={200},
        operation="list strategy runs",
        headers=headers,
    )
    if not isinstance(body, list):
        raise RuntimeError("strategy runs response was not a list")
    return body


def choose_strategy_run(
    runs: list[dict[str, Any]],
    requested_strategy_run_id: str | None = None,
) -> dict[str, Any] | None:
    if requested_strategy_run_id:
        return next((run for run in runs if run.get("id") == requested_strategy_run_id), None)
    completed = next(
        (
            run
            for run in runs
            if run.get("id") and str(run.get("status") or "") in SUCCESS_STATUSES
        ),
        None,
    )
    return completed or next((run for run in runs if run.get("id")), None)


def _input_count(run: dict[str, Any], key: str) -> int:
    input_counts = run.get("input_counts") or {}
    if not isinstance(input_counts, dict):
        return 0
    try:
        return int(input_counts.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _sitemap_snapshot_count(run: dict[str, Any], key: str) -> int:
    snapshot = run.get("sitemap_comparison_snapshot") or {}
    if not isinstance(snapshot, dict):
        return 0
    try:
        return int(snapshot.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _sitemap_snapshot_list_count(run: dict[str, Any], key: str) -> int:
    snapshot = run.get("sitemap_comparison_snapshot") or {}
    if not isinstance(snapshot, dict):
        return 0
    rows = snapshot.get(key) or []
    return len(rows) if isinstance(rows, list) else 0


def _positive_count(value: Any) -> bool:
    try:
        return int(value or 0) > 0
    except (TypeError, ValueError):
        return False


def _source_id_slug(value: Any) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return slug or "unknown"


def _sitemap_source_id(source_type: str, value: Any) -> str:
    return f"sitemap:{source_type}:{_source_id_slug(value)}"


def _normalized_url(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().rstrip("/")


def _sitemap_source_rows(run: dict[str, Any], key: str) -> list[dict[str, Any]]:
    snapshot = run.get("sitemap_comparison_snapshot") or {}
    if not isinstance(snapshot, dict):
        return []
    rows = snapshot.get(key) or []
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _valid_sitemap_source_row(row: dict[str, Any]) -> bool:
    return bool(
        row.get("source_id")
        and row.get("url")
        and row.get("sitemap_url")
        and _positive_count(row.get("pages_with_sitemap_metadata"))
        and _positive_count(row.get("pages_with_sitemap_url"))
        and _positive_count(row.get("pages_with_sitemap_lastmod"))
        and _is_iso_timestamp(row.get("latest_sitemap_lastmod"))
    )


def _sitemap_source_ledger_count(run: dict[str, Any], key: str) -> int:
    return len([row for row in _sitemap_source_rows(run, key) if _valid_sitemap_source_row(row)])


def _sitemap_source_ledger_match_count(
    run: dict[str, Any],
    key: str,
    *,
    source_kind: str,
    resource_id: str | None = None,
    resource_url: str | None = None,
) -> int:
    expected_url = _normalized_url(resource_url)
    expected_source_id = _sitemap_source_id(f"source:{source_kind}", expected_url) if expected_url else None
    id_keys = {
        "owned": ("domain_id", "owned_domain_id"),
        "competitor": ("competitor_id", "competitor_domain_id"),
    }.get(source_kind, ())

    matches = []
    for row in _sitemap_source_rows(run, key):
        if not _valid_sitemap_source_row(row):
            continue
        row_matches_id = bool(resource_id and any(row.get(key_name) == resource_id for key_name in id_keys))
        if resource_id:
            if row_matches_id:
                matches.append(row)
            continue
        row_url = _normalized_url(row.get("url"))
        row_matches_url = bool(expected_url and row_url == expected_url)
        row_matches_source_id = bool(expected_source_id and row.get("source_id") == expected_source_id)
        if row_matches_url or row_matches_source_id:
            matches.append(row)
    return len(matches)


def _query_intent_gap_count(run: dict[str, Any]) -> int:
    snapshot = run.get("sitemap_comparison_snapshot") or {}
    if not isinstance(snapshot, dict):
        return 0
    query_intent = snapshot.get("query_intent_coverage") or {}
    if not isinstance(query_intent, dict):
        return 0
    gaps = query_intent.get("gaps") or []
    return len(gaps) if isinstance(gaps, list) else 0


def validate_strategy_sitemap_context(
    run: dict[str, Any] | None,
    *,
    owned_domain_id: str | None = None,
    owned_domain_url: str | None = None,
    competitor_id: str | None = None,
    competitor_url: str | None = None,
    require_topic_gaps: bool = False,
    require_intent_gaps: bool = False,
    require_query_intent_gaps: bool = False,
    require_source_ledger: bool = False,
) -> list[str]:
    if not run:
        return ["strategy sitemap context check could not find a strategy run"]
    errors: list[str] = []
    status = str(run.get("status") or "")
    if status and status not in SUCCESS_STATUSES:
        errors.append(f"strategy run is not completed: status={status}")
    if _input_count(run, "owned_domains") <= 0:
        errors.append("strategy run input_counts missing owned_domains")
    if _input_count(run, "owned_pages") <= 0:
        errors.append("strategy run input_counts missing owned_pages")
    if _sitemap_snapshot_count(run, "owned_page_count") <= 0:
        errors.append("strategy run sitemap snapshot missing owned_page_count")
    if _input_count(run, "competitors") <= 0:
        errors.append("strategy run input_counts missing competitors")
    if _input_count(run, "competitor_pages") <= 0:
        errors.append("strategy run input_counts missing competitor_pages")
    if _sitemap_snapshot_count(run, "competitor_page_count") <= 0:
        errors.append("strategy run sitemap snapshot missing competitor_page_count")
    if require_topic_gaps and _sitemap_snapshot_list_count(run, "topic_coverage_gaps") <= 0:
        errors.append("strategy run sitemap snapshot missing topic_coverage_gaps")
    if require_intent_gaps and _sitemap_snapshot_list_count(run, "intent_gaps") <= 0:
        errors.append("strategy run sitemap snapshot missing intent_gaps")
    if require_query_intent_gaps and _query_intent_gap_count(run) <= 0:
        errors.append("strategy run sitemap snapshot missing query_intent_coverage.gaps")
    if require_source_ledger:
        if not (owned_domain_id or owned_domain_url):
            errors.append("strategy sitemap source-ledger check missing selected owned domain context")
        if not (competitor_id or competitor_url):
            errors.append("strategy sitemap source-ledger check missing selected competitor context")
        if _sitemap_source_ledger_count(run, "owned_sitemap_sources") <= 0:
            errors.append("strategy run sitemap snapshot missing owned_sitemap_sources")
        elif (owned_domain_id or owned_domain_url) and _sitemap_source_ledger_match_count(
            run,
            "owned_sitemap_sources",
            source_kind="owned",
            resource_id=owned_domain_id,
            resource_url=owned_domain_url,
        ) <= 0:
            errors.append("strategy run sitemap snapshot missing selected owned domain in owned_sitemap_sources")
        if _sitemap_source_ledger_count(run, "competitor_sitemap_sources") <= 0:
            errors.append("strategy run sitemap snapshot missing competitor_sitemap_sources")
        elif (competitor_id or competitor_url) and _sitemap_source_ledger_match_count(
            run,
            "competitor_sitemap_sources",
            source_kind="competitor",
            resource_id=competitor_id,
            resource_url=competitor_url,
        ) <= 0:
            errors.append(
                "strategy run sitemap snapshot missing selected competitor in competitor_sitemap_sources"
            )
    return errors


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    headers = auth_headers(args)
    if not headers:
        print("No auth configured. Pass --api-key, --bearer-token, or set CSIP_SITEMAP_SMOKE_API_KEY.", file=sys.stderr)
        return 2

    errors: list[str] = []
    selected_domain_id: str | None = None
    selected_domain_url: str | None = None
    selected_competitor_id: str | None = None
    selected_competitor_url: str | None = None
    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        if not args.skip_ready:
            await check_ready(client, args.base_url)

        if not args.skip_owned:
            domain = choose_domain(await list_domains(client, args, headers), args.domain_id)
            if not domain:
                raise RuntimeError("no owned domain found; pass --domain-id or add a project domain")
            domain_id = domain["id"]
            selected_domain_id = str(domain_id)
            selected_domain_url = str(domain.get("url") or "") or None
            print(f"owned_domain_id={domain_id} url={domain.get('url')!r} sitemap_url={domain.get('sitemap_url')!r}")

            if args.trigger_owned_crawl:
                crawl = await trigger_owned_crawl(client, args, headers, domain_id)
                print(f"owned_crawl_task_id={crawl.get('task_id')} crawl_run_id={crawl.get('crawl_run_id')}")
                crawl_task_id = require_response_id(crawl, "task_id", "owner crawl")
                crawl_run_id = require_response_id(crawl, "crawl_run_id", "owner crawl")
                if crawl_task_id:
                    await wait_for_task_completion(
                        client,
                        args,
                        headers,
                        task_id=crawl_task_id,
                        label="owner crawl",
                    )
                run_record = await wait_for_crawl_run_completion(
                    client,
                    args,
                    headers,
                    crawl_run_id=crawl_run_id,
                )
                print(
                    "owned_crawl_run="
                    + json.dumps(
                        {
                            "status": run_record.get("status"),
                            "pages_crawled": run_record.get("pages_crawled"),
                            "chunks_created": run_record.get("chunks_created"),
                        },
                        sort_keys=True,
                    )
                )

            documents = await list_documents(client, args, headers)
            owned_errors = validate_owned_sitemap_documents(
                documents,
                domain_id=domain_id,
                min_pages=args.min_owned_sitemap_pages,
                min_sitemap_url_pages=args.min_owned_sitemap_url_pages,
                min_chunked_pages=args.min_owned_chunked_pages,
                min_lastmod_pages=args.min_owned_sitemap_lastmod_pages,
            )
            matching_count = len([item for item in documents if is_owned_sitemap_document(item, domain_id=domain_id)])
            sitemap_url_count = len(
                [
                    item
                    for item in documents
                    if is_owned_sitemap_document(item, domain_id=domain_id) and item.get("sitemap_url")
                ]
            )
            lastmod_count = len(
                [
                    item
                    for item in documents
                    if is_owned_sitemap_document(item, domain_id=domain_id)
                    and _is_iso_timestamp(item.get("sitemap_lastmod"))
                ]
            )
            latest_lastmod = _latest_iso_timestamp(
                [
                    item.get("sitemap_lastmod")
                    for item in documents
                    if is_owned_sitemap_document(item, domain_id=domain_id)
                ]
            )
            print(
                f"owned_sitemap_documents={matching_count} "
                f"owned_sitemap_url_pages={sitemap_url_count} "
                f"owned_sitemap_lastmod_pages={lastmod_count} "
                f"latest_owned_sitemap_lastmod={latest_lastmod}"
            )
            errors.extend(owned_errors)

        if not args.skip_competitor:
            competitor = choose_competitor(await list_competitors(client, args, headers), args.competitor_id)
            if not competitor:
                raise RuntimeError("no competitor found; pass --competitor-id or add a project competitor")
            competitor_id = competitor["id"]
            selected_competitor_id = str(competitor_id)
            selected_competitor_url = str(competitor.get("url") or "") or None
            print(f"competitor_id={competitor_id} url={competitor.get('url')!r}")

            if args.trigger_competitor_analysis:
                analysis = await trigger_competitor_analysis(client, args, headers, competitor_id)
                print(f"competitor_task_id={analysis.get('task_id')}")
                competitor_task_id = require_response_id(analysis, "task_id", "competitor analysis")
                await wait_for_task_completion(
                    client,
                    args,
                    headers,
                    task_id=competitor_task_id,
                    label="competitor analysis",
                )

            comparison = await get_comparison_summary(client, args, headers)
            competitor_summary = find_competitor_summary(comparison, competitor_id)
            if competitor_summary:
                sitemap_summary = competitor_summary.get("sitemap_summary") or {}
                print(
                    "competitor_sitemap_summary="
                    + json.dumps(
                        {
                            "pages_indexed": competitor_summary.get("pages_indexed"),
                            "sitemap_url": competitor_summary.get("sitemap_url"),
                            "pages_with_sitemap_metadata": sitemap_summary.get("pages_with_sitemap_metadata"),
                            "pages_with_sitemap_url": sitemap_summary.get("pages_with_sitemap_url"),
                            "pages_with_sitemap_lastmod": sitemap_summary.get("pages_with_sitemap_lastmod"),
                            "latest_sitemap_lastmod": sitemap_summary.get("latest_sitemap_lastmod"),
                            "sitemap_urls": sitemap_summary.get("sitemap_urls"),
                        },
                        sort_keys=True,
                    )
                )
            errors.extend(
                validate_competitor_sitemap_summary(
                    competitor_summary,
                    competitor_id=competitor_id,
                    min_pages_indexed=args.min_competitor_pages,
                    min_sitemap_metadata_pages=args.min_competitor_sitemap_metadata_pages,
                    min_sitemap_url_pages=args.min_competitor_sitemap_url_pages,
                    min_sitemap_lastmod_pages=args.min_competitor_sitemap_pages,
                )
            )

        if args.require_strategy_sitemap_context:
            strategy_run = choose_strategy_run(
                await list_strategy_runs(client, args, headers),
                args.strategy_run_id,
            )
            if strategy_run:
                snapshot = strategy_run.get("sitemap_comparison_snapshot") or {}
                input_counts = strategy_run.get("input_counts") or {}
                strategy_context = {
                    "strategy_run_id": strategy_run.get("id"),
                    "status": strategy_run.get("status"),
                    "owned_domains": input_counts.get("owned_domains")
                    if isinstance(input_counts, dict)
                    else None,
                    "owned_pages": input_counts.get("owned_pages") if isinstance(input_counts, dict) else None,
                    "competitors": input_counts.get("competitors") if isinstance(input_counts, dict) else None,
                    "competitor_pages": input_counts.get("competitor_pages")
                    if isinstance(input_counts, dict)
                    else None,
                    "owned_page_count": snapshot.get("owned_page_count") if isinstance(snapshot, dict) else None,
                    "competitor_page_count": snapshot.get("competitor_page_count")
                    if isinstance(snapshot, dict)
                    else None,
                    "topic_coverage_gap_count": _sitemap_snapshot_list_count(strategy_run, "topic_coverage_gaps"),
                    "intent_gap_count": _sitemap_snapshot_list_count(strategy_run, "intent_gaps"),
                    "query_intent_gap_count": _query_intent_gap_count(strategy_run),
                    "owned_sitemap_source_count": _sitemap_source_ledger_count(
                        strategy_run,
                        "owned_sitemap_sources",
                    ),
                    "selected_owned_sitemap_source_count": _sitemap_source_ledger_match_count(
                        strategy_run,
                        "owned_sitemap_sources",
                        source_kind="owned",
                        resource_id=selected_domain_id,
                        resource_url=selected_domain_url,
                    ),
                    "competitor_sitemap_source_count": _sitemap_source_ledger_count(
                        strategy_run,
                        "competitor_sitemap_sources",
                    ),
                    "selected_competitor_sitemap_source_count": _sitemap_source_ledger_match_count(
                        strategy_run,
                        "competitor_sitemap_sources",
                        source_kind="competitor",
                        resource_id=selected_competitor_id,
                        resource_url=selected_competitor_url,
                    ),
                }
                print("strategy_sitemap_context=" + json.dumps(strategy_context, sort_keys=True))
            errors.extend(
                validate_strategy_sitemap_context(
                    strategy_run,
                    owned_domain_id=selected_domain_id,
                    owned_domain_url=selected_domain_url,
                    competitor_id=selected_competitor_id,
                    competitor_url=selected_competitor_url,
                    require_topic_gaps=args.require_strategy_topic_sitemap_gaps,
                    require_intent_gaps=args.require_strategy_intent_sitemap_gaps,
                    require_query_intent_gaps=args.require_strategy_query_intent_gaps,
                    require_source_ledger=args.require_strategy_sitemap_source_ledger,
                )
            )

    if errors:
        print("sitemap analysis smoke test failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    print("sitemap analysis smoke test passed")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke-test Content Intelligence owner and competitor sitemap analysis.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_SITEMAP_SMOKE_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--domain-id", default=None)
    parser.add_argument("--competitor-id", default=None)
    parser.add_argument("--strategy-run-id", default=None)
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--bearer-token", default=None)
    parser.add_argument("--trigger-owned-crawl", action="store_true")
    parser.add_argument("--trigger-competitor-analysis", action="store_true")
    parser.add_argument(
        "--require-strategy-sitemap-context",
        action="store_true",
        help=(
            "Require a recent or selected StrategyRun to show owned and competitor "
            "sitemap inputs in input_counts and sitemap_comparison_snapshot."
        ),
    )
    parser.add_argument(
        "--require-strategy-topic-sitemap-gaps",
        action="store_true",
        help="Require the selected StrategyRun sitemap snapshot to include topic_coverage_gaps.",
    )
    parser.add_argument(
        "--require-strategy-intent-sitemap-gaps",
        action="store_true",
        help="Require the selected StrategyRun sitemap snapshot to include intent_gaps.",
    )
    parser.add_argument(
        "--require-strategy-query-intent-gaps",
        action="store_true",
        help="Require the selected StrategyRun sitemap snapshot to include query_intent_coverage.gaps.",
    )
    parser.add_argument(
        "--require-strategy-sitemap-source-ledger",
        action="store_true",
        help="Require the selected StrategyRun sitemap snapshot to include owned and competitor sitemap source rows.",
    )
    parser.add_argument("--skip-owned", action="store_true")
    parser.add_argument("--skip-competitor", action="store_true")
    parser.add_argument("--min-owned-sitemap-pages", type=int, default=1)
    parser.add_argument("--min-owned-sitemap-url-pages", type=int, default=1)
    parser.add_argument("--min-owned-chunked-pages", type=int, default=1)
    parser.add_argument("--min-owned-sitemap-lastmod-pages", type=int, default=1)
    parser.add_argument("--min-competitor-pages", type=int, default=1)
    parser.add_argument("--min-competitor-sitemap-metadata-pages", type=int, default=1)
    parser.add_argument("--min-competitor-sitemap-url-pages", type=int, default=1)
    parser.add_argument("--min-competitor-sitemap-pages", type=int, default=1)
    parser.add_argument("--document-limit", type=int, default=500)
    parser.add_argument("--strategy-run-limit", type=int, default=20)
    parser.add_argument("--max-wait-seconds", type=float, default=600)
    parser.add_argument("--poll-interval-seconds", type=float, default=5)
    parser.add_argument("--timeout-seconds", type=float, default=60)
    parser.add_argument("--skip-ready", action="store_true")
    args = parser.parse_args()
    if args.skip_owned and args.skip_competitor:
        parser.error("cannot skip both owner and competitor verification")
    if (
        args.require_strategy_topic_sitemap_gaps
        or args.require_strategy_intent_sitemap_gaps
        or args.require_strategy_query_intent_gaps
        or args.require_strategy_sitemap_source_ledger
    ):
        args.require_strategy_sitemap_context = True
    for field in (
        "min_owned_sitemap_pages",
        "min_owned_sitemap_url_pages",
        "min_owned_chunked_pages",
        "min_owned_sitemap_lastmod_pages",
        "min_competitor_pages",
        "min_competitor_sitemap_metadata_pages",
        "min_competitor_sitemap_url_pages",
        "min_competitor_sitemap_pages",
    ):
        if getattr(args, field) < 0:
            parser.error(f"--{field.replace('_', '-')} must be zero or greater")
    if args.document_limit <= 0 or args.document_limit > 500:
        parser.error("--document-limit must be between 1 and 500")
    if args.strategy_run_limit <= 0 or args.strategy_run_limit > 100:
        parser.error("--strategy-run-limit must be between 1 and 100")
    if args.max_wait_seconds <= 0:
        parser.error("--max-wait-seconds must be greater than zero")
    if args.poll_interval_seconds <= 0:
        parser.error("--poll-interval-seconds must be greater than zero")
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
