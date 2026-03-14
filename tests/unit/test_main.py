from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from agent_router.config import Settings, get_settings
from agent_router.main import app


@pytest.fixture
async def client(tmp_db_path: Path) -> AsyncGenerator[AsyncClient, None]:
    settings = Settings(embed_provider="mock", db_path=tmp_db_path)
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        async with (
            LifespanManager(app),
            AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
            ) as async_client,
        ):
            yield async_client
    finally:
        app.dependency_overrides.clear()


async def test_given_server_running_when_health_called_then_200(
    client: AsyncClient,
) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "alive"


async def test_given_server_running_when_ready_called_then_responds(
    client: AsyncClient,
) -> None:
    response = await client.get("/readyz")
    assert response.status_code in (200, 503)
    assert "status" in response.json()


async def test_given_valid_body_when_post_route_called_then_not_422(
    client: AsyncClient,
) -> None:
    response = await client.post("/route", json={"task": "write a function"})
    assert response.status_code in (200, 501)


async def test_given_missing_task_when_post_route_called_then_422(
    client: AsyncClient,
) -> None:
    response = await client.post("/route", json={})
    assert response.status_code == 422


async def test_given_task_over_limit_when_post_route_called_then_422(
    client: AsyncClient,
) -> None:
    response = await client.post("/route", json={"task": "x" * 8193})
    assert response.status_code == 422


async def test_given_server_running_when_metrics_called_then_prometheus_text(
    client: AsyncClient,
) -> None:
    await client.get("/healthz")
    await client.get("/metrics")
    response = await client.get("/metrics")
    assert response.status_code == 200
    assert b"agent_router_requests_total" in response.content
    assert b'route="/metrics"' in response.content


async def test_given_dynamic_route_when_metrics_scraped_then_route_label_is_normalized(
    client: AsyncClient,
) -> None:
    await client.put(
        "/agents/example-agent",
        json={
            "name": "Example",
            "description": "Example agent",
            "tags": [],
            "anchor_phrases": ["example"],
        },
    )
    response = await client.get("/agents/example-agent")
    assert response.status_code == 200
    await client.get("/metrics")
    metrics_response = await client.get("/metrics")
    assert b'route="/agents/{agent_id}"' in metrics_response.content
    assert b'route="/agents/example-agent"' not in metrics_response.content


async def test_given_requests_complete_when_metrics_scraped_then_inflight_returns_to_zero(
    client: AsyncClient,
) -> None:
    await client.get("/healthz")
    response = await client.get("/metrics")
    assert b"agent_router_inflight_requests 0.0" in response.content


async def test_given_request_when_response_received_then_request_id_header_present(
    client: AsyncClient,
) -> None:
    response = await client.get("/healthz")
    assert "x-request-id" in response.headers


async def test_given_get_agents_when_called_then_returns_list(
    client: AsyncClient,
) -> None:
    response = await client.get("/agents")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


async def test_given_get_rules_when_called_then_returns_list(
    client: AsyncClient,
) -> None:
    response = await client.get("/agents/rules")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


async def test_given_dashboard_summary_when_called_then_returns_frontend_friendly_payload(
    client: AsyncClient,
) -> None:
    await client.put(
        "/agents/example-agent",
        json={
            "name": "Example",
            "description": "Example agent",
            "tags": [],
            "anchor_phrases": ["example"],
        },
    )
    await client.post("/route", json={"task": "Explain the tradeoffs and recommend a plan."})
    response = await client.get("/dashboard/summary")
    assert response.status_code == 200
    body = response.json()
    assert body["liveness_status"] == "alive"
    assert "throughput" in body
    assert "cache" in body


async def test_given_recent_routes_when_dashboard_activity_called_then_returns_items(
    client: AsyncClient,
) -> None:
    await client.put(
        "/agents/example-agent",
        json={
            "name": "Example",
            "description": "Example agent",
            "tags": [],
            "anchor_phrases": ["example"],
        },
    )
    await client.post("/route", json={"task": "Debug server.py and add a test."})
    response = await client.get("/dashboard/activity?limit=5")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] >= 1
    assert "assigned_model" in body["items"][0]


async def test_given_scaling_artifacts_when_dashboard_scaling_called_then_returns_items(
    client: AsyncClient,
) -> None:
    response = await client.get("/dashboard/scaling")
    assert response.status_code == 200
    body = response.json()
    assert "items" in body
    assert len(body["items"]) >= 1
