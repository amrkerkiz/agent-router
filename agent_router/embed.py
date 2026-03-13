"""Embedding layer abstractions for Agent Router."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path
from time import perf_counter
from typing import Any, Protocol, runtime_checkable

import numpy as np
import numpy.typing as npt
from cashews import cache

from agent_router import metrics
from agent_router.config import Settings

EMBEDDING_DIM = 384  # BAAI/bge-small-en-v1.5 output dimension

try:
    from loguru import logger as _loguru
except ImportError:
    _loguru = None  # type: ignore[assignment]

if _loguru is not None:
    _loguru.remove()
    _loguru.add(lambda message: logging.getLogger("fastembed").info(str(message).rstrip()))


@runtime_checkable
class EmbedderBase(Protocol):
    """Protocol for all embedder implementations."""

    async def embed(self, text: str) -> npt.NDArray[np.float32]:
        """Return a unit-normed (EMBEDDING_DIM,) float32 vector for *text*."""
        ...


class MockEmbedder:
    """Deterministic: sha256(text) seeds an RNG → unit-normed (384,) float32.

    Same input always → same output. Never used in production.
    """

    async def embed(self, text: str) -> npt.NDArray[np.float32]:
        """Return a deterministic unit-normed embedding vector."""
        digest = hashlib.sha256(text.encode()).digest()
        seed = int.from_bytes(digest[:4], "big")
        rng = np.random.default_rng(seed)
        vec: npt.NDArray[np.float32] = rng.standard_normal(EMBEDDING_DIM).astype(np.float32)
        norm: float = float(np.linalg.norm(vec))
        return vec / norm


class FastEmbedder:
    """Production embedder backed by fastembed.

    - fastembed bundles onnxruntime; do NOT import onnxruntime directly.
    - TextEmbedding.embed() is synchronous - call via asyncio.to_thread().
    - Output is already L2-normalised by fastembed.
    - Raise FileNotFoundError at __init__ if model is missing.
    """

    def __init__(self, model_name: str, cache_dir: Path) -> None:
        """Initialise FastEmbedder, raising FileNotFoundError if model absent."""
        if not cache_dir.exists():
            raise FileNotFoundError(f"Model directory not found: {cache_dir}")
        from fastembed import TextEmbedding

        self._model: Any = TextEmbedding(
            model_name=model_name,
            cache_dir=str(cache_dir),
        )

    def _embed_sync(self, text: str) -> npt.NDArray[np.float32]:
        results = list(self._model.embed([text]))
        return np.array(results[0], dtype=np.float32)

    async def embed(self, text: str) -> npt.NDArray[np.float32]:
        """Return a unit-normed embedding from the ONNX model."""
        return await asyncio.to_thread(self._embed_sync, text)


class CachedEmbedder:
    """Async LRU+TTL cache over EmbedderBase using cashews (mem:// backend).

    Key: sha256(text.encode()).hexdigest()
    On hit: increment metrics.cache_hits_total
    On miss: call inner.embed(), store with TTL
    """

    def __init__(self, inner: EmbedderBase, ttl_s: int = 3600) -> None:
        """Wrap *inner* embedder with a cashews async cache."""
        self._inner = inner
        self._ttl_s = ttl_s

    async def embed(self, text: str) -> npt.NDArray[np.float32]:
        """Return cached embedding or compute and store it."""
        key = "embed:" + hashlib.sha256(text.encode()).hexdigest()
        cached: npt.NDArray[np.float32] | None = await cache.get(key)
        if cached is not None:
            metrics.cache_hits_total.inc()
            return cached
        start = perf_counter()
        vec = await self._inner.embed(text)
        metrics.embed_latency_ms.observe((perf_counter() - start) * 1000)
        await cache.set(key, vec, expire=self._ttl_s)
        return vec


async def configure_cache(settings: Settings) -> None:
    """Configure the shared cache backend for embeddings and route caching."""
    cache.setup(settings.resolved_cache_url)
    await cache.init()


def build_embedder(settings: Settings) -> CachedEmbedder:
    """Factory: mock → MockEmbedder, onnx_local → FastEmbedder, wrapped in CachedEmbedder."""
    if settings.resolved_embed_provider == "onnx_local":
        inner: EmbedderBase = FastEmbedder(
            model_name=settings.embed_model_name,
            cache_dir=settings.embed_model_path,
        )
    else:
        inner = MockEmbedder()
    return CachedEmbedder(inner, ttl_s=settings.embed_cache_ttl_s)
