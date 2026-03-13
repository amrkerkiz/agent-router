"""Rule evaluation for Agent Router."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import aiosqlite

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

    @classmethod
    async def load_from_db(cls, conn: aiosqlite.Connection) -> RuleEngine:
        """Load all rules from the rule_set table and return a RuleEngine."""
        rows = await conn.execute_fetchall(
            "SELECT id, rule_type, effect, agent_ids, pattern, priority FROM rule_set"
        )
        rules: list[Rule] = []
        for row in rows:
            rule_id: str = row[0]
            rule_type = RuleType(row[1])
            effect = RuleEffect(row[2])
            agent_ids: list[str] = json.loads(row[3])
            pattern: str | None = row[4] if row[4] else None
            priority: int = int(row[5])
            compiled: re.Pattern[str] | None = None
            if rule_type == RuleType.regex_match and pattern:
                try:
                    compiled = re.compile(pattern, re.IGNORECASE)
                except re.error:
                    continue
            for agent_id in agent_ids:
                rules.append(
                    Rule(
                        id=rule_id,
                        rule_type=rule_type,
                        effect=effect,
                        agent_id=agent_id,
                        priority=priority,
                        pattern=pattern,
                        compiled=compiled,
                    )
                )
        return cls(rules)
