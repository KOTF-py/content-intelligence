#!/usr/bin/env python3
"""Smoke-test Content Intelligence strategy generation and evidence citations.

This script is intended for production-readiness drills against a live Content Intelligence
deployment. It can trigger a strategy run, wait for completion, then verify that
stored recommendations are backed by structured, traceable evidence items.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from typing import Any
from urllib.parse import urlparse

import httpx


ALLOWED_EVIDENCE_SOURCE_TYPES = {"gap", "seo", "owned_page", "competitor_page", "sitemap"}
SUCCESS_STATUSES = {"SUCCESS", "completed", "COMPLETED"}
FAILURE_STATUSES = {"FAILURE", "REVOKED", "failed", "FAILED"}
SUCCEEDED_ATTEMPT_STATUSES = {"succeeded", "success", "completed"}


def _is_openai_generation_model(model: str) -> bool:
    normalized = model.strip().lower()
    return (
        normalized.startswith("gpt-")
        or normalized.startswith("chatgpt-")
        or re.fullmatch(r"o\d(?:[-\w.]*)?", normalized) is not None
    )


def auth_headers(args: argparse.Namespace) -> dict[str, str]:
    headers: dict[str, str] = {}
    api_key = args.api_key or os.getenv("CSIP_STRATEGY_SMOKE_API_KEY") or os.getenv("CSIP_API_TOKEN")
    bearer = args.bearer_token or os.getenv("CSIP_STRATEGY_SMOKE_BEARER_TOKEN")
    if api_key:
        headers["X-API-Key"] = api_key
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    return headers


async def check_ready(client: httpx.AsyncClient, base_url: str) -> None:
    for path in ("/health", "/health/ready"):
        response = await client.get(f"{base_url}{path}")
        response.raise_for_status()


def _json_body(response: httpx.Response) -> dict[str, Any]:
    if response.headers.get("content-type", "").startswith("application/json"):
        return response.json()
    return {}


def require_response_id(body: dict[str, Any], key: str, operation: str) -> str:
    value = body.get(key) if isinstance(body, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"{operation} response did not include {key}")
    return value.strip()


async def trigger_strategy_run(
    client: httpx.AsyncClient,
    base_url: str,
    project_id: str,
    headers: dict[str, str],
) -> tuple[str | None, str]:
    response = await client.post(
        f"{base_url}/api/v1/strategy/{project_id}/generate",
        headers=headers,
    )
    body = _json_body(response)
    if response.status_code >= 400:
        raise RuntimeError(
            f"strategy generate failed {response.status_code}: "
            f"{json.dumps(body)[:500] or response.text[:500]}"
        )
    task_id = require_response_id(body, "task_id", "strategy generate")
    strategy_run_id = require_response_id(body, "strategy_run_id", "strategy generate")
    return task_id, strategy_run_id


async def get_task_status(
    client: httpx.AsyncClient,
    base_url: str,
    task_id: str,
    headers: dict[str, str],
) -> dict[str, Any]:
    response = await client.get(f"{base_url}/api/v1/tasks/{task_id}", headers=headers)
    body = _json_body(response)
    if response.status_code >= 400:
        raise RuntimeError(
            f"task status failed {response.status_code}: "
            f"{json.dumps(body)[:500] or response.text[:500]}"
        )
    return body


async def list_strategy_runs(
    client: httpx.AsyncClient,
    base_url: str,
    project_id: str,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    response = await client.get(f"{base_url}/api/v1/strategy/{project_id}/runs?limit=50", headers=headers)
    body = response.json() if response.headers.get("content-type", "").startswith("application/json") else []
    if response.status_code >= 400:
        raise RuntimeError(
            f"strategy runs failed {response.status_code}: "
            f"{json.dumps(body)[:500] or response.text[:500]}"
        )
    if not isinstance(body, list):
        raise RuntimeError("strategy runs response was not a list")
    return body


async def get_strategy_run(
    client: httpx.AsyncClient,
    base_url: str,
    project_id: str,
    strategy_run_id: str,
    headers: dict[str, str],
) -> dict[str, Any] | None:
    runs = await list_strategy_runs(client, base_url, project_id, headers)
    return next((run for run in runs if run.get("id") == strategy_run_id), None)


async def wait_for_strategy_run(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    task_id: str | None,
    strategy_run_id: str,
) -> dict[str, Any]:
    deadline = time.monotonic() + args.max_wait_seconds
    last_status = "unknown"
    while time.monotonic() < deadline:
        if task_id:
            task = await get_task_status(client, args.base_url, task_id, headers)
            task_status = str(task.get("status") or "")
            if task_status:
                last_status = f"task:{task_status}"
            if task_status in FAILURE_STATUSES:
                raise RuntimeError(f"strategy task failed: {task.get('error') or task.get('result') or task_status}")

        run = await get_strategy_run(client, args.base_url, args.project_id, strategy_run_id, headers)
        if run:
            run_status = str(run.get("status") or "")
            last_status = f"run:{run_status}"
            if run_status in FAILURE_STATUSES:
                raise RuntimeError(f"strategy run failed: {run.get('error') or run_status}")
            if run_status in SUCCESS_STATUSES or run_status == "completed":
                return run

        await asyncio.sleep(args.poll_interval_seconds)

    raise TimeoutError(
        f"strategy run {strategy_run_id} did not complete within "
        f"{args.max_wait_seconds}s; last_status={last_status}"
    )


async def fetch_recommendations(
    client: httpx.AsyncClient,
    base_url: str,
    project_id: str,
    strategy_run_id: str,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    response = await client.get(
        f"{base_url}/api/v1/strategy/{project_id}/recommendations?strategy_run_id={strategy_run_id}",
        headers=headers,
    )
    body = response.json() if response.headers.get("content-type", "").startswith("application/json") else []
    if response.status_code >= 400:
        raise RuntimeError(
            f"recommendations failed {response.status_code}: "
            f"{json.dumps(body)[:500] or response.text[:500]}"
        )
    if not isinstance(body, list):
        raise RuntimeError("recommendations response was not a list")
    return body


def validate_run_metadata(run: dict[str, Any], args: argparse.Namespace) -> list[str]:
    errors: list[str] = []
    status = str(run.get("status") or "")
    provider = str(run.get("llm_provider") or "")
    model = str(run.get("llm_model") or "")
    prompt_version = str(run.get("prompt_version") or "")
    expected_provider = "any" if args.allow_non_openai else args.expect_provider
    if status and status not in SUCCESS_STATUSES:
        errors.append(f"expected completed strategy run, got status={status}")
    if expected_provider != "any" and provider != expected_provider:
        errors.append(f"expected {expected_provider}-backed strategy run, got provider={provider or 'missing'}")
    if expected_provider == "openai" and not _is_openai_generation_model(model):
        errors.append(f"expected OpenAI/GPT model for GPT smoke test, got model={model or 'missing'}")
    if expected_provider == "heuristic" and model:
        errors.append(f"expected heuristic fallback run to have no llm_model, got model={model}")
    if args.prompt_version and prompt_version != args.prompt_version:
        errors.append(f"expected prompt_version={args.prompt_version}, got {prompt_version or 'missing'}")
    if int(run.get("recommendation_count") or 0) < args.min_recommendations:
        errors.append(
            f"run recommendation_count {run.get('recommendation_count')} below minimum {args.min_recommendations}"
        )
    if not getattr(args, "skip_llm_attempt_check", False):
        errors.extend(_validate_llm_attempts(run, expected_provider))
    errors.extend(_validate_required_input_context(run, getattr(args, "require_input_context", [])))
    errors.extend(_validate_evidence_quality_audit(run, args))
    errors.extend(_validate_input_quality_audit(run, args))
    return errors


def _validate_llm_attempts(run: dict[str, Any], expected_provider: str) -> list[str]:
    if expected_provider == "any":
        return []
    attempts = run.get("llm_attempts") or []
    if not isinstance(attempts, list):
        return ["llm_attempts is not a list"]

    run_model = str(run.get("llm_model") or "")
    require_model_match = _requires_attempt_model_match(expected_provider, run_model)
    mismatched_attempt_models: list[str] = []
    for attempt in attempts:
        if not isinstance(attempt, dict):
            continue
        provider = str(attempt.get("provider") or "")
        status = str(attempt.get("status") or "").lower()
        model = str(attempt.get("model") or "")
        if provider != expected_provider or status not in SUCCEEDED_ATTEMPT_STATUSES:
            continue
        if expected_provider == "openai" and not _is_openai_generation_model(model):
            continue
        if require_model_match and model != run_model:
            mismatched_attempt_models.append(model or "missing")
            continue
        return []

    if mismatched_attempt_models:
        observed = ", ".join(sorted(set(mismatched_attempt_models)))
        return [
            f"expected llm_attempts to include a succeeded {expected_provider} attempt "
            f"matching run llm_model={run_model}, got {observed}"
        ]
    if expected_provider == "openai":
        return ["expected llm_attempts to include a succeeded OpenAI/GPT attempt"]
    return [f"expected llm_attempts to include a succeeded {expected_provider} attempt"]


def _requires_attempt_model_match(expected_provider: str, run_model: str) -> bool:
    if not run_model:
        return False
    if expected_provider == "heuristic":
        return False
    if expected_provider == "openai":
        return _is_openai_generation_model(run_model)
    return True


def _input_count(run: dict[str, Any], key: str) -> int:
    input_counts = run.get("input_counts") or {}
    if not isinstance(input_counts, dict):
        return 0
    try:
        return int(input_counts.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _evidence_quality_audit(run: dict[str, Any]) -> dict[str, Any] | None:
    input_counts = run.get("input_counts") or {}
    if not isinstance(input_counts, dict):
        return None
    audit = input_counts.get("evidence_quality")
    return audit if isinstance(audit, dict) else None


def _input_quality_audit(run: dict[str, Any]) -> dict[str, Any] | None:
    input_counts = run.get("input_counts") or {}
    if not isinstance(input_counts, dict):
        return None
    audit = input_counts.get("input_quality")
    return audit if isinstance(audit, dict) else None


def _int_audit_value(audit: dict[str, Any], key: str) -> int:
    try:
        return int(audit.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _non_negative_int_audit_value(audit: dict[str, Any], key: str) -> int | None:
    value = audit.get(key)
    if not isinstance(value, int) or value < 0:
        return None
    return value


def _float_value(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed == parsed else None


def _validate_evidence_quality_audit(run: dict[str, Any], args: argparse.Namespace) -> list[str]:
    if not getattr(args, "require_evidence_quality_audit", False):
        return []

    audit = _evidence_quality_audit(run)
    if audit is None:
        return ["strategy run input_counts missing evidence_quality audit"]

    errors: list[str] = []
    recommendation_count = int(run.get("recommendation_count") or 0)
    persisted_count = _int_audit_value(audit, "persisted_recommendation_count")
    raw_count = _int_audit_value(audit, "raw_recommendation_count")
    required_min = _int_audit_value(audit, "required_min_evidence_items")
    target_min = _int_audit_value(audit, "target_min_evidence_items")
    total_evidence = _int_audit_value(audit, "total_evidence_items")
    without_evidence = _int_audit_value(audit, "recommendations_without_evidence")
    dropped_without_evidence = _int_audit_value(audit, "dropped_without_evidence")
    dropped_invalid = _int_audit_value(audit, "dropped_invalid_recommendations")
    raw_model_evidence = _non_negative_int_audit_value(audit, "raw_model_evidence_items")
    accepted_model_evidence = _non_negative_int_audit_value(audit, "accepted_model_evidence_items")
    dropped_model_evidence = _non_negative_int_audit_value(audit, "dropped_model_evidence_items")
    fallback_evidence = _non_negative_int_audit_value(audit, "fallback_evidence_items")
    dropped_reasons = audit.get("dropped_model_evidence_reasons")

    if persisted_count != recommendation_count:
        errors.append(
            "evidence_quality persisted_recommendation_count "
            f"{persisted_count} does not match run recommendation_count {recommendation_count}"
        )
    if raw_count < persisted_count:
        errors.append(
            f"evidence_quality raw_recommendation_count {raw_count} below persisted count {persisted_count}"
        )
    if raw_count < persisted_count + dropped_without_evidence + dropped_invalid:
        errors.append(
            "evidence_quality raw_recommendation_count "
            f"{raw_count} below persisted+dropped count "
            f"{persisted_count + dropped_without_evidence + dropped_invalid}"
        )
    if required_min < 1:
        errors.append("evidence_quality required_min_evidence_items must be at least 1")
    if target_min < required_min:
        errors.append("evidence_quality target_min_evidence_items below required minimum")
    if recommendation_count > 0 and total_evidence < recommendation_count:
        errors.append(
            f"evidence_quality total_evidence_items {total_evidence} below recommendation_count {recommendation_count}"
        )
    if without_evidence:
        errors.append(
            f"evidence_quality reports {without_evidence} persisted recommendations without evidence"
        )
    for key, value in {
        "raw_model_evidence_items": raw_model_evidence,
        "accepted_model_evidence_items": accepted_model_evidence,
        "dropped_model_evidence_items": dropped_model_evidence,
        "fallback_evidence_items": fallback_evidence,
    }.items():
        if value is None:
            errors.append(f"evidence_quality {key} is missing or invalid")
    if (
        raw_model_evidence is not None
        and accepted_model_evidence is not None
        and dropped_model_evidence is not None
        and raw_model_evidence != accepted_model_evidence + dropped_model_evidence
    ):
        errors.append("evidence_quality raw_model_evidence_items must equal accepted+dropped model evidence items")
    if not isinstance(dropped_reasons, dict) or not all(
        isinstance(reason, str) and isinstance(count, int) and count >= 0
        for reason, count in (dropped_reasons or {}).items()
    ):
        errors.append("evidence_quality dropped_model_evidence_reasons must map reasons to non-negative integers")
    return errors


def _validate_input_quality_audit(run: dict[str, Any], args: argparse.Namespace) -> list[str]:
    if not getattr(args, "require_input_quality_audit", False):
        return []

    audit = _input_quality_audit(run)
    if audit is None:
        return ["strategy run input_counts missing input_quality audit"]

    errors: list[str] = []
    warnings = audit.get("warnings")
    if not isinstance(warnings, list):
        return ["input_quality warnings must be a list"]

    warning_count = _int_audit_value(audit, "warning_count")
    info_count = _int_audit_value(audit, "info_count")
    actual_warning_count = 0
    actual_info_count = 0

    for index, warning in enumerate(warnings):
        prefix = f"input_quality.warnings[{index}]"
        if not isinstance(warning, dict):
            errors.append(f"{prefix} must be an object")
            continue
        code = str(warning.get("code") or "").strip()
        severity = str(warning.get("severity") or "").strip()
        field = str(warning.get("field") or "").strip()
        message = str(warning.get("message") or "").strip()
        if not code:
            errors.append(f"{prefix} missing code")
        if severity not in {"warning", "info"}:
            errors.append(f"{prefix} has invalid severity={severity or 'missing'}")
        elif severity == "warning":
            actual_warning_count += 1
        else:
            actual_info_count += 1
        if not field:
            errors.append(f"{prefix} missing field")
        if not message:
            errors.append(f"{prefix} missing message")

    if warning_count != actual_warning_count:
        errors.append(
            f"input_quality warning_count {warning_count} does not match warnings list {actual_warning_count}"
        )
    if info_count != actual_info_count:
        errors.append(
            f"input_quality info_count {info_count} does not match warnings list {actual_info_count}"
        )

    stale_thresholds = audit.get("stale_threshold_days")
    if not isinstance(stale_thresholds, dict) or not stale_thresholds:
        errors.append("input_quality stale_threshold_days is missing or invalid")
    elif not all(isinstance(key, str) and isinstance(value, int) and value > 0 for key, value in stale_thresholds.items()):
        errors.append("input_quality stale_threshold_days must map timestamp fields to positive day thresholds")

    sitemap_signal_counts = audit.get("sitemap_signal_counts")
    if sitemap_signal_counts is not None:
        if not isinstance(sitemap_signal_counts, dict):
            errors.append("input_quality sitemap_signal_counts must be an object when present")
        elif not all(
            isinstance(key, str) and isinstance(value, int) and value >= 0
            for key, value in sitemap_signal_counts.items()
        ):
            errors.append("input_quality sitemap_signal_counts must map signal fields to non-negative integers")

    return errors


def _sitemap_count(run: dict[str, Any], key: str) -> int:
    snapshot = run.get("sitemap_comparison_snapshot") or {}
    if not isinstance(snapshot, dict):
        return 0
    try:
        return int(snapshot.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _query_intent_rows(run: dict[str, Any]) -> int:
    snapshot = run.get("sitemap_comparison_snapshot") or {}
    if not isinstance(snapshot, dict):
        return 0
    query_intent = snapshot.get("query_intent_coverage") or {}
    if not isinstance(query_intent, dict):
        return 0
    rows = query_intent.get("intent_demand") or []
    return len(rows) if isinstance(rows, list) else 0


def _validate_required_input_context(run: dict[str, Any], contexts: list[str]) -> list[str]:
    errors: list[str] = []
    for context in contexts:
        if context == "gaps" and _input_count(run, "gaps") <= 0:
            errors.append("required strategy input context missing: gaps")
        elif context == "seo" and _input_count(run, "seo_items") <= 0:
            errors.append("required strategy input context missing: seo")
        elif context == "seo_intent" and _input_count(run, "seo_intent_segments") <= 0:
            errors.append("required strategy input context missing: seo_intent")
        elif context == "owned_sitemap" and (
            _input_count(run, "owned_domains") <= 0
            or _input_count(run, "owned_pages") <= 0
            or _sitemap_count(run, "owned_page_count") <= 0
        ):
            errors.append("required strategy input context missing: owned_sitemap")
        elif context == "competitor" and _input_count(run, "competitors") <= 0:
            errors.append("required strategy input context missing: competitor")
        elif context == "competitor_sitemap" and (
            _input_count(run, "competitors") <= 0
            or _input_count(run, "competitor_pages") <= 0
            or _sitemap_count(run, "competitor_page_count") <= 0
        ):
            errors.append("required strategy input context missing: competitor_sitemap")
        elif context == "query_intent" and (
            _input_count(run, "seo_intent_segments") <= 0
            or _query_intent_rows(run) <= 0
        ):
            errors.append("required strategy input context missing: query_intent")
    return errors


def _is_http_url(value: Any) -> bool:
    parsed = urlparse(str(value or "").strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _validate_evidence_item(item: dict[str, Any], item_prefix: str) -> list[str]:
    errors: list[str] = []
    source_type = item.get("source_type")
    label = str(item.get("label") or "").strip()
    source_id = str(item.get("source_id") or "").strip()
    metric = str(item.get("metric") or "").strip()

    if source_type not in ALLOWED_EVIDENCE_SOURCE_TYPES:
        errors.append(f"{item_prefix} unsupported source_type={source_type!r}")
    if not label:
        errors.append(f"{item_prefix} missing label")
    if not metric:
        errors.append(f"{item_prefix} missing metric")

    if source_type == "gap" and not source_id:
        errors.append(f"{item_prefix} gap citation missing source_id")
    elif source_type in {"owned_page", "competitor_page"} and not _is_http_url(item.get("url")):
        errors.append(f"{item_prefix} {source_type} citation missing valid url")
    elif source_type == "sitemap" and not source_id.startswith("sitemap:"):
        errors.append(f"{item_prefix} sitemap citation missing sitemap source_id")

    return errors


def _validate_recommendation_evidence_quality(
    rec: dict[str, Any],
    *,
    evidence_count: int,
    prefix: str,
) -> list[str]:
    quality = rec.get("evidence_quality")
    if not isinstance(quality, dict):
        return [f"{prefix} missing evidence_quality metadata"]

    errors: list[str] = []
    evidence_item_count = _int_audit_value(quality, "evidence_item_count")
    if evidence_item_count != evidence_count:
        errors.append(
            f"{prefix} evidence_quality evidence_item_count {evidence_item_count} "
            f"does not match evidence items {evidence_count}"
        )

    source_types = quality.get("source_types")
    if not isinstance(source_types, list) or not all(isinstance(item, str) for item in source_types):
        errors.append(f"{prefix} evidence_quality source_types is missing or invalid")

    base_priority = _float_value(quality.get("base_priority"))
    adjusted_priority = _float_value(quality.get("adjusted_priority"))
    rec_priority = _float_value(rec.get("priority"))
    if base_priority is None:
        errors.append(f"{prefix} evidence_quality base_priority is missing or invalid")
    if adjusted_priority is None:
        errors.append(f"{prefix} evidence_quality adjusted_priority is missing or invalid")
    if adjusted_priority is not None and rec_priority is not None and abs(adjusted_priority - rec_priority) > 0.0001:
        errors.append(
            f"{prefix} evidence_quality adjusted_priority {adjusted_priority} "
            f"does not match recommendation priority {rec_priority}"
        )

    priority_adjusted = quality.get("priority_adjusted")
    if not isinstance(priority_adjusted, bool):
        errors.append(f"{prefix} evidence_quality priority_adjusted is missing or invalid")
    if priority_adjusted is True:
        penalty_reasons = quality.get("penalty_reasons")
        if not isinstance(penalty_reasons, list) or not penalty_reasons:
            errors.append(f"{prefix} evidence_quality priority_adjusted without penalty_reasons")

    normalization = quality.get("evidence_normalization")
    if not isinstance(normalization, dict):
        errors.append(f"{prefix} evidence_quality evidence_normalization is missing or invalid")
    else:
        raw_model_evidence = _non_negative_int_audit_value(normalization, "raw_model_evidence_items")
        accepted_model_evidence = _non_negative_int_audit_value(normalization, "accepted_model_evidence_items")
        dropped_model_evidence = _non_negative_int_audit_value(normalization, "dropped_model_evidence_items")
        final_evidence = _non_negative_int_audit_value(normalization, "final_evidence_items")
        dropped_reasons = normalization.get("dropped_model_evidence_reasons")
        for key, value in {
            "raw_model_evidence_items": raw_model_evidence,
            "accepted_model_evidence_items": accepted_model_evidence,
            "dropped_model_evidence_items": dropped_model_evidence,
            "final_evidence_items": final_evidence,
        }.items():
            if value is None:
                errors.append(f"{prefix} evidence_quality evidence_normalization {key} is missing or invalid")
        if (
            raw_model_evidence is not None
            and accepted_model_evidence is not None
            and dropped_model_evidence is not None
            and raw_model_evidence != accepted_model_evidence + dropped_model_evidence
        ):
            errors.append(
                f"{prefix} evidence_quality evidence_normalization raw_model_evidence_items "
                "must equal accepted+dropped model evidence items"
            )
        if final_evidence is not None and final_evidence != evidence_count:
            errors.append(
                f"{prefix} evidence_quality evidence_normalization final_evidence_items "
                f"{final_evidence} does not match evidence items {evidence_count}"
            )
        if not isinstance(dropped_reasons, dict) or not all(
            isinstance(reason, str) and isinstance(count, int) and count >= 0
            for reason, count in (dropped_reasons or {}).items()
        ):
            errors.append(
                f"{prefix} evidence_quality evidence_normalization dropped_model_evidence_reasons "
                "must map reasons to non-negative integers"
            )

    return errors


def validate_recommendations(
    recommendations: list[dict[str, Any]],
    args: argparse.Namespace,
    *,
    expected_strategy_run_id: str | None = None,
) -> list[str]:
    errors: list[str] = []
    has_traceable_sitemap_evidence = False
    has_competitive_sitemap_evidence = False
    if len(recommendations) < args.min_recommendations:
        errors.append(f"expected at least {args.min_recommendations} recommendations, got {len(recommendations)}")
        return errors

    for index, rec in enumerate(recommendations):
        prefix = f"recommendation[{index}]"
        if expected_strategy_run_id and rec.get("strategy_run_id") != expected_strategy_run_id:
            errors.append(f"{prefix} strategy_run_id did not match selected strategy run")
        if not str(rec.get("title") or "").strip():
            errors.append(f"{prefix} missing title")
        priority = rec.get("priority")
        if priority is not None:
            try:
                priority_value = float(priority)
            except (TypeError, ValueError):
                errors.append(f"{prefix} priority is not numeric: {priority!r}")
            else:
                if not (0 <= priority_value <= 1):
                    errors.append(f"{prefix} priority outside 0..1: {priority}")

        evidence = rec.get("evidence_items") or []
        if len(evidence) < args.min_evidence_items:
            errors.append(f"{prefix} has {len(evidence)} evidence items; expected {args.min_evidence_items}")
            continue
        if getattr(args, "require_evidence_quality_audit", False):
            errors.extend(
                _validate_recommendation_evidence_quality(
                    rec,
                    evidence_count=len(evidence),
                    prefix=prefix,
                )
            )
        for evidence_index, item in enumerate(evidence):
            item_prefix = f"{prefix}.evidence[{evidence_index}]"
            if not isinstance(item, dict):
                errors.append(f"{item_prefix} is not an object")
                continue
            errors.extend(_validate_evidence_item(item, item_prefix))
            source_id = str(item.get("source_id") or "").strip()
            if item.get("source_type") == "sitemap" and source_id.startswith("sitemap:"):
                has_traceable_sitemap_evidence = True
                metric = str(item.get("metric") or "").strip()
                if "competitor_minus_owned" in metric:
                    has_competitive_sitemap_evidence = True
    if getattr(args, "require_sitemap_evidence", False) and not has_traceable_sitemap_evidence:
        errors.append("expected at least one traceable sitemap evidence citation across recommendations")
    if getattr(args, "require_competitive_sitemap_evidence", False) and not has_competitive_sitemap_evidence:
        errors.append("expected at least one owner-vs-competitor sitemap evidence citation across recommendations")
    return errors


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    headers = auth_headers(args)
    if not headers:
        print(
            "No auth configured. Pass --api-key, --bearer-token, or set "
            "CSIP_STRATEGY_SMOKE_API_KEY.",
            file=sys.stderr,
        )
        return 2

    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        if not args.skip_ready:
            await check_ready(client, args.base_url)

        task_id = None
        strategy_run_id = args.strategy_run_id
        if strategy_run_id:
            print(f"validating_existing_strategy_run={strategy_run_id}")
            run_record = await get_strategy_run(client, args.base_url, args.project_id, strategy_run_id, headers)
            if not run_record:
                raise RuntimeError(f"strategy run {strategy_run_id} was not found")
        else:
            task_id, strategy_run_id = await trigger_strategy_run(client, args.base_url, args.project_id, headers)
            print(f"triggered_strategy_run={strategy_run_id} task_id={task_id or 'none'}")
            run_record = await wait_for_strategy_run(
                client,
                args,
                headers,
                task_id=task_id,
                strategy_run_id=strategy_run_id,
            )

        recommendations = await fetch_recommendations(client, args.base_url, args.project_id, strategy_run_id, headers)

    errors = [
        *validate_run_metadata(run_record, args),
        *validate_recommendations(
            recommendations,
            args,
            expected_strategy_run_id=strategy_run_id,
        ),
    ]

    provider = run_record.get("llm_provider")
    model = run_record.get("llm_model")
    prompt_version = run_record.get("prompt_version")
    evidence_count = sum(len(rec.get("evidence_items") or []) for rec in recommendations)
    adjusted_count = sum(
        1
        for rec in recommendations
        if isinstance(rec.get("evidence_quality"), dict)
        and rec["evidence_quality"].get("priority_adjusted") is True
    )
    evidence_audit = _evidence_quality_audit(run_record)
    input_audit = _input_quality_audit(run_record)
    print(
        f"strategy_run_id={strategy_run_id} provider={provider} model={model} "
        f"prompt_version={prompt_version} recommendations={len(recommendations)} evidence_items={evidence_count}"
    )
    if evidence_audit:
        print(
            "evidence_quality="
            f"persisted:{evidence_audit.get('persisted_recommendation_count')} "
            f"dropped_without_evidence:{evidence_audit.get('dropped_without_evidence')} "
            f"dropped_invalid:{evidence_audit.get('dropped_invalid_recommendations', 0)} "
            f"below_target:{evidence_audit.get('recommendations_below_target')} "
            f"avg:{evidence_audit.get('avg_evidence_items')} "
            f"priority_adjusted:{adjusted_count}"
        )
    if input_audit:
        print(
            "input_quality="
            f"warnings:{input_audit.get('warning_count')} "
            f"info:{input_audit.get('info_count')}"
        )
    if args.print_recommendations:
        for rec in recommendations[: args.print_recommendations]:
            print(
                f"- {rec.get('title')} evidence={len(rec.get('evidence_items') or [])} "
                f"priority={rec.get('priority')}"
            )

    if errors:
        print("strategy smoke test failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    print("strategy smoke test passed")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smoke-test Content Intelligence strategy generation evidence citations.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_STRATEGY_SMOKE_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--project-id", required=True)
    parser.add_argument(
        "--strategy-run-id",
        default=None,
        help="Validate an existing strategy run instead of triggering one.",
    )
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--bearer-token", default=None)
    parser.add_argument("--timeout-seconds", type=float, default=30)
    parser.add_argument("--poll-interval-seconds", type=float, default=3)
    parser.add_argument("--max-wait-seconds", type=float, default=300)
    parser.add_argument("--min-recommendations", type=int, default=1)
    parser.add_argument("--min-evidence-items", type=int, default=1)
    parser.add_argument(
        "--require-sitemap-evidence",
        action="store_true",
        help="Require at least one traceable sitemap evidence citation across stored recommendations.",
    )
    parser.add_argument(
        "--require-competitive-sitemap-evidence",
        action="store_true",
        help="Require at least one sitemap citation whose metric compares competitor and owned coverage.",
    )
    parser.add_argument(
        "--require-input-context",
        nargs="+",
        choices=[
            "gaps",
            "seo",
            "seo_intent",
            "owned_sitemap",
            "competitor",
            "competitor_sitemap",
            "query_intent",
        ],
        default=[],
        help=(
            "Require completed StrategyRun input_counts/sitemap snapshot context. "
            "Example: --require-input-context gaps seo owned_sitemap competitor_sitemap"
        ),
    )
    parser.add_argument("--prompt-version", default="strategy-v8")
    parser.add_argument(
        "--expect-provider",
        choices=["openai", "anthropic", "heuristic", "any"],
        default="openai",
        help="Expected provider recorded on the strategy run. Defaults to the GPT-primary OpenAI gate.",
    )
    parser.add_argument(
        "--allow-non-openai",
        action="store_true",
        help="Deprecated alias for --expect-provider any.",
    )
    parser.add_argument(
        "--skip-llm-attempt-check",
        action="store_true",
        help="Skip validation of the persisted llm_attempts audit trail for old runs.",
    )
    parser.add_argument(
        "--require-evidence-quality-audit",
        action="store_true",
        help=(
            "Require completed StrategyRun input_counts.evidence_quality metadata "
            "and per-recommendation evidence_quality metadata."
        ),
    )
    parser.add_argument(
        "--require-input-quality-audit",
        action="store_true",
        help=(
            "Require completed StrategyRun input_counts.input_quality metadata "
            "with structured missing/stale input warnings."
        ),
    )
    parser.add_argument("--skip-ready", action="store_true")
    parser.add_argument("--print-recommendations", type=int, default=0)
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    if args.poll_interval_seconds <= 0:
        parser.error("--poll-interval-seconds must be greater than zero")
    if args.max_wait_seconds <= 0:
        parser.error("--max-wait-seconds must be greater than zero")
    if args.min_recommendations <= 0:
        parser.error("--min-recommendations must be greater than zero")
    if args.min_evidence_items <= 0:
        parser.error("--min-evidence-items must be greater than zero")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
