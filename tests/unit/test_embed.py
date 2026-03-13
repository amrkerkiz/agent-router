"""Tests for the embedding layer."""

import math
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from cashews import cache as cashews_cache

from agent_router.config import Settings
from agent_router.embed import (
    EMBEDDING_DIM,
    CachedEmbedder,
    MockEmbedder,
    build_embedder,
    configure_cache,
)


@pytest.fixture(autouse=True)
async def configured_cache() -> AsyncIterator[None]:
    await configure_cache(Settings(embed_provider="mock"))
    await cashews_cache.clear()
    yield
    await cashews_cache.clear()
    await cashews_cache.close()


async def test_given_mock_embedder_when_embed_called_then_correct_shape() -> None:
    e = MockEmbedder()
    vec = await e.embed("hello world")
    assert vec.shape == (EMBEDDING_DIM,)
    assert vec.dtype == np.float32


async def test_given_mock_embedder_when_embed_called_then_unit_vector() -> None:
    e = MockEmbedder()
    vec = await e.embed("any text")
    assert abs(np.linalg.norm(vec) - 1.0) < 1e-5


async def test_given_mock_embedder_when_same_input_twice_then_identical() -> None:
    e = MockEmbedder()
    a = await e.embed("deterministic")
    b = await e.embed("deterministic")
    np.testing.assert_array_equal(a, b)


async def test_given_mock_embedder_when_different_inputs_then_different() -> None:
    e = MockEmbedder()
    a = await e.embed("alpha")
    b = await e.embed("beta")
    assert not np.array_equal(a, b)


async def test_given_cached_embedder_when_same_input_twice_then_cache_hit() -> None:
    from agent_router import metrics

    inner = MockEmbedder()
    cached = CachedEmbedder(inner, ttl_s=60)
    await cached.embed("hello")
    before = metrics.cache_hits_total._value.get()
    await cached.embed("hello")
    after = metrics.cache_hits_total._value.get()
    assert after > before


async def test_given_mock_settings_when_build_embedder_called_then_cached_mock() -> None:
    s = Settings(embed_provider="mock")
    embedder = build_embedder(s)
    assert isinstance(embedder, CachedEmbedder)
    vec = await embedder.embed("test")
    assert vec.shape == (EMBEDDING_DIM,)


def test_given_onnx_settings_when_build_embedder_called_then_fastembed_receives_configured_model(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, Any] = {}

    class FakeFastEmbedder:
        def __init__(self, model_name: str, cache_dir: Path) -> None:
            captured["model_name"] = model_name
            captured["cache_dir"] = cache_dir

        async def embed(self, text: str) -> np.ndarray:
            del text
            return np.full(EMBEDDING_DIM, 1 / math.sqrt(EMBEDDING_DIM), dtype=np.float32)

    monkeypatch.setattr("agent_router.embed.FastEmbedder", FakeFastEmbedder)
    settings = Settings(
        embed_provider="onnx_local",
        embed_model_name="custom/model",
        embed_model_path=tmp_path,
    )
    embedder = build_embedder(settings)
    assert isinstance(embedder, CachedEmbedder)
    assert captured == {"model_name": "custom/model", "cache_dir": tmp_path}


@pytest.mark.skipif(
    not Path("models/bge-small-en-v1.5").exists(),
    reason="fastembed model not present; default startup falls back to mock",
)
async def test_given_default_settings_when_build_embedder_called_then_cached_fastembed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("EMBED_PROVIDER", raising=False)
    settings = Settings()
    embedder = build_embedder(settings)
    assert isinstance(embedder, CachedEmbedder)
    assert type(embedder._inner).__name__ == "FastEmbedder"
    vec = await embedder.embed("test")
    assert vec.shape == (EMBEDDING_DIM,)


async def test_given_invalid_model_path_when_build_embedder_called_then_raises() -> None:
    # This test MUST NOT be skipped - it verifies fail-fast error detection.
    # Settings.validate_model_path raises at construction time, so we catch
    # the pydantic error before build_embedder() is even called.
    from pydantic import ValidationError

    with pytest.raises((FileNotFoundError, ValueError, ValidationError)):
        bad = Settings(
            embed_provider="onnx_local",
            embed_model_path=Path("/nonexistent/definitely/not/here"),
        )
        build_embedder(bad)


@pytest.mark.skipif(
    not Path("models/bge-small-en-v1.5").exists(),
    reason="fastembed model not present; set EMBED_PROVIDER=onnx_local to run",
)
async def test_given_fast_embedder_when_embed_called_then_unit_vector() -> None:
    from agent_router.embed import FastEmbedder

    e = FastEmbedder(model_name="BAAI/bge-small-en-v1.5", cache_dir=Path("models"))
    vec = await e.embed("implement OAuth2")
    assert vec.shape == (EMBEDDING_DIM,)
    assert abs(np.linalg.norm(vec) - 1.0) < 2e-4
