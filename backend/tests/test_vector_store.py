import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from storage import vector_store


class FakeMappings:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def one(self):
        return self._rows[0]


class FakeResult:
    def __init__(self, rows=None, *, rowcount=0, scalar_value=None):
        self._rows = rows or []
        self.rowcount = rowcount
        self._scalar_value = scalar_value

    def mappings(self):
        return FakeMappings(self._rows)

    def scalar(self):
        return self._scalar_value


class FakeSessionContext:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, exc_type, exc, tb):
        return False


def test_embedding_literal_validates_dimension_and_finiteness(monkeypatch):
    monkeypatch.setattr(vector_store.settings, "embedding_dimension", 3, raising=False)

    assert vector_store._embedding_literal([0.1, 2, -3.5]) == "[0.1,2.0,-3.5]"

    with pytest.raises(ValueError, match="Embedding dimension mismatch"):
        vector_store._embedding_literal([0.1, 0.2])

    with pytest.raises(ValueError, match="non-finite"):
        vector_store._embedding_literal([0.1, float("nan"), 0.3])


def test_metadata_filter_rejects_malformed_and_clauses():
    with pytest.raises(ValueError, match="sibling"):
        vector_store._with_metadata_filter({"$and": [], "project_id": "project-1"}, {})

    with pytest.raises(ValueError, match="non-empty list"):
        vector_store._with_metadata_filter({"$and": []}, {})

    with pytest.raises(ValueError, match="non-empty objects"):
        vector_store._with_metadata_filter({"$and": [{"project_id": "project-1"}, {}]}, {})


@pytest.mark.asyncio
async def test_add_documents_stamps_project_metadata_and_uses_pgvector_cast(monkeypatch):
    monkeypatch.setattr(vector_store.settings, "embedding_dimension", 3, raising=False)
    session = SimpleNamespace(execute=AsyncMock())

    await vector_store.add_documents(
        "csip_content",
        ids=["chunk-1"],
        documents=["Enterprise RAG"],
        embeddings=[[0.1, 0.2, 0.3]],
        metadatas=[{"domain_id": "domain-1"}],
        project_id="project-1",
        org_id="org-1",
        session=session,
    )

    statement, rows = session.execute.await_args.args
    assert "CAST(:embedding AS vector)" in str(statement)
    assert "ON CONFLICT (collection_name, id)" in str(statement)
    assert rows[0]["embedding"] == "[0.1,0.2,0.3]"
    assert json.loads(rows[0]["metadata"]) == {
        "domain_id": "domain-1",
        "org_id": "org-1",
        "project_id": "project-1",
    }


@pytest.mark.asyncio
async def test_query_documents_merges_tenant_filters_into_jsonb_params(monkeypatch):
    monkeypatch.setattr(vector_store.settings, "embedding_dimension", 3, raising=False)
    captured = {}

    async def execute(statement, params):
        captured["statement"] = str(statement)
        captured["params"] = params
        return FakeResult([
            {
                "id": "chunk-1",
                "document": "Enterprise RAG",
                "metadata": {"project_id": "project-1"},
                "distance": 0.25,
            }
        ])

    session = SimpleNamespace(execute=execute)
    monkeypatch.setattr(vector_store, "AsyncSessionLocal", lambda: FakeSessionContext(session))

    result = await vector_store.query_documents(
        "csip_content",
        [0.1, 0.2, 0.3],
        n_results=5,
        where={"domain_id": "domain-1"},
        project_id="project-1",
        org_id="org-1",
    )

    assert result == {
        "ids": [["chunk-1"]],
        "documents": [["Enterprise RAG"]],
        "metadatas": [[{"project_id": "project-1"}]],
        "distances": [[0.25]],
    }
    assert "embedding <=> CAST(:query_embedding AS vector)" in captured["statement"]
    assert "metadata @> CAST(:w_0_0 AS jsonb)" in captured["statement"]
    assert captured["params"]["collection_name"] == "csip_content"
    assert captured["params"]["query_embedding"] == "[0.1,0.2,0.3]"
    assert captured["params"]["limit"] == 5
    assert json.loads(captured["params"]["w_0_0"]) == {"domain_id": "domain-1"}
    assert json.loads(captured["params"]["w_1_0"]) == {"project_id": "project-1"}
    assert json.loads(captured["params"]["w_2_0"]) == {"org_id": "org-1"}


@pytest.mark.asyncio
async def test_collection_helpers_merge_tenant_filters(monkeypatch):
    captured = []

    async def execute(statement, params):
        captured.append({"statement": str(statement), "params": params})
        if "COUNT(*) AS chunk_count" in str(statement):
            return FakeResult([{"chunk_count": 1, "last_indexed_at": None}])
        return FakeResult([
            {
                "id": "chunk-1",
                "document": "Tenant scoped document",
                "metadata": {"project_id": "project-1", "org_id": "org-1"},
            }
        ])

    session = SimpleNamespace(execute=execute)
    monkeypatch.setattr(vector_store, "AsyncSessionLocal", lambda: FakeSessionContext(session))

    docs = await vector_store.get_collection_documents(
        "csip_content",
        where={"page_id": "page-1"},
        project_id="project-1",
        org_id="org-1",
    )
    fingerprint = await vector_store.collection_fingerprint(
        "csip_content",
        where={"page_id": "page-1"},
        project_id="project-1",
        org_id="org-1",
    )

    assert docs["ids"] == ["chunk-1"]
    assert fingerprint == {"chunk_count": 1, "last_indexed_at": None}
    assert "metadata @> CAST(:w_0_0 AS jsonb)" in captured[0]["statement"]
    assert json.loads(captured[0]["params"]["w_0_0"]) == {"page_id": "page-1"}
    assert json.loads(captured[0]["params"]["w_1_0"]) == {"project_id": "project-1"}
    assert json.loads(captured[0]["params"]["w_2_0"]) == {"org_id": "org-1"}
    assert json.loads(captured[1]["params"]["w_0_0"]) == {"page_id": "page-1"}
    assert json.loads(captured[1]["params"]["w_1_0"]) == {"project_id": "project-1"}
    assert json.loads(captured[1]["params"]["w_2_0"]) == {"org_id": "org-1"}


@pytest.mark.asyncio
async def test_collection_count_merges_tenant_filters(monkeypatch):
    captured = {}

    async def execute(statement, params):
        captured["statement"] = str(statement)
        captured["params"] = params
        return FakeResult(scalar_value=7)

    session = SimpleNamespace(execute=execute)
    monkeypatch.setattr(vector_store, "AsyncSessionLocal", lambda: FakeSessionContext(session))

    count = await vector_store.collection_count(
        "csip_content",
        where={"domain_id": "domain-1"},
        project_id="project-1",
        org_id="org-1",
    )

    assert count == 7
    assert "FROM vector_chunks" in captured["statement"]
    assert "metadata @> CAST(:w_0_0 AS jsonb)" in captured["statement"]
    assert captured["params"]["collection_name"] == "csip_content"
    assert json.loads(captured["params"]["w_0_0"]) == {"domain_id": "domain-1"}
    assert json.loads(captured["params"]["w_1_0"]) == {"project_id": "project-1"}
    assert json.loads(captured["params"]["w_2_0"]) == {"org_id": "org-1"}


@pytest.mark.asyncio
async def test_query_documents_rejects_non_positive_limit(monkeypatch):
    monkeypatch.setattr(vector_store.settings, "embedding_dimension", 3, raising=False)

    with pytest.raises(ValueError, match="n_results"):
        await vector_store.query_documents("csip_content", [0.1, 0.2, 0.3], n_results=0)


@pytest.mark.asyncio
async def test_delete_stale_documents_merges_tenant_filters_and_returns_count():
    captured = {}

    async def execute(statement, params):
        captured["statement"] = str(statement)
        captured["params"] = params
        return FakeResult(rowcount=2)

    session = SimpleNamespace(execute=execute)

    deleted = await vector_store.delete_stale_documents(
        "csip_content",
        {"page_id": "page-1"},
        ["page-1:0"],
        session=session,
        project_id="project-1",
        org_id="org-1",
    )

    assert deleted == 2
    assert "DELETE FROM vector_chunks" in captured["statement"]
    assert "id NOT IN (:keep_id_0)" in captured["statement"]
    assert captured["params"]["collection_name"] == "csip_content"
    assert captured["params"]["keep_id_0"] == "page-1:0"
    assert json.loads(captured["params"]["w_0_0"]) == {"page_id": "page-1"}
    assert json.loads(captured["params"]["w_1_0"]) == {"project_id": "project-1"}
    assert json.loads(captured["params"]["w_2_0"]) == {"org_id": "org-1"}


@pytest.mark.asyncio
async def test_delete_by_metadata_all_collections_requires_filter():
    with pytest.raises(ValueError, match="non-empty metadata filter"):
        await vector_store.delete_by_metadata_all_collections({})


@pytest.mark.asyncio
async def test_metadata_group_stats_rejects_unsafe_group_key():
    with pytest.raises(ValueError, match="Invalid metadata group key"):
        await vector_store.metadata_group_stats("csip_content", "project_id;drop")


@pytest.mark.asyncio
async def test_metadata_group_stats_filters_to_group_values():
    captured = {}

    class FakeResult:
        def mappings(self):
            return self

        def all(self):
            return [
                {
                    "group_value": "page-1",
                    "chunk_count": 2,
                    "last_indexed_at": None,
                },
            ]

    class FakeSession:
        async def execute(self, sql, params):
            captured["sql"] = str(sql)
            captured["params"] = params
            return FakeResult()

    stats = await vector_store.metadata_group_stats(
        "csip_content",
        "page_id",
        where={"domain_id": "domain-1"},
        session=FakeSession(),
        group_values=["page-1", "page-1", "page-2"],
        project_id="project-1",
        org_id="org-1",
    )

    assert stats == {"page-1": {"chunk_count": 2, "last_indexed_at": None}}
    assert "metadata ->> 'page_id' IN" in captured["sql"]
    assert captured["params"]["group_values"] == ["page-1", "page-2"]
    assert json.loads(captured["params"]["w_0_0"]) == {"domain_id": "domain-1"}
    assert json.loads(captured["params"]["w_1_0"]) == {"project_id": "project-1"}
    assert json.loads(captured["params"]["w_2_0"]) == {"org_id": "org-1"}


@pytest.mark.asyncio
async def test_metadata_group_stats_empty_group_values_avoid_query():
    class FakeSession:
        async def execute(self, _sql, _params):
            raise AssertionError("metadata_group_stats should not query for empty group_values")

    assert await vector_store.metadata_group_stats(
        "csip_content",
        "page_id",
        session=FakeSession(),
        group_values=[],
    ) == {}
