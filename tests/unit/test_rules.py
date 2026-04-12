"""Tests for the Rule Engine."""

import re

from agent_router.rules import Rule, RuleEngine
from agent_router.schemas import RouteContext, RuleEffect, RuleType


def make_rule(
    rule_type: RuleType,
    effect: RuleEffect,
    agent_id: str,
    pattern: str | None = None,
    priority: int = 10,
) -> Rule:
    compiled = None
    if rule_type == RuleType.regex_match and pattern:
        compiled = re.compile(pattern, re.IGNORECASE)
    return Rule(
        id=f"{rule_type}-{agent_id}",
        rule_type=rule_type,
        effect=effect,
        agent_id=agent_id,
        priority=priority,
        pattern=pattern,
        compiled=compiled,
    )


def test_given_keyword_rule_when_task_contains_keyword_then_matches() -> None:
    engine = RuleEngine(
        [make_rule(RuleType.keyword_match, RuleEffect.exclusive, "sec", "security audit")]
    )
    agents, effect = engine.evaluate("please run a SECURITY AUDIT", None)
    assert "sec" in agents
    assert effect == RuleEffect.exclusive


def test_given_keyword_rule_when_task_missing_keyword_then_no_match() -> None:
    engine = RuleEngine(
        [make_rule(RuleType.keyword_match, RuleEffect.exclusive, "sec", "security audit")]
    )
    agents, effect = engine.evaluate("write unit tests", None)
    assert agents == []
    assert effect is None


def test_given_regex_rule_when_task_matches_pattern_then_fires() -> None:
    engine = RuleEngine(
        [make_rule(RuleType.regex_match, RuleEffect.exclusive, "sec", r"CVE-\d{4}-\d+")]
    )
    agents, effect = engine.evaluate("fix CVE-2024-1234 vulnerability", None)
    assert "sec" in agents


def test_given_regex_rule_when_task_does_not_match_then_no_fire() -> None:
    engine = RuleEngine(
        [make_rule(RuleType.regex_match, RuleEffect.exclusive, "sec", r"CVE-\d{4}-\d+")]
    )
    agents, effect = engine.evaluate("refactor auth module", None)
    assert agents == []


def test_given_metadata_equals_rule_when_context_matches_then_fires() -> None:
    engine = RuleEngine(
        [make_rule(RuleType.metadata_equals, RuleEffect.prepend, "cobol", "language=cobol")]
    )
    ctx = RouteContext(metadata={"language": "cobol"})
    agents, effect = engine.evaluate("migrate payroll system", ctx)
    assert "cobol" in agents
    assert effect == RuleEffect.prepend


def test_given_tag_any_rule_when_context_has_matching_tag_then_fires() -> None:
    engine = RuleEngine(
        [make_rule(RuleType.tag_any, RuleEffect.prepend, "oncall", "urgent,critical")]
    )
    ctx = RouteContext(tags=["urgent"])
    agents, effect = engine.evaluate("everything is on fire", ctx)
    assert "oncall" in agents


def test_given_always_prepend_rule_when_any_task_given_then_rule_is_ignored() -> None:
    engine = RuleEngine([make_rule(RuleType.always, RuleEffect.prepend, "default")])
    agents, effect = engine.evaluate("anything at all", None)
    assert agents == []
    assert effect is None


def test_given_two_rules_with_different_priority_when_evaluated_then_lower_priority_wins() -> None:
    low = make_rule(RuleType.always, RuleEffect.exclusive, "low", priority=5)
    high = make_rule(RuleType.always, RuleEffect.exclusive, "high", priority=2)
    engine = RuleEngine([low, high])
    agents, _ = engine.evaluate("test", None)
    assert agents[0] == "high"
    # priority 2 fires first


def test_given_no_rules_when_evaluated_then_empty_result() -> None:
    engine = RuleEngine([])
    agents, effect = engine.evaluate("any task", None)
    assert agents == []
    assert effect is None
