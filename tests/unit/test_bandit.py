"""Tests for the LinUCB bandit."""

import math
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from agent_router.bandit import LinUCBBandit
from agent_router.db import get_db_conn, run_migrations

EMBED_DIM = 384
PROJ_DIM = 16
ALPHA = 0.2


def make_bandit(alpha: float = ALPHA, dim: int = PROJ_DIM, seed: int = 42) -> LinUCBBandit:
    return LinUCBBandit(alpha=alpha, projection_dim=dim, projection_seed=seed)


def rnd_vec(seed: int = 0) -> np.ndarray:  # type: ignore[type-arg]
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(EMBED_DIM).astype(np.float32)
    return v / np.linalg.norm(v)  # type: ignore[return-value]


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


async def test_given_persisted_state_dims_mismatch_when_loaded_then_state_is_reset(
    tmp_db_path: Path,
) -> None:
    await run_migrations(tmp_db_path)
    bandit1 = make_bandit()
    bandit1.update("test-agent", rnd_vec(), reward=0.8)
    async with get_db_conn(tmp_db_path) as conn:
        await bandit1.persist_to_db(conn, "test-agent")
        await conn.execute(
            "UPDATE bandit_state SET dims = ? WHERE agent_id = ?",
            ("8,8", "test-agent"),
        )
        await conn.commit()

    bandit2 = make_bandit()
    async with get_db_conn(tmp_db_path) as conn:
        await bandit2.load_from_db(conn)

    scores = bandit2.ucb_scores(rnd_vec(), ["test-agent"])
    assert math.isfinite(scores["test-agent"])
    A, b = bandit2._state["test-agent"]
    np.testing.assert_array_almost_equal(A, np.eye(PROJ_DIM))
    np.testing.assert_array_almost_equal(b, np.zeros(PROJ_DIM))
