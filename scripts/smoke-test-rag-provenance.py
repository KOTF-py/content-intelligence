#!/usr/bin/env python3
"""Smoke-test RAG document creator/source provenance against a live Content Intelligence deployment."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import sys
import time
from datetime import datetime
from typing import Any

import httpx


def auth_headers(args: argparse.Namespace) -> dict[str, str]:
    headers: dict[str, str] = {}
    bearer = args.bearer_token or os.getenv("CSIP_RAG_PROVENANCE_SMOKE_BEARER_TOKEN")
    api_key = args.api_key or os.getenv("CSIP_RAG_PROVENANCE_SMOKE_API_KEY")
    if not bearer:
        api_key = api_key or os.getenv("CSIP_API_TOKEN")
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    elif api_key:
        headers["X-API-Key"] = api_key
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


def _is_iso_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    parsed = float(value)
    return parsed if math.isfinite(parsed) else None


def build_marker(args: argparse.Namespace) -> str:
    return f"Content Intelligence RAG provenance smoke test {args.run_label}"


def build_payload(args: argparse.Namespace) -> bytes:
    marker = build_marker(args)
    body = (
        f"# {marker}\n\n"
        "This retained source proves RAG inventory creator provenance, "
        "document activity events, admin audit events, pgvector indexing, "
        "and source-byte recovery after deployment changes.\n\n"
    )
    repeated = "enterprise RAG provenance evidence\n"
    content = body + repeated * 32
    encoded = content.encode("utf-8")
    if len(encoded) >= args.payload_bytes:
        return encoded[: args.payload_bytes]
    return encoded + (b"x" * (args.payload_bytes - len(encoded)))


def build_filename(args: argparse.Namespace) -> str:
    if args.filename:
        return args.filename
    safe_label = "".join(char if char.isalnum() or char in {"-", "_"} else "-" for char in args.run_label)
    return f"csip-rag-provenance-{safe_label}.txt"


async def upload_document(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    payload: bytes,
    filename: str,
) -> dict[str, Any]:
    body = await checked_request(
        client,
        "POST",
        f"{args.base_url}/api/v1/ingest/upload",
        expected={200},
        operation="upload provenance smoke document",
        headers=headers,
        data={"project_id": args.project_id},
        files={"file": (filename, payload, "text/plain")},
    )
    if not isinstance(body, dict):
        raise RuntimeError("upload response was not an object")
    return body


async def list_documents(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents",
        expected={200},
        operation="list RAG documents",
        headers=headers,
        params={"limit": args.document_list_limit},
    )
    documents = body.get("documents") if isinstance(body, dict) else None
    if not isinstance(documents, list):
        raise RuntimeError("document inventory response did not include documents")
    return documents


async def wait_for_inventory_document(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    page_id: str,
) -> dict[str, Any] | None:
    deadline = time.monotonic() + args.provenance_wait_seconds
    while True:
        documents = await list_documents(client, args, headers)
        document = next((item for item in documents if item.get("page_id") == page_id), None)
        if document or time.monotonic() >= deadline:
            return document
        await asyncio.sleep(args.provenance_poll_interval_seconds)


async def list_document_events(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    page_id: str,
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/{page_id}/events",
        expected={200},
        operation="list document events",
        headers=headers,
        params={"limit": args.event_limit},
    )
    events = body.get("events") if isinstance(body, dict) else None
    if not isinstance(events, list):
        raise RuntimeError("document events response did not include events")
    return events


async def list_ingest_audit_events(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/admin/audit-events",
        expected={200},
        operation="list RAG ingest audit events",
        headers=headers,
        params={
            "project_id": args.project_id,
            "event_type": "rag_document_ingested",
            "limit": args.audit_event_limit,
        },
    )
    events = body.get("events") if isinstance(body, dict) else None
    if not isinstance(events, list):
        raise RuntimeError("audit events response did not include events")
    return events


async def search_document_context(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    query: str,
) -> dict[str, Any]:
    body = await checked_request(
        client,
        "GET",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/search",
        expected={200},
        operation="search RAG document context",
        headers=headers,
        params={"q": query, "limit": args.retrieval_limit},
    )
    if not isinstance(body, dict):
        raise RuntimeError("RAG document search response was not an object")
    return body


async def download_source_bytes(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    page_id: str,
) -> tuple[bytes, str | None]:
    response = await client.get(
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/{page_id}/source",
        headers=headers,
    )
    if response.status_code != 200:
        raise RuntimeError(f"download retained source failed {response.status_code}: {_short_body(response)}")
    return response.content, response.headers.get("x-csip-source-sha256")


async def delete_document(
    client: httpx.AsyncClient,
    args: argparse.Namespace,
    headers: dict[str, str],
    *,
    page_id: str,
) -> None:
    await checked_request(
        client,
        "DELETE",
        f"{args.base_url}/api/v1/ingest/{args.project_id}/documents/{page_id}",
        expected={200},
        operation="delete provenance smoke document",
        headers=headers,
        json={},
    )


def validate_upload_response(
    response: dict[str, Any],
    *,
    expected_sha256: str,
    expected_byte_size: int,
    expected_actor_user_id: str | None,
) -> list[str]:
    errors: list[str] = []
    if not response.get("page_id"):
        errors.append("upload response did not include page_id")
    if not response.get("document_source_id"):
        errors.append("upload response did not include document_source_id")
    if not response.get("ingest_job_id"):
        errors.append("upload response did not include ingest_job_id")
    if int(response.get("chunks") or 0) <= 0:
        errors.append("upload response did not report indexed chunks")
    if int(response.get("word_count") or 0) <= 0:
        errors.append("upload response did not report word_count")
    if not _is_iso_timestamp(response.get("rag_added_at")):
        errors.append("upload response did not expose a valid rag_added_at timestamp")
    if not response.get("created_by_user_id"):
        errors.append("upload response did not expose created_by_user_id")
    if not response.get("source_created_by_user_id"):
        errors.append("upload response did not expose source_created_by_user_id")
    if not _is_iso_timestamp(response.get("source_created_at")):
        errors.append("upload response did not expose a valid source_created_at timestamp")
    if not response.get("source_storage_backend"):
        errors.append("upload response did not expose source_storage_backend")
    if response.get("source_sha256") != expected_sha256:
        errors.append("upload response source_sha256 did not match uploaded payload")
    if int(response.get("source_byte_size") or 0) != expected_byte_size:
        errors.append("upload response source_byte_size did not match uploaded payload")
    if response.get("source_extraction_status") != "completed":
        errors.append("upload response source_extraction_status was not completed")
    if not response.get("source_extraction_method"):
        errors.append("upload response did not expose source_extraction_method")
    page_creator = response.get("created_by_user_id")
    source_creator = response.get("source_created_by_user_id")
    if page_creator and source_creator and page_creator != source_creator:
        errors.append("upload response page creator and source creator did not match for the new upload")
    if expected_actor_user_id:
        if page_creator != expected_actor_user_id:
            errors.append("upload response created_by_user_id did not match expected actor")
        if source_creator != expected_actor_user_id:
            errors.append("upload response source_created_by_user_id did not match expected actor")
    return errors


def validate_inventory_document(
    document: dict[str, Any],
    *,
    page_id: str,
    document_source_id: str,
    filename: str,
    expected_sha256: str,
    expected_byte_size: int,
    expected_actor_user_id: str | None,
) -> list[str]:
    errors: list[str] = []
    if document.get("page_id") != page_id:
        errors.append("inventory document page_id did not match upload response")
    if document.get("document_source_id") != document_source_id:
        errors.append("inventory document_source_id did not match upload response")
    if document.get("source_type") != "upload":
        errors.append(f"inventory source_type expected 'upload', got {document.get('source_type')!r}")
    if document.get("source_label") != filename:
        errors.append("inventory source_label did not match uploaded filename")
    if document.get("source_filename") != filename:
        errors.append("inventory source_filename did not match uploaded filename")
    if document.get("source_sha256") != expected_sha256:
        errors.append("inventory source_sha256 did not match uploaded payload")
    if int(document.get("source_byte_size") or 0) != expected_byte_size:
        errors.append("inventory source_byte_size did not match uploaded payload")
    if not document.get("source_storage_backend"):
        errors.append("inventory did not expose source_storage_backend")
    if document.get("source_extraction_status") != "completed":
        errors.append("inventory source_extraction_status was not completed")
    if int(document.get("chunk_count") or 0) <= 0:
        errors.append("inventory did not report pgvector chunks for the document")
    if not _is_iso_timestamp(document.get("last_indexed_at")):
        errors.append("inventory did not expose a valid last_indexed_at timestamp")
    if not _is_iso_timestamp(document.get("rag_added_at")):
        errors.append("inventory did not expose a valid rag_added_at timestamp")
    if not _is_iso_timestamp(document.get("source_created_at")):
        errors.append("inventory did not expose a valid source_created_at timestamp")

    page_creator = document.get("created_by_user_id")
    source_creator = document.get("source_created_by_user_id")
    if not page_creator:
        errors.append("inventory did not expose created_by_user_id")
    if not source_creator:
        errors.append("inventory did not expose source_created_by_user_id")
    if page_creator and source_creator and page_creator != source_creator:
        errors.append("inventory page creator and source creator did not match for the new upload")
    if expected_actor_user_id:
        if page_creator != expected_actor_user_id:
            errors.append("inventory created_by_user_id did not match expected actor")
        if source_creator != expected_actor_user_id:
            errors.append("inventory source_created_by_user_id did not match expected actor")
    return errors


def validate_retrieval_response(
    response: dict[str, Any],
    *,
    query: str,
    marker: str,
    page_id: str,
    document_source_id: str,
    filename: str,
    expected_sha256: str,
    expected_actor_user_id: str | None,
    min_vector_score: float = 0.01,
) -> list[str]:
    errors: list[str] = []
    if response.get("query") != query:
        errors.append("retrieval response query did not match smoke query")
    context = response.get("context")
    if not isinstance(context, str) or marker not in context:
        errors.append("retrieval context did not include the uploaded smoke marker")
    if int(response.get("result_count") or 0) <= 0:
        errors.append("retrieval response did not report any matching RAG results")

    sources = response.get("sources")
    if not isinstance(sources, list) or not sources:
        errors.append("retrieval response did not include sources")
        return errors

    source = next(
        (
            item
            for item in sources
            if isinstance(item, dict) and item.get("document_source_id") == document_source_id
        ),
        None,
    )
    if not source:
        errors.append("retrieval sources did not include the uploaded document_source_id")
        return errors

    if source.get("page_id") != page_id:
        errors.append("retrieval source page_id did not match upload response")
    if source.get("source_type") != "upload":
        errors.append(f"retrieval source_type expected 'upload', got {source.get('source_type')!r}")
    if source.get("source_label") != filename:
        errors.append("retrieval source_label did not match uploaded filename")
    if source.get("source_sha256") != expected_sha256:
        errors.append("retrieval source_sha256 did not match uploaded payload")
    if not source.get("source_storage_backend"):
        errors.append("retrieval source did not expose source_storage_backend")
    if source.get("source_extraction_status") != "completed":
        errors.append("retrieval source_extraction_status was not completed")
    source_snippet = source.get("content_snippet")
    if not isinstance(source_snippet, str) or marker not in source_snippet:
        errors.append("retrieval uploaded source content_snippet did not include the smoke marker")
    if _finite_number(source.get("score")) is None:
        errors.append("retrieval source did not expose a finite numeric score")
    retrieval_modes = source.get("retrieval_modes")
    if not isinstance(retrieval_modes, list) or "vector" not in retrieval_modes:
        errors.append("retrieval source did not prove vector-backed retrieval")
    vector_score = _finite_number(source.get("vector_score"))
    if vector_score is None:
        errors.append("retrieval source did not expose a finite numeric vector_score")
    elif vector_score < min_vector_score:
        errors.append(
            f"retrieval source vector_score {vector_score:g} below minimum {min_vector_score:g}"
        )
    vector_distance = _finite_number(source.get("vector_distance"))
    if vector_distance is None:
        errors.append("retrieval source did not expose a finite numeric vector_distance")
    elif vector_distance < 0:
        errors.append(f"retrieval source vector_distance {vector_distance:g} was negative")

    page_creator = source.get("created_by_user_id")
    source_creator = source.get("source_created_by_user_id")
    if not page_creator:
        errors.append("retrieval source did not expose created_by_user_id")
    if not source_creator:
        errors.append("retrieval source did not expose source_created_by_user_id")
    if page_creator and source_creator and page_creator != source_creator:
        errors.append("retrieval page creator and source creator did not match for the new upload")
    if expected_actor_user_id:
        if page_creator != expected_actor_user_id:
            errors.append("retrieval source created_by_user_id did not match expected actor")
        if source_creator != expected_actor_user_id:
            errors.append("retrieval source source_created_by_user_id did not match expected actor")
    if not _is_iso_timestamp(source.get("source_created_at")):
        errors.append("retrieval source did not expose a valid source_created_at timestamp")
    return errors


def find_upload_event(
    events: list[dict[str, Any]],
    *,
    page_id: str,
    document_source_id: str,
    filename: str,
    expected_sha256: str,
) -> dict[str, Any] | None:
    for event in events:
        metadata = event.get("event_metadata") or {}
        if (
            event.get("page_id") == page_id
            and event.get("document_source_id") == document_source_id
            and event.get("event_type") == "upload"
            and metadata.get("operation") == "created"
            and metadata.get("source_label") == filename
            and metadata.get("sha256") == expected_sha256
        ):
            return event
    return None


def validate_document_event(event: dict[str, Any] | None, *, expected_actor_user_id: str | None) -> list[str]:
    if not event:
        return ["document activity trail is missing the created upload event"]
    errors: list[str] = []
    if expected_actor_user_id and event.get("actor_user_id") != expected_actor_user_id:
        errors.append("document upload event actor_user_id did not match expected actor")
    elif not event.get("actor_user_id"):
        errors.append("document upload event did not expose actor_user_id")
    if not _is_iso_timestamp(event.get("created_at")):
        errors.append("document upload event did not expose a valid created_at timestamp")
    metadata = event.get("event_metadata") or {}
    if int(metadata.get("chunks") or 0) <= 0:
        errors.append("document upload event did not report indexed chunks")
    if not metadata.get("ingest_job_id"):
        errors.append("document upload event did not report ingest_job_id")
    source_creator = metadata.get("source_created_by_user_id")
    if not source_creator:
        errors.append("document upload event did not expose source_created_by_user_id")
    elif expected_actor_user_id and source_creator != expected_actor_user_id:
        errors.append("document upload event source_created_by_user_id did not match expected actor")
    if not _is_iso_timestamp(metadata.get("source_created_at")):
        errors.append("document upload event did not expose a valid source_created_at timestamp")
    return errors


def find_ingest_audit_event(
    events: list[dict[str, Any]],
    *,
    project_id: str,
    page_id: str,
    document_source_id: str,
    document_event_id: str,
    filename: str,
    expected_sha256: str,
) -> dict[str, Any] | None:
    for event in events:
        metadata = event.get("event_metadata") or {}
        if (
            event.get("project_id") == project_id
            and event.get("event_type") == "rag_document_ingested"
            and metadata.get("document_event_id") == document_event_id
            and metadata.get("document_event_type") == "upload"
            and metadata.get("page_id") == page_id
            and metadata.get("document_source_id") == document_source_id
            and metadata.get("source_type") == "upload"
            and metadata.get("source_label") == filename
            and metadata.get("operation") == "created"
            and metadata.get("sha256") == expected_sha256
        ):
            return event
    return None


def validate_audit_event(event: dict[str, Any] | None, *, expected_actor_user_id: str | None) -> list[str]:
    if not event:
        return ["admin audit log is missing rag_document_ingested for the smoke upload"]
    errors: list[str] = []
    if expected_actor_user_id and event.get("actor_user_id") != expected_actor_user_id:
        errors.append("rag_document_ingested audit actor_user_id did not match expected actor")
    elif not event.get("actor_user_id"):
        errors.append("rag_document_ingested audit event did not expose actor_user_id")
    if not _is_iso_timestamp(event.get("created_at")):
        errors.append("rag_document_ingested audit event did not expose a valid created_at timestamp")
    metadata = event.get("event_metadata") or {}
    if int(metadata.get("chunks") or 0) <= 0:
        errors.append("rag_document_ingested audit event did not report indexed chunks")
    if not metadata.get("ingest_job_id"):
        errors.append("rag_document_ingested audit event did not report ingest_job_id")
    source_creator = metadata.get("source_created_by_user_id")
    if not source_creator:
        errors.append("rag_document_ingested audit event did not expose source_created_by_user_id")
    elif expected_actor_user_id and source_creator != expected_actor_user_id:
        errors.append("rag_document_ingested audit source_created_by_user_id did not match expected actor")
    if not _is_iso_timestamp(metadata.get("source_created_at")):
        errors.append("rag_document_ingested audit event did not expose a valid source_created_at timestamp")
    return errors


async def run(args: argparse.Namespace) -> int:
    args.base_url = args.base_url.rstrip("/")
    headers = auth_headers(args)
    if not headers:
        print(
            "No auth configured. Pass --bearer-token or set CSIP_RAG_PROVENANCE_SMOKE_BEARER_TOKEN for core actor proof; use --api-key only for manual API-token drills.",
            file=sys.stderr,
        )
        return 2

    payload = build_payload(args)
    marker = build_marker(args)
    retrieval_query = args.retrieval_query or marker
    expected_sha256 = hashlib.sha256(payload).hexdigest()
    filename = build_filename(args)
    errors: list[str] = []
    page_id: str | None = None

    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            if not args.skip_ready:
                await check_ready(client, args.base_url)

            upload = await upload_document(client, args, headers, payload, filename)
            errors.extend(
                validate_upload_response(
                    upload,
                    expected_sha256=expected_sha256,
                    expected_byte_size=len(payload),
                    expected_actor_user_id=args.expected_actor_user_id,
                )
            )
            page_id = upload.get("page_id")
            document_source_id = upload.get("document_source_id")
            if not page_id or not document_source_id:
                raise RuntimeError(f"upload response missing IDs: {json.dumps(upload, sort_keys=True)[:700]}")
            print(f"page_id={page_id} document_source_id={document_source_id} filename={filename}")

            document = await wait_for_inventory_document(client, args, headers, page_id=page_id)
            if not document:
                errors.append("uploaded document was not returned by the RAG inventory endpoint")
            else:
                errors.extend(
                    validate_inventory_document(
                        document,
                        page_id=page_id,
                        document_source_id=document_source_id,
                        filename=filename,
                        expected_sha256=expected_sha256,
                        expected_byte_size=len(payload),
                        expected_actor_user_id=args.expected_actor_user_id,
                    )
                )

            if not args.skip_retrieval_check:
                retrieval = await search_document_context(client, args, headers, query=retrieval_query)
                print(f"retrieval_result_count={retrieval.get('result_count', 0)}")
                errors.extend(
                    validate_retrieval_response(
                        retrieval,
                        query=retrieval_query,
                        marker=marker,
                        page_id=page_id,
                        document_source_id=document_source_id,
                        filename=filename,
                        expected_sha256=expected_sha256,
                        expected_actor_user_id=args.expected_actor_user_id,
                        min_vector_score=args.min_vector_score,
                    )
                )

            downloaded, header_sha256 = await download_source_bytes(client, args, headers, page_id=page_id)
            actual_sha256 = hashlib.sha256(downloaded).hexdigest()
            if actual_sha256 != expected_sha256 or header_sha256 != expected_sha256:
                errors.append("downloaded retained source checksum did not match uploaded payload")

            events = await list_document_events(client, args, headers, page_id=page_id)
            upload_event = find_upload_event(
                events,
                page_id=page_id,
                document_source_id=document_source_id,
                filename=filename,
                expected_sha256=expected_sha256,
            )
            errors.extend(validate_document_event(upload_event, expected_actor_user_id=args.expected_actor_user_id))

            if not args.skip_audit_event_check and upload_event:
                audit_events = await list_ingest_audit_events(client, args, headers)
                audit_event = find_ingest_audit_event(
                    audit_events,
                    project_id=args.project_id,
                    page_id=page_id,
                    document_source_id=document_source_id,
                    document_event_id=upload_event["id"],
                    filename=filename,
                    expected_sha256=expected_sha256,
                )
                errors.extend(validate_audit_event(audit_event, expected_actor_user_id=args.expected_actor_user_id))
        finally:
            if page_id and not args.keep_document:
                try:
                    await delete_document(client, args, headers, page_id=page_id)
                    print(f"deleted_page_id={page_id}")
                except Exception as exc:  # noqa: BLE001 - best-effort smoke cleanup must continue.
                    errors.append(f"delete smoke document {page_id} failed: {exc}")

    if errors:
        print("RAG provenance smoke test failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    if page_id and args.keep_document:
        print(f"kept_page_id={page_id}")
    print("RAG provenance smoke test passed")
    return 0


def parse_args() -> argparse.Namespace:
    default_run_label = str(int(time.time()))
    parser = argparse.ArgumentParser(description="Smoke-test Content Intelligence RAG document provenance.")
    parser.add_argument("--base-url", default=os.getenv("CSIP_RAG_PROVENANCE_SMOKE_BASE_URL", "http://localhost:8001"))
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--bearer-token", default=None)
    parser.add_argument(
        "--expected-actor-user-id",
        default=os.getenv("CSIP_RAG_PROVENANCE_SMOKE_EXPECTED_ACTOR_USER_ID")
        or os.getenv("CSIP_API_TOKEN_USER_ID"),
        help="Expected creator/actor user ID; omit to only require non-empty provenance.",
    )
    parser.add_argument("--filename", default=None)
    parser.add_argument("--run-label", default=default_run_label)
    parser.add_argument("--payload-bytes", type=int, default=2048)
    parser.add_argument("--timeout-seconds", type=float, default=30)
    parser.add_argument("--provenance-wait-seconds", type=float, default=5)
    parser.add_argument("--provenance-poll-interval-seconds", type=float, default=0.5)
    parser.add_argument("--document-list-limit", type=int, default=100)
    parser.add_argument("--event-limit", type=int, default=50)
    parser.add_argument("--audit-event-limit", type=int, default=25)
    parser.add_argument("--retrieval-query", default=None)
    parser.add_argument("--retrieval-limit", type=int, default=5)
    parser.add_argument(
        "--min-vector-score",
        type=float,
        default=0.01,
        help="Minimum vector score required for the uploaded source retrieval citation.",
    )
    parser.add_argument("--keep-document", action="store_true")
    parser.add_argument(
        "--skip-retrieval-check",
        action="store_true",
        help="Do not verify retrieval-level RAG source provenance.",
    )
    parser.add_argument(
        "--skip-audit-event-check",
        action="store_true",
        help="Do not verify the org-scoped rag_document_ingested audit event.",
    )
    parser.add_argument("--skip-ready", action="store_true")
    args = parser.parse_args()
    if args.payload_bytes <= 0:
        parser.error("--payload-bytes must be greater than zero")
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be greater than zero")
    if args.provenance_wait_seconds <= 0:
        parser.error("--provenance-wait-seconds must be greater than zero")
    if args.provenance_poll_interval_seconds <= 0:
        parser.error("--provenance-poll-interval-seconds must be greater than zero")
    if args.document_list_limit <= 0 or args.document_list_limit > 500:
        parser.error("--document-list-limit must be between 1 and 500")
    if args.event_limit <= 0 or args.event_limit > 200:
        parser.error("--event-limit must be between 1 and 200")
    if args.audit_event_limit <= 0 or args.audit_event_limit > 200:
        parser.error("--audit-event-limit must be between 1 and 200")
    if args.retrieval_limit <= 0 or args.retrieval_limit > 20:
        parser.error("--retrieval-limit must be between 1 and 20")
    if args.min_vector_score < 0 or not math.isfinite(args.min_vector_score):
        parser.error("--min-vector-score must be a finite non-negative number")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
