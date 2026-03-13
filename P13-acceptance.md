# P13 - Acceptance Criteria Suite

**Commit message:** `test: add acceptance criteria suite and document remaining AC gaps`

## Recovery check
Read `PROGRESS.md` – If Active Phase is P13, check your Todo tool and continue from the first unchecked item.

## Todos – create these before writing any code
- [ ] Write `tests/integration/test_acceptance_criteria.py` covering the ACs currently specified in this doc set
- [ ] Run – identify which ACs fail; fix each in turn
- [ ] All currently specified AC tests pass
- [ ] Full test suite passes: `uv run pytest tests/ -v --timeout=60`
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P13 [x], Active Phase → P14
- [ ] Commit

## What you are building
This phase adds the currently specified acceptance suite in this repo:
- 11 explicit AC tests in this file
- AC3 and AC8 already covered in P12
- AC11, AC13, AC15, AC17, AC18, and AC19 are not yet specified elsewhere in this doc set and must be written before claiming full MVP sign-off
Write easy ACs first (reuse code from earlier phases). Fix blockers. Ship clean.

`tests/integration/test_acceptance_criteria.py`
```python
"""MVP Acceptance Criteria test suite.
This file covers the acceptance criteria currently specified in this doc set.
AC3 and AC8 are covered in P12; several ACs remain to be specified before final MVP sign-off.
"""

import asyncio
import time
import pytest
import aiosqlite
from asgi_lifespan import LifespanManager
from httpx import AsyncClient, ASGITransport
from pathlib import Path
from pydantic import ValidationError
from datetime import datetime, timedelta, timezone
from agent_router.main import app, create_app
from agent_router.config import get_settings, Settings

@pytest.fixture
async def ac_client(tmp_db_path: Path):
    s = Settings(
        embed_provider="mock", db_path=tmp_db_path,
        bandit_update_interval_s=0.05, route_cache_ttl_s=1,
    )
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with LifespanManager(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c:
                for agent_id in ["alpha", "beta", "gamma"]:
                    await c.put(f"/agents/{agent_id}", json={
                        "name": agent_id.title(),
                        "description": f"{agent_id} agent",
                        "tags": [],
                        "anchor_phrases": [f"{agent_id} task"],
                    })
                yield c
    finally:
        app.dependency_overrides.clear()

async def test_ac1_route_returns_valid_decision_for_any_task(ac_client) -> None:
    """AC1: POST /route returns a valid RouteDecision with primary and alternatives."""
    r = await ac_client.post("/route", json={"task": "a" * 100})
    assert r.status_code == 200
    body = r.json()
    assert "request_id" in body
    assert body["primary"] is not None
    assert isinstance(body["alternatives"], list)

async def test_ac2_exclusive_rule_produces_single_agent_and_rule_exclusive_strategy(
    ac_client,
) -> None:
    """AC2: Exclusive rule → strategy=rule_exclusive and exactly one agent."""
    await ac_client.put("/agents/rules", json={
        "rule_type": "keyword_match",
        "effect": "exclusive",
        "agent_id": "alpha",
        "pattern": "ac2-exclusive",
        "priority": 1,
    })
    r = await ac_client.post("/route", json={"task": "ac2-exclusive task"})
    body = r.json()
    assert body["routing_strategy"] == "rule_exclusive"
    assert body["primary"]["agent_id"] == "alpha"
    assert body["alternatives"] == []

async def test_ac4_duplicate_feedback_returns_not_queued(ac_client) -> None:
    """AC4: Duplicate feedback is idempotent."""
    r = await ac_client.post("/route", json={"task": "ac4 idempotency task"})
    rid = r.json()["request_id"]
    payload = {"request_id": rid, "agent_id": "alpha", "outcome": "success"}
    r1 = await ac_client.post("/feedback", json=payload)
    r2 = await ac_client.post("/feedback", json=payload)
    assert r1.json()["queued_for_processing"] is True
    assert r2.json()["queued_for_processing"] is False

async def test_ac5_stale_feedback_returns_410(
    ac_client, tmp_db_path: Path
) -> None:
    """AC5: Feedback older than `feedback_staleness_secs` returns 410."""
    r = await ac_client.post("/route", json={"task": "ac5 stale task"})
    rid = r.json()["request_id"]
    old = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    async with aiosqlite.connect(tmp_db_path) as conn:
        await conn.execute(
            "UPDATE routing_log SET created_at=? WHERE request_id=?", (old, rid)
        )
        await conn.commit()
    r2 = await ac_client.post("/feedback", json={
        "request_id": rid, "agent_id": "alpha", "outcome": "success",
    })
    assert r2.status_code == 410

async def test_ac6_dry_run_produces_decision_but_no_db_row(
    ac_client, tmp_db_path: Path
) -> None:
    """AC6: dry_run=True → valid decision, zero routing_log rows."""
    r = await ac_client.post(
        "/route", json={"task": "ac6 dry run", "options": {"dry_run": True}}
    )
    assert r.status_code == 200
    assert r.json()["primary"] is not None
    async with aiosqlite.connect(tmp_db_path) as conn:
        async with conn.execute("SELECT COUNT(*) FROM routing_log") as cur:
            row = await cur.fetchone()
            assert row is not None and row[0] == 0

async def test_ac7_service_starts_from_fresh_database(tmp_db_path: Path) -> None:
    """AC7: Service starts cleanly from a fresh empty database."""
    fresh_app = create_app()
    s = Settings(embed_provider="mock", db_path=tmp_db_path)
    fresh_app.dependency_overrides[get_settings] = lambda: s
    try:
        async with LifespanManager(fresh_app):
            async with AsyncClient(
                transport=ASGITransport(app=fresh_app), base_url="http://test"
            ) as c:
                r = await c.get("/healthz")
                assert r.status_code == 200
    finally:
        fresh_app.dependency_overrides.clear()

async def test_ac9_healthz_always_200_under_load(ac_client) -> None:
    """AC9: GET /healthz is always 200 with sub-100ms average latency."""
    start = time.monotonic()
    responses = await asyncio.gather(
        *[ac_client.get("/healthz") for _ in range(50)]
    )
    elapsed_ms = (time.monotonic() - start) * 1000 / 50
    assert all(r.status_code == 200 for r in responses)
    assert elapsed_ms < 100

async def test_ac10_readyz_returns_503_before_ready_and_200_after(
    tmp_db_path: Path,
) -> None:
    """AC10: /readyz is 503 when app.state.ready=False, 200 when True."""
    s = Settings(embed_provider="mock", db_path=tmp_db_path)
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with LifespanManager(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c:
                app.state.ready = False
                r = await c.get("/readyz")
                assert r.status_code == 503
                app.state.ready = True
                r2 = await c.get("/readyz")
                assert r2.status_code == 200
    finally:
        app.dependency_overrides.clear()

async def test_ac12_missing_onnx_model_raises_at_construction_time() -> None:
    """AC12: Missing ONNX model → ValidationError at Settings construction time."""
    with pytest.raises(ValidationError, match="embed_model_path"):
        Settings(embed_provider="onnx_local", embed_model_path=Path("/nonexistent"))

async def test_ac14_mock_embedder_handles_500_concurrent_requests(
    ac_client,
) -> None:
    """AC14: Average latency stays under 20ms for 500 concurrent mock-embedder requests."""
    tasks = [
        ac_client.post("/route", json={"task": f"concurrent task {i}"}) for i in range(500)
    ]
    start = time.monotonic()
    responses = await asyncio.gather(*tasks, return_exceptions=True)
    elapsed_ms = (time.monotonic() - start) * 1000
    ok = [
        r for r in responses
        if hasattr(r, "status_code") and r.status_code == 200
    ]
    assert len(ok) > 450  # allow some rate-limit 429s
    avg_ms = elapsed_ms / len(responses)
    assert avg_ms < 20, f"Average latency {avg_ms:.1f}ms exceeds 20ms"

async def test_ac16_metrics_exposes_all_required_prometheus_counters(
    ac_client,
) -> None:
    """AC16: GET /metrics exposes all required metric names."""
    await ac_client.post("/route", json={"task": "warm up"})  # ensure counters exist
    r = await ac_client.get("/metrics")
    body = r.content
    for name in [
        b"agent_router_requests_total",
        b"agent_router_request_latency_ms",
        b"agent_router_cache_hits_total",
        b"agent_router_embed_latency_ms",
        b"agent_router_routings_total",
        b"agent_router_bandit_updates_total",
        b"agent_router_feedback_queue_depth",
    ]:
        assert name in body, f"{name!r} not found in /metrics output"
```

## Verify and commit
```bash
uv run pytest tests/integration/test_acceptance_criteria.py -v --timeout=60
uv run pytest tests/ -v --timeout=60  # must be all green
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "test: add acceptance criteria suite and document remaining AC gaps"
```

## Done when
- All AC tests currently specified in this file pass.
- Full suite (`tests/`) is green.
- No pending mypy errors.
- P12 remains the source of truth for AC3 and AC8 until the suite is consolidated.

## Next
In Stream 3, continue with `P14-docker.md`.
