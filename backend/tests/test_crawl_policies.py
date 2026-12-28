"""Tests for per-domain crawl politeness controls."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from agents import crawl_agent
from agents.crawl_agent import (
    _domain_crawl_concurrency,
    _domain_crawl_delay,
    _domain_robots_policy,
    _existing_pages_by_url,
    _fetch_crawl_batch,
    _record_crawl_document_event,
)
from models.domain import DocumentEvent
from utils.time import parse_content_datetime


@pytest.mark.parametrize("sitemap", [True, False])
def test_external_timestamps_use_naive_utc_for_postgres(sitemap):
    def parse(value):
        return parse_content_datetime(value, sitemap=sitemap)

    assert parse("2026-12-24T00:15:00+02:00") == datetime(2026, 12, 23, 22, 15)
    assert parse("2026-12-23T22:15:00Z") == datetime(2026, 12, 23, 22, 15)
    assert parse("2026-12-23") == datetime(2026, 12, 23)
    assert parse("2026-12-23T22:15") == datetime(2026, 12, 23, 22, 15)
    assert parse("0001-01-01T00:00:00+02:00") is None
    assert parse("bad date") is None


class _ScalarOneResult:
    def __init__(self, row):
        self._row = row

    def scalar_one_or_none(self):
        return self._row


class _RowsResult:
    def all(self):
        return []

    def scalar(self):
        return 0


def test_domain_crawl_policy_helpers_clamp_values():
    domain = SimpleNamespace(
        crawl_delay_seconds=2.5,
        crawl_max_concurrency=99,
        crawl_robots_policy="unknown",
    )

    assert _domain_crawl_delay(domain) == 2.5
    assert _domain_crawl_concurrency(domain) == 10
    assert _domain_robots_policy(domain) == "respect"


@pytest.mark.asyncio
async def test_existing_pages_by_url_prefetches_unique_urls_once():
    pages = [
        SimpleNamespace(url="https://example.com/a"),
        SimpleNamespace(url="https://example.com/b"),
    ]
    result = MagicMock()
    result.scalars.return_value.all.return_value = pages
    db = AsyncMock()
    db.execute = AsyncMock(return_value=result)

    found = await _existing_pages_by_url(
        "domain-1",
        [
            "https://example.com/a",
            "https://example.com/a",
            "https://example.com/b",
        ],
        db,
    )

    assert found == {
        "https://example.com/a": pages[0],
        "https://example.com/b": pages[1],
    }
    db.execute.assert_awaited_once()
    statement = str(db.execute.await_args.args[0])
    assert "pages" in statement
    assert "pages.url IN" in statement


@pytest.mark.asyncio
async def test_existing_pages_by_url_skips_empty_batches():
    db = AsyncMock()

    assert await _existing_pages_by_url("domain-1", [], db) == {}
    db.execute.assert_not_called()


@pytest.mark.asyncio
async def test_fetch_crawl_batch_respects_block_all_policy(monkeypatch):
    domain = SimpleNamespace(url="https://example.com")
    record = SimpleNamespace(id="url-1", url="https://example.com/page")

    async def fail_fetch(_url):
        raise AssertionError("fetch_page should not be called")

    monkeypatch.setattr("agents.crawl_agent.fetch_page", fail_fetch)

    result = await _fetch_crawl_batch(
        [record],
        domain,
        robots_policy="block_all",
        robots_parser=None,
        delay_seconds=0,
        concurrency=1,
    )

    assert result["url-1"]["status"] == "skipped"
    assert "blocks fetching" in result["url-1"]["reason"]


@pytest.mark.asyncio
async def test_fetch_crawl_batch_skips_robots_disallowed_url(monkeypatch):
    domain = SimpleNamespace(url="https://example.com")
    record = SimpleNamespace(id="url-1", url="https://example.com/private")

    monkeypatch.setattr("agents.crawl_agent.robots_allows", lambda *_args: False)

    result = await _fetch_crawl_batch(
        [record],
        domain,
        robots_policy="respect",
        robots_parser=object(),
        delay_seconds=0,
        concurrency=1,
    )

    assert result["url-1"] == {"status": "skipped", "reason": "Disallowed by robots.txt"}


@pytest.mark.asyncio
async def test_fetch_crawl_batch_fetches_allowed_urls(monkeypatch):
    domain = SimpleNamespace(url="https://example.com")
    record = SimpleNamespace(id="url-1", url="https://example.com/public")

    async def fake_fetch(url, *, allowed_domain_url=None):
        assert allowed_domain_url == domain.url
        return f"<html><title>{url}</title></html>"

    monkeypatch.setattr("agents.crawl_agent.fetch_page", fake_fetch)

    result = await _fetch_crawl_batch(
        [record],
        domain,
        robots_policy="ignore",
        robots_parser=None,
        delay_seconds=0,
        concurrency=2,
    )

    assert result["url-1"]["status"] == "fetched"
    assert "https://example.com/public" in result["url-1"]["html"]


def test_record_crawl_document_event_captures_actor_and_sitemap_metadata():
    db = MagicMock()
    page = SimpleNamespace(
        id="page-1",
        domain_id="domain-1",
        url="https://example.com/guide",
        title="Enterprise Guide",
        content_hash="hash-1",
        word_count=250,
        ingest_job_id="crawl-run-1",
        source_type="crawl",
        source_label="https://example.com/sitemap.xml",
        source_trust_label="owned_site",
        sitemap_url="https://example.com/sitemap.xml",
        sitemap_lastmod=datetime(2026, 6, 4, 12, 0, tzinfo=UTC),
        sitemap_changefreq="weekly",
        sitemap_priority=0.8,
    )
    crawl_run = SimpleNamespace(id="crawl-run-1")
    url_record = SimpleNamespace(id="url-record-1")

    event = _record_crawl_document_event(
        db,
        project_id="project-1",
        actor_user_id="user-editor",
        page=page,
        action="created",
        crawl_run=crawl_run,
        url_record=url_record,
        chunks_created=3,
        stale_chunks_deleted=2,
    )

    assert isinstance(event, DocumentEvent)
    assert event.project_id == "project-1"
    assert event.page_id == "page-1"
    assert event.actor_user_id == "user-editor"
    assert event.event_type == "crawl_ingest"
    assert event.event_metadata["action"] == "created"
    assert event.event_metadata["url"] == "https://example.com/guide"
    assert event.event_metadata["chunks_created"] == 3
    assert event.event_metadata["stale_chunks_deleted"] == 2
    assert event.event_metadata["crawl_run_id"] == "crawl-run-1"
    assert event.event_metadata["crawl_run_url_id"] == "url-record-1"
    assert event.event_metadata["sitemap_lastmod"] == "2026-06-04T12:00:00+00:00"
    db.add.assert_called_once_with(event)


@pytest.mark.asyncio
async def test_crawl_domain_rejects_invalid_stored_sitemap_url_before_fetch(monkeypatch):
    domain = SimpleNamespace(
        id="domain-1",
        project_id="project-1",
        url="https://example.com/",
        sitemap_url="https://other.example/sitemap.xml",
        crawl_status=None,
    )
    project = SimpleNamespace(org_id=None)
    captured = {}
    db = AsyncMock()

    def capture_added(obj):
        if isinstance(obj, crawl_agent.CrawlRun):
            captured["crawl_run"] = obj

    calls = 0

    async def execute(_stmt, *_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return _ScalarOneResult(domain)
        if calls == 2:
            return _ScalarOneResult(project)
        if calls == 3:
            return _ScalarOneResult(None)
        if calls == 4:
            return _ScalarOneResult(domain)
        if calls == 5:
            return _ScalarOneResult(captured["crawl_run"])
        if calls in (6, 7):
            return _RowsResult()
        raise AssertionError(f"unexpected execute call {calls}")

    db.add = MagicMock(side_effect=capture_added)
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.execute = AsyncMock(side_effect=execute)
    discover_sitemap = AsyncMock()
    fetch_sitemap_entries = AsyncMock()
    monkeypatch.setattr(crawl_agent, "discover_sitemap", discover_sitemap)
    monkeypatch.setattr(crawl_agent, "fetch_sitemap_entries", fetch_sitemap_entries)

    with pytest.raises(ValueError, match="configured domain sitemap URL must use the domain host"):
        await crawl_agent.crawl_domain(
            "domain-1",
            db,
            ingest_job_id="crawl-run-1",
        )

    assert domain.crawl_status == "failed"
    assert captured["crawl_run"].status == "failed"
    assert "configured domain sitemap URL must use the domain host" in captured["crawl_run"].last_error
    discover_sitemap.assert_not_awaited()
    fetch_sitemap_entries.assert_not_awaited()
