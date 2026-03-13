"""Tests for the Semantic Scorer."""

import numpy as np
import pytest

from agent_router.embed import CachedEmbedder, MockEmbedder
from agent_router.semantic import SemanticScorer


def make_scorer() -> SemanticScorer:
    return SemanticScorer(CachedEmbedder(MockEmbedder(), ttl_s=3600))


def unit_vec(seed: int) -> np.ndarray:  # type: ignore[type-arg]
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(384).astype(np.float32)
    return v / np.linalg.norm(v)  # type: ignore[return-value]


async def test_given_agent_with_no_anchors_when_scored_then_returns_zero() -> None:
    scorer = make_scorer()
    scores = await scorer.score(unit_vec(0), ["agent-a"])
    assert scores["agent-a"] == pytest.approx(0.0)


async def test_given_two_agents_when_scored_then_scores_in_zero_one() -> None:
    scorer = make_scorer()
    await scorer.load_anchors(
        [
            {"agent_id": "a", "anchors": ["implement OAuth2", "add JWT"]},
            {"agent_id": "b", "anchors": ["write unit tests", "add coverage"]},
        ]
    )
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
