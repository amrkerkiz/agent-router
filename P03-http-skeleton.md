# P03 - HTTP Skeleton + Prometheus Metrics

**Commit message:** `feat: add FastAPI skeleton with all endpoints stubbed and Prometheus metrics`

---

## Recovery check
Read `PROGRESS.md`. If Active Phase is P03, check your todo tool and continue from the first unchecked item.

## Todos - create these before writing any code
- [ ] Write `tests/unit/test_main.py` - run, confirm tests FAIL
- [ ] Write `tests/unit/test_metrics.py` - run, confirm tests FAIL
- [ ] Implement `agent_router/metrics.py` (7 Prometheus metrics as module-level singletons)
- [ ] Implement `agent_router/main.py` (Lifespan, middleware, server-owned shutdown coordination hooks, 9 routes)
- [ ] `/healthz` returns 200; `/readyz` returns JSON; `/metrics` returns Prometheus text
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → P03 [x], Active Phase → P04
- [ ] Commit

## What you are building
A running FastAPI server with:
- All 9 endpoints registered (some stubbed with `501`)
- Request-ID middleware injecting `X-Request-ID`
- Lifespan handler (`app.state.ready`)
- Override-aware settings resolved into `app.state.settings` during lifespan startup
- Shutdown coordination handled through lifespan/server hooks owned by the ASGI server
- Prometheus metrics module imported at startup

## Write tests first

### `tests/unit/test_main.py`

```python
import pytest
from pathlib import Path
from asgi_lifespan import LifespanManager
from httpx import AsyncClient, ASGITransport

from agent_router.main import app
from agent_router.config import get_settings, Settings


@pytest.fixture
async def client(tmp_db_path: Path):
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


async def test_given_server_running_when_health_called_then_200(client) -> None:
    r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "alive"


async def test_given_server_running_when_ready_called_then_responds(client) -> None:
    r = await client.get("/readyz")
    assert r.status_code in (200, 503)
    assert "status" in r.json()


async def test_given_valid_body_when_post_route_called_then_not_422(client) -> None:
    r = await client.post("/route", json={"task": "write a function"})
    assert r.status_code in (200, 501)


async def test_given_missing_task_when_post_route_called_then_422(client) -> None:
    r = await client.post("/route", json={})
    assert r.status_code == 422


async def test_given_task_over_limit_when_post_route_called_then_422(client) -> None:
    r = await client.post("/route", json={"task": "x" * 8193})
    assert r.status_code == 422


async def test_given_server_running_when_metrics_called_then_prometheus_text(
    client,
) -> None:
    r = await client.get("/metrics")
    assert r.status_code == 200
    assert b"agent_router_requests_total" in r.content


async def test_given_request_when_response_received_then_request_id_header_present(
    client,
) -> None:
    r = await client.get("/healthz")
    assert "x-request-id" in r.headers


async def test_given_get_agents_when_called_then_returns_list(client) -> None:
    r = await client.get("/agents")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


async def test_given_get_rules_when_called_then_returns_list(client) -> None:
    r = await client.get("/agents/rules")
    assert r.status_code == 200
    assert isinstance(r.json(), list)
```

### `tests/unit/test_metrics.py`

```python
import agent_router.main  # noqa: F401  # ensures metrics registration side effects run
from prometheus_client import REGISTRY


def test_all_required_metrics_are_registered() -> None:
    metric_names = {m.name for m in REGISTRY.collect()}
    required = {
        "agent_router_requests_total",
        "agent_router_request_latency_ms",
        "agent_router_cache_hits_total",
        "agent_router_embed_latency_ms",
        "agent_router_routings_total",
        "agent_router_bandit_updates_total",
        "agent_router_feedback_queue_depth",
    }
    assert required.issubset(metric_names)
```

## Implement

### `agent_router/metrics.py`
Define all 7 metrics as module-level singletons:

```python
from prometheus_client import Counter, Gauge, Histogram

requests_total = Counter(
    "agent_router_requests_total",
    "Total HTTP requests",
    ["method", "endpoint", "status"],
)
request_latency_ms = Histogram(
    "agent_router_request_latency_ms",
    "HTTP request latency in milliseconds",
    buckets=[1, 5, 10, 25, 50, 100, 250, 500, 1000, 5000],
)
cache_hits_total = Counter(
    "agent_router_cache_hits_total",
    "Embedding cache hits",
)
embed_latency_ms = Histogram(
    "agent_router_embed_latency_ms",
    "Embedding inference latency in ms",
    buckets=[1, 5, 10, 25, 50, 100, 250, 500],
)
routings_total = Counter(
    "agent_router_routings_total",
    "Routing decisions made",
    ["strategy", "agent_id"],
)
bandit_updates_total = Counter(
    "agent_router_bandit_updates_total",
    "LinUCB bandit weight updates applied",
)
feedback_queue_depth = Gauge(
    "agent_router_feedback_queue_depth",
    "Number of feedback items pending processing",
)
```

### `agent_router/main.py`
1. Import `metrics` at the top (ensures Prometheus registration at startup)
2. Expose an application factory and keep `app = create_app()` at module scope.
3. Lifespan:
```python
def _resolve_settings(app: FastAPI) -> Settings:
    provider = app.dependency_overrides.get(get_settings, get_settings)
    return provider()

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    app.state.ready = False
    app.state.shutting_down = False
    app.state.inflight_requests = 0
    app.state.settings = _resolve_settings(app)
    # startup work (logging, later: db init, embedder warmup)
    app.state.ready = True
    yield
    app.state.ready = False
```

4. `create_app()` should build the FastAPI instance, register middleware/routes,
   and return it. Keep:
```python
app = create_app()
```

5. Shutdown coordination:
```python
# Do not register signal.signal(...) in application code.
# Let Uvicorn/Gunicorn own SIGTERM delivery and call your application
# shutdown hook from lifespan/shutdown handling instead.
```

6. Request-ID middleware (add `uuid4` to every response as `X-Request-ID`)
7. All 9 routes (stub `POST /route`, `POST /feedback`, `PUT /agents/{id}`, `PUT /agents/rules` with `501` until later phases wire them)
8. Mount Prometheus:
```python
app.mount("/metrics", make_asgi_app())
```

## Verify and commit

```bash
uv run pytest tests/unit/test_main.py tests/unit/test_metrics.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add FastAPI skeleton with all endpoints stubbed and Prometheus metrics"
```

## Done when
- All 9 `test_main` tests pass.
- `test_all_required_metrics_are_registered` passes.
- `GET /metrics` returns Prometheus text with `agent_router_requests_total`.

## Next
The shared base is ready. Fan out into the concurrent streams:

- Stream 2: open **P04-embeddings.md** and continue with `P06`, then `P08`.
- Stream 3: open **P05-rules.md** and continue with `P07`.
- Hold Stream 1 until Streams 2 and 3 are merged into an integration branch.
