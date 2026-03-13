"""Tests for reward computation."""

import pytest

from agent_router.config import Settings
from agent_router.feedback import compute_reward
from agent_router.schemas import OutcomeEnum


@pytest.fixture
def settings() -> Settings:
    return Settings(embed_provider="mock")


def test_given_success_outcome_when_reward_computed_then_positive(settings: Settings) -> None:
    r = compute_reward(OutcomeEnum.success, None, None, settings)
    assert r > 0.0


def test_given_failure_outcome_when_reward_computed_then_negative(settings: Settings) -> None:
    r = compute_reward(OutcomeEnum.failure, None, None, settings)
    assert r < 0.0


def test_given_fast_success_when_reward_computed_then_bonus_applied(settings: Settings) -> None:
    slow = compute_reward(OutcomeEnum.success, 5000.0, None, settings)
    fast = compute_reward(OutcomeEnum.success, 100.0, None, settings)
    assert fast > slow


def test_given_high_quality_score_when_reward_computed_then_bonus_positive(
    settings: Settings,
) -> None:
    base = compute_reward(OutcomeEnum.success, None, None, settings)
    with_quality = compute_reward(OutcomeEnum.success, None, 1.0, settings)
    assert with_quality >= base


def test_given_invalid_quality_score_when_reward_computed_then_ignored(
    settings: Settings,
) -> None:
    _none = compute_reward(OutcomeEnum.success, None, None, settings)
    _invalid = compute_reward(OutcomeEnum.success, None, 1.5, settings)  # out of [0, 1]
    assert _none == pytest.approx(_invalid)


def test_given_extreme_reward_when_computed_then_clipped(settings: Settings) -> None:
    # Pydantic BaseSettings: use model_copy(update=...) not dataclasses.replace()
    s = settings.model_copy(update={"reward_base_success": 100.0})
    r = compute_reward(OutcomeEnum.success, 0.0, 1.0, s)
    assert r == s.reward_clip_max
