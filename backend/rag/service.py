"""CSIP RAG Service.

Provides: search (hybrid), context retrieval, and query decomposition.
"""

import threading
from typing import Any

from config import settings
from rag.reranker import rerank
from rag.search import hybrid_search, vector_search
from storage.vector_store import collection_count

RAG_CONTEXT_SOURCE_METADATA_FIELDS = (
    "page_id",
    "source_type",
    "source_label",
    "source_trust_label",
    "created_by_user_id",
    "updated_by_user_id",
    "ingest_job_id",
    "document_source_id",
    "source_sha256",
    "source_storage_backend",
    "source_created_by_user_id",
    "source_created_at",
    "source_updated_by_user_id",
    "source_updated_at",
    "source_extraction_status",
    "source_extraction_method",
)

RAG_CONTEXT_SOURCE_RESULT_FIELDS = (
    "retrieval_modes",
    "rrf_score",
    "vector_score",
    "vector_distance",
    "bm25_score",
)

RAG_CONTEXT_SOURCE_SNIPPET_CHARS = 500


def _source_payload(result: dict[str, Any]) -> dict[str, Any]:
    metadata = result.get("metadata") or {}
    content = result.get("content")
    source = {
        "url": metadata.get("url", ""),
        "heading_path": metadata.get("heading_path", ""),
        "score": result.get("score", result.get("rrf_score", 0)),
    }
    if isinstance(content, str) and content:
        source["content_snippet"] = content[:RAG_CONTEXT_SOURCE_SNIPPET_CHARS]
    for field in RAG_CONTEXT_SOURCE_RESULT_FIELDS:
        value = result.get(field)
        if value is not None:
            source[field] = value
    for field in RAG_CONTEXT_SOURCE_METADATA_FIELDS:
        value = metadata.get(field)
        if value is not None:
            source[field] = value
    return source


class RAGService:
    """Content-intelligence RAG service."""

    def __init__(self):
        self.collection_name = "csip_content"

    async def search(
        self,
        query: str,
        n_results: int = 10,
        hybrid: bool = True,
        domain_id: str | None = None,
        project_id: str | None = None,
        org_id: str | None = None,
        use_reranker: bool = False,
    ) -> list[dict[str, Any]]:
        where_parts = []
        if domain_id:
            where_parts.append({"domain_id": domain_id})

        if len(where_parts) > 1:
            where = {"$and": where_parts}
        elif where_parts:
            where = where_parts[0]
        else:
            where = None

        candidate_count = n_results * settings.rag_search_oversample_factor
        if hybrid:
            results = await hybrid_search(
                query,
                self.collection_name,
                candidate_count,
                where,
                project_id=project_id,
                org_id=org_id,
            )
        else:
            results = await vector_search(
                query,
                self.collection_name,
                candidate_count,
                where,
                project_id=project_id,
                org_id=org_id,
            )

        if use_reranker and results:
            results = rerank(query, results, n_results)
        else:
            results = results[:n_results]

        return results

    async def get_context(
        self,
        query: str,
        n_results: int = 5,
        min_relevance: float | None = None,
        domain_id: str | None = None,
        project_id: str | None = None,
        org_id: str | None = None,
    ) -> dict[str, Any]:
        """Get context for a query — returns stitched content and sources."""
        results = await self.search(
            query, n_results, hybrid=True,
            domain_id=domain_id, project_id=project_id, org_id=org_id,
            use_reranker=True,
        )

        relevance_floor = settings.rag_context_min_relevance if min_relevance is None else min_relevance
        filtered = [r for r in results if r.get("score", r.get("rrf_score", 0)) >= relevance_floor]
        if not filtered:
            filtered = results[:settings.rag_context_fallback_results]

        context_parts = []
        sources = []
        for r in filtered:
            context_parts.append(r.get("content", ""))
            sources.append(_source_payload(r))

        return {
            "context": "\n\n---\n\n".join(context_parts),
            "sources": sources,
            "result_count": len(filtered),
        }

    def decompose_query(self, query: str) -> list[str]:
        """Simple query decomposition — breaks compound queries into sub-queries."""
        conjunctions = [" and ", " also ", " additionally ", " plus "]
        sub_queries = [query]
        for conj in conjunctions:
            new_subs = []
            for sq in sub_queries:
                parts = sq.split(conj)
                new_subs.extend([p.strip() for p in parts if p.strip()])
            sub_queries = new_subs

        if "?" in query:
            question_parts = [p.strip() + "?" for p in query.split("?") if p.strip()]
            if len(question_parts) > len(sub_queries):
                sub_queries = question_parts

        return sub_queries[:settings.rag_query_max_subqueries]

    async def stats(
        self,
        domain_id: str | None = None,
        project_id: str | None = None,
        org_id: str | None = None,
    ) -> dict[str, Any]:
        where = {"domain_id": domain_id} if domain_id else None
        count = await collection_count(
            self.collection_name,
            where=where,
            project_id=project_id,
            org_id=org_id,
        )
        return {
            "collection": self.collection_name,
            "total_chunks": count,
            "domain_id": domain_id,
            "project_id": project_id,
            "org_id": org_id,
        }


_rag_service: RAGService | None = None
_rag_service_lock = threading.Lock()


def get_rag_service() -> RAGService:
    global _rag_service
    if _rag_service is None:
        with _rag_service_lock:
            if _rag_service is None:
                _rag_service = RAGService()
    return _rag_service
