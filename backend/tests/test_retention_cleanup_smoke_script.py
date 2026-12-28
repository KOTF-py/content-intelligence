import importlib.util
import sys
from argparse import Namespace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-retention-cleanup.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("retention_cleanup_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_retention_cleanup_smoke_auth_headers_prefer_explicit_args(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_RETENTION_CLEANUP_SMOKE_API_KEY", "env-cleanup")
    monkeypatch.setenv("CSIP_API_TOKEN", "env-shared")
    args = Namespace(api_key="arg-cleanup", bearer_token="bearer")

    assert module.auth_headers(args) == {
        "X-API-Key": "arg-cleanup",
        "Authorization": "Bearer bearer",
    }


def test_validate_dry_run_candidate_requires_smoke_page():
    module = _load_script()
    body = {
        "status": "dry_run",
        "matched": 1,
        "candidates": [{"page_id": "other-page"}],
    }

    assert module.validate_dry_run_candidate(body, "page-smoke") == [
        "dry-run candidates did not include the disposable smoke-test document"
    ]


def test_validate_dry_run_candidate_accepts_matching_page():
    module = _load_script()
    body = {
        "status": "dry_run",
        "matched": 1,
        "candidates": [{"page_id": "page-smoke"}],
    }

    assert module.validate_dry_run_candidate(body, "page-smoke") == []


def test_validate_cleanup_result_can_require_task_payload():
    module = _load_script()

    assert module.validate_cleanup_result(None, "page-smoke", require_task_result=True) == [
        "cleanup task did not expose a result payload"
    ]
    assert module.validate_cleanup_result(None, "page-smoke", require_task_result=False) == []


def test_validate_cleanup_result_checks_deleted_outcome_and_failures():
    module = _load_script()
    result = {
        "deleted": 1,
        "failed": 0,
        "outcomes": [{"page_id": "page-smoke", "deleted": True}],
    }

    assert module.validate_cleanup_result(result, "page-smoke", require_task_result=True) == []


def test_validate_cleanup_events_requires_retention_delete_metadata():
    module = _load_script()
    events = [{
        "event_type": "retention_delete",
        "event_metadata": {
            "reason": "retention_expired_cleanup",
            "deleted_chunks": 2,
            "source_storage_deleted": True,
        },
    }]

    assert module.validate_cleanup_events(events) == []


def test_validate_cleanup_events_rejects_missing_pgvector_cleanup():
    module = _load_script()
    events = [{
        "event_type": "retention_delete",
        "event_metadata": {
            "reason": "retention_expired_cleanup",
            "deleted_chunks": 0,
            "source_storage_deleted": True,
        },
    }]

    assert module.validate_cleanup_events(events) == [
        "retention_delete event did not report deleted pgvector chunks"
    ]


def test_validate_post_cleanup_integrity_accepts_clean_scan():
    module = _load_script()
    report = {
        "include_orphans": True,
        "summary": {
            "orphaned_storage_objects": 0,
            "orphaned_temporary_files": 0,
        },
        "orphan_scan_error": None,
        "orphaned_storage_objects": [],
    }
    event = {
        "event_metadata": {
            "storage_backend": "filesystem",
            "storage_key": "uploads/project-1/source.txt",
        }
    }

    assert module.validate_post_cleanup_integrity(report, event, require_project_clean=True) == []


def test_validate_post_cleanup_integrity_rejects_deleted_source_orphan():
    module = _load_script()
    report = {
        "include_orphans": True,
        "summary": {
            "orphaned_storage_objects": 1,
            "orphaned_temporary_files": 0,
        },
        "orphan_scan_error": None,
        "orphaned_storage_objects": [
            {
                "storage_key": "uploads/project-1/source.txt",
                "status": "orphaned_storage_object",
            }
        ],
    }
    event = {
        "event_metadata": {
            "storage_backend": "s3",
            "storage_key": "uploads/project-1/source.txt",
        }
    }

    assert module.validate_post_cleanup_integrity(report, event, require_project_clean=True) == [
        ("post-cleanup integrity scan found the deleted retained source storage key as an orphan: "
        "uploads/project-1/source.txt"),
        "post-cleanup summary.orphaned_storage_objects expected 0, got 1",
        "post-cleanup integrity reported 1 orphaned storage objects",
    ]


def test_validate_post_cleanup_integrity_can_allow_unrelated_existing_orphans():
    module = _load_script()
    report = {
        "include_orphans": True,
        "summary": {
            "orphaned_storage_objects": 1,
            "orphaned_temporary_files": 0,
        },
        "orphan_scan_error": None,
        "orphaned_storage_objects": [
            {
                "storage_key": "uploads/project-1/old-orphan.txt",
                "status": "orphaned_storage_object",
            }
        ],
    }
    event = {
        "event_metadata": {
            "storage_backend": "filesystem",
            "storage_key": "uploads/project-1/source.txt",
        }
    }

    assert module.validate_post_cleanup_integrity(report, event, require_project_clean=False) == []


def test_validate_post_cleanup_integrity_rejects_scan_disabled_or_failed():
    module = _load_script()
    report = {
        "include_orphans": False,
        "summary": {
            "orphaned_storage_objects": 0,
            "orphaned_temporary_files": 0,
        },
        "orphan_scan_error": "storage unavailable",
        "orphaned_storage_objects": [],
    }

    assert module.validate_post_cleanup_integrity(report, None, require_project_clean=True) == [
        "post-cleanup integrity include_orphans expected True, got False",
        "post-cleanup orphan scan error: storage unavailable",
    ]


def test_validate_post_cleanup_integrity_rejects_truncated_rows():
    module = _load_script()
    report = {
        "include_orphans": True,
        "summary": {
            "orphaned_storage_objects": 0,
            "orphaned_temporary_files": 0,
        },
        "orphan_scan_error": None,
        "sources_truncated": True,
        "orphaned_storage_objects_truncated": True,
        "orphaned_storage_objects": [],
    }

    assert module.validate_post_cleanup_integrity(report, None, require_project_clean=True) == [
        "post-cleanup integrity source rows were truncated; increase --integrity-limit or inspect the admin report",
        "post-cleanup integrity orphan rows were truncated; increase --integrity-limit or inspect the admin report",
    ]


def test_retention_cleanup_smoke_parse_args_rejects_invalid_poll_interval(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-retention-cleanup.py",
            "--project-id",
            "proj-1",
            "--poll-interval-seconds",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_retention_cleanup_smoke_parse_args_requires_task_result_by_default(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        ["smoke-test-retention-cleanup.py", "--project-id", "proj-1"],
    )

    args = module.parse_args()

    assert args.allow_missing_task_result is False
    assert args.skip_post_cleanup_integrity is False
    assert args.allow_existing_storage_orphans is False
    assert args.integrity_limit == 500


def test_retention_cleanup_smoke_parse_args_rejects_invalid_integrity_limit(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-retention-cleanup.py",
            "--project-id",
            "proj-1",
            "--integrity-limit",
            "501",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()
