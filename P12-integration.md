# P12 - Learning Loop Integration Test

**Commit message:** `test: add learning loop integration test (AC3, AC4, AC8)`

## Recovery check
Read `PROGRESS.md` – If Active Phase is P12, check your Todo tool and continue from the first unchecked item.

## Todos – create these before writing any code
- [ ] Write `tests/integration/test_learning_loop.py` – run it, confirm it FAILS first
- [ ] Fix until passes: agent-a wins >80% after positive/negative feedback split
- [ ] AC4 passes: duplicate feedback returns `queued_for_processing=False`
- [ ] AC8 passes: bandit weights survive a service restart
- [ ] Full test suite passes: `uv run pytest tests/ -v --timeout=60`
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P12 [x], Active Phase → P13
- [ ] Commit

## What you are building
A single integration test file validating the complete route → feedback → improved-route cycle end-to-end. This is the most critical test – if it fails, the service cannot learn.

`tests/integration/test_learning_loop.py`
```python
"""Integration test: validates the full route → feedback → learning cycle.
Given two agents (agent-a: positive history, agent-b: negative history),
When /route is called for the same task class,
Then agent-a should rank above agent-b in >80% of trials.
Covers: AC3, AC4, AC8.
"""

import asyncio
import pytest
from asgi_lifespan import LifespanManager
from httpx import AsyncClient, ASGITransport
from pathlib import Path
from agent_router.main import app, create_app
from agent_router.config import get_settings, Settings

@pytest.fixture
async def learning_client(tmp_db_path: Path):
    s = Settings(
        embed_provider="mock",
        db_path=tmp_db_path,
        bandit_update_interval_s=0.05,  # Fast for tests
        bandit_update_batch_size=100,
        route_cache_ttl_s=0,  # Disable cache so bandit scores are live
    )
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with LifespanManager(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c:
                yield c
    finally:
        app.dependency_overrides.clear()

async def test_given_positive_history_for_a_and_negative_for_b_then_a_wins(
    learning_client,
) -> None:
    """AC3: After feedback, preferred agent wins >80% of routing trials."""
    c = learning_client

    await c.put("/agents/agent-a", json={
        "name": "Agent A",
        "description": "Preferred agent",
        "tags": [],
        "anchor_phrases": ["code review task"],
    })
    await c.put("/agents/agent-b", json={
        "name": "Agent B",
        "description": "Disfavoured agent",
        "tags": [],
        "anchor_phrases": ["code review task"],
    })

    # Submit 12 rounds of feedback: positive for A, negative for B
    for i in range(12):
        r_a = await c.post("/route", json={"task": f"code review variant {i}"})
        await c.post("/feedback", json={
            "request_id": r_a.json()["request_id"],
            "agent_id": "agent-a",
            "outcome": "success",
            "latency_ms": 200.0,
        })
        r_b = await c.post("/route", json={"task": f"code review negative {i}"})
        await c.post("/feedback", json={
            "request_id": r_b.json()["request_id"],
            "agent_id": "agent-b",
            "outcome": "failure",
        })
    # Allow background processor to run
    await asyncio.sleep(0.3)
    wins = 0
    for i in range(10):
        r = await c.post("/route", json={"task": "code review task"})
        if r.json()["primary"]["agent_id"] == "agent-a":
            wins += 1
    assert wins >= 8, (
        f"Expected agent-a to win >=8/10 trials, got {wins}/10"
    )

async def test_given_duplicate_feedback_when_submitted_twice_then_not_queued_again(
    learning_client,
) -> None:
    """AC4: Duplicate feedback is idempotent – bandit not updated twice."""
    c = learning_client
    await c.put("/agents/agent-c", json={
        "name": "C",
        "description": "Test agent",
        "tags": [],
        "anchor_phrases": ["unique task"],
    })
    r = await c.post("/route", json={"task": "unique task for idempotency"})
    request_id = r.json()["request_id"]
    payload = {"request_id": request_id, "agent_id": "agent-c", "outcome": "success"}
    r1 = await c.post("/feedback", json=payload)
    r2 = await c.post("/feedback", json=payload)
    assert r1.json()["queued_for_processing"] is True
    assert r2.json()["queued_for_processing"] is False  # AC4

async def test_given_bandit_state_persisted_when_reloaded_then_learning_preserved(
    tmp_db_path: Path,
) -> None:
    """AC8: Restarting preserves bandit weights."""
    s = Settings(
        embed_provider="mock", db_path=tmp_db_path,
        bandit_update_interval_s=0.05, route_cache_ttl_s=0,
    )
    # Session 1: train the bandit
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with LifespanManager(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c:
                await c.put("/agents/persist-a", json={
                    "name": "A",
                    "description": "",
                    "tags": [],
                    "anchor_phrases": ["persistence test"],
                })
                for i in range(5):
                    r = await c.post("/route", json={"task": f"persistence task {i}"})
                    await c.post("/feedback", json={
                        "request_id": r.json()["request_id"],
                        "agent_id": "persist-a",
                        "outcome": "success",
                    })
                await asyncio.sleep(0.3)
                r_before = await c.post("/route", json={"task": "persistence test"})
                score_before = r_before.json()["primary"]["confidence"]
    finally:
        app.dependency_overrides.clear()
    # Session 2: fresh app instance against the same DB (simulated restart)
    fresh_app = create_app()
    fresh_app.dependency_overrides[get_settings] = lambda: Settings(
        embed_provider="mock",
        db_path=tmp_db_path,
        bandit_update_interval_s=0.05,
        bandit_update_batch_size=100,
        route_cache_ttl_s=0,
    )
    try:
        async with LifespanManager(fresh_app):
            async with AsyncClient(
                transport=ASGITransport(app=fresh_app), base_url="http://test"
            ) as c2:
                r_after = await c2.post("/route", json={"task": "persistence test"})
                score_after = r_after.json()["primary"]["confidence"]
    finally:
        fresh_app.dependency_overrides.clear()
    assert abs(score_before - score_after) < 0.15, (
        f"Scores diverged after restart: before={score_before:.3f} after={score_after:.3f}"
    )
```

## Verify and commit
```bash
uv run pytest tests/integration/test_learning_loop.py -v --timeout=60
uv run pytest tests/ -v --timeout=60  # full suite
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "test: add learning loop integration test (AC3, AC4, AC8)"
```

## Done when
- All 3 learning loop tests pass.
- Full test suite (`tests/`) passes.
- AC3: agent-a wins ≥8/10 trials after divergent feedback.
- AC4: duplicate feedback `queued_for_processing=False`.
- AC8: confidence scores within 0.15 after DB reload.

## Next
In Stream 3, continue with `P13-acceptance.md`.
