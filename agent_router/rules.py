"""Rule evaluation for Agent Router."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from agent_router.schemas import RouteContext, RuleEffect, RuleType


@dataclass
class Rule:
    """A single operator-defined routing rule."""

    id: str
    rule_type: RuleType
    effect: RuleEffect
    agent_id: str
    priority: int = 10
    pattern: str | None = None
    compiled: re.Pattern[str] | None = field(default=None, repr=False)

    def matches(self, task: str, context: RouteContext | None) -> bool:
        """Return True if this rule fires for the given task and context."""
        if self.rule_type == RuleType.always:
            return True

        if self.rule_type == RuleType.keyword_match:
            if self.pattern is None:
                return False
            return self.pattern.lower() in task.lower()

        if self.rule_type == RuleType.regex_match:
            if self.compiled is None:
                return False
            return bool(self.compiled.search(task))

        if self.rule_type == RuleType.metadata_equals:
            if self.pattern is None or context is None or context.metadata is None:
                return False
            key, _, value = self.pattern.partition("=")
            return context.metadata.get(key) == value

        if self.rule_type == RuleType.tag_any:
            if self.pattern is None or context is None:
                return False
            rule_tags = frozenset(t.strip() for t in self.pattern.split(","))
            return bool(rule_tags & frozenset(context.tags))

        return False


class RuleEngine:
    """Evaluates operator-defined rules against a routing request."""

    def __init__(self, rules: list[Rule]) -> None:
        """Initialise with a list of rules sorted by priority ascending."""
        self._rules = sorted(rules, key=lambda r: r.priority)

    def evaluate(
        self, task: str, context: RouteContext | None
    ) -> tuple[list[str], RuleEffect | None]:
        """Return the first matching rule's agent list and effect, or ([], None)."""
        for rule in self._rules:
            if rule.matches(task, context):
                return [rule.agent_id], rule.effect
        return [], None

    @classmethod
    def from_db(cls) -> RuleEngine:
        """Stub: returns an empty engine. Wired to DB in P07."""
        return cls([])
