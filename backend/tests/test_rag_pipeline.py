import sys
from types import SimpleNamespace

import pytest

from rag import reranker, search, service
from rag.embeddings import (
    EmbeddingModelUnavailable,
    HashEmbedder,
    OpenAIEmbedder,
    SentenceTransformerEmbedder,
    embed_texts,
    embed_texts_batched,
)


def test_hash_embedder_is_deterministic_and_respects_dimension():
    embedder = HashEmbedder(dimension=8)

    first = embedder.embed(["enterprise rag"])[0]
    second = embedder.embed(["enterprise rag"])[0]
    different = embedder.embed(["different text"])[0]

    assert first == second
    assert first != different
    assert len(first) == 8
    assert all(-1.0 <= value <= 1.0 for value in first)


@pytest.mark.asyncio
async def test_vector_search_passes_tenant_scope_and_formats_results(monkeypatch):
    class FakeEmbedder:
        dimension = 3

        def embed(self, texts):
            assert texts == ["sitemap strategy"]
            return [[0.1, 0.2, 0.3]]

    calls = {}

    async def fake_query_documents(
        collection_name,
        query_embedding,
        n_results,
        where,
        *,
        project_id=None,
        org_id=None,
    ):
        calls.update({
            "collection_name": collection_name,
            "query_embedding": query_embedding,
            "n_results": n_results,
            "where": where,
            "project_id": project_id,
            "org_id": org_id,
        })
        return {
            "ids": [["chunk-1"]],
            "documents": [["Sitemap strategy page"]],
            "metadatas": [[{"url": "https://example.com/strategy"}]],
            "distances": [[0.25]],
        }

    monkeypatch.setattr(search, "get_embedder", lambda: FakeEmbedder())
    monkeypatch.setattr(search, "query_documents", fake_query_documents)

    results = await search.vector_search(
        "sitemap strategy",
        collection_name="csip_content",
        n_results=3,
        where={"domain_id": "domain-1"},
        project_id="project-1",
        org_id="org-1",
    )

    assert calls == {
        "collection_name": "csip_content",
        "query_embedding": [0.1, 0.2, 0.3],
        "n_results": 3,
        "where": {"domain_id": "domain-1"},
        "project_id": "project-1",
        "org_id": "org-1",
    }
    assert results == [{
        "id": "chunk-1",
        "content": "Sitemap strategy page",
        "metadata": {"url": "https://example.com/strategy"},
        "distance": 0.25,
        "score": 0.75,
        "vector_distance": 0.25,
        "vector_score": 0.75,
        "retrieval_modes": ["vector"],
    }]


@pytest.mark.asyncio
async def test_embed_texts_uses_async_embedder_and_validates_dimensions():
    class AsyncEmbedder:
        dimension = 2

        def __init__(self):
            self.calls = []

        async def aembed(self, texts):
            self.calls.append(list(texts))
            return [[0.1, 0.2] for _ in texts]

    embedder = AsyncEmbedder()

    assert await embed_texts(["one", "two"], embedder=embedder) == [[0.1, 0.2], [0.1, 0.2]]
    assert embedder.calls == [["one", "two"]]


@pytest.mark.asyncio
async def test_embed_texts_rejects_wrong_vector_dimension():
    class BadDimensionEmbedder:
        dimension = 3

        def embed(self, texts):
            return [[0.1, 0.2] for _ in texts]

    with pytest.raises(ValueError, match="vector dimension 2, expected 3"):
        await embed_texts(["bad"], embedder=BadDimensionEmbedder())


@pytest.mark.asyncio
async def test_embed_texts_batched_preserves_configured_batch_size():
    class BatchedEmbedder:
        dimension = 1

        def __init__(self):
            self.calls = []

        def embed(self, texts):
            self.calls.append(list(texts))
            return [[float(len(text))] for text in texts]

    embedder = BatchedEmbedder()

    embeddings = await embed_texts_batched(["a", "bb", "ccc"], embedder=embedder, batch_size=2)

    assert embeddings == [[1.0], [2.0], [3.0]]
    assert embedder.calls == [["a", "bb"], ["ccc"]]


def test_openai_embedder_requests_configured_dimension_for_pgvector():
    embedder = OpenAIEmbedder(model_name="text-embedding-3-small", dimension=1024)

    assert embedder.dimension == 1024
    assert embedder._request_kwargs(["hello"]) == {
        "model": "text-embedding-3-small",
        "input": ["hello"],
        "dimensions": 1024,
    }


def test_rerank_falls_back_to_input_order_when_model_unavailable(monkeypatch):
    monkeypatch.setattr(reranker, "_load_reranker", lambda: None)
    results = [{"id": "a"}, {"id": "b"}, {"id": "c"}]

    assert reranker.rerank("query", results, top_k=2) == [{"id": "a"}, {"id": "b"}]


def test_rerank_applies_cross_encoder_scores(monkeypatch):
    class FakeModel:
        def predict(self, pairs):
            assert pairs == [
                ("query", "low relevance"),
                ("query", "high relevance"),
            ]
            return [0.1, 0.9]

    monkeypatch.setattr(reranker, "_load_reranker", lambda: FakeModel())
    results = [
        {"id": "low", "content": "low relevance"},
        {"id": "high", "content": "high relevance"},
    ]

    ranked = reranker.rerank("query", results, top_k=2)

    assert [item["id"] for item in ranked] == ["high", "low"]
    assert ranked[0]["rerank_score"] == 0.9


@pytest.mark.asyncio
async def test_rag_service_search_propagates_scope_and_domain_filter(monkeypatch):
    calls = {}

    async def fake_hybrid_search(
        query,
        collection_name,
        n_results,
        where,
        *,
        project_id=None,
        org_id=None,
    ):
        calls.update({
            "query": query,
            "collection_name": collection_name,
            "n_results": n_results,
            "where": where,
            "project_id": project_id,
            "org_id": org_id,
        })
        return [
            {"id": "a", "content": "A", "score": 0.1},
            {"id": "b", "content": "B", "score": 0.9},
        ]

    def fake_rerank(query, results, top_k):
        assert query == "enterprise sitemap"
        assert [item["id"] for item in results] == ["a", "b"]
        return [{"id": "b", "content": "B", "score": 0.9}]

    monkeypatch.setattr(service, "hybrid_search", fake_hybrid_search)
    monkeypatch.setattr(service, "rerank", fake_rerank)
    monkeypatch.setattr(service.settings, "rag_search_oversample_factor", 2, raising=False)

    rag_service = service.RAGService()
    results = await rag_service.search(
        "enterprise sitemap",
        n_results=1,
        hybrid=True,
        domain_id="domain-1",
        project_id="project-1",
        org_id="org-1",
        use_reranker=True,
    )

    assert calls == {
        "query": "enterprise sitemap",
        "collection_name": "csip_content",
        "n_results": 2,
        "where": {"domain_id": "domain-1"},
        "project_id": "project-1",
        "org_id": "org-1",
    }
    assert results == [{"id": "b", "content": "B", "score": 0.9}]


@pytest.mark.asyncio
async def test_rag_service_search_uses_configured_oversampling(monkeypatch):
    calls = {}

    async def fake_vector_search(
        query,
        collection_name,
        n_results,
        where,
        project_id=None,
        org_id=None,
    ):
        calls["n_results"] = n_results
        return [{"id": "a", "content": "A", "score": 0.9}]

    monkeypatch.setattr(service, "vector_search", fake_vector_search)
    monkeypatch.setattr(service.settings, "rag_search_oversample_factor", 4, raising=False)

    results = await service.RAGService().search("strategy", n_results=2, hybrid=False)

    assert calls["n_results"] == 8
    assert results == [{"id": "a", "content": "A", "score": 0.9}]


@pytest.mark.asyncio
async def test_rag_service_stats_propagates_scope(monkeypatch):
    calls = {}

    async def fake_collection_count(
        collection_name,
        where=None,
        project_id=None,
        org_id=None,
    ):
        calls.update({
            "collection_name": collection_name,
            "where": where,
            "project_id": project_id,
            "org_id": org_id,
        })
        return 3

    monkeypatch.setattr(service, "collection_count", fake_collection_count)

    stats = await service.RAGService().stats(
        domain_id="domain-1",
        project_id="project-1",
        org_id="org-1",
    )

    assert calls == {
        "collection_name": "csip_content",
        "where": {"domain_id": "domain-1"},
        "project_id": "project-1",
        "org_id": "org-1",
    }
    assert stats == {
        "collection": "csip_content",
        "total_chunks": 3,
        "domain_id": "domain-1",
        "project_id": "project-1",
        "org_id": "org-1",
    }


@pytest.mark.asyncio
async def test_rag_service_context_returns_sources_and_low_relevance_fallback(monkeypatch):
    async def fake_search(
        self,
        query,
        n_results,
        *,
        hybrid,
        domain_id=None,
        project_id=None,
        org_id=None,
        use_reranker=False,
    ):
        assert query == "strategy"
        assert n_results == 5
        assert hybrid is True
        assert use_reranker is True
        assert project_id == "project-1"
        return [
            {
                "content": "First chunk",
                "metadata": {
                    "url": "https://example.com/one",
                    "heading_path": "Guide",
                    "page_id": "page-1",
                    "source_type": "upload",
                    "source_trust_label": "uploaded_doc",
                    "created_by_user_id": "original-uploader",
                    "updated_by_user_id": "latest-indexer",
                    "ingest_job_id": "ingest-1",
                    "document_source_id": "source-1",
                    "source_sha256": "abc123",
                    "source_storage_backend": "s3",
                    "source_created_by_user_id": "source-uploader",
                    "source_created_at": "2026-06-04T11:55:00+00:00",
                    "source_updated_by_user_id": "source-refresher",
                    "source_updated_at": "2026-06-05T09:30:00+00:00",
                    "source_extraction_status": "completed",
                    "source_extraction_method": "text_decode:utf-8",
                },
                "score": 0.1,
                "retrieval_modes": ["vector", "bm25"],
                "rrf_score": 0.032,
                "vector_score": 0.82,
                "vector_distance": 0.18,
                "bm25_score": 1.7,
            },
            {
                "content": "Second chunk",
                "metadata": {"url": "https://example.com/two", "heading_path": "Pricing"},
                "score": 0.2,
            },
        ]

    monkeypatch.setattr(service.RAGService, "search", fake_search)
    monkeypatch.setattr(service.settings, "rag_context_fallback_results", 3, raising=False)

    context = await service.RAGService().get_context(
        "strategy",
        min_relevance=0.8,
        project_id="project-1",
    )

    assert context["result_count"] == 2
    assert context["context"] == "First chunk\n\n---\n\nSecond chunk"
    assert context["sources"] == [
        {
            "url": "https://example.com/one",
            "heading_path": "Guide",
            "score": 0.1,
            "content_snippet": "First chunk",
            "retrieval_modes": ["vector", "bm25"],
            "rrf_score": 0.032,
            "vector_score": 0.82,
            "vector_distance": 0.18,
            "bm25_score": 1.7,
            "page_id": "page-1",
            "source_type": "upload",
            "source_trust_label": "uploaded_doc",
            "created_by_user_id": "original-uploader",
            "updated_by_user_id": "latest-indexer",
            "ingest_job_id": "ingest-1",
            "document_source_id": "source-1",
            "source_sha256": "abc123",
            "source_storage_backend": "s3",
            "source_created_by_user_id": "source-uploader",
            "source_created_at": "2026-06-04T11:55:00+00:00",
            "source_updated_by_user_id": "source-refresher",
            "source_updated_at": "2026-06-05T09:30:00+00:00",
            "source_extraction_status": "completed",
            "source_extraction_method": "text_decode:utf-8",
        },
        {
            "url": "https://example.com/two",
            "heading_path": "Pricing",
            "score": 0.2,
            "content_snippet": "Second chunk",
        },
    ]


def test_rag_service_decomposes_compound_queries():
    queries = service.RAGService().decompose_query(
        "How should we use sitemaps? How do we compare competitors?"
    )

    assert queries == [
        "How should we use sitemaps?",
        "How do we compare competitors?",
    ]


def test_rag_service_decompose_query_uses_configured_limit(monkeypatch):
    monkeypatch.setattr(service.settings, "rag_query_max_subqueries", 1, raising=False)

    queries = service.RAGService().decompose_query(
        "How should we use sitemaps? How do we compare competitors?"
    )

    assert queries == ["How should we use sitemaps?"]


def test_missing_offline_model_reports_recovery_and_can_retry(monkeypatch):
    calls = []

    def load(name, *, local_files_only):
        calls.append((name, local_files_only))
        if len(calls) == 1:
            raise OSError("sensitive cache path")
        return object()

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=load))
    monkeypatch.setitem(sys.modules, "huggingface_hub.constants", SimpleNamespace(HF_HUB_OFFLINE=True))
    backend = SentenceTransformerEmbedder()
    with pytest.raises(EmbeddingModelUnavailable, match="worker model cache") as error:
        backend._load()
    assert "sensitive" not in str(error.value)
    backend._load()
    backend._load()
    assert calls == [("BAAI/bge-m3", True)] * 2
