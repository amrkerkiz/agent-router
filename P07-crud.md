# P07 - Agent CRUD Endpoints

**Commit message:** `feat: add agent and rule CRUD endpoints with DB persistence`

## Recovery check
Read `PROGRESS.md`. If Active Phase is P07, check your todo tool and continue from the first unchecked item.

## Todos - create these before writing any code
- [ ] Write `tests/unit/test_agents_api.py` - run, confirm tests FAIL
- [ ] Wire `GET /agents` → DB select all agents
- [ ] Wire `PUT /agents/{agent_id}` - upsert + background re-embed
- [ ] Wire `GET /agents/rules` → DB select all rules
- [ ] Wire `PUT /agents/rules` → DB upsert (atomic, rollback on invalid regex)
- [ ] Add `run_migrations` to lifespan in `main.py`
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P07 [x], Active Phase → P08
- [ ] Commit

---

## What you are building
Four endpoints fully wired to SQLite and the `SemanticScorer`. Anchor re-embedding is triggered as an `asyncio.create_task` (non-blocking) on agent upsert.

## Write tests first

### `tests/unit/test_agents_api.py`

```python
import pytest
from asgi_lifespan import LifespanManager
from httpx import AsyncClient, ASGITransport
from pathlib import Path

from agent_router.main import app
from agent_router.config import get_settings, Settings


@pytest.fixture
async def test_client(tmp_db_path: Path):
    settings = Settings(embed_provider="mock", db_path=tmp_db_path)
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        async with LifespanManager(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c:
                yield c
    finally:
        app.dependency_overrides.clear()


async def test_given_no_agents_when_get_agents_called_then_empty_list(
    test_client,
) -> None:
    r = await test_client.get("/agents")
    assert r.status_code == 200
    assert r.json() == []


async def test_given_agent_upserted_when_get_agents_called_then_agent_returned(
    test_client,
) -> None:
    agent = {
        "name": "coder",
        "description": "Writes and refactors code",
        "tags": ["code", "impl"],
        "anchor_phrases": ["implement feature", "write function"],
    }
    r = await test_client.put("/agents/coder", json=agent)
    assert r.status_code in (200, 201)
    r2 = await test_client.get("/agents")
    names = [a["name"] for a in r2.json()]
    assert "coder" in names


async def test_given_agent_upserted_twice_when_get_agents_called_then_one_record(
    test_client,
) -> None:
    agent = {
        "name": "tester",
        "description": "writes tests",
        "tags": [],
        "anchor_phrases": ["write tests"],
    }
    await test_client.put("/agents/tester", json=agent)
    await test_client.put("/agents/tester", json=agent)
    r = await test_client.get("/agents")
    count = sum(1 for a in r.json() if a["name"] == "tester")
    assert count == 1


async def test_given_rules_when_put_and_get_then_rules_persisted(
    test_client,
) -> None:
    rules = {
        "rule_type": "keyword_match",
        "effect": "exclusive",
        "agent_id": "sec",
        "pattern": "security",
        "priority": 1,
    }
    r = await test_client.put("/agents/rules", json=rules)
    assert r.status_code == 200
    r2 = await test_client.get("/agents/rules")
    assert len(r2.json()) == 1


async def test_given_invalid_regex_in_rules_when_put_then_422_and_old_rules_preserved(
    test_client,
) -> None:
    good = {
        "rule_type": "keyword_match",
        "effect": "exclusive",
        "agent_id": "a",
        "pattern": "good",
        "priority": 1,
    }
    await test_client.put("/agents/rules", json=good)
    bad = {
        "rule_type": "regex_match",
        "effect": "exclusive",
        "agent_id": "b",
        "pattern": "[invalid",
        "priority": 2,
    }
    r = await test_client.put("/agents/rules", json=bad)
    assert r.status_code == 422
    r2 = await test_client.get("/agents/rules")
    assert len(r2.json()) == 1
    # good rule preserved
```

## Implement

Changes to `agent_router/main.py`:
1. Add `run_migrations(settings.db_path)` to the lifespan startup block (call it before setting `app.state.ready = True`).
2. Update the earlier `tests/unit/test_main.py` fixture from P03 to use `tmp_db_path` + `Settings(db_path=tmp_db_path, embed_provider="mock")` with `app.dependency_overrides[get_settings]`, so lifespan migrations do not depend on a pre-existing `./data/` directory.
3. Wire the 4 CRUD endpoints to `get_db_conn`.
4. On `PUT /agents/{agent_id}`: after the DB write, spawn a background task:
```python
asyncio.create_task(semantic_scorer.update_agent(agent))
```
5. On `PUT /agents/rules`: validate all regex patterns **before** writing to DB. If any regex is invalid, return 422 and leave the existing rules untouched.

### Agent schema for the PUT body
Add `AgentUpsert` to `schemas.py`:
```python
class AgentUpsert(BaseModel):
    name: str
    description: str
    tags: list[str] = []
    anchor_phrases: list[str] = []
```

### Rule schema for the PUT body
Add `RuleUpsert` to `schemas.py` (`RuleType` and `RuleEffect` are already there from P05 - do not re-define them):
```python
class RuleUpsert(BaseModel):
    rule_type: RuleType
    effect: RuleEffect
    agent_id: str
    pattern: str | None = None
    priority: int = 10
```

## Verify and commit

```bash
uv run pytest tests/unit/test_agents_api.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add agent and rule CRUD endpoints with DB persistence"
```

---

## Done when
- All 5 CRUD tests pass.
- Invalid regex on `PUT /agents/rules` returns 422 and preserves old rules.
- Duplicate upsert does not create duplicate agent records.

## Next
Stream 3 is at its first merge checkpoint. Wait for Stream 2 to finish `P08`,
then merge Streams 2 and 3 into the integration branch before starting `P09`.
