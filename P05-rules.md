# P05 - Rule Engine

**Commit message:** `feat: add Rule Engine with all five rule types and hot-reload support`

## Recovery check
Read `PROGRESS.md`. If Active Phase is P05, check your todo tool and continue from the first unchecked item.

## Todos - create these before writing any code
- [ ] Write `tests/unit/test_rules.py` - run, confirm tests FAIL
- [ ] Add `RuleType` and `RuleEffect` enums to `agent_router/schemas.py` (they live in schemas to avoid a circular import — see Implement section)
- [ ] Implement `Rule`, `RuleEngine` in `agent_router/rules.py` (imports `RuleType` / `RuleEffect` from schemas, not re-defines them)
- [ ] Implement all 5 rule types: `keyword_match`, `regex_match`, `metadata_equals`, `tag_any`, `always`
- [ ] Implement `RuleEffect`: `exclusive` (short-circuits) and `prepend` (boosts)
- [ ] `exclusive` removes all other agents; `prepend` reorders without excluding
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P05 [x], Active Phase → P06
- [ ] Commit

---

## What you are building
`rules.py` — operator-defined hard routing rules that always override learned scores. These fire before any embedding or bandit computation.

## Write tests first

### `tests/unit/test_rules.py`

```python
import re

import pytest

from agent_router.rules import Rule, RuleEngine
from agent_router.schemas import RouteContext, RuleType, RuleEffect


def make_rule(
    rule_type: RuleType, effect: RuleEffect, agent_id: str,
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


def test_given_always_rule_when_any_task_given_then_always_fires() -> None:
    engine = RuleEngine([make_rule(RuleType.always, RuleEffect.prepend, "default")])
    agents, effect = engine.evaluate("anything at all", None)
    assert "default" in agents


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
```

## Implement

### `agent_router/rules.py`
Key implementation notes:
- Import `RuleType` and `RuleEffect` from `agent_router.schemas` — do NOT redefine them here. They belong in `schemas.py` as part of the API contract (P07 adds `RuleUpsert` to schemas which references these enums, and circular imports will crash if they are defined in `rules.py` while `rules.py` already imports `RouteContext` from `schemas.py`).
- Add to `schemas.py` in this phase:

```python
class RuleType(str, Enum):
    keyword_match = "keyword_match"
    regex_match = "regex_match"
    metadata_equals = "metadata_equals"
    tag_any = "tag_any"
    always = "always"


class RuleEffect(str, Enum):
    exclusive = "exclusive"
    prepend = "prepend"
```

- `Rule`: dataclass with `id`, `rule_type`, `effect`, `agent_id`, `priority`, `pattern: str | None`, `compiled: re.Pattern | None`
- `RuleEngine.evaluate(task, context)` → `tuple[list[str], RuleEffect | None]`:
  - Iterate rules sorted by priority (lowest int = highest priority)
  - For each rule, check if it matches (see pattern formats below)
  - Return on first match
  - If no match: return `([], None)`
- `from_db()` classmethod: stub returning `RuleEngine([])` — wired to DB in P07

**Pattern formats:**
- `keyword_match`: `task.lower()` must contain `pattern.lower()`
- `regex_match`: `compiled.search(task)` (pre-compile at construction)
- `metadata_equals`: pattern `"key=value"` — split on first `=`, check `context.metadata`
- `tag_any`: pattern `"tag1,tag2"` — split on `,` into frozenset, check `context.tags`
- `always`: always matches (no pattern check)

## Verify and commit

```bash
uv run pytest tests/unit/test_rules.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add Rule Engine with all five rule types and hot-reload support"
```

## Done when
- All 9 rule tests pass.
- `exclusive` removes all other agent candidates.
- Lower priority integer = higher precedence (tested).

## Next
Open **P06-semantic.md** and begin immediately.
