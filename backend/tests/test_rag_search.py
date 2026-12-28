import pytest

from config import Settings
from rag import search


@pytest.fixture(autouse=True)
def clear_bm25_cache_between_tests():
    search.clear_bm25_cache()
    yield
    search.clear_bm25_cache()


@pytest.mark.asyncio
async def test_bm25_search_reuses_cached_index_for_stable_fingerprint(monkeypatch):
    calls = {"fingerprint": 0, "documents": 0}

    async def fake_fingerprint(collection_name, where, project_id=None, org_id=None):
        calls["fingerprint"] += 1
        assert collection_name == "csip_content"
        assert where is None
        assert project_id == "project-1"
        assert org_id is None
        return {"chunk_count": 2, "last_indexed_at": "2026-06-05T00:00:00"}

    async def fake_documents(collection_name, where, project_id=None, org_id=None):
        calls["documents"] += 1
        assert where is None
        assert project_id == "project-1"
        assert org_id is None
        return {
            "ids": ["doc-1", "doc-2", "doc-3"],
            "documents": ["enterprise search resilience", "billing configuration", "sitemap crawl policy"],
            "metadatas": [
                {"url": "https://example.com/search"},
                {"url": "https://example.com/billing"},
                {"url": "https://example.com/sitemap"},
            ],
        }

    monkeypatch.setattr(search, "collection_fingerprint", fake_fingerprint)
    monkeypatch.setattr(search, "get_collection_documents", fake_documents)
    monkeypatch.setattr(search.settings, "rag_bm25_cache_ttl_seconds", 300, raising=False)
    monkeypatch.setattr(search.settings, "rag_bm25_cache_max_entries", 32, raising=False)

    first = await search.bm25_search("enterprise search", project_id="project-1")
    second = await search.bm25_search("billing", project_id="project-1")

    assert first[0]["id"] == "doc-1"
    assert second[0]["id"] == "doc-2"
    assert calls == {"fingerprint": 2, "documents": 1}


@pytest.mark.asyncio
async def test_bm25_search_rebuilds_index_when_fingerprint_changes(monkeypatch):
    fingerprints = [
        {"chunk_count": 1, "last_indexed_at": "2026-06-05T00:00:00"},
        {"chunk_count": 2, "last_indexed_at": "2026-06-05T00:01:00"},
    ]
    calls = {"documents": 0}

    async def fake_fingerprint(collection_name, where, project_id=None, org_id=None):
        return fingerprints.pop(0)

    async def fake_documents(collection_name, where, project_id=None, org_id=None):
        calls["documents"] += 1
        if calls["documents"] == 1:
            return {
                "ids": ["doc-old", "doc-billing", "doc-crawl"],
                "documents": ["legacy sitemap", "billing controls", "crawl resilience"],
                "metadatas": [
                    {"url": "https://example.com/old"},
                    {"url": "https://example.com/billing"},
                    {"url": "https://example.com/crawl"},
                ],
            }
        return {
            "ids": ["doc-new", "doc-billing", "doc-crawl"],
            "documents": ["fresh sitemap", "billing controls", "crawl resilience"],
            "metadatas": [
                {"url": "https://example.com/new"},
                {"url": "https://example.com/billing"},
                {"url": "https://example.com/crawl"},
            ],
        }

    monkeypatch.setattr(search, "collection_fingerprint", fake_fingerprint)
    monkeypatch.setattr(search, "get_collection_documents", fake_documents)

    first = await search.bm25_search("legacy")
    second = await search.bm25_search("fresh")

    assert first[0]["id"] == "doc-old"
    assert second[0]["id"] == "doc-new"
    assert calls["documents"] == 2


@pytest.mark.asyncio
async def test_bm25_cache_is_partitioned_by_tenant_scope(monkeypatch):
    calls = {"documents": 0}

    async def fake_fingerprint(collection_name, where, project_id=None, org_id=None):
        return {"chunk_count": 1, "last_indexed_at": "2026-06-05T00:00:00"}

    async def fake_documents(collection_name, where, project_id=None, org_id=None):
        calls["documents"] += 1
        assert project_id == "project-1"
        document = "alpha tenant guide" if org_id == "org-a" else "beta tenant guide"
        return {
            "ids": [f"doc-{org_id}", f"noise-{org_id}-1", f"noise-{org_id}-2"],
            "documents": [document, "unrelated operations note", "separate billing control"],
            "metadatas": [
                {"org_id": org_id, "project_id": project_id},
                {"org_id": org_id, "project_id": project_id},
                {"org_id": org_id, "project_id": project_id},
            ],
        }

    monkeypatch.setattr(search, "collection_fingerprint", fake_fingerprint)
    monkeypatch.setattr(search, "get_collection_documents", fake_documents)
    monkeypatch.setattr(search.settings, "rag_bm25_cache_ttl_seconds", 300, raising=False)
    monkeypatch.setattr(search.settings, "rag_bm25_cache_max_entries", 32, raising=False)

    first = await search.bm25_search("alpha", project_id="project-1", org_id="org-a")
    second = await search.bm25_search("beta", project_id="project-1", org_id="org-b")

    assert first[0]["id"] == "doc-org-a"
    assert second[0]["id"] == "doc-org-b"
    assert calls["documents"] == 2


def test_settings_reject_invalid_bm25_cache_limits():
    with pytest.raises(ValueError, match="CSIP_RAG_BM25_CACHE_TTL_SECONDS"):
        Settings(debug=True, rag_bm25_cache_ttl_seconds=0)
    with pytest.raises(ValueError, match="CSIP_RAG_BM25_CACHE_MAX_ENTRIES"):
        Settings(debug=True, rag_bm25_cache_max_entries=0)


def test_settings_reject_invalid_rag_thresholds():
    with pytest.raises(ValueError, match="CSIP_RAG_CHUNK_MAX_CHARS"):
        Settings(debug=True, rag_chunk_max_chars=0)
    with pytest.raises(ValueError, match="CSIP_RAG_CHUNK_OVERLAP_CHARS"):
        Settings(debug=True, rag_chunk_max_chars=100, rag_chunk_overlap_chars=100)
    with pytest.raises(ValueError, match="CSIP_RAG_SEARCH_OVERSAMPLE_FACTOR"):
        Settings(debug=True, rag_search_oversample_factor=0)
    with pytest.raises(ValueError, match="CSIP_RAG_CONTEXT_MIN_RELEVANCE"):
        Settings(debug=True, rag_context_min_relevance=1.5)
    with pytest.raises(ValueError, match="CSIP_RAG_CONTEXT_FALLBACK_RESULTS"):
        Settings(debug=True, rag_context_fallback_results=0)
    with pytest.raises(ValueError, match="CSIP_RAG_QUERY_MAX_SUBQUERIES"):
        Settings(debug=True, rag_query_max_subqueries=0)
    with pytest.raises(ValueError, match="CSIP_RAG_RRF_K"):
        Settings(debug=True, rag_rrf_k=0)


def test_reciprocal_rank_fusion_uses_configured_k(monkeypatch):
    monkeypatch.setattr(search.settings, "rag_rrf_k", 9, raising=False)

    results = search._reciprocal_rank_fusion([
        [{"id": "a", "content": "A"}],
        [{"id": "a", "content": "A"}],
    ])

    assert results[0]["rrf_score"] == pytest.approx(0.2)


def test_reciprocal_rank_fusion_preserves_vector_and_bm25_evidence():
    results = search._reciprocal_rank_fusion([
        [
            {
                "id": "a",
                "content": "A",
                "metadata": {"page_id": "page-1"},
                "score": 0.75,
                "vector_score": 0.75,
                "vector_distance": 0.25,
                "retrieval_modes": ["vector"],
            }
        ],
        [
            {
                "id": "a",
                "content": "A",
                "metadata": {"page_id": "page-1"},
                "score": 1.4,
                "bm25_score": 1.4,
                "retrieval_modes": ["bm25"],
            }
        ],
    ])

    assert results[0]["retrieval_modes"] == ["vector", "bm25"]
    assert results[0]["vector_score"] == 0.75
    assert results[0]["vector_distance"] == 0.25
    assert results[0]["bm25_score"] == 1.4


def test_settings_reject_invalid_embedding_batch_size():
    with pytest.raises(ValueError, match="CSIP_EMBEDDING_BATCH_SIZE"):
        Settings(debug=True, embedding_batch_size=0)


def test_settings_require_openai_key_for_openai_embeddings():
    with pytest.raises(ValueError, match="CSIP_OPENAI_API_KEY"):
        Settings(
            debug=True,
            embedding_model="text-embedding-3-small",
            openai_api_key=None,
        )


def test_settings_reject_invalid_retained_content_caps():
    with pytest.raises(ValueError, match="CSIP_MAX_PAGES_PER_CRAWL"):
        Settings(debug=True, max_pages_per_crawl=0)
    with pytest.raises(ValueError, match="CSIP_CRAWL_DELAY_SECONDS"):
        Settings(debug=True, crawl_delay_seconds=-0.1)
    with pytest.raises(ValueError, match="CSIP_CRAWL_RUN_STALE_AFTER_MINUTES"):
        Settings(debug=True, crawl_run_stale_after_minutes=0)
    with pytest.raises(ValueError, match="CSIP_MAX_CRAWL_CONTENT_CHARS"):
        Settings(debug=True, max_crawl_content_chars=0)
    with pytest.raises(ValueError, match="CSIP_MAX_COMPETITOR_CONTENT_CHARS"):
        Settings(debug=True, max_competitor_content_chars=0)


def test_settings_parse_crawl_allowed_ports():
    settings = Settings(debug=True, crawl_allowed_ports="80, 443,8443")

    assert settings.crawl_allowed_port_set == {80, 443, 8443}


def test_settings_reject_invalid_crawl_allowed_ports():
    with pytest.raises(ValueError, match="CSIP_CRAWL_ALLOWED_PORTS"):
        Settings(debug=True, crawl_allowed_ports="443,abc")
    with pytest.raises(ValueError, match="CSIP_CRAWL_ALLOWED_PORTS"):
        Settings(debug=True, crawl_allowed_ports="443,70000")
    with pytest.raises(ValueError, match="CSIP_CRAWL_ALLOWED_PORTS"):
        Settings(debug=True, crawl_allowed_ports=",")


def test_settings_reject_invalid_sitemap_limits():
    invalid_settings = [
        ("CSIP_MAX_SITEMAP_BYTES", {"max_sitemap_bytes": 0}),
        ("CSIP_MAX_ROBOTS_TXT_BYTES", {"max_robots_txt_bytes": 0}),
        ("CSIP_MAX_SITEMAP_INDEX_CHILDREN", {"max_sitemap_index_children": 0}),
        ("CSIP_MAX_SITEMAP_FETCHES_PER_CRAWL", {"max_sitemap_fetches_per_crawl": 0}),
    ]

    for expected, kwargs in invalid_settings:
        with pytest.raises(ValueError, match=expected):
            Settings(debug=True, **kwargs)


@pytest.mark.asyncio
async def test_empty_project_needs_no_embedding_model(monkeypatch):
    async def fingerprint(*args, **kwargs):
        return {"count": 0}

    async def documents(*args, **kwargs):
        assert kwargs == {"project_id": "empty", "org_id": "org"}
        return {"ids": [], "documents": []}

    monkeypatch.setattr(search, "collection_fingerprint", fingerprint)
    monkeypatch.setattr(search, "get_collection_documents", documents)
    monkeypatch.setattr(search, "get_embedder", lambda: pytest.fail("unexpected embedding"))
    for query in [search.hybrid_search, search.bm25_search]:
        assert await query("topic", project_id="empty", org_id="org") == []
