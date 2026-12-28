import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "load-test-ingest.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("load_test_ingest_script", SCRIPT_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if isinstance(self._payload, BaseException):
            raise self._payload
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []

    async def get(self, url):
        self.urls.append(url)
        return self.responses.pop(0)


def _ready_payload(overrides=None):
    module = _load_module()
    checks = {
        check_name: {"ok": True, "status": "ready", "critical": True}
        for check_name in module.REQUIRED_READY_CHECKS
    }
    checks.update(overrides or {})
    return {"status": "ok", "service": "csip", "checks": checks}


@pytest.mark.asyncio
async def test_check_ready_accepts_required_enterprise_checks():
    module = _load_module()
    assert set(module.REQUIRED_READY_CHECKS) >= {
        "projects_table",
        "domains_table",
        "pages_table",
        "content_gaps_table",
        "seo_data_table",
        "topic_nodes_table",
        "competitor_domains_table",
        "competitor_pages_table",
        "project_members_table",
        "gap_comments_table",
        "subscriptions_table",
        "usage_records_table",
        "project_billing_override_columns",
        "usage_records_project_scope_columns",
        "page_sitemap_provenance_columns",
        "competitor_sitemap_provenance_columns",
        "document_source_provenance_columns",
        "document_event_audit_columns",
        "gap_collaboration_columns",
        "gap_comment_metadata_columns",
        "strategy_run_audit_columns",
        "strategy_recommendation_evidence_columns",
        "strategy_gap_link_columns",
        "document_sources_table",
        "document_events_table",
        "document_retention_approvals_table",
        "crawl_runs_table",
        "crawl_run_urls_table",
        "strategy_runs_table",
        "strategy_recommendations_table",
        "strategy_recommendation_gap_links_table",
        "strategy_review_events_table",
        "notifications_table",
        "audit_events_table",
    }
    client = FakeClient([
        FakeResponse(payload={"status": "ok"}),
        FakeResponse(payload=_ready_payload()),
    ])

    await module.check_ready(client, "http://csip.example")

    assert client.urls == [
        "http://csip.example/health",
        "http://csip.example/health/ready",
    ]


@pytest.mark.asyncio
async def test_check_ready_requires_enterprise_readiness_checks():
    module = _load_module()
    payload = _ready_payload()
    del payload["checks"]["strategy_runs_table"]
    client = FakeClient([
        FakeResponse(payload={"status": "ok"}),
        FakeResponse(payload=payload),
    ])

    with pytest.raises(RuntimeError, match="strategy_runs_table: missing"):
        await module.check_ready(client, "http://csip.example")


@pytest.mark.asyncio
async def test_check_ready_reports_unready_check_details():
    module = _load_module()
    payload = _ready_payload({
        "pgvector": {
            "ok": False,
            "status": "missing",
            "critical": True,
            "detail": "PostgreSQL vector extension is not installed",
        },
    })
    payload["status"] = "unready"
    client = FakeClient([
        FakeResponse(payload={"status": "ok"}),
        FakeResponse(status_code=503, payload=payload),
    ])

    with pytest.raises(RuntimeError) as exc:
        await module.check_ready(client, "http://csip.example")

    message = str(exc.value)
    assert "Content Intelligence readiness check failed before load test" in message
    assert "pgvector: missing" in message
    assert "PostgreSQL vector extension is not installed" in message
