"""Hybrid search — combines vector similarity with BM25 keyword retrieval via RRF."""

import asyncio
import json
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from rank_bm25 import BM25Okapi

from config import settings
from rag.embeddings import embed_texts, get_embedder
from storage.vector_store import (
    collection_fingerprint,
    get_collection_documents,
    query_documents,
)

logger = logging.getLogger(__name__)


@dataclass
class _BM25Index:
    ids: list[str]
    documents: list[str]
    metadatas: list[dict[str, Any]]
    bm25: BM25Okapi | None
    fingerprint: dict[str, Any]
    expires_at: float


_bm25_cache: "OrderedDict[str, _BM25Index]" = OrderedDict()
_bm25_cache_lock = asyncio.Lock()


def _bm25_cache_key(
    collection_name: str,
    where: dict[str, Any] | None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> str:
    return json.dumps(
        {
            "collection": collection_name,
            "org_id": org_id,
            "project_id": project_id,
            "where": where or {},
        },
        sort_keys=True,
        separators=(",", ":"),
    )


async def _get_bm25_index(
    collection_name: str,
    where: dict[str, Any] | None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> _BM25Index:
    key = _bm25_cache_key(
        collection_name,
        where,
        project_id=project_id,
        org_id=org_id,
    )
    fingerprint = await collection_fingerprint(
        collection_name,
        where,
        project_id=project_id,
        org_id=org_id,
    )
    now = time.monotonic()

    async with _bm25_cache_lock:
        cached = _bm25_cache.get(key)
        if cached and cached.fingerprint == fingerprint and cached.expires_at > now:
            _bm25_cache.move_to_end(key)
            return cached

    all_docs = await get_collection_documents(
        collection_name,
        where,
        project_id=project_id,
        org_id=org_id,
    )
    tokenized_corpus = [doc.lower().split() for doc in all_docs["documents"]]
    entry = _BM25Index(
        ids=all_docs["ids"],
        documents=all_docs["documents"],
        metadatas=all_docs.get("metadatas") or [],
        bm25=BM25Okapi(tokenized_corpus) if any(tokenized_corpus) else None,
        fingerprint=fingerprint,
        expires_at=now + settings.rag_bm25_cache_ttl_seconds,
    )

    async with _bm25_cache_lock:
        _bm25_cache[key] = entry
        _bm25_cache.move_to_end(key)
        while len(_bm25_cache) > settings.rag_bm25_cache_max_entries:
            _bm25_cache.popitem(last=False)
    return entry


def clear_bm25_cache() -> None:
    """Clear the process-local BM25 cache, primarily for tests and operators."""
    _bm25_cache.clear()


def _reciprocal_rank_fusion(
    ranked_lists: list[list[dict[str, Any]]],
    k: int | None = None,
) -> list[dict[str, Any]]:
    """Merge multiple ranked lists using Reciprocal Rank Fusion."""
    rrf_k = settings.rag_rrf_k if k is None else k
    scores: dict[str, float] = {}
    doc_map: dict[str, dict[str, Any]] = {}

    for ranked in ranked_lists:
        for rank, doc in enumerate(ranked):
            doc_id = doc["id"]
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (rrf_k + rank + 1)
            if doc_id not in doc_map:
                doc_map[doc_id] = doc.copy()
            else:
                existing = doc_map[doc_id]
                merged_modes = list(existing.get("retrieval_modes") or [])
                for mode in doc.get("retrieval_modes") or []:
                    if mode not in merged_modes:
                        merged_modes.append(mode)
                existing.update({
                    key: value
                    for key, value in doc.items()
                    if key not in {"retrieval_modes", "score"}
                })
                if merged_modes:
                    existing["retrieval_modes"] = merged_modes

    sorted_ids = sorted(scores, key=lambda x: scores[x], reverse=True)
    result = []
    for doc_id in sorted_ids:
        entry = doc_map[doc_id].copy()
        entry["rrf_score"] = scores[doc_id]
        result.append(entry)
    return result


async def vector_search(
    query: str,
    collection_name: str = "csip_content",
    n_results: int = 10,
    where: dict[str, Any] | None = None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> list[dict[str, Any]]:
    """Pure vector similarity search."""
    embedder = get_embedder()
    query_embedding = (await embed_texts([query], embedder=embedder))[0]
    raw = await query_documents(
        collection_name,
        query_embedding,
        n_results,
        where,
        project_id=project_id,
        org_id=org_id,
    )

    results = []
    if raw.get("ids") and raw["ids"][0]:
        for i, doc_id in enumerate(raw["ids"][0]):
            results.append({
                "id": doc_id,
                "content": raw["documents"][0][i] if raw.get("documents") else "",
                "metadata": raw["metadatas"][0][i] if raw.get("metadatas") else {},
                "distance": raw["distances"][0][i] if raw.get("distances") else 0,
                "score": 1 - (raw["distances"][0][i] if raw.get("distances") else 0),
                "vector_distance": raw["distances"][0][i] if raw.get("distances") else 0,
                "vector_score": 1 - (raw["distances"][0][i] if raw.get("distances") else 0),
                "retrieval_modes": ["vector"],
            })
    return results


async def bm25_search(
    query: str,
    collection_name: str = "csip_content",
    n_results: int = 10,
    where: dict[str, Any] | None = None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> list[dict[str, Any]]:
    """BM25 keyword search over stored vector documents."""
    index = await _get_bm25_index(
        collection_name,
        where,
        project_id=project_id,
        org_id=org_id,
    )

    return _rank_keywords(index, query, n_results)


def _rank_keywords(index: _BM25Index, query: str, n_results: int) -> list[dict[str, Any]]:
    if index.bm25 is None:
        return []

    query_tokens = query.lower().split()
    scores = index.bm25.get_scores(query_tokens)

    indexed = list(enumerate(scores))
    indexed.sort(key=lambda x: x[1], reverse=True)

    results = []
    for idx, score in indexed[:n_results]:
        if score <= 0:
            continue
        results.append({
            "id": index.ids[idx],
            "content": index.documents[idx],
            "metadata": index.metadatas[idx] if index.metadatas else {},
            "score": float(score),
            "bm25_score": float(score),
            "retrieval_modes": ["bm25"],
        })
    return results


async def hybrid_search(
    query: str,
    collection_name: str = "csip_content",
    n_results: int = 10,
    where: dict[str, Any] | None = None,
    project_id: str | None = None,
    org_id: str | None = None,
) -> list[dict[str, Any]]:
    """Hybrid search combining vector + BM25 via Reciprocal Rank Fusion."""
    candidate_count = n_results * settings.rag_search_oversample_factor
    # The scoped corpus is needed for keyword ranking anyway. An empty index
    # cannot produce a vector match, so it needs no model download or API call.
    index = await _get_bm25_index(collection_name, where, project_id=project_id, org_id=org_id)
    if not index.ids:
        return []
    vec_results = await vector_search(
        query, collection_name, candidate_count, where,
        project_id=project_id, org_id=org_id,
    )
    bm25_results = _rank_keywords(index, query, candidate_count)
    fused = _reciprocal_rank_fusion([vec_results, bm25_results])
    return fused[:n_results]
