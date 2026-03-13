# P06 - Semantic Scorer

**Commit message:** `feat: add SemanticScorer with cosine similarity and anchor embeddings`

---

## Recovery check
Read `PROGRESS.md`. If Active Phase is P06, check your todo tool and continue from the first unchecked item.

---

## Todos - create these before writing any code
- [ ] Write `tests/unit/test_semantic.py` - run, confirm tests FAIL
- [ ] Implement `SemanticScorer` with `_anchor_matrix: dict[str, np.ndarray]`
- [ ] Implement `load_anchors(agents)` - embed all anchors per agent
- [ ] Implement `score(task_vec, agent_ids)` - cosine max + min-max normalise
- [ ] Implement `update_agent(agent)` - re-embed one agent's anchors
- [ ] Identical task vector + anchor → similarity == 1.0 (tested)
- [ ] Score uses max over multiple anchors, not average (tested)
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P06 [x], Active Phase → P07
- [ ] Commit

## What you are building
`semantic.py` — computes how well each agent's description anchors match the routed task via cosine similarity. Both task vector and anchor vectors are L2-normalised so cosine similarity = dot product.

## Write tests first

### `tests/unit/test_semantic.py`

```python
import numpy as np
import pytest

from agent_router.embed import MockEmbedder, CachedEmbedder
from agent_router.semantic import SemanticScorer


def make_scorer() -> SemanticScorer:
    return SemanticScorer(CachedEmbedder(MockEmbedder(), ttl_s=3600))


def unit_vec(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(384).astype(np.float32)
    return v / np.linalg.norm(v)


async def test_given_agent_with_no_anchors_when_scored_then_returns_zero() -> None:
    scorer = make_scorer()
    scores = await scorer.score(unit_vec(0), ["agent-a"])
    assert scores["agent-a"] == pytest.approx(0.0)


async def test_given_two_agents_when_scored_then_scores_in_zero_one() -> None:
    scorer = make_scorer()
    await scorer.load_anchors([
        {"agent_id": "a", "anchors": ["implement OAuth2", "add JWT"]},
        {"agent_id": "b", "anchors": ["write unit tests", "add coverage"]},
    ])
    scores = await scorer.score(unit_vec(42), ["a", "b"])
    for v in scores.values():
        assert 0.0 <= v <= 1.0 + 1e-6


async def test_given_similar_anchor_when_scored_then_scores_higher_than_orthogonal() -> None:
    scorer = make_scorer()
    task_vec = unit_vec(1)
    scorer._anchor_matrix["agent_a"] = task_vec.copy().reshape(1, -1)
    scorer._anchor_matrix["agent_b"] = unit_vec(999).reshape(1, -1)
    scores = await scorer.score(task_vec, ["agent_a", "agent_b"])
    assert scores["agent_a"] > scores["agent_b"]


async def test_given_multiple_anchors_when_scored_then_max_used_not_average() -> None:
    scorer = make_scorer()
    task_vec = unit_vec(1)
    great_anchor = task_vec.copy()
    bad_anchor = -task_vec
    # opposite direction
    scorer._anchor_matrix["agent"] = np.stack([great_anchor, bad_anchor])
    scores = await scorer.score(task_vec, ["agent"])
    # If average were used, score would be ~0. Max should give ~1.
    assert scores["agent"] > 0.8


async def test_given_scores_computed_then_all_in_zero_one() -> None:
    scorer = make_scorer()
    scorer._anchor_matrix["a"] = unit_vec(1).reshape(1, -1)
    scorer._anchor_matrix["b"] = unit_vec(2).reshape(1, -1)
    scores = await scorer.score(unit_vec(3), ["a", "b"])
    for v in scores.values():
        assert 0.0 <= v <= 1.0 + 1e-6
```

## Implement

### `agent_router/semantic.py`

```python
class SemanticScorer:
    def __init__(self, embedder: CachedEmbedder) -> None:
        self._embedder = embedder
        self._anchor_matrix: dict[str, np.ndarray] = {}  # agent_id → (N, 384)

    async def load_anchors(
        self, agents: list[dict[str, Any]],
    ) -> None:
        """Embed all anchor phrases for each agent."""
        ...

    async def score(
        self, task_vec: np.ndarray, agent_ids: list[str],
    ) -> dict[str, float]:
        """For each agent:
        raw = max(anchor_matrix @ task_vec)  # max cosine similarity
        Then min-max normalise raw scores across all agents.
        Agents with no anchors score 0.0 and are excluded from normalisation.
        """
        ...

    async def update_agent(self, agent: dict[str, Any]) -> None:
        """Re-embed anchors for one agent. Thread-safe for single-event-loop use."""
        ...
```

**Cosine similarity = dot product** when both vectors are L2-normalised.
`anchor_matrix @ task_vec` gives an array of cosine similarities; `max()` selects the best-matching anchor.

**Min-max normalisation:** `(x - min) / (max - min + ε)` where `ε = 1e-8` to avoid division by zero. If all scores are identical, all normalise to 1.0.

## Verify and commit

```bash
uv run pytest tests/unit/test_semantic.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add SemanticScorer with cosine similarity and anchor embeddings"
```

## Done when
- All 5 semantic tests pass.
- `score()` uses `max` over anchors, not mean (tested explicitly).
- All scores lie in `[0.0, 1.0]`.

## Next
In Stream 2, continue with **P08-bandit.md**.
