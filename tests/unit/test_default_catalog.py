"""Tests for the optional built-in catalog seed."""

from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from agent_router.config import Settings, get_settings
from agent_router.db import get_db_conn, run_migrations
from agent_router.default_catalog import DEFAULT_AGENTS, DEFAULT_RULES, seed_default_catalog
from agent_router.main import app


@pytest.fixture
async def seeded_client(tmp_db_path: Path) -> AsyncGenerator[AsyncClient, None]:
    settings = Settings(embed_provider="mock", db_path=tmp_db_path, seed_default_catalog=True)
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        async with (
            LifespanManager(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
        ):
            yield c
    finally:
        app.dependency_overrides.clear()


async def test_given_seed_enabled_when_app_starts_then_default_catalog_is_available(
    seeded_client: AsyncClient,
) -> None:
    agents_response = await seeded_client.get("/agents")
    rules_response = await seeded_client.get("/agents/rules")

    assert agents_response.status_code == 200
    assert rules_response.status_code == 200
    assert {agent["agent_id"] for agent in agents_response.json()} == {
        agent.agent_id for agent in DEFAULT_AGENTS
    }
    assert len(rules_response.json()) == len(DEFAULT_RULES)


async def test_given_seeded_catalog_when_route_called_then_default_rules_apply(
    seeded_client: AsyncClient,
) -> None:
    security_response = await seeded_client.post(
        "/route", json={"task": "Review this pull request for security risks."}
    )
    frontend_response = await seeded_client.post(
        "/route", json={"task": "Fix the responsive UI layout."}
    )

    assert security_response.status_code == 200
    assert security_response.json()["routing_strategy"] == "rule_exclusive"
    assert security_response.json()["primary"]["agent_id"] == "security"
    assert frontend_response.status_code == 200
    assert frontend_response.json()["routing_strategy"] == "rule_prepend"
    assert frontend_response.json()["primary"]["agent_id"] == "frontend"


async def test_given_catalog_seed_runs_twice_when_rules_exist_then_duplicates_are_not_created(
    tmp_db_path: Path,
) -> None:
    settings = Settings(embed_provider="mock", db_path=tmp_db_path)
    await run_migrations(settings)

    async with get_db_conn(settings) as conn:
        await seed_default_catalog(conn)
        await seed_default_catalog(conn)
        agent_count = await conn.execute_fetchone("SELECT COUNT(*) FROM agents")
        rule_count = await conn.execute_fetchone("SELECT COUNT(*) FROM rule_set")

    assert agent_count == (len(DEFAULT_AGENTS),)
    assert rule_count == (len(DEFAULT_RULES),)
