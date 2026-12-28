from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from agents import competitor_agent


class _ScalarRows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _ExecuteResult:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return _ScalarRows(self._rows)


class _ScalarOneResult:
    def __init__(self, row):
        self._row = row

    def scalar_one_or_none(self):
        return self._row


class _FakeEmbedder:
    dimension = 2

    def __init__(self):
        self.calls = []

    def embed(self, texts):
        self.calls.append(list(texts))
        return [[float(index), 0.0] for index, _text in enumerate(texts, start=1)]


def test_competitor_collection_name_preserves_existing_safe_ids():
    assert competitor_agent.competitor_collection_name("competitor-1") == "competitor_competitor-1"


def test_competitor_collection_name_sanitizes_unsafe_ids():
    name = competitor_agent.competitor_collection_name("../../bad competitor?id=1")

    assert name == competitor_agent.competitor_collection_name("../../bad competitor?id=1")
    assert name.startswith("competitor_bad_competitor_id_1_")
    assert "/" not in name
    assert "?" not in name
    assert len(name.rsplit("_", 1)[-1]) == 12


@pytest.mark.asyncio
async def test_competitor_sitemap_summary_reports_sitemap_url_coverage():
    pages = [
        SimpleNamespace(
            url="https://competitor.test/a",
            title="A",
            created_by_user_id="creator",
            updated_by_user_id="analyst",
            sitemap_url="https://competitor.test/sitemap.xml",
            sitemap_lastmod=datetime(2026, 6, 5),
            sitemap_changefreq="weekly",
            sitemap_priority=0.8,
        ),
        SimpleNamespace(
            url="https://competitor.test/b",
            title="B",
            created_by_user_id="creator",
            updated_by_user_id="analyst",
            sitemap_url="https://competitor.test/news-sitemap.xml",
            sitemap_lastmod=None,
            sitemap_changefreq=None,
            sitemap_priority=None,
        ),
        SimpleNamespace(
            url="https://competitor.test/c",
            title="C",
            created_by_user_id=None,
            updated_by_user_id=None,
            sitemap_url=None,
            sitemap_lastmod=None,
            sitemap_changefreq=None,
            sitemap_priority=None,
        ),
    ]
    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ExecuteResult(pages))

    summary = await competitor_agent._competitor_sitemap_summary("competitor-1", db)

    assert summary["pages_with_sitemap_metadata"] == 2
    assert summary["pages_with_sitemap_url"] == 2
    assert summary["pages_with_sitemap_lastmod"] == 1
    assert summary["latest_sitemap_lastmod"] == "2026-06-05T00:00:00"
    assert summary["sitemap_urls"] == [
        "https://competitor.test/news-sitemap.xml",
        "https://competitor.test/sitemap.xml",
    ]
    assert summary["recent_pages"][0]["sitemap_url"] == "https://competitor.test/sitemap.xml"


@pytest.mark.asyncio
async def test_embed_texts_batched_rejects_mismatched_embedding_count(monkeypatch):
    class BadEmbedder:
        dimension = 2

        def embed(self, texts):
            return [[1.0, 0.0]]

    monkeypatch.setattr(competitor_agent.settings, "embedding_batch_size", 10, raising=False)

    with pytest.raises(ValueError, match="unexpected number of vectors"):
        await competitor_agent.embed_texts_batched(
            ["one", "two"],
            embedder=BadEmbedder(),
            batch_size=10,
        )


@pytest.mark.asyncio
async def test_analyze_competitor_uses_configured_sitemap_url(monkeypatch):
    competitor = SimpleNamespace(
        id="competitor-1",
        url="https://competitor.test",
        sitemap_url="https://competitor.test/custom-sitemap.xml",
        page_count=0,
        last_analyzed=None,
    )
    page = SimpleNamespace(
        id="page-a",
        url="https://competitor.test/a",
        title="Old",
        content="old",
        word_count=1,
        crawled_at=None,
    )
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        _ScalarOneResult(competitor),
        _ScalarOneResult(SimpleNamespace(org_id="org-1")),
        _ExecuteResult([page]),
    ])
    parsed = SimpleNamespace(title="Configured Sitemap", content="c" * 200, word_count=80)
    discover_sitemap = AsyncMock(return_value="https://competitor.test/discovered.xml")
    fetch_sitemap_entries = AsyncMock(return_value=[
        competitor_agent.SitemapEntry(
            url=page.url,
            sitemap_url="https://competitor.test/custom-sitemap.xml",
            lastmod="2026-06-01",
            changefreq="weekly",
            priority=0.8,
        )
    ])
    indexed_metadata = []
    add_kwargs = []

    async def fake_add_documents(_collection, *, ids, documents, embeddings, metadatas, **kwargs):
        indexed_metadata.extend(metadatas)
        add_kwargs.append(kwargs)

    monkeypatch.setattr(competitor_agent.settings, "max_pages_per_crawl", 10, raising=False)
    monkeypatch.setattr(competitor_agent, "discover_sitemap", discover_sitemap)
    monkeypatch.setattr(competitor_agent, "fetch_sitemap_entries", fetch_sitemap_entries)
    monkeypatch.setattr(competitor_agent, "fetch_page", AsyncMock(return_value="<html></html>"))
    monkeypatch.setattr(competitor_agent, "parse_html", lambda _html, _url: parsed)
    monkeypatch.setattr(competitor_agent, "get_embedder", lambda: _FakeEmbedder())
    monkeypatch.setattr(competitor_agent, "add_documents", fake_add_documents)
    monkeypatch.setattr(
        competitor_agent,
        "_compare_against_ontology",
        AsyncMock(return_value={"topics_analyzed": 0}),
    )
    monkeypatch.setattr(
        competitor_agent,
        "_competitor_sitemap_summary",
        AsyncMock(return_value={"recent_pages": []}),
    )

    result = await competitor_agent.analyze_competitor(
        "competitor-1",
        "project-1",
        db,
        initiated_by_user_id="user-analyst",
    )

    discover_sitemap.assert_not_awaited()
    fetch_sitemap_entries.assert_awaited_once_with(
        "https://competitor.test/custom-sitemap.xml",
        10,
    )
    assert result["sitemap_url"] == "https://competitor.test/custom-sitemap.xml"
    assert page.sitemap_url == "https://competitor.test/custom-sitemap.xml"
    assert page.sitemap_changefreq == "weekly"
    assert page.sitemap_priority == 0.8
    assert page.updated_by_user_id == "user-analyst"
    assert indexed_metadata[0]["org_id"] == "org-1"
    assert indexed_metadata[0]["sitemap_url"] == "https://competitor.test/custom-sitemap.xml"
    assert indexed_metadata[0]["updated_by_user_id"] == "user-analyst"
    assert add_kwargs[0]["project_id"] == "project-1"
    assert add_kwargs[0]["org_id"] == "org-1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("sitemap_url", "error"),
    [
        (
            "https://other.test/sitemap.xml",
            "configured competitor sitemap URL must use the competitor domain",
        ),
        (
            "https://user:pass@competitor.test/sitemap.xml",
            "configured competitor sitemap URL must not include credentials",
        ),
    ],
)
async def test_analyze_competitor_rejects_invalid_stored_sitemap_url(
    monkeypatch,
    sitemap_url,
    error,
):
    competitor = SimpleNamespace(
        id="competitor-1",
        url="https://competitor.test",
        sitemap_url=sitemap_url,
        page_count=0,
        last_analyzed=None,
    )
    db = AsyncMock()
    db.commit = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        _ScalarOneResult(competitor),
        _ScalarOneResult(SimpleNamespace(org_id="org-1")),
    ])
    discover_sitemap = AsyncMock()
    fetch_sitemap_entries = AsyncMock()
    monkeypatch.setattr(competitor_agent, "discover_sitemap", discover_sitemap)
    monkeypatch.setattr(competitor_agent, "fetch_sitemap_entries", fetch_sitemap_entries)

    result = await competitor_agent.analyze_competitor(
        "competitor-1",
        "project-1",
        db,
    )

    assert result == {
        "error": error,
        "competitor_id": "competitor-1",
        "sitemap_url": sitemap_url,
    }
    discover_sitemap.assert_not_awaited()
    fetch_sitemap_entries.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_analyze_competitor_fallback_page_does_not_claim_sitemap_provenance(monkeypatch):
    competitor = SimpleNamespace(
        id="competitor-1",
        url="https://competitor.test",
        sitemap_url=None,
        page_count=0,
        last_analyzed=None,
    )
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        _ScalarOneResult(competitor),
        _ScalarOneResult(SimpleNamespace(org_id="org-1")),
        _ExecuteResult([]),
    ])
    parsed = SimpleNamespace(
        title="Competitor Home",
        content="homepage content " * 20,
        word_count=80,
    )
    indexed_metadata = []

    async def fake_add_documents(_collection, *, ids, documents, embeddings, metadatas, **_kwargs):
        indexed_metadata.extend(metadatas)

    monkeypatch.setattr(competitor_agent.settings, "max_pages_per_crawl", 10, raising=False)
    monkeypatch.setattr(
        competitor_agent,
        "discover_sitemap",
        AsyncMock(return_value="https://competitor.test/sitemap.xml"),
    )
    monkeypatch.setattr(competitor_agent, "fetch_sitemap_entries", AsyncMock(return_value=[]))
    monkeypatch.setattr(competitor_agent, "fetch_page", AsyncMock(return_value="<html></html>"))
    monkeypatch.setattr(competitor_agent, "parse_html", lambda _html, _url: parsed)
    monkeypatch.setattr(competitor_agent, "get_embedder", lambda: _FakeEmbedder())
    monkeypatch.setattr(competitor_agent, "add_documents", fake_add_documents)
    monkeypatch.setattr(
        competitor_agent,
        "_compare_against_ontology",
        AsyncMock(return_value={"topics_analyzed": 0}),
    )
    monkeypatch.setattr(
        competitor_agent,
        "_competitor_sitemap_summary",
        AsyncMock(return_value={"recent_pages": []}),
    )

    result = await competitor_agent.analyze_competitor(
        "competitor-1",
        "project-1",
        db,
    )

    added_page = db.add.call_args.args[0]
    assert result["pages_crawled"] == 1
    assert result["sitemap_url"] == "https://competitor.test/sitemap.xml"
    assert added_page.url == "https://competitor.test"
    assert added_page.sitemap_url is None
    assert indexed_metadata[0]["sitemap_url"] is None


@pytest.mark.asyncio
async def test_analyze_competitor_caps_retained_content_but_indexes_full_preview(monkeypatch):
    competitor = SimpleNamespace(
        id="competitor-1",
        url="https://competitor.test",
        page_count=0,
        last_analyzed=None,
    )
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        _ScalarOneResult(competitor),
        _ScalarOneResult(SimpleNamespace(org_id="org-1")),
        _ExecuteResult([]),
    ])
    full_content = "abcdef" * 20
    parsed = SimpleNamespace(
        title="Large competitor page",
        content=full_content,
        word_count=100,
    )
    indexed_documents = []

    async def fake_add_documents(_collection, *, ids, documents, embeddings, metadatas, **_kwargs):
        indexed_documents.extend(documents)

    monkeypatch.setattr(competitor_agent.settings, "max_pages_per_crawl", 1, raising=False)
    monkeypatch.setattr(competitor_agent.settings, "max_competitor_content_chars", 12, raising=False)
    monkeypatch.setattr(competitor_agent, "discover_sitemap", AsyncMock(return_value=None))
    monkeypatch.setattr(competitor_agent, "fetch_page", AsyncMock(return_value="<html></html>"))
    monkeypatch.setattr(competitor_agent, "parse_html", lambda _html, _url: parsed)
    monkeypatch.setattr(competitor_agent, "get_embedder", lambda: _FakeEmbedder())
    monkeypatch.setattr(competitor_agent, "add_documents", fake_add_documents)
    monkeypatch.setattr(
        competitor_agent,
        "_compare_against_ontology",
        AsyncMock(return_value={"topics_analyzed": 0}),
    )
    monkeypatch.setattr(
        competitor_agent,
        "_competitor_sitemap_summary",
        AsyncMock(return_value={"recent_pages": []}),
    )

    await competitor_agent.analyze_competitor(
        "competitor-1",
        "project-1",
        db,
        initiated_by_user_id="user-crawler",
    )

    added_page = db.add.call_args.args[0]
    assert added_page.content == full_content[:12]
    assert added_page.created_by_user_id == "user-crawler"
    assert added_page.updated_by_user_id == "user-crawler"
    assert indexed_documents == [full_content[:2000]]


@pytest.mark.asyncio
async def test_analyze_competitor_prefetches_existing_pages_once(monkeypatch):
    competitor = SimpleNamespace(
        id="competitor-1",
        url="https://competitor.test",
        page_count=0,
        last_analyzed=None,
    )
    page_a = SimpleNamespace(
        id="page-a",
        url="https://competitor.test/a",
        title="Old A",
        content="old",
        word_count=1,
        crawled_at=None,
        created_by_user_id="original-user",
        updated_by_user_id="previous-user",
    )
    page_b = SimpleNamespace(
        id="page-b",
        url="https://competitor.test/b",
        title="Old B",
        content="old",
        word_count=1,
        crawled_at=None,
        created_by_user_id="original-user",
        updated_by_user_id="previous-user",
    )
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        _ScalarOneResult(competitor),
        _ScalarOneResult(SimpleNamespace(org_id="org-1")),
        _ExecuteResult([page_a, page_b]),
    ])
    parsed_by_url = {
        page_a.url: SimpleNamespace(title="New A", content="a" * 200, word_count=80),
        page_b.url: SimpleNamespace(title="New B", content="b" * 200, word_count=90),
    }
    indexed_ids = []

    async def fake_add_documents(_collection, *, ids, documents, embeddings, metadatas, **_kwargs):
        indexed_ids.extend(ids)

    monkeypatch.setattr(competitor_agent.settings, "max_pages_per_crawl", 10, raising=False)
    monkeypatch.setattr(competitor_agent, "discover_sitemap", AsyncMock(return_value="https://competitor.test/sitemap.xml"))
    monkeypatch.setattr(
        competitor_agent,
        "fetch_sitemap_entries",
        AsyncMock(return_value=[
            competitor_agent.SitemapEntry(url=page_a.url),
            competitor_agent.SitemapEntry(url=page_b.url),
        ]),
    )
    monkeypatch.setattr(competitor_agent, "fetch_page", AsyncMock(return_value="<html></html>"))
    monkeypatch.setattr(competitor_agent, "parse_html", lambda _html, url: parsed_by_url[url])
    monkeypatch.setattr(competitor_agent, "get_embedder", lambda: _FakeEmbedder())
    monkeypatch.setattr(competitor_agent, "add_documents", fake_add_documents)
    monkeypatch.setattr(
        competitor_agent,
        "_compare_against_ontology",
        AsyncMock(return_value={"topics_analyzed": 0}),
    )
    monkeypatch.setattr(
        competitor_agent,
        "_competitor_sitemap_summary",
        AsyncMock(return_value={"recent_pages": []}),
    )

    result = await competitor_agent.analyze_competitor("competitor-1", "project-1", db)

    assert result["pages_crawled"] == 2
    assert db.execute.await_count == 3
    db.add.assert_not_called()
    assert page_a.title == "New A"
    assert page_a.content == "a" * 200
    assert page_b.title == "New B"
    assert page_b.content == "b" * 200
    assert page_a.updated_by_user_id == "previous-user"
    assert page_b.updated_by_user_id == "previous-user"
    assert indexed_ids == ["page-a", "page-b"]


@pytest.mark.asyncio
async def test_analyze_competitor_reports_page_failures_without_losing_successes(monkeypatch):
    competitor = SimpleNamespace(
        id="competitor-1",
        url="https://competitor.test",
        page_count=0,
        last_analyzed=None,
    )
    page_ok = SimpleNamespace(
        id="page-ok",
        url="https://competitor.test/ok",
        title="Old",
        content="old",
        word_count=1,
        crawled_at=None,
    )
    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        _ScalarOneResult(competitor),
        _ScalarOneResult(SimpleNamespace(org_id="org-1")),
        _ExecuteResult([page_ok]),
        _ScalarOneResult(competitor),
        _ExecuteResult([page_ok]),
    ])
    parsed_ok = SimpleNamespace(title="OK", content="o" * 200, word_count=80)

    def fake_parse(_html, url):
        if url.endswith("/bad"):
            raise ValueError("parse failed")
        return parsed_ok

    async def fake_add_documents(_collection, *, ids, documents, embeddings, metadatas, **_kwargs):
        return None

    monkeypatch.setattr(competitor_agent.settings, "max_pages_per_crawl", 10, raising=False)
    monkeypatch.setattr(competitor_agent, "discover_sitemap", AsyncMock(return_value="https://competitor.test/sitemap.xml"))
    monkeypatch.setattr(
        competitor_agent,
        "fetch_sitemap_entries",
        AsyncMock(return_value=[
            competitor_agent.SitemapEntry(url=page_ok.url),
            competitor_agent.SitemapEntry(url="https://competitor.test/bad"),
        ]),
    )
    monkeypatch.setattr(competitor_agent, "fetch_page", AsyncMock(return_value="<html></html>"))
    monkeypatch.setattr(competitor_agent, "parse_html", fake_parse)
    monkeypatch.setattr(competitor_agent, "get_embedder", lambda: _FakeEmbedder())
    monkeypatch.setattr(competitor_agent, "add_documents", fake_add_documents)
    monkeypatch.setattr(
        competitor_agent,
        "_compare_against_ontology",
        AsyncMock(return_value={"topics_analyzed": 0}),
    )
    monkeypatch.setattr(
        competitor_agent,
        "_competitor_sitemap_summary",
        AsyncMock(return_value={"recent_pages": []}),
    )

    result = await competitor_agent.analyze_competitor("competitor-1", "project-1", db)

    assert result["pages_crawled"] == 1
    assert result["pages_errored"] == 1
    assert result["failed_pages"] == [
        {"url": "https://competitor.test/bad", "error": "ValueError: parse failed"}
    ]
    assert page_ok.title == "OK"
    assert competitor.page_count == 1
    db.rollback.assert_awaited_once()
    assert db.commit.await_count >= 2


@pytest.mark.asyncio
async def test_compare_against_ontology_batches_topic_embeddings(monkeypatch):
    topics = [
        SimpleNamespace(id="topic-1", name="Pricing"),
        SimpleNamespace(id="topic-2", name="Integrations"),
        SimpleNamespace(id="topic-3", name="Security"),
    ]
    db = AsyncMock()
    db.execute = AsyncMock(return_value=_ExecuteResult(topics))
    embedder = _FakeEmbedder()
    query_calls = []

    async def fake_query_documents(collection_name, embedding, n_results, project_id, org_id=None):
        query_calls.append({
            "collection_name": collection_name,
            "embedding": embedding,
            "n_results": n_results,
            "project_id": project_id,
            "org_id": org_id,
        })
        return {"distances": [[0.2 if collection_name == "csip_content" else 0.3]]}

    monkeypatch.setattr(competitor_agent.settings, "embedding_batch_size", 10, raising=False)
    monkeypatch.setattr(competitor_agent, "get_embedder", lambda: embedder)
    monkeypatch.setattr(competitor_agent, "query_documents", fake_query_documents)

    result = await competitor_agent._compare_against_ontology(
        "competitor-1",
        "project-1",
        db,
        org_id="org-1",
    )

    assert embedder.calls == [["Pricing", "Integrations", "Security"]]
    assert result["topics_analyzed"] == 3
    assert [row["topic"] for row in result["coverage_matrix"]] == [
        "Pricing",
        "Integrations",
        "Security",
    ]
    assert len(query_calls) == 6
    assert {call["org_id"] for call in query_calls} == {"org-1"}
    assert [call["collection_name"] for call in query_calls] == [
        "csip_content",
        "competitor_competitor-1",
        "csip_content",
        "competitor_competitor-1",
        "csip_content",
        "competitor_competitor-1",
    ]
