# P10 - Feedback Processor

**Commit message:** `feat: add feedback endpoint and async bandit update loop`

## Recovery check
Read `PROGRESS.md` – If Active Phase is P10, check your Todo tool and continue from the first unchecked item.

## Todos – create these before writing any code
- [ ] Write `tests/unit/test_feedback.py` – run, confirm tests FAIL
- [ ] Write `tests/unit/test_feedback_api.py` – run, confirm tests FAIL
- [ ] Implement `compute_reward()` in `agent_router/feedback.py`
- [ ] Implement `feedback_processor_loop()` (async background task)
- [ ] Wire `POST /feedback` in `main.py` (validate request_id, TTL check, INSERT OR IGNORE)
- [ ] Start loop as `asyncio.create_task` in lifespan
- [ ] Duplicate feedback returns `queued_for_processing=False` (idempotent)
- [ ] Stale routing_log returns 410
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P10 [x], Active Phase → P11
- [ ] Commit

## What you are building
`feedback.py` – reward computation and the async background loop that applies feedback to the bandit. The `POST /feedback` endpoint accepts outcomes, writes to the `feedback` table, and the loop drains that table to update bandit weights.

## Write tests first

`tests/unit/test_feedback.py`
```python
import pytest
from agent_router.feedback import compute_reward
from agent_router.schemas import OutcomeEnum
from agent_router.config import Settings

@pytest.fixture
def settings() -> Settings:
    return Settings(embed_provider="mock")

def test_given_success_outcome_when_reward_computed_then_positive(settings) -> None:
    r = compute_reward(OutcomeEnum.success, None, None, settings)
    assert r > 0.0

def test_given_failure_outcome_when_reward_computed_then_negative(settings) -> None:
    r = compute_reward(OutcomeEnum.failure, None, None, settings)
    assert r < 0.0

def test_given_fast_success_when_reward_computed_then_bonus_applied(settings) -> None:
    slow = compute_reward(OutcomeEnum.success, 5000.0, None, settings)
    fast = compute_reward(OutcomeEnum.success, 100.0, None, settings)
    assert fast > slow

def test_given_high_quality_score_when_reward_computed_then_bonus_positive(settings) -> None:
    base = compute_reward(OutcomeEnum.success, None, None, settings)
    with_quality = compute_reward(OutcomeEnum.success, None, 1.0, settings)
    assert with_quality >= base

def test_given_invalid_quality_score_when_reward_computed_then_ignored(settings) -> None:
    _none = compute_reward(OutcomeEnum.success, None, None, settings)
    _invalid = compute_reward(OutcomeEnum.success, None, 1.5, settings)  # out of [0, 1]
    assert _none == pytest.approx(_invalid)

def test_given_extreme_reward_when_computed_then_clipped(settings) -> None:
    # Pydantic BaseSettings: use model_copy(update=...) not dataclasses.replace()
    s = settings.model_copy(update={"reward_base_success": 100.0})
    r = compute_reward(OutcomeEnum.success, 0.0, 1.0, s)
    assert r == s.reward_clip_max
```

`tests/unit/test_feedback_api.py`
```python
import pytest
import aiosqlite
from asgi_lifespan import LifespanManager
from httpx import AsyncClient, ASGITransport
from pathlib import Path
from datetime import datetime, timedelta, timezone
from agent_router.main import app
from agent_router.config import get_settings, Settings

@pytest.fixture
async def feedback_client(tmp_db_path: Path):
    s = Settings(embed_provider="mock", db_path=tmp_db_path)
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with LifespanManager(app):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c:
                await c.put("/agents/coder", json={
                    "name": "Coder",
                    "description": "Writes code",
                    "tags": [],
                    "anchor_phrases": ["write code"],
                })
                yield c
    finally:
        app.dependency_overrides.clear()

async def test_given_unknown_request_id_when_feedback_submitted_then_404(
    feedback_client,
) -> None:
    r = await feedback_client.post("/feedback", json={
        "request_id": "does-not-exist",
        "agent_id": "coder",
        "outcome": "success",
    })
    assert r.status_code == 404

async def test_given_valid_request_id_when_feedback_submitted_then_accepted(
    feedback_client,
) -> None:
    route_r = await feedback_client.post("/route", json={"task": "write a test"})
    request_id = route_r.json()["request_id"]
    r = await feedback_client.post("/feedback", json={
        "request_id": request_id,
        "agent_id": "coder",
        "outcome": "success",
    })
    assert r.status_code == 200
    body = r.json()
    assert body["accepted"] is True
    assert body["queued_for_processing"] is True

async def test_given_duplicate_feedback_when_submitted_twice_then_idempotent(
    feedback_client,
) -> None:
    route_r = await feedback_client.post("/route", json={"task": "idempotency test"})
    request_id = route_r.json()["request_id"]
    payload = {"request_id": request_id, "agent_id": "coder", "outcome": "success"}
    await feedback_client.post("/feedback", json=payload)
    r2 = await feedback_client.post("/feedback", json=payload)
    assert r2.status_code == 200
    assert r2.json()["queued_for_processing"] is False

async def test_given_stale_routing_log_when_feedback_submitted_then_410(
    feedback_client, tmp_db_path: Path
) -> None:
    route_r = await feedback_client.post("/route", json={"task": "old task"})
    request_id = route_r.json()["request_id"]
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    async with aiosqlite.connect(tmp_db_path) as conn:
        await conn.execute(
            "UPDATE routing_log SET created_at = ? WHERE request_id = ?",
            (old_ts, request_id),
        )
        await conn.commit()
    r = await feedback_client.post("/feedback", json={
        "request_id": request_id,
        "agent_id": "coder",
        "outcome": "success",
    })
    assert r.status_code == 410
```

## Implement

### agent_router/feedback.py
```python
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

def compute_reward(
    outcome: OutcomeEnum,
    latency_ms: float | None,
    quality_score: float | None,
    settings: Settings,
) -> float:
    """base_reward + latency_bonus + quality_bonus, clipped to [clip_min, clip_max].
    - quality_score outside [0.0, 1.0] is treated as absent.
    - latency_bonus = 0.0 when latency_ms is None.
    """

async def feedback_processor_loop(
    db_factory: Callable[[], AbstractAsyncContextManager[aiosqlite.Connection]],
    bandit: LinUCBBandit,
    embedder: EmbedderBase,
    settings: Settings,
) -> None:
    """
    Wake every bandit_update_interval_s seconds.
    Query up to bandit_update_batch_size feedback rows WHERE processed_at IS NULL,
    joined to routing_log on request_id so you can recover the original task text.
    Keep bandit-state persistence and feedback-row marking in the same DB transaction
    so a crash cannot double-apply feedback after restart.
    For each row:
    1. compute_reward(...)
    2. task_vec = await embedder.embed(routing_log.task)
    3. bandit.update(agent_id, task_vec, reward)
    4. persist the updated bandit state using the same DB connection/transaction
    5. mark processed_at in that same transaction
    Update metrics: feedback_queue_depth gauge.
    Sleep until next cycle.
    """
```

### Add to `Settings` in `config.py`
```python
reward_base_success: float = 1.0
reward_base_failure: float = -1.0
reward_clip_min: float = -2.0
reward_clip_max: float = 2.0
bandit_update_interval_s: float = 5.0
bandit_update_batch_size: int = 50
# NOTE: feedback_staleness_secs is already defined in P01 with default 86400 (24h)
# The staleness test uses timedelta(hours=25) which works correctly with this default.
```

### `POST /feedback` in `main.py`
1. Look up `request_id` in `routing_log` – 404 if not found
2. Check age against `feedback_staleness_secs` – 410 if stale
3. `INSERT OR IGNORE INTO feedback (...)` – idempotent
4. If no rows affected → set `queued_for_processing=False`
5. Return `FeedbackAck(accepted=True, queued_for_processing=...)`
6. Start `feedback_processor_loop` as `asyncio.create_task` in lifespan, passing:
   - `db_factory=lambda: get_db_conn(app.state.settings.db_path)`
   - the `bandit` instance stored on `app.state`
   - the same `embedder` instance used by `/route`
   - `settings=app.state.settings`

## Verify and commit
```bash
uv run pytest tests/unit/test_feedback.py tests/unit/test_feedback_api.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add feedback endpoint and async bandit update loop"
```

## Done when
- All 6 reward tests and 4 feedback API tests pass.
- Duplicate feedback is idempotent (no duplicate DB rows, `queued_for_processing=False`).
- Stale feedback returns 410.

## Next
Merge Stream 1, then resume Stream 3 with `P11-hardening.md`.
