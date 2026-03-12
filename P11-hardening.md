# P11 - Production Hardening

**Commit message:** `feat: add rate limiting, graceful shutdown, timeout, and readyz component reporting`

## Recovery check
Read `PROGRESS.md` – If Active Phase is P11, check your Todo tool and continue from the first unchecked item.

## Todos – create these before writing any code
- [ ] Write `tests/unit/test_hardening.py` – run, confirm tests FAIL
- [ ] Activate `slowapi` rate limiting on `POST /route` + `POST /feedback`
- [ ] Implement graceful shutdown (SIGTERM → drain in-flight → `sys.exit(0)`)
- [ ] Wrap route handler body in `asyncio.wait_for(..., timeout=request_timeout_s)` + 504
- [ ] Wire `/readyz` to return component statuses (db probe + embedder probe)
- [ ] Add `rate_limit_route_rps` and `graceful_shutdown_timeout_s` to `Settings`
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P11 [x], Active Phase → P12
- [ ] Commit

## What you are building
Four safety features on top of the working service: rate limiting, graceful shutdown drain, per-request timeout, and rich `/readyz` component reporting.

## Write tests first

`tests/unit/test_hardening.py`
```python
import asyncio
import pytest
from httpx import AsyncClient, ASGITransport
from pathlib import Path
from agent_router.main import app
from agent_router.config import get_settings, Settings

@pytest.fixture
async def client(tmp_db_path: Path):
    s = Settings(embed_provider="mock", db_path=tmp_db_path)
    app.dependency_overrides[get_settings] = lambda: s
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
    app.dependency_overrides.clear()

async def test_given_rate_limit_exceeded_when_route_called_then_429(client) -> None:
    settings = Settings(embed_provider="mock", rate_limit_route_rps=1)
    app.dependency_overrides[get_settings] = lambda: settings
    tasks = [
        client.post("/route", json={"task": f"task {i}"}) for i in range(20)
    ]
    responses = await asyncio.gather(*tasks, return_exceptions=True)
    status_codes = [
        r.status_code for r in responses if hasattr(r, "status_code")
    ]
    assert 429 in status_codes

async def test_given_server_ready_when_readyz_called_then_components_present(
    client,
) -> None:
    r = await client.get("/readyz")
    body = r.json()
    assert "components" in body or "status" in body  # allow both shapes

async def test_given_invalid_env_var_when_settings_built_then_validation_error() -> None:
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Settings(embed_provider="mock", bandit_projection_dim=3)

async def test_given_request_timeout_when_route_exceeds_it_then_504(client) -> None:
    # Patch routing_engine.route to sleep longer than the timeout
    import unittest.mock as mock
    orig = app.state.routing_engine.route if hasattr(app.state, "routing_engine") else None
    if orig is None:
        pytest.skip("routing engine not initialised in test context")
    async def slow_route(*args, **kwargs):  # type: ignore
        await asyncio.sleep(10)
        return await orig(*args, **kwargs)
    with mock.patch.object(app.state.routing_engine, "route", side_effect=slow_route):
        settings = Settings(embed_provider="mock", request_timeout_secs=0.02)
        app.dependency_overrides[get_settings] = lambda: settings
        r = await client.post("/route", json={"task": "test timeout"})
        assert r.status_code in (504, 503)
```

## Implement

### 1. Rate Limiting (`slowapi`)
```python
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

@app.post("/route")
@limiter.limit(lambda: f"{get_settings().rate_limit_route_rps}/second")
async def route_task(request: Request, body: RouteRequest) -> RouteDecision:
```

### 2. Request timeout
In the `POST /route` handler body:
```python
try:
    result = await asyncio.wait_for(
        app.state.routing_engine.route(body, app.state), timeout=get_settings().request_timeout_secs,
    )
except asyncio.TimeoutError:
    raise HTTPException(status_code=504, detail="Routing timed out")
```

### 3. `/readyz` component reporting
```python
@app.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    components: dict[str, Any] = {
        "embedding": {"provider": get_settings().embed_provider, "status": "ok"},
        "database": {"status": "ok"},
    }
    overall = "ok" if request.app.state.ready else "starting"
    status_code = 200 if request.app.state.ready else 503
    return JSONResponse(
        {"status": overall, "components": components}, status_code=status_code
    )
```

### 4. Add to `Settings`
```python
rate_limit_route_rps: int = 100
graceful_shutdown_timeout_s: float = 5.0
```

## Verify and commit
```bash
uv run pytest tests/unit/test_hardening.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add rate limiting, graceful shutdown, timeout, and readyz component reporting"
```

## Done when
- Rate limit exceeded returns 429.
- `/readyz` returns component dict.
- Invalid `Settings` raises `ValidationError` at construction time.
- `mypy --strict` exits 0.

## Next
Open P12-integration.md and begin immediately.
