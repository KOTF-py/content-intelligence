import importlib.util
import sys
from argparse import Namespace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-rag-provenance.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("rag_provenance_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _args(**overrides):
    defaults = {
        "run_label": "run-1",
        "payload_bytes": 512,
    }
    defaults.update(overrides)
    return Namespace(**defaults)


def _inventory_doc(**overrides):
    doc = {
        "page_id": "page-1",
        "document_source_id": "source-1",
        "source_type": "upload",
        "source_label": "source.txt",
        "source_filename": "source.txt",
        "source_sha256": "abc123",
        "source_byte_size": 512,
        "source_storage_backend": "s3",
        "source_extraction_status": "completed",
        "chunk_count": 3,
        "last_indexed_at": "2026-06-05T12:00:00Z",
        "rag_added_at": "2026-06-05T11:59:00Z",
        "source_created_at": "2026-06-05T11:58:00Z",
        "created_by_user_id": "user-editor",
        "source_created_by_user_id": "user-editor",
    }
    doc.update(overrides)
    return doc


def _upload_response(**overrides):
    response = {
        "page_id": "page-1",
        "document_source_id": "source-1",
        "ingest_job_id": "ingest-1",
        "chunks": 3,
        "word_count": 42,
        "rag_added_at": "2026-06-05T11:59:00Z",
        "created_by_user_id": "user-editor",
        "updated_by_user_id": "user-editor",
        "source_created_by_user_id": "user-editor",
        "source_created_at": "2026-06-05T11:58:00Z",
        "source_updated_by_user_id": "user-editor",
        "source_updated_at": "2026-06-05T11:58:00Z",
        "source_storage_backend": "s3",
        "source_sha256": "abc123",
        "source_byte_size": 512,
        "source_extraction_status": "completed",
        "source_extraction_method": "text_decode:utf-8",
    }
    response.update(overrides)
    return response


def _retrieval_response(**overrides):
    response = {
        "query": "Content Intelligence RAG provenance smoke test run-1",
        "context": "Content Intelligence RAG provenance smoke test run-1\n\nenterprise RAG provenance evidence",
        "result_count": 1,
        "sources": [
            {
                "page_id": "page-1",
                "url": "source.txt",
                "heading_path": "",
                "score": 0.91,
                "content_snippet": "Content Intelligence RAG provenance smoke test run-1\n\nenterprise RAG provenance evidence",
                "retrieval_modes": ["vector", "bm25"],
                "rrf_score": 0.032,
                "vector_score": 0.91,
                "vector_distance": 0.09,
                "bm25_score": 1.4,
                "source_type": "upload",
                "source_label": "source.txt",
                "source_trust_label": "uploaded_doc",
                "created_by_user_id": "user-editor",
                "document_source_id": "source-1",
                "source_sha256": "abc123",
                "source_storage_backend": "s3",
                "source_created_by_user_id": "user-editor",
                "source_created_at": "2026-06-05T11:58:00Z",
                "source_extraction_status": "completed",
                "source_extraction_method": "text_decode:utf-8",
            }
        ],
    }
    response.update(overrides)
    return response


def _upload_event(**overrides):
    event = {
        "id": "event-1",
        "page_id": "page-1",
        "document_source_id": "source-1",
        "actor_user_id": "user-editor",
        "event_type": "upload",
        "created_at": "2026-06-05T12:00:01Z",
        "event_metadata": {
            "operation": "created",
            "source_label": "source.txt",
            "sha256": "abc123",
            "chunks": 3,
            "ingest_job_id": "ingest-1",
            "source_created_by_user_id": "user-editor",
            "source_created_at": "2026-06-05T11:58:00Z",
        },
    }
    event.update(overrides)
    return event


def _audit_event(**overrides):
    event = {
        "id": "audit-1",
        "project_id": "proj-1",
        "actor_user_id": "user-editor",
        "event_type": "rag_document_ingested",
        "created_at": "2026-06-05T12:00:02Z",
        "event_metadata": {
            "document_event_id": "event-1",
            "document_event_type": "upload",
            "page_id": "page-1",
            "document_source_id": "source-1",
            "source_type": "upload",
            "source_label": "source.txt",
            "operation": "created",
            "sha256": "abc123",
            "chunks": 3,
            "ingest_job_id": "ingest-1",
            "source_created_by_user_id": "user-editor",
            "source_created_at": "2026-06-05T11:58:00Z",
        },
    }
    event.update(overrides)
    return event


def test_rag_provenance_auth_headers_fall_back_to_api_token(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "shared-token")
    args = Namespace(api_key=None, bearer_token=None)

    assert module.auth_headers(args) == {"X-API-Key": "shared-token"}


def test_rag_provenance_auth_headers_prefers_bearer_for_actor_proof(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "shared-token")
    monkeypatch.setenv("CSIP_RAG_PROVENANCE_SMOKE_BEARER_TOKEN", "clerk-session")
    args = Namespace(api_key=None, bearer_token=None)

    assert module.auth_headers(args) == {"Authorization": "Bearer clerk-session"}


def test_rag_provenance_build_payload_and_filename_are_stable():
    module = _load_script()
    args = _args(run_label="run 1", payload_bytes=256, filename=None)

    payload = module.build_payload(args)

    assert len(payload) == 256
    assert b"Content Intelligence RAG provenance smoke test run 1" in payload
    assert module.build_marker(args) == "Content Intelligence RAG provenance smoke test run 1"
    assert module.build_filename(args) == "csip-rag-provenance-run-1.txt"


def test_rag_provenance_validate_upload_response_accepts_complete_response():
    module = _load_script()

    assert module.validate_upload_response(
        _upload_response(),
        expected_sha256="abc123",
        expected_byte_size=512,
        expected_actor_user_id="user-editor",
    ) == []


def test_rag_provenance_validate_upload_response_rejects_missing_provenance():
    module = _load_script()

    assert module.validate_upload_response(
        {"chunks": 0, "word_count": 0},
        expected_sha256="abc123",
        expected_byte_size=512,
        expected_actor_user_id="user-editor",
    ) == [
        "upload response did not include page_id",
        "upload response did not include document_source_id",
        "upload response did not include ingest_job_id",
        "upload response did not report indexed chunks",
        "upload response did not report word_count",
        "upload response did not expose a valid rag_added_at timestamp",
        "upload response did not expose created_by_user_id",
        "upload response did not expose source_created_by_user_id",
        "upload response did not expose a valid source_created_at timestamp",
        "upload response did not expose source_storage_backend",
        "upload response source_sha256 did not match uploaded payload",
        "upload response source_byte_size did not match uploaded payload",
        "upload response source_extraction_status was not completed",
        "upload response did not expose source_extraction_method",
        "upload response created_by_user_id did not match expected actor",
        "upload response source_created_by_user_id did not match expected actor",
    ]


def test_rag_provenance_validate_upload_response_rejects_mismatched_actor_and_source():
    module = _load_script()

    assert module.validate_upload_response(
        _upload_response(
            created_by_user_id="page-author",
            source_created_by_user_id="source-author",
        ),
        expected_sha256="abc123",
        expected_byte_size=512,
        expected_actor_user_id="user-editor",
    ) == [
        "upload response page creator and source creator did not match for the new upload",
        "upload response created_by_user_id did not match expected actor",
        "upload response source_created_by_user_id did not match expected actor",
    ]


def test_rag_provenance_validate_inventory_accepts_creator_and_source_provenance():
    module = _load_script()

    assert module.validate_inventory_document(
        _inventory_doc(),
        page_id="page-1",
        document_source_id="source-1",
        filename="source.txt",
        expected_sha256="abc123",
        expected_byte_size=512,
        expected_actor_user_id="user-editor",
    ) == []


def test_rag_provenance_validate_inventory_rejects_missing_actor_and_timestamps():
    module = _load_script()

    errors = module.validate_inventory_document(
        _inventory_doc(
            created_by_user_id=None,
            source_created_by_user_id=None,
            rag_added_at=None,
            source_created_at="not-a-date",
            last_indexed_at=None,
            chunk_count=0,
        ),
        page_id="page-1",
        document_source_id="source-1",
        filename="source.txt",
        expected_sha256="abc123",
        expected_byte_size=512,
        expected_actor_user_id="user-editor",
    )

    assert errors == [
        "inventory did not report pgvector chunks for the document",
        "inventory did not expose a valid last_indexed_at timestamp",
        "inventory did not expose a valid rag_added_at timestamp",
        "inventory did not expose a valid source_created_at timestamp",
        "inventory did not expose created_by_user_id",
        "inventory did not expose source_created_by_user_id",
        "inventory created_by_user_id did not match expected actor",
        "inventory source_created_by_user_id did not match expected actor",
    ]


def test_rag_provenance_validate_retrieval_accepts_source_provenance():
    module = _load_script()

    assert module.validate_retrieval_response(
        _retrieval_response(),
        query="Content Intelligence RAG provenance smoke test run-1",
        marker="Content Intelligence RAG provenance smoke test run-1",
        page_id="page-1",
        document_source_id="source-1",
        filename="source.txt",
        expected_sha256="abc123",
        expected_actor_user_id="user-editor",
    ) == []


def test_rag_provenance_validate_retrieval_rejects_missing_source_provenance():
    module = _load_script()

    errors = module.validate_retrieval_response(
        _retrieval_response(
            query="wrong",
            context="other content",
            result_count=0,
            sources=[
                {
                    "page_id": "other-page",
                    "document_source_id": "source-1",
                    "source_type": "crawl",
                    "source_label": "other.txt",
                    "source_sha256": "wrong",
                    "source_extraction_status": "failed",
                    "content_snippet": "other source content",
                    "score": None,
                    "retrieval_modes": ["bm25"],
                    "vector_score": None,
                    "vector_distance": None,
                }
            ],
        ),
        query="Content Intelligence RAG provenance smoke test run-1",
        marker="Content Intelligence RAG provenance smoke test run-1",
        page_id="page-1",
        document_source_id="source-1",
        filename="source.txt",
        expected_sha256="abc123",
        expected_actor_user_id="user-editor",
    )

    assert errors == [
        "retrieval response query did not match smoke query",
        "retrieval context did not include the uploaded smoke marker",
        "retrieval response did not report any matching RAG results",
        "retrieval source page_id did not match upload response",
        "retrieval source_type expected 'upload', got 'crawl'",
        "retrieval source_label did not match uploaded filename",
        "retrieval source_sha256 did not match uploaded payload",
        "retrieval source did not expose source_storage_backend",
        "retrieval source_extraction_status was not completed",
        "retrieval uploaded source content_snippet did not include the smoke marker",
        "retrieval source did not expose a finite numeric score",
        "retrieval source did not prove vector-backed retrieval",
        "retrieval source did not expose a finite numeric vector_score",
        "retrieval source did not expose a finite numeric vector_distance",
        "retrieval source did not expose created_by_user_id",
        "retrieval source did not expose source_created_by_user_id",
        "retrieval source created_by_user_id did not match expected actor",
        "retrieval source source_created_by_user_id did not match expected actor",
        "retrieval source did not expose a valid source_created_at timestamp",
    ]


def test_rag_provenance_validate_retrieval_requires_uploaded_source():
    module = _load_script()

    errors = module.validate_retrieval_response(
        _retrieval_response(sources=[{"document_source_id": "other-source"}]),
        query="Content Intelligence RAG provenance smoke test run-1",
        marker="Content Intelligence RAG provenance smoke test run-1",
        page_id="page-1",
        document_source_id="source-1",
        filename="source.txt",
        expected_sha256="abc123",
        expected_actor_user_id="user-editor",
    )

    assert errors == ["retrieval sources did not include the uploaded document_source_id"]


def test_rag_provenance_validate_retrieval_rejects_weak_vector_metrics():
    module = _load_script()

    errors = module.validate_retrieval_response(
        _retrieval_response(
            sources=[
                {
                    **_retrieval_response()["sources"][0],
                    "score": float("nan"),
                    "vector_score": 0.001,
                    "vector_distance": -0.1,
                }
            ],
        ),
        query="Content Intelligence RAG provenance smoke test run-1",
        marker="Content Intelligence RAG provenance smoke test run-1",
        page_id="page-1",
        document_source_id="source-1",
        filename="source.txt",
        expected_sha256="abc123",
        expected_actor_user_id="user-editor",
        min_vector_score=0.01,
    )

    assert errors == [
        "retrieval source did not expose a finite numeric score",
        "retrieval source vector_score 0.001 below minimum 0.01",
        "retrieval source vector_distance -0.1 was negative",
    ]


def test_rag_provenance_validate_retrieval_requires_marker_on_uploaded_source():
    module = _load_script()

    errors = module.validate_retrieval_response(
        _retrieval_response(
            context=(
                "Content Intelligence RAG provenance smoke test run-1\n\n"
                "marker from another citation, not the uploaded source"
            ),
            sources=[
                {
                    **_retrieval_response()["sources"][0],
                    "content_snippet": "enterprise RAG provenance evidence without the marker",
                }
            ],
        ),
        query="Content Intelligence RAG provenance smoke test run-1",
        marker="Content Intelligence RAG provenance smoke test run-1",
        page_id="page-1",
        document_source_id="source-1",
        filename="source.txt",
        expected_sha256="abc123",
        expected_actor_user_id="user-editor",
    )

    assert errors == ["retrieval uploaded source content_snippet did not include the smoke marker"]


def test_rag_provenance_find_and_validate_upload_event():
    module = _load_script()
    event = module.find_upload_event(
        [_upload_event()],
        page_id="page-1",
        document_source_id="source-1",
        filename="source.txt",
        expected_sha256="abc123",
    )

    assert event["id"] == "event-1"
    assert module.validate_document_event(event, expected_actor_user_id="user-editor") == []


def test_rag_provenance_document_event_rejects_missing_actor_and_ingest_job():
    module = _load_script()

    errors = module.validate_document_event(
        _upload_event(
            actor_user_id=None,
            created_at="bad-date",
            event_metadata={"operation": "created", "source_label": "source.txt", "sha256": "abc123"},
        ),
        expected_actor_user_id=None,
    )

    assert errors == [
        "document upload event did not expose actor_user_id",
        "document upload event did not expose a valid created_at timestamp",
        "document upload event did not report indexed chunks",
        "document upload event did not report ingest_job_id",
        "document upload event did not expose source_created_by_user_id",
        "document upload event did not expose a valid source_created_at timestamp",
    ]


def test_rag_provenance_find_and_validate_ingest_audit_event():
    module = _load_script()
    event = module.find_ingest_audit_event(
        [_audit_event()],
        project_id="proj-1",
        page_id="page-1",
        document_source_id="source-1",
        document_event_id="event-1",
        filename="source.txt",
        expected_sha256="abc123",
    )

    assert event["id"] == "audit-1"
    assert module.validate_audit_event(event, expected_actor_user_id="user-editor") == []


def test_rag_provenance_audit_event_rejects_missing_metadata():
    module = _load_script()

    errors = module.validate_audit_event(
        _audit_event(actor_user_id=None, created_at=None, event_metadata={}),
        expected_actor_user_id=None,
    )

    assert errors == [
        "rag_document_ingested audit event did not expose actor_user_id",
        "rag_document_ingested audit event did not expose a valid created_at timestamp",
        "rag_document_ingested audit event did not report indexed chunks",
        "rag_document_ingested audit event did not report ingest_job_id",
        "rag_document_ingested audit event did not expose source_created_by_user_id",
        "rag_document_ingested audit event did not expose a valid source_created_at timestamp",
    ]


def test_rag_provenance_parse_args_uses_expected_actor_env(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_RAG_PROVENANCE_SMOKE_EXPECTED_ACTOR_USER_ID", "user-editor")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-rag-provenance.py",
            "--project-id",
            "proj-1",
            "--keep-document",
            "--skip-audit-event-check",
        ],
    )

    args = module.parse_args()

    assert args.expected_actor_user_id == "user-editor"
    assert args.keep_document is True
    assert args.skip_audit_event_check is True
    assert args.skip_retrieval_check is False
    assert args.audit_event_limit == 25
    assert args.retrieval_limit == 5
    assert args.min_vector_score == 0.01


def test_rag_provenance_parse_args_rejects_invalid_limits(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-rag-provenance.py",
            "--project-id",
            "proj-1",
            "--retrieval-limit",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_rag_provenance_parse_args_rejects_invalid_vector_threshold(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-rag-provenance.py",
            "--project-id",
            "proj-1",
            "--min-vector-score",
            "-0.1",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()
