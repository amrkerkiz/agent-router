# P09 - Score Combiner + Full `/route` Pipeline

**Commit message:** `feat: add Score Combiner and wire full /route endpoint`

## Recovery check
Read `PROGRESS.md` – If Active Phase is P09, check your Todo tool and continue from the first unchecked item.

## Todos – create these before writing any code
- [ ] Write `tests/unit/test_combiner.py` – run, confirm tests FAIL
- [ ] Write `tests/unit/test_router.py` – run, confirm tests FAIL
- [ ] Implement `agent_router/combiner.py` (`combine()` pure function)
- [ ] Implement `agent_router/router.py` (`RoutingEngine` class, 12-step pipeline)
- [ ] Wire `POST /route` in `main.py` (replace `501` stub)
- [ ] Cache hit returns `cache_hit=True`, `routing_strategy="cache_hit"`
- [ ] `dry_run=True` skips DB write (tested with aiosqlite assertion)
- [ ] Exclusive rule sets `routing_strategy="rule_exclusive"`
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P09 [x], Active Phase → P10
- [ ] Commit

## What you are building

**combiner.py**
- pure weighted blend of semantic + bandit scores into a ranked list.

**router.py**
- the full routing pipeline end-to-end.
- `POST /route` becomes a real endpoint.

## Write tests first

`tests/unit/test_combiner.py`
```python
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
```

`tests/unit/test_router.py`
```python
import pytest
import aiosqlite
from asgi_lifespan import LifespanManager
from httpx import AsyncClient, ASGITransport
from pathlib import Path
from agent_router.main import app
from agent_router.config import get_settings, Settings

@pytest.fixture
async def routed_client(tmp_db_path: Path):
    s = Settings(embed_provider="mock", db_path=tmp_db_path)
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with LifespanManager(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c:
                for agent_id, name, anchor in [
                    ("coder", "Coder", "implement feature"),
                    ("tester", "Tester", "write unit tests"),
                    ("reviewer", "Reviewer", "review pull request"),
                ]:
                    await c.put(f"/agents/{agent_id}", json={
                        "name": name,
                        "description": f"{name} agent",
                        "tags": [],
                        "anchor_phrases": [anchor],
                    })
                yield c
    finally:
        app.dependency_overrides.clear()

async def test_given_agents_registered_when_route_called_then_returns_decision(
    routed_client,
) -> None:
    r = await routed_client.post("/route", json={"task": "write a function"})
    assert r.status_code == 200
    body = r.json()
    assert "request_id" in body
    assert "primary" in body
    assert "alternatives" in body
    assert "routing_strategy" in body

async def test_given_same_task_repeated_when_routed_then_second_is_cache_hit(
    routed_client,
) -> None:
    payload = {"task": "implement feature X"}
    await routed_client.post("/route", json=payload)
    r2 = await routed_client.post("/route", json=payload)
    assert r2.status_code == 200
    assert r2.json()["cache_hit"] is True
    assert r2.json()["routing_strategy"] == "cache_hit"

async def test_given_dry_run_when_routed_then_no_db_record(
    routed_client, tmp_db_path: Path
) -> None:
    r = await routed_client.post(
        "/route", json={"task": "dry run task", "options": {"dry_run": True}}
    )
    assert r.status_code == 200
    async with aiosqlite.connect(tmp_db_path) as conn:
        async with conn.execute("SELECT COUNT(*) FROM routing_log") as cur:
            row = await cur.fetchone()
            assert row is not None and row[0] == 0

async def test_given_exclusive_rule_when_routed_then_strategy_is_rule_exclusive(
    routed_client,
) -> None:
    await routed_client.put("/agents/rules", json={
        "rule_type": "keyword_match",
        "effect": "exclusive",
        "agent_id": "coder",
        "pattern": "magic keyword",
        "priority": 1,
    })
    r = await routed_client.post("/route", json={"task": "use the magic keyword here"})
    assert r.status_code == 200
    body = r.json()
    assert body["routing_strategy"] == "rule_exclusive"
    assert body["primary"]["agent_id"] == "coder"

async def test_given_task_over_limit_when_routed_then_422(routed_client) -> None:
    r = await routed_client.post("/route", json={"task": "x" * 8193})
    assert r.status_code == 422
```

## Implement

### agent_router/combiner.py
```python
def combine(
    semantic_scores: dict[str, float],
    bandit_scores: dict[str, float],
    alpha_semantic: float,
    alpha_bandit: float,
    exclude_agents: set[str],
) -> list[tuple[str, float]]:
    """Weighted blend returned as [(agent_id, score)] sorted descending.
    - Agents in exclude_agents are filtered first.
    - If one score dict is empty, the other is used at 100%.
    """
```

### agent_router/router.py
Implement `RoutingEngine` with a `route(request, app_state) -> RouteDecision` async method.

**Route-level LRU cache:** Use an in-memory dict (or `functools.lru_cache` equivalent) keyed by sha256(task + str(options)). TTL controlled by `settings.route_cache_ttl_s`.
Set `route_cache_ttl_s=0` to disable (used in integration tests so bandit scores are live).

**The 12-step pipeline:**
1. Hash `(task, options)` → `cache_key` (sha256)
2. Check LRU cache – if hit, return with `cache_hit=True`, `strategy="cache_hit"`
3. Run `rule_engine.evaluate(task, context)` – if exclusive match → skip steps 4-8
4. `task_vec = await embedder.embed(task)`
5. `semantic_scores = await semantic_scorer.score(task_vec, candidate_agent_ids)`
6. `bandit_scores = bandit.ucb_scores(task_vec, candidate_agent_ids)`
7. `ranked = combine(semantic_scores, bandit_scores, alpha_s, alpha_b, exclude)`
8. Build `RouteDecision` with `primary` (top-1) and `alternatives` (top-k rest)
9. Determine `routing_strategy`
10. Emit Prometheus metrics (`routings_total`, `request_latency_ms`)
11. Unless `dry_run=True`, write to `routing_log` in DB
12. Store in LRU cache and return

Wire into `main.py` lifespan and replace the `POST /route` stub.

## Verify and commit
```bash
uv run pytest tests/unit/test_combiner.py tests/unit/test_router.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add Score Combiner and wire full /route endpoint"
```

## Done when
- All 5 combiner tests and all 5 router tests pass.
- Cache hit correctly sets `routing_strategy="cache_hit"`
- `dry_run=True` produces no DB rows (verified via aiosqlite).

## Next
In Stream 1, continue with `P10-feedback.md`.
