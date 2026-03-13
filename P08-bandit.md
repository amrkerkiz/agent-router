# P08 - LinUCB Bandit

**Commit message:** `feat: add LinUCB bandit with JL projection, NaN guard, and SQLite persistence`

---

## Recovery check
Read `PROGRESS.md`. If Active Phase is P08, check your todo tool and continue from the first unchecked item.

## Todos - create these before writing any code
- [ ] Write `tests/unit/test_bandit.py` - run, confirm tests FAIL
- [ ] Implement `LinUCBBandit` with JL random projection (`_W: (d, 384)` matrix)
- [ ] UCB formula: `θ·x + α√(x·A⁻¹·x)` via `np.linalg.solve`, NEVER `np.linalg.inv`
- [ ] Rank-1 update: `A += outer(x, x)`, `b += reward * x`
- [ ] NaN/Inf guard: detect, log warning, reset state to `(I, 0)`, increment metric
- [ ] Add `bandit_resets_total` Counter to `metrics.py`
- [ ] Implement `persist_to_db` / `load_from_db` (numpy `frombuffer` / `tobytes`)
- [ ] Serialise round-trip: scores identical before and after DB persist
- [ ] Mock-patch test: `np.linalg.inv` must never be called
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P08 [x], Active Phase → P09
- [ ] Commit

## What you are building
`bandit.py` — the learning core. Linear UCB with Johnson-Lindenstrauss random projection compresses the 384-dim embedding down to `projection_dim` dims. Per-agent A/b matrices track reward history. UCB score = exploitation (θ·x) + exploration (α√(x·A⁻¹·x)).

---

## Write tests first

### `tests/unit/test_bandit.py`

```python
import math

import numpy as np
import pytest
from pathlib import Path
from unittest.mock import patch

from agent_router.bandit import LinUCBBandit
from agent_router.db import get_db_conn, run_migrations

EMBED_DIM = 384
PROJ_DIM = 16
ALPHA = 0.2


def make_bandit(alpha: float = ALPHA, dim: int = PROJ_DIM, seed: int = 42) -> LinUCBBandit:
    return LinUCBBandit(alpha=alpha, projection_dim=dim, projection_seed=seed)


def rnd_vec(seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(EMBED_DIM).astype(np.float32)
    return v / np.linalg.norm(v)


def test_given_new_bandit_when_agent_scored_then_score_is_positive_and_finite() -> None:
    bandit = make_bandit()
    scores = bandit.ucb_scores(rnd_vec(), ["agent-a"])
    assert math.isfinite(scores["agent-a"])
    assert scores["agent-a"] > 0.0


def test_given_same_seed_when_two_bandits_created_then_projection_matrices_identical() -> None:
    b1 = make_bandit(seed=99)
    b2 = make_bandit(seed=99)
    np.testing.assert_array_equal(b1._W, b2._W)


def test_given_different_seeds_when_two_bandits_created_then_matrices_differ() -> None:
    b1 = make_bandit(seed=1)
    b2 = make_bandit(seed=2)
    assert not np.array_equal(b1._W, b2._W)


def test_given_positive_updates_for_a_and_negative_for_b_then_a_wins() -> None:
    bandit = make_bandit()
    task = rnd_vec(seed=5)
    for _ in range(10):
        bandit.update("agent-a", task, reward=1.0)
        bandit.update("agent-b", task, reward=-1.0)
    scores = bandit.ucb_scores(task, ["agent-a", "agent-b"])
    assert scores["agent-a"] > scores["agent-b"]


def test_given_nan_in_state_when_scored_then_state_reset_to_identity() -> None:
    bandit = make_bandit()
    d = bandit._d
    bandit._state["corrupt"] = (np.full((d, d), np.nan), np.zeros(d))
    scores = bandit.ucb_scores(rnd_vec(), ["corrupt"])
    assert math.isfinite(scores["corrupt"])
    A, b = bandit._state["corrupt"]
    np.testing.assert_array_almost_equal(A, np.eye(d))
    np.testing.assert_array_almost_equal(b, np.zeros(d))


def test_given_nan_score_when_guard_triggers_then_metric_incremented() -> None:
    from agent_router import metrics
    bandit = make_bandit()
    d = bandit._d
    bandit._state["bad"] = (np.full((d, d), np.inf), np.zeros(d))
    before = metrics.bandit_resets_total._value.get()
    bandit.ucb_scores(rnd_vec(), ["bad"])
    after = metrics.bandit_resets_total._value.get()
    assert after > before


def test_given_ucb_scores_called_then_np_linalg_inv_never_called() -> None:
    bandit = make_bandit()
    bandit.update("a", rnd_vec(), reward=0.5)
    with patch("numpy.linalg.inv") as mock_inv:
        bandit.ucb_scores(rnd_vec(), ["a"])
    mock_inv.assert_not_called()


async def test_given_bandit_state_when_persisted_and_reloaded_then_scores_identical(
    tmp_db_path: Path,
) -> None:
    await run_migrations(tmp_db_path)
    bandit1 = make_bandit()
    task = rnd_vec()
    for _ in range(5):
        bandit1.update("test-agent", task, reward=0.8)
    async with get_db_conn(tmp_db_path) as conn:
        await bandit1.persist_to_db(conn, "test-agent")
    bandit2 = make_bandit()
    async with get_db_conn(tmp_db_path) as conn:
        await bandit2.load_from_db(conn)
    s1 = bandit1.ucb_scores(task, ["test-agent"])
    s2 = bandit2.ucb_scores(task, ["test-agent"])
    assert s1["test-agent"] == pytest.approx(s2["test-agent"], abs=1e-5)
```

## Implement

### `agent_router/bandit.py`

```python
class LinUCBBandit:
    """Linear UCB with Johnson-Lindenstrauss random projection.

    Internals:
        _W:     (projection_dim, 384) JL projection matrix (fixed, seeded)
        _d:     int = projection_dim
        _state: dict[str, tuple[np.ndarray, np.ndarray]]
                agent_id → (A: d×d, b: d-vec)
                A initialised to identity, b to zeros.

    UCB score for agent a:
        x = _W @ task_vec           # project to d-dims
        theta = solve(A, b)         # ridge regression weights (A\\b)
        exploit = theta @ x
        explore = alpha * sqrt(x @ solve(A, x))  # x^T A^-1 x via solve
        score = exploit + explore

    DO NOT USE np.linalg.inv - it is numerically unstable.
    Use np.linalg.solve(A, x) which is equivalent to A^-1 x.
    """

    def ucb_scores(
        self, task_vec: np.ndarray, agent_ids: list[str],
    ) -> dict[str, float]:
        """Return UCB scores for each agent_id.
        NaN/Inf guard: if score is not finite, reset state to (I, 0),
        increment metrics.bandit_resets_total, return alpha * sqrt(d).
        """
        ...

    def update(
        self, agent_id: str, task_vec: np.ndarray, reward: float,
    ) -> None:
        """Rank-1 update: A += outer(x, x), b += reward * x."""
        ...

    async def persist_to_db(
        self, conn: aiosqlite.Connection, agent_id: str,
    ) -> None:
        """Upsert A and b as numpy tobytes() BLOBs into bandit_state table."""
        ...

    async def load_from_db(self, conn: aiosqlite.Connection) -> None:
        """Load all agent states from bandit_state table.
        Use np.frombuffer to deserialise. Use dims column to reshape A.
        """
        ...
```

### Add `bandit_resets_total` to `metrics.py`

```python
bandit_resets_total = Counter(
    "agent_router_bandit_resets_total",
    "Number of times bandit state was reset due to NaN/Inf",
)
```

## Verify and commit

```bash
uv run pytest tests/unit/test_bandit.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add LinUCB bandit with JL projection, NaN guard, and SQLite persistence"
```

---

## Done when
- All 8 bandit tests pass.
- `np.linalg.inv` is provably never called (mock-patch test passes).
- Serialise round-trip scores match to `abs=1e-5`.

## Next
Merge Stream 2 into the integration branch. Once Stream 3 is also merged there,
start Stream 1 with **P09-route.md**.
