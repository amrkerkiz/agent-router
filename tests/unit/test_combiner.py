"""Tests for the score combiner."""

from agent_router.combiner import combine


def test_given_both_scores_when_combined_then_weighted_sum_correct() -> None:
    semantic = {"a": 0.8, "b": 0.2}
    bandit = {"a": 0.4, "b": 0.6}
    result = combine(semantic, bandit, alpha_semantic=0.5, alpha_bandit=0.5, exclude_agents=set())
    names = [r[0] for r in result]
    # a: 0.5*0.8 + 0.5*0.4 = 0.6 | b: 0.5*0.2 + 0.5*0.6 = 0.4
    assert names[0] == "a"
    assert names[1] == "b"


def test_given_empty_bandit_when_combined_then_uses_semantic_only() -> None:
    semantic = {"a": 0.9, "b": 0.1}
    result = combine(semantic, {}, alpha_semantic=0.4, alpha_bandit=0.6, exclude_agents=set())
    assert result[0][0] == "a"


def test_given_empty_semantic_when_combined_then_uses_bandit_only() -> None:
    bandit = {"x": 0.7, "y": 0.3}
    result = combine({}, bandit, alpha_semantic=0.4, alpha_bandit=0.6, exclude_agents=set())
    assert result[0][0] == "x"


def test_given_excluded_agent_when_combined_then_absent_from_result() -> None:
    semantic = {"a": 0.9, "b": 0.5}
    bandit = {"a": 0.8, "b": 0.4}
    result = combine(semantic, bandit, 0.5, 0.5, exclude_agents={"a"})
    names = [r[0] for r in result]
    assert "a" not in names
    assert "b" in names


def test_given_all_equal_scores_when_combined_then_all_agents_returned() -> None:
    semantic = {"a": 0.5, "b": 0.5, "c": 0.5}
    bandit = {"a": 0.5, "b": 0.5, "c": 0.5}
    result = combine(semantic, bandit, 0.5, 0.5, exclude_agents=set())
    assert len(result) == 3
