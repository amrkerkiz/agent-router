"""Rule evaluation for Agent Router."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from agent_router.db import DatabaseConnection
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

    def _match_always(self, task: str, context: RouteContext | None) -> bool:  # noqa: ARG002
        return True

    def _match_keyword(self, task: str, context: RouteContext | None) -> bool:  # noqa: ARG002
        if self.pattern is None:
            return False
        return self.pattern.lower() in task.lower()

    def _match_regex(self, task: str, context: RouteContext | None) -> bool:  # noqa: ARG002
        if self.compiled is None:
            return False
        return bool(self.compiled.search(task))

    def _match_metadata(self, task: str, context: RouteContext | None) -> bool:  # noqa: ARG002
        if self.pattern is None or context is None or context.metadata is None:
            return False
        key, _, value = self.pattern.partition("=")
        return context.metadata.get(key) == value

    def _match_tag(self, task: str, context: RouteContext | None) -> bool:  # noqa: ARG002
        if self.pattern is None or context is None:
            return False
        rule_tags = frozenset(t.strip() for t in self.pattern.split(","))
        return bool(rule_tags & frozenset(context.tags))

    def matches(self, task: str, context: RouteContext | None) -> bool:
        """Return True if this rule fires for the given task and context."""
        dispatch: dict[RuleType, Callable[[str, RouteContext | None], bool]] = {
            RuleType.always: self._match_always,
            RuleType.keyword_match: self._match_keyword,
            RuleType.regex_match: self._match_regex,
            RuleType.metadata_equals: self._match_metadata,
            RuleType.tag_any: self._match_tag,
        }
        handler = dispatch.get(self.rule_type)
        return handler(task, context) if handler is not None else False


class RuleEngine:
    """Evaluates operator-defined rules against a routing request."""

    def __init__(self, rules: list[Rule]) -> None:
        """Initialise with a list of rules sorted by priority ascending."""
        self._rules = sorted(
            (
                rule
                for rule in rules
                if not (rule.rule_type == RuleType.always and rule.effect == RuleEffect.prepend)
            ),
            key=lambda r: r.priority,
        )

    def evaluate(
        self, task: str, context: RouteContext | None
    ) -> tuple[list[str], RuleEffect | None]:
        """Return the first matching rule's agent list and effect, or ([], None)."""
        for rule in self._rules:
            if rule.matches(task, context):
                return [rule.agent_id], rule.effect
        return [], None

    @classmethod
    async def load_from_db(cls, conn: DatabaseConnection) -> RuleEngine:
        """Load all rules from the rule_set table and return a RuleEngine."""
        rows = await conn.execute_fetchall(
            "SELECT id, rule_type, effect, agent_ids, pattern, priority FROM rule_set"
        )
        rules: list[Rule] = []
        for row in rows:
            rules.extend(_rules_from_row(row))
        return cls(rules)


def _rules_from_row(row: tuple[object, ...]) -> list[Rule]:
    """Parse a DB row into one Rule per agent_id."""
    rule_id: str = str(row[0])
    rule_type = RuleType(str(row[1]))
    effect = RuleEffect(str(row[2]))
    agent_ids: list[str] = json.loads(str(row[3]))
    pattern: str | None = str(row[4]) if row[4] else None
    priority: int = int(str(row[5]))
    compiled: re.Pattern[str] | None = None
    if rule_type == RuleType.regex_match and pattern:
        try:
            compiled = re.compile(pattern, re.IGNORECASE)
        except re.error:
            return []
    return [
        Rule(
            id=rule_id,
            rule_type=rule_type,
            effect=effect,
            agent_id=agent_id,
            priority=priority,
            pattern=pattern,
            compiled=compiled,
        )
        for agent_id in agent_ids
    ]
