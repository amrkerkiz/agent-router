# P04 - Embedding Layer

**Commit message:** `feat: add embedding layer with mock and fastembed backends plus cashews LRU cache`

---

## Recovery check
Read `PROGRESS.md`. If Active Phase is P04, check your todo tool and continue from the first unchecked item.

---

## Todos - create these before writing any code
- [ ] Write `tests/unit/test_embed.py` - run, confirm tests FAIL
- [ ] Implement `MockEmbedder` (deterministic hash-based, unit-normed)
- [ ] Implement `CachedEmbedder` (cashews async LRU+TTL)
- [ ] Implement `FastEmbedder` (fastembed, wrapped in `asyncio.to_thread`)
- [ ] Implement `build_embedder(settings)` factory
- [ ] FastEmbedder tests marked `skipif` model directory absent
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P04 [x], Active Phase → P05
- [ ] Commit

## What you are building
Three classes behind a shared `EmbedderBase` protocol:
- `MockEmbedder` - deterministic, no model required, always used in tests
- `FastEmbedder` - real inference via `fastembed` + ONNX runtime
- `CachedEmbedder` - async LRU+TTL wrapper using `cashews` (not `cachetools`)

All public tests run against `MockEmbedder`. `FastEmbedder` tests are `skipif` the model directory is absent.

## Write tests first

### `tests/unit/test_embed.py`

```python
import numpy as np
import pytest
from pathlib import Path

from agent_router.embed import (
    MockEmbedder, CachedEmbedder, build_embedder, EMBEDDING_DIM,
)
from agent_router.config import Settings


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
    e = FastEmbedder(cache_dir=Path("models"))
    vec = await e.embed("implement OAuth2")
    assert vec.shape == (EMBEDDING_DIM,)
    assert abs(np.linalg.norm(vec) - 1.0) < 2e-4
```

## Implement

### Protocol and constants in `agent_router/embed.py`

```python
EMBEDDING_DIM = 384  # BAAI/bge-small-en-v1.5 output dimension


class EmbedderBase(Protocol):
    async def embed(self, text: str) -> np.ndarray: ...


class MockEmbedder(EmbedderBase):
    """Deterministic: sha256(text) seeds an RNG → unit-normed (384,) float32.
    Same input always → same output. Never used in production."""


class FastEmbedder(EmbedderBase):
    """Production: fastembed.TextEmbedding("BAAI/bge-small-en-v1.5").
    - fastembed bundles onnxruntime; do NOT import onnxruntime directly.
    - TextEmbedding.embed() is synchronous - call via asyncio.to_thread().
    - Output is already L2-normalised by fastembed.
    - Raise FileNotFoundError at __init__ if model is missing.
    """


class CachedEmbedder(EmbedderBase):
    """Async LRU+TTL cache over EmbedderBase using cashews (mem:// backend).
    Key: sha256(text.encode()).hexdigest()
    On hit: increment metrics.cache_hits_total
    On miss: call inner.embed(), store with TTL
    Use cashews, NOT cachetools. cachetools is sync-only and needs external locking.
    cashews handles stampede protection natively.
    """


def build_embedder(settings: Settings) -> CachedEmbedder:
    """Factory: mock → MockEmbedder, onnx_local → FastEmbedder."""
```

**Optional loguru bridge (only if `loguru` is importable in your environment):**
Do **not** add a direct `loguru` dependency just for this. If fastembed emits duplicate
log lines in your environment, guard the bridge behind an optional import:

```python
import logging

try:
    from loguru import logger as _loguru
except ImportError:
    _loguru = None

if _loguru is not None:
    _loguru.remove()
    _loguru.add(lambda message: logging.getLogger("fastembed").info(str(message).rstrip()))
```

**TTL expiry tests:** use `freezegun.freeze_time(auto_tick_seconds=N)` to advance the clock. Do NOT use `time-machine` - it patches `CLOCK_REALTIME` only, not `time.monotonic()`, which cashews uses internally.

## Verify and commit

```bash
uv run pytest tests/unit/test_embed.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add embedding layer with mock and fastembed backends plus cashews LRU cache"
```

## Done when
- All non-skipped embed tests pass.
- `test_given_invalid_model_path_when_build_embedder_called_then_raises` is **not** skipped.
- `mypy --strict` exits 0.

## Next
In Stream 2, continue with **P06-semantic.md**.
