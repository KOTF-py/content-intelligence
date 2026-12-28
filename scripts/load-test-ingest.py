#!/usr/bin/env python3
"""Concurrent ingestion load test for Content Intelligence.

This script targets an existing project and uploads synthetic text documents
through the public ingestion API. It is intended for production-readiness drills
against real PostgreSQL plus the configured retained-source storage backend.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

from csip_readiness_checks import REQUIRED_READY_CHECKS, readiness_failures  # noqa: E402


@dataclass
class Result:
    index: int
    ok: bool
    status_code: int | None
    elapsed_ms: float
    error: str | None = None
    response: dict[str, Any] | None = None
    download_ok: bool | None = None
    delete_ok: bool | None = None


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * pct
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def build_payload(index: int, payload_bytes: int) -> bytes:
    prefix = (
        f"# Content Intelligence Load Test Document {index}\n\n"
        "This synthetic retained source exercises manual upload ingestion, "
        "document source storage, pgvector indexing, and audit events.\n\n"
    )
    topic = f"enterprise durability topic {index % 17}"
    body = (prefix + (topic + "\n") * 32).encode("utf-8")
    if len(body) >= payload_bytes:
        return body[:payload_bytes]
    return body + (b"x" * (payload_bytes - len(body)))


def auth_headers(args: argparse.Namespace) -> dict[str, str]:
    headers: dict[str, str] = {}
    api_key = args.api_key or os.getenv("CSIP_LOAD_TEST_API_KEY") or os.getenv("CSIP_API_TOKEN")
    bearer = args.bearer_token or os.getenv("CSIP_LOAD_TEST_BEARER_TOKEN")
    if api_key:
        headers["X-API-Key"] = api_key
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    return headers


async def check_ready(client: httpx.AsyncClient, base_url: str) -> None:
    health_response = await client.get(f"{base_url}/health")
    health_response.raise_for_status()

    ready_response = await client.get(f"{base_url}/health/ready")
    try:
        payload = ready_response.json()
    except ValueError:
        payload = {}

    failures = readiness_failures(payload if isinstance(payload, dict) else {})
    if ready_response.status_code >= 400 or payload.get("status") != "ok" or failures:
        detail = "; ".join(failures) if failures else ready_response.text[:500]
        raise RuntimeError(
            f"Content Intelligence readiness check failed before load test "
            f"({ready_response.status_code}): {detail}"
        )


async def upload_one(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    index: int,
) -> Result:
    payload = build_payload(index, args.payload_bytes)
    expected_sha256 = hashlib.sha256(payload).hexdigest()
    filename = f"csip-load-{int(time.time())}-{index}.txt"
    start = time.perf_counter()
    try:
        response = await client.post(
            f"{args.base_url}/api/v1/ingest/upload",
            headers=headers,
            data={"project_id": args.project_id},
            files={"file": (filename, payload, "text/plain")},
        )
        elapsed_ms = (time.perf_counter() - start) * 1000
        body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        ok = 200 <= response.status_code < 300
        result = Result(index=index, ok=ok, status_code=response.status_code, elapsed_ms=elapsed_ms, response=body)
        if not ok:
            result.error = json.dumps(body)[:500] if body else response.text[:500]
            return result

        if args.verify_download:
            page_id = body.get("page_id")
            if not page_id:
                result.ok = False
                result.download_ok = False
                result.error = "Upload response did not include page_id for download verification"
                return result
            source_response = await client.get(
                f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/{page_id}/source",
                headers=headers,
            )
            source_response.raise_for_status()
            actual_sha256 = hashlib.sha256(source_response.content).hexdigest()
            header_sha256 = source_response.headers.get("x-csip-source-sha256")
            result.download_ok = actual_sha256 == expected_sha256 and header_sha256 == expected_sha256
            if not result.download_ok:
                result.ok = False
                result.error = "Retained source download checksum mismatch"
        if args.delete_after:
            page_id = body.get("page_id")
            if not page_id:
                result.ok = False
                result.delete_ok = False
                result.error = "Upload response did not include page_id for cleanup"
                return result
            delete_response = await client.request(
                "DELETE",
                f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/{page_id}",
                headers=headers,
                json={},
            )
            result.delete_ok = 200 <= delete_response.status_code < 300
            if not result.delete_ok:
                result.ok = False
                result.error = f"Cleanup delete failed with {delete_response.status_code}: {delete_response.text[:500]}"
        return result
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - start) * 1000
        return Result(index=index, ok=False, status_code=None, elapsed_ms=elapsed_ms, error=str(exc))


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    headers = auth_headers(args)
    if not headers:
        print("No auth configured. Pass --api-key, --bearer-token, or set CSIP_LOAD_TEST_API_KEY.", file=sys.stderr)
        return 2

    limits = httpx.Limits(max_connections=max(args.concurrency * 2, 10), max_keepalive_connections=args.concurrency)
    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
        if not args.skip_ready:
            await check_ready(client, args.base_url)

        semaphore = asyncio.Semaphore(args.concurrency)

        async def guarded(index: int) -> Result:
            async with semaphore:
                return await upload_one(client, args, headers, index)

        started = time.perf_counter()
        results = await asyncio.gather(*(guarded(i) for i in range(args.requests)))
        total_elapsed = time.perf_counter() - started

    successes = [result for result in results if result.ok]
    failures = [result for result in results if not result.ok]
    latencies = [result.elapsed_ms for result in results]
    error_rate = len(failures) / max(len(results), 1)
    throughput = len(results) / total_elapsed if total_elapsed > 0 else 0.0

    print(f"requests={len(results)} concurrency={args.concurrency} payload_bytes={args.payload_bytes}")
    print(f"successes={len(successes)} failures={len(failures)} error_rate={error_rate:.2%}")
    print(f"throughput={throughput:.2f} uploads/sec total_elapsed={total_elapsed:.2f}s")
    print(
        "latency_ms "
        f"min={min(latencies):.1f} "
        f"p50={statistics.median(latencies):.1f} "
        f"p95={percentile(latencies, 0.95):.1f} "
        f"max={max(latencies):.1f}"
    )

    if args.verify_download:
        verified = sum(1 for result in results if result.download_ok)
        print(f"download_verified={verified}/{len(results)}")
    if args.delete_after:
        deleted = sum(1 for result in results if result.delete_ok)
        print(f"cleanup_deleted={deleted}/{len(results)}")

    if failures:
        print("failures:")
        for result in failures[: args.print_failures]:
            print(
                f"  index={result.index} status={result.status_code} "
                f"elapsed_ms={result.elapsed_ms:.1f} error={result.error}"
            )

    if error_rate > args.max_error_rate:
        print(f"error_rate {error_rate:.2%} exceeded threshold {args.max_error_rate:.2%}", file=sys.stderr)
        return 1
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Load-test Content Intelligence manual upload ingestion.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_LOAD_TEST_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--bearer-token", default=None)
    parser.add_argument("--requests", type=int, default=50)
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--payload-bytes", type=int, default=4096)
    parser.add_argument("--timeout-seconds", type=float, default=60)
    parser.add_argument("--max-error-rate", type=float, default=0.0)
    parser.add_argument("--verify-download", action="store_true")
    parser.add_argument("--delete-after", action="store_true")
    parser.add_argument("--skip-ready", action="store_true")
    parser.add_argument("--print-failures", type=int, default=10)
    args = parser.parse_args()
    if args.requests <= 0:
        parser.error("--requests must be greater than zero")
    if args.concurrency <= 0:
        parser.error("--concurrency must be greater than zero")
    if args.payload_bytes <= 0:
        parser.error("--payload-bytes must be greater than zero")
    if args.max_error_rate < 0 or args.max_error_rate > 1:
        parser.error("--max-error-rate must be between 0 and 1")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
