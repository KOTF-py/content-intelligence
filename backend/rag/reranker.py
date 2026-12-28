"""Cross-encoder reranker for result refinement."""

import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

_reranker = None
_reranker_lock = threading.Lock()


def _load_reranker():
    global _reranker
    if _reranker is None:
        with _reranker_lock:
            if _reranker is None:
                try:
                    from sentence_transformers import CrossEncoder
                    _reranker = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
                    logger.info("Reranker loaded: cross-encoder/ms-marco-MiniLM-L-6-v2")
                except Exception as e:  # noqa: BLE001  Isolate optional provider failures
                    logger.warning("Reranker not available: %s", type(e).__name__)
    return _reranker


def rerank(
    query: str,
    results: list[dict[str, Any]],
    top_k: int = 10,
) -> list[dict[str, Any]]:
    """Rerank search results using a cross-encoder. Falls back to input order if unavailable."""
    model = _load_reranker()
    if not model or not results:
        return results[:top_k]

    pairs = [(query, r.get("content", "")) for r in results]
    scores = model.predict(pairs)

    for i, score in enumerate(scores):
        results[i]["rerank_score"] = float(score)

    results.sort(key=lambda x: x.get("rerank_score", 0), reverse=True)
    return results[:top_k]
