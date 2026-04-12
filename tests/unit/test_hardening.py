"""Tests for production hardening features."""

import asyncio
import unittest.mock as mock
from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from agent_router.config import Settings, get_settings
from agent_router.main import app


@pytest.fixture
async def client(tmp_db_path: Path) -> AsyncClient:
    s = Settings(embed_provider="mock", db_path=tmp_db_path)
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with (
            LifespanManager(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
        ):
            yield c
    finally:
        app.dependency_overrides.clear()


async def test_given_rate_limit_exceeded_when_route_called_then_429(
    client: AsyncClient,
) -> None:
    settings = Settings(embed_provider="mock", rate_limit_route_rps=1)
    app.dependency_overrides[get_settings] = lambda: settings
    app.state.settings = settings  # lifespan already resolved startup settings
    tasks = [client.post("/route", json={"task": f"task {i}"}) for i in range(20)]
    responses = await asyncio.gather(*tasks, return_exceptions=True)
    status_codes = [r.status_code for r in responses if hasattr(r, "status_code")]
    assert 429 in status_codes


async def test_given_server_ready_when_readyz_called_then_components_present(
    client: AsyncClient,
) -> None:
    r = await client.get("/readyz")
    body = r.json()
    assert body["status"] in {"ok", "starting"}
    assert "components" in body
    assert "embedding" in body["components"]
    assert "database" in body["components"]
    assert "cache" in body["components"]


async def test_given_database_check_fails_when_readyz_called_then_503(
    client: AsyncClient,
) -> None:
    with (
        mock.patch(
            "agent_router.main._database_component_status",
            return_value={"backend": "sqlite+aiosqlite", "status": "error"},
        ),
        mock.patch(
            "agent_router.main._cache_component_status",
            return_value={"backend": "mem", "status": "ok"},
        ),
    ):
        app.state.ready = True
        r = await client.get("/readyz")
    assert r.status_code == 503
    assert r.json()["status"] == "error"
    assert r.json()["components"]["database"]["status"] == "error"


async def test_given_allowed_cors_origin_when_preflight_then_cors_headers_returned(
    client: AsyncClient,
    tmp_db_path: Path,
) -> None:
    settings = Settings(
        embed_provider="mock",
        db_path=tmp_db_path,
        cors_allow_origins="http://localhost:8080",
    )
    app.state.settings = settings

    response = await client.options(
        "/route",
        headers={
            "Origin": "http://localhost:8080",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 204
    assert response.headers["access-control-allow-origin"] == "http://localhost:8080"
    assert "POST" in response.headers["access-control-allow-methods"]
    assert "x-request-id" in response.headers

    metrics_response = await client.get("/metrics")
    assert (
        'agent_router_requests_total{method="OPTIONS",route="/route",status="204"}'
        in metrics_response.text
    )


async def test_given_disallowed_cors_origin_when_preflight_then_no_cors_headers(
    client: AsyncClient,
    tmp_db_path: Path,
) -> None:
    settings = Settings(
        embed_provider="mock",
        db_path=tmp_db_path,
        cors_allow_origins="http://localhost:8080",
    )
    app.state.settings = settings

    response = await client.options(
        "/route",
        headers={
            "Origin": "http://evil.localhost",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 204
    assert "access-control-allow-origin" not in response.headers
    assert "x-request-id" in response.headers


async def test_given_invalid_env_var_when_settings_built_then_validation_error() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(embed_provider="mock", bandit_projection_dim=3)


async def test_given_request_timeout_when_route_exceeds_it_then_504(
    client: AsyncClient,
    tmp_db_path: Path,
) -> None:
    # Patch routing_engine.route to sleep longer than the timeout
    orig = app.state.routing_engine.route if hasattr(app.state, "routing_engine") else None
    if orig is None:
        pytest.skip("routing engine not initialised in test context")

    async def slow_route(*args: object, **kwargs: object) -> object:
        await asyncio.sleep(10)
        return await orig(*args, **kwargs)

    with mock.patch.object(app.state.routing_engine, "route", side_effect=slow_route):
        settings = Settings(embed_provider="mock", request_timeout_secs=0.02, db_path=tmp_db_path)
        app.dependency_overrides[get_settings] = lambda: settings
        app.state.settings = settings  # lifespan already resolved startup settings
        r = await client.post("/route", json={"task": "test timeout"})
        assert r.status_code in (504, 503)


async def test_given_shutdown_hook_called_then_ready_false(client: AsyncClient) -> None:
    from agent_router.main import begin_graceful_shutdown

    app.state.ready = True
    await begin_graceful_shutdown(app)
    assert app.state.ready is False
    assert app.state.shutting_down is True
