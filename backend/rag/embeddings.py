"""Embedding backends — hash (dev), sentence-transformers (prod), OpenAI (cloud)."""

import asyncio
import hashlib
import logging
import threading
from typing import Protocol

from config import settings

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    dimension: int
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder:
    """Deterministic hash-based embeddings for development/testing."""

    def __init__(self, dimension: int = 1024):
        self.dimension = dimension

    def embed(self, texts: list[str]) -> list[list[float]]:
        results = []
        for text in texts:
            seed = text.encode()
            digest = hashlib.sha256(seed).digest()
            bytes_out = bytearray()
            while len(bytes_out) < self.dimension:
                bytes_out.extend(digest)
                digest = hashlib.sha256(digest + seed).digest()
            vec = [((b % 200) - 100) / 100.0 for b in bytes_out[:self.dimension]]
            while len(vec) < self.dimension:
                vec.append(0.0)
            results.append(vec[:self.dimension])
        return results


class EmbeddingModelUnavailable(RuntimeError):
    """The worker cannot load its configured local embedding model."""


class SentenceTransformerEmbedder:
    """Production embeddings via sentence-transformers."""

    def __init__(self, model_name: str = "BAAI/bge-m3", dimension: int = 1024):
        self.dimension = dimension
        self._model = None
        self._model_name = model_name

    def _load(self):
        if self._model is None:
            from huggingface_hub.constants import HF_HUB_OFFLINE
            from sentence_transformers import SentenceTransformer

            try:
                self._model = SentenceTransformer(
                    self._model_name, local_files_only=HF_HUB_OFFLINE
                )
            except OSError:
                raise EmbeddingModelUnavailable(
                    "The local embedding model could not load. Check the worker model cache "
                    "and permissions, then retry the crawl. See Local indexing in docs/SELF_HOST.md."
                ) from None
            logger.info("Loaded embedding model: %s", self._model_name)

    def embed(self, texts: list[str]) -> list[list[float]]:
        self._load()
        embeddings = self._model.encode(texts, normalize_embeddings=True)
        return [e.tolist() for e in embeddings]


class OpenAIEmbedder:
    """OpenAI embeddings sized to the configured pgvector column."""

    def __init__(self, model_name: str = "text-embedding-3-small", dimension: int = 1024):
        self.model_name = model_name
        self.dimension = dimension
        self._client = None
        self._async_client = None

    def _request_kwargs(self, texts: list[str]) -> dict:
        kwargs = {"model": self.model_name, "input": texts}
        if self.model_name.startswith("text-embedding-3-"):
            kwargs["dimensions"] = self.dimension
        return kwargs

    def embed(self, texts: list[str]) -> list[list[float]]:
        import openai
        if self._client is None:
            self._client = openai.OpenAI(api_key=settings.openai_api_key)
        resp = self._client.embeddings.create(**self._request_kwargs(texts))
        return [d.embedding for d in resp.data]

    async def aembed(self, texts: list[str]) -> list[list[float]]:
        import openai
        if self._async_client is None:
            self._async_client = openai.AsyncOpenAI(api_key=settings.openai_api_key)
        resp = await self._async_client.embeddings.create(**self._request_kwargs(texts))
        return [d.embedding for d in resp.data]


_embedder: Embedder | None = None
_embedder_lock = threading.Lock()


def get_embedder() -> Embedder:
    global _embedder
    if _embedder is not None:
        return _embedder

    with _embedder_lock:
        if _embedder is not None:
            return _embedder

        if settings.embedding_model == "hash":
            _embedder = HashEmbedder(settings.embedding_dimension)
        elif settings.openai_api_key and settings.embedding_model.startswith("text-embedding"):
            _embedder = OpenAIEmbedder(
                model_name=settings.embedding_model,
                dimension=settings.embedding_dimension,
            )
        else:
            _embedder = SentenceTransformerEmbedder(
                model_name=settings.embedding_model,
                dimension=settings.embedding_dimension,
            )
        logger.info("Embedder: %s (dim=%d)", type(_embedder).__name__, _embedder.dimension)
        return _embedder


async def embed_texts(texts: list[str], embedder: Embedder | None = None) -> list[list[float]]:
    """Embed texts from async code without blocking the event loop."""
    active_embedder = embedder or get_embedder()
    async_embed = getattr(active_embedder, "aembed", None)
    if callable(async_embed):
        embeddings = await async_embed(texts)
    else:
        embeddings = await asyncio.to_thread(active_embedder.embed, texts)

    if len(embeddings) != len(texts):
        raise ValueError("Embedding provider returned an unexpected number of vectors")
    for embedding in embeddings:
        if len(embedding) != active_embedder.dimension:
            raise ValueError(
                f"Embedding provider returned vector dimension {len(embedding)}, "
                f"expected {active_embedder.dimension}"
            )
    return embeddings


async def embed_texts_batched(
    texts: list[str],
    embedder: Embedder | None = None,
    batch_size: int | None = None,
) -> list[list[float]]:
    """Embed texts in configured batches from async code."""
    embeddings: list[list[float]] = []
    active_embedder = embedder or get_embedder()
    size = batch_size or settings.embedding_batch_size
    for index in range(0, len(texts), max(size, 1)):
        embeddings.extend(
            await embed_texts(texts[index:index + max(size, 1)], embedder=active_embedder)
        )
    return embeddings
