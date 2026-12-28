#!/usr/bin/env python3
"""Smoke-test live Content Intelligence runtime readiness.

This gate verifies the public health endpoints before deeper project-specific
smoke tests run. It is intentionally read-only.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

from csip_readiness_checks import REQUIRED_READY_CHECKS, readiness_failures  # noqa: E402


async def check_ready(client: httpx.AsyncClient, base_url: str) -> dict[str, Any]:
    health_response = await client.get(f"{base_url}/health")
    health_response.raise_for_status()

    ready_response = await client.get(f"{base_url}/health/ready")
    try:
        payload = ready_response.json()
    except ValueError:
        payload = {}

    if not isinstance(payload, dict):
        payload = {}

    failures = readiness_failures(payload)
    if ready_response.status_code >= 400 or payload.get("status") != "ok" or failures:
        detail = "; ".join(failures) if failures else ready_response.text[:700]
        raise RuntimeError(f"Content Intelligence readiness check failed ({ready_response.status_code}): {detail}")
    return payload


async def run(args: argparse.Namespace) -> int:
    base_url = args.base_url.rstrip("/")
    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            payload = await check_ready(client, base_url)
        except Exception as exc:
            print(f"readiness smoke test failed: {exc}", file=sys.stderr)
            return 1

    checks = payload.get("checks") if isinstance(payload, dict) else {}
    ready_count = sum(
        1
        for check_name in REQUIRED_READY_CHECKS
        if isinstance(checks, dict)
        and isinstance(checks.get(check_name), dict)
        and checks[check_name].get("ok") is True
    )
    print(
        f"readiness smoke test passed: status={payload.get('status')} "
        f"checks={ready_count}/{len(REQUIRED_READY_CHECKS)}"
    )
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke-test Content Intelligence runtime readiness.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_READINESS_SMOKE_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--timeout-seconds", type=float, default=15)
    parser.add_argument("--json", action="store_true", help="Print the readiness payload after validation.")
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
