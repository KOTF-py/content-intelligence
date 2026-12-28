import importlib.util
import sys
from argparse import Namespace
from pathlib import Path
from typing import ClassVar

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-document-integrity.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("document_integrity_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _args(**overrides):
    values = {
        "min_checked": 1,
        "include_orphans": True,
        "include_ok": False,
        "allow_reported_sources": False,
        "allow_truncated_report_rows": False,
        "require_vector_repair_actions": True,
    }
    values.update(overrides)
    return Namespace(**values)


def _healthy_report(**summary_overrides):
    summary = {
        "checked": 2,
        "ok": 2,
        "missing": 0,
        "corrupt": 0,
        "error": 0,
        "failed": 0,
        "failed_retained_sources": 0,
        "vector_missing": 0,
        "vector_stale": 0,
        "orphaned_storage_objects": 0,
        "orphaned_temporary_files": 0,
        "failed_source_cleanup_events": 0,
    }
    summary.update(summary_overrides)
    return {
        "project_id": "project-1",
        "healthy": True,
        "include_orphans": True,
        "summary": summary,
        "vector_scan_error": None,
        "orphan_scan_error": None,
        "sources_truncated": False,
        "orphaned_storage_objects_truncated": False,
        "sources": [],
        "orphaned_storage_objects": [],
    }


def _repairable_drift_source(**overrides):
    source = {
        "document_source_id": "source-vectorless",
        "page_id": "page-1",
        "status": "ok",
        "vector_status": "missing",
        "repairable": True,
        "repair_action": "reindex",
        "repair_endpoint": "/api/v1/ingest/project-1/documents/page-1/reindex",
    }
    source.update(overrides)
    return source


def _storage_orphan(**overrides):
    item = {
        "storage_backend": "filesystem",
        "storage_bucket": None,
        "storage_key": "document-sources/project-1/orphan.txt",
        "byte_size": 12,
        "last_modified": None,
        "status": "orphaned",
    }
    item.update(overrides)
    return item


def test_document_integrity_smoke_auth_headers_prefer_explicit_args(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_DOCUMENT_INTEGRITY_SMOKE_API_KEY", "env-integrity")
    monkeypatch.setenv("CSIP_API_TOKEN", "env-shared")
    args = Namespace(api_key="arg-integrity", bearer_token="bearer")

    assert module.auth_headers(args) == {
        "X-API-Key": "arg-integrity",
        "Authorization": "Bearer bearer",
    }


def test_validate_integrity_report_accepts_healthy_report():
    module = _load_script()

    assert module.validate_integrity_report(_healthy_report(), _args()) == []


def test_validate_integrity_report_requires_summary():
    module = _load_script()

    assert module.validate_integrity_report({"healthy": True}, _args()) == [
        "document integrity response did not include a summary object"
    ]


def test_validate_integrity_report_rejects_missing_vectors_and_failures():
    module = _load_script()
    report = _healthy_report(failed=3, vector_missing=2, vector_stale=1)
    report["healthy"] = False

    assert module.validate_integrity_report(report, _args()) == [
        "expected healthy=true, got False",
        "summary.failed expected 0, got 3",
        "summary.vector_missing expected 0, got 2",
        "summary.vector_stale expected 0, got 1",
        "vector drift summary did not include repairable source rows",
    ]


def test_validate_integrity_report_rejects_unresolved_cleanup_failures():
    module = _load_script()
    report = _healthy_report(failed=1, failed_source_cleanup_events=1)
    report["healthy"] = False

    assert module.validate_integrity_report(report, _args()) == [
        "expected healthy=true, got False",
        "summary.failed expected 0, got 1",
        "summary.failed_source_cleanup_events expected 0, got 1",
    ]


def test_validate_integrity_report_requires_reindex_action_for_vector_drift():
    module = _load_script()
    report = _healthy_report(failed=1, vector_missing=1)
    report["healthy"] = False
    report["sources"] = [
        {
            "document_source_id": "source-vectorless",
            "page_id": "page-1",
            "status": "ok",
            "vector_status": "missing",
            "repairable": False,
            "repair_action": None,
            "repair_endpoint": None,
        }
    ]

    assert module.validate_integrity_report(report, _args(allow_reported_sources=True)) == [
        "expected healthy=true, got False",
        "summary.failed expected 0, got 1",
        "summary.vector_missing expected 0, got 1",
        "source source-vectorless has missing vectors without a reindex repair action",
    ]


def test_validate_integrity_report_accepts_reindex_action_for_vector_drift_when_reported_sources_allowed():
    module = _load_script()
    report = _healthy_report(failed=1, vector_stale=1)
    report["healthy"] = False
    report["sources"] = [
        {
            "document_source_id": "source-stale",
            "page_id": "page-1",
            "status": "ok",
            "vector_status": "stale",
            "repairable": True,
            "repair_action": "reindex",
            "repair_endpoint": "/api/v1/ingest/project-1/documents/page-1/reindex",
        }
    ]

    assert module.validate_integrity_report(
        report,
        _args(allow_reported_sources=True, require_vector_repair_actions=True),
    ) == [
        "expected healthy=true, got False",
        "summary.failed expected 0, got 1",
        "summary.vector_stale expected 0, got 1",
    ]


def test_repair_endpoint_url_rejects_non_reindex_endpoint():
    module = _load_script()
    source = _repairable_drift_source(repair_endpoint="https://evil.example/reindex")

    with pytest.raises(RuntimeError, match="unsafe repair endpoint"):
        module._repair_endpoint_url("https://csip.example", source)


@pytest.mark.asyncio
async def test_repair_vector_drift_posts_reindex_endpoint():
    module = _load_script()
    report = _healthy_report(failed=1, vector_missing=1)
    report["sources"] = [_repairable_drift_source()]

    class FakeResponse:
        status_code = 200
        headers: ClassVar[dict] = {"content-type": "application/json"}
        text = "{}"

        def json(self):
            return {}

    class FakeClient:
        def __init__(self):
            self.posts = []

        async def post(self, url, headers):
            self.posts.append((url, headers))
            return FakeResponse()

    client = FakeClient()
    args = Namespace(base_url="https://csip.example", max_vector_repairs=5)

    repaired = await module.repair_vector_drift(client, args, {"X-API-Key": "secret"}, report)

    assert client.posts == [
        (
            "https://csip.example/api/v1/ingest/project-1/documents/page-1/reindex",
            {"X-API-Key": "secret"},
        )
    ]
    assert repaired == [
        {
            "document_source_id": "source-vectorless",
            "page_id": "page-1",
            "repair_endpoint": "/api/v1/ingest/project-1/documents/page-1/reindex",
            "status_code": 200,
        }
    ]


@pytest.mark.asyncio
async def test_repair_vector_drift_refuses_too_many_repairs():
    module = _load_script()
    report = _healthy_report(failed=2, vector_missing=2)
    report["sources"] = [
        _repairable_drift_source(document_source_id="source-1", page_id="page-1"),
        _repairable_drift_source(
            document_source_id="source-2",
            page_id="page-2",
            repair_endpoint="/api/v1/ingest/project-1/documents/page-2/reindex",
        ),
    ]

    with pytest.raises(RuntimeError, match="refusing to repair 2 vector drift rows"):
        await module.repair_vector_drift(
            client=object(),
            args=Namespace(base_url="https://csip.example", max_vector_repairs=1),
            headers={},
            report=report,
        )


@pytest.mark.asyncio
async def test_cleanup_storage_orphans_posts_admin_cleanup_endpoint():
    module = _load_script()
    report = _healthy_report(orphaned_storage_objects=1)
    report["orphaned_storage_objects"] = [
        _storage_orphan(storage_key="document-sources/project-1/orphan.txt")
    ]

    class FakeResponse:
        status_code = 200
        headers: ClassVar[dict] = {"content-type": "application/json"}
        text = "{}"

        def json(self):
            return {"source_storage_deleted": True, "audit_event_id": "audit-1"}

    class FakeClient:
        def __init__(self):
            self.posts = []

        async def post(self, url, headers, json):
            self.posts.append((url, headers, json))
            return FakeResponse()

    client = FakeClient()
    args = Namespace(
        base_url="https://csip.example",
        project_id="project-1",
        max_storage_orphan_cleanups=5,
    )

    cleaned = await module.cleanup_storage_orphans(client, args, {"X-API-Key": "secret"}, report)

    assert client.posts == [
        (
            "https://csip.example/api/v1/admin/projects/project-1/documents/storage-orphans/delete",
            {"X-API-Key": "secret"},
            {
                "storage_backend": "filesystem",
                "storage_bucket": None,
                "storage_key": "document-sources/project-1/orphan.txt",
            },
        )
    ]
    assert cleaned == [
        {
            "storage_backend": "filesystem",
            "storage_bucket": None,
            "storage_key": "document-sources/project-1/orphan.txt",
            "status_code": 200,
            "source_storage_deleted": True,
            "audit_event_id": "audit-1",
        }
    ]


@pytest.mark.asyncio
async def test_cleanup_storage_orphans_refuses_temporary_write_remnants():
    module = _load_script()
    report = _healthy_report(orphaned_storage_objects=1, orphaned_temporary_files=1)
    report["orphaned_storage_objects"] = [
        _storage_orphan(
            storage_key="document-sources/project-1/.orphan.txt.123.tmp",
            status="orphaned_temporary_file",
        )
    ]

    with pytest.raises(RuntimeError, match="--cleanup-temporary-storage-orphans"):
        await module.cleanup_storage_orphans(
            client=object(),
            args=Namespace(
                base_url="https://csip.example",
                project_id="project-1",
                max_storage_orphan_cleanups=5,
            ),
            headers={},
            report=report,
        )


@pytest.mark.asyncio
async def test_cleanup_temporary_storage_orphans_posts_temp_cleanup_endpoint():
    module = _load_script()
    report = _healthy_report(orphaned_storage_objects=1, orphaned_temporary_files=1)
    report["orphaned_storage_objects"] = [
        _storage_orphan(
            storage_key="document-sources/project-1/.orphan.txt.123.tmp",
            status="orphaned_temporary_file",
        )
    ]

    class FakeResponse:
        status_code = 200
        headers: ClassVar[dict] = {"content-type": "application/json"}
        text = "{}"

        def json(self):
            return {
                "project_id": "project-1",
                "deleted": 1,
                "audit_event_id": "audit-temp",
            }

    class FakeClient:
        def __init__(self):
            self.posts = []

        async def post(self, url, headers, json):
            self.posts.append((url, headers, json))
            return FakeResponse()

    client = FakeClient()
    args = Namespace(
        base_url="https://csip.example",
        project_id="project-1",
        temporary_storage_orphan_min_age_seconds=3600,
        max_temporary_storage_orphan_cleanups=5,
    )

    cleaned = await module.cleanup_temporary_storage_orphans(
        client,
        args,
        {"X-API-Key": "secret"},
        report,
    )

    assert client.posts == [
        (
            "https://csip.example/api/v1/admin/projects/project-1/documents/storage-temporary-orphans/cleanup",
            {"X-API-Key": "secret"},
            {"min_age_seconds": 3600, "limit": 5},
        )
    ]
    assert cleaned == {
        "project_id": "project-1",
        "deleted": 1,
        "audit_event_id": "audit-temp",
    }


@pytest.mark.asyncio
async def test_cleanup_temporary_storage_orphans_refuses_too_many_cleanups():
    module = _load_script()
    report = _healthy_report(orphaned_storage_objects=2, orphaned_temporary_files=2)
    report["orphaned_storage_objects"] = [
        _storage_orphan(
            storage_key="document-sources/project-1/.orphan-1.txt.123.tmp",
            status="orphaned_temporary_file",
        ),
        _storage_orphan(
            storage_key="document-sources/project-1/.orphan-2.txt.123.tmp",
            status="orphaned_temporary_file",
        ),
    ]

    with pytest.raises(RuntimeError, match="refusing to clean up 2 temporary storage orphan rows"):
        await module.cleanup_temporary_storage_orphans(
            client=object(),
            args=Namespace(
                base_url="https://csip.example",
                project_id="project-1",
                temporary_storage_orphan_min_age_seconds=3600,
                max_temporary_storage_orphan_cleanups=1,
            ),
            headers={},
            report=report,
        )


@pytest.mark.asyncio
async def test_cleanup_temporary_storage_orphans_requires_successful_orphan_scan():
    module = _load_script()
    report = _healthy_report(orphaned_storage_objects=1, orphaned_temporary_files=1)
    report["orphan_scan_error"] = "storage unavailable"

    with pytest.raises(RuntimeError, match="refusing temporary orphan cleanup because orphan scan failed"):
        await module.cleanup_temporary_storage_orphans(
            client=object(),
            args=Namespace(
                base_url="https://csip.example",
                project_id="project-1",
                temporary_storage_orphan_min_age_seconds=3600,
                max_temporary_storage_orphan_cleanups=1,
            ),
            headers={},
            report=report,
        )


@pytest.mark.asyncio
async def test_cleanup_storage_orphans_refuses_too_many_cleanups():
    module = _load_script()
    report = _healthy_report(orphaned_storage_objects=2)
    report["orphaned_storage_objects"] = [
        _storage_orphan(storage_key="document-sources/project-1/orphan-1.txt"),
        _storage_orphan(storage_key="document-sources/project-1/orphan-2.txt"),
    ]

    with pytest.raises(RuntimeError, match="refusing to clean up 2 storage orphan rows"):
        await module.cleanup_storage_orphans(
            client=object(),
            args=Namespace(
                base_url="https://csip.example",
                project_id="project-1",
                max_storage_orphan_cleanups=1,
            ),
            headers={},
            report=report,
        )


@pytest.mark.asyncio
async def test_cleanup_storage_orphans_requires_successful_orphan_scan():
    module = _load_script()
    report = _healthy_report()
    report["orphan_scan_error"] = "storage unavailable"

    with pytest.raises(RuntimeError, match="refusing orphan cleanup because orphan scan failed"):
        await module.cleanup_storage_orphans(
            client=object(),
            args=Namespace(
                base_url="https://csip.example",
                project_id="project-1",
                max_storage_orphan_cleanups=1,
            ),
            headers={},
            report=report,
        )


def test_validate_integrity_report_rejects_scan_errors_and_reported_sources():
    module = _load_script()
    report = _healthy_report()
    report["vector_scan_error"] = "RuntimeError: vector table unavailable"
    report["orphan_scan_error"] = "storage unavailable"
    report["sources"] = [{"document_source_id": "source-1"}]
    report["orphaned_storage_objects"] = [{"storage_key": "orphan.txt"}]

    assert module.validate_integrity_report(report, _args()) == [
        "vector scan error: RuntimeError: vector table unavailable",
        "orphan scan error: storage unavailable",
        "expected no reported source issues, got 1",
        "expected no orphaned storage objects, got 1",
    ]


def test_validate_integrity_report_allows_reported_sources_when_requested():
    module = _load_script()
    report = _healthy_report()
    report["sources"] = [{"document_source_id": "source-ok"}]

    assert module.validate_integrity_report(report, _args(allow_reported_sources=True)) == []
    assert module.validate_integrity_report(report, _args(include_ok=True)) == []


def test_validate_integrity_report_checks_minimum_sources_and_orphan_scan_mode():
    module = _load_script()
    report = _healthy_report(checked=0)
    report["include_orphans"] = False

    assert module.validate_integrity_report(report, _args(min_checked=1, include_orphans=True)) == [
        "checked 0 retained sources; expected at least 1",
        "include_orphans expected True, got False",
    ]


def test_validate_integrity_report_rejects_truncated_result_rows_by_default():
    module = _load_script()
    report = _healthy_report()
    report["sources_truncated"] = True
    report["orphaned_storage_objects_truncated"] = True

    assert module.validate_integrity_report(report, _args()) == [
        "integrity report source rows were truncated; increase --limit or inspect the admin report",
        "integrity report orphan rows were truncated; increase --limit or inspect the admin report",
    ]
    assert module.validate_integrity_report(report, _args(allow_truncated_report_rows=True)) == []


def test_document_integrity_smoke_parse_args_defaults_to_orphan_scan(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        ["smoke-test-document-integrity.py", "--project-id", "project-1"],
    )

    args = module.parse_args()

    assert args.include_orphans is True
    assert args.min_checked == 1
    assert args.require_vector_repair_actions is True
    assert args.repair_vector_drift is False
    assert args.max_vector_repairs == 25
    assert args.cleanup_temporary_storage_orphans is False
    assert args.allow_truncated_report_rows is False
    assert args.temporary_storage_orphan_min_age_seconds == 3600
    assert args.max_temporary_storage_orphan_cleanups == 50
    assert args.cleanup_storage_orphans is False
    assert args.max_storage_orphan_cleanups == 10


def test_document_integrity_smoke_parse_args_can_skip_repair_action_check(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--skip-vector-repair-action-check",
        ],
    )

    args = module.parse_args()

    assert args.require_vector_repair_actions is False


def test_document_integrity_smoke_parse_args_supports_vector_repair(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--repair-vector-drift",
            "--max-vector-repairs",
            "3",
        ],
    )

    args = module.parse_args()

    assert args.repair_vector_drift is True
    assert args.max_vector_repairs == 3


def test_document_integrity_smoke_parse_args_supports_storage_orphan_cleanup(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--cleanup-storage-orphans",
            "--max-storage-orphan-cleanups",
            "2",
        ],
    )

    args = module.parse_args()

    assert args.cleanup_storage_orphans is True
    assert args.max_storage_orphan_cleanups == 2


def test_document_integrity_smoke_parse_args_supports_temporary_storage_orphan_cleanup(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--cleanup-temporary-storage-orphans",
            "--temporary-storage-orphan-min-age-seconds",
            "7200",
            "--max-temporary-storage-orphan-cleanups",
            "3",
        ],
    )

    args = module.parse_args()

    assert args.cleanup_temporary_storage_orphans is True
    assert args.temporary_storage_orphan_min_age_seconds == 7200
    assert args.max_temporary_storage_orphan_cleanups == 3


def test_document_integrity_smoke_parse_args_rejects_cleanup_without_orphan_scan(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--cleanup-storage-orphans",
            "--skip-orphan-scan",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_document_integrity_smoke_parse_args_rejects_temp_cleanup_without_orphan_scan(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--cleanup-temporary-storage-orphans",
            "--skip-orphan-scan",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_document_integrity_smoke_parse_args_rejects_invalid_min_checked(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--min-checked",
            "-1",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_document_integrity_smoke_parse_args_rejects_invalid_max_vector_repairs(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--max-vector-repairs",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_document_integrity_smoke_parse_args_rejects_invalid_max_storage_orphan_cleanups(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--max-storage-orphan-cleanups",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_document_integrity_smoke_parse_args_rejects_invalid_temp_orphan_age(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--temporary-storage-orphan-min-age-seconds",
            "59",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_document_integrity_smoke_parse_args_rejects_invalid_max_temp_orphan_cleanups(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-document-integrity.py",
            "--project-id",
            "project-1",
            "--max-temporary-storage-orphan-cleanups",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()
