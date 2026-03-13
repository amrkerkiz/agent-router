"""Tests for the full /route pipeline."""

import asyncio
from collections.abc import AsyncGenerator
from pathlib import Path

import aiosqlite
import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from agent_router.config import Settings, get_settings
from agent_router.main import app


@pytest.fixture
async def routed_client(tmp_db_path: Path) -> AsyncGenerator[AsyncClient, None]:
    s = Settings(embed_provider="mock", db_path=tmp_db_path)
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with (
            LifespanManager(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
        ):
            for agent_id, name, anchor in [
                ("coder", "Coder", "implement feature"),
                ("tester", "Tester", "write unit tests"),
                ("reviewer", "Reviewer", "review pull request"),
            ]:
                await c.put(
                    f"/agents/{agent_id}",
                    json={
                        "name": name,
                        "description": f"{name} agent",
                        "tags": [],
                        "anchor_phrases": [anchor],
                    },
                )
            yield c
    finally:
        app.dependency_overrides.clear()


async def test_given_agents_registered_when_route_called_then_returns_decision(
    routed_client: AsyncClient,
) -> None:
    r = await routed_client.post("/route", json={"task": "write a function"})
    assert r.status_code == 200
    body = r.json()
    assert "request_id" in body
    assert "primary" in body
    assert "alternatives" in body
    assert "routing_strategy" in body


async def test_given_same_task_repeated_when_routed_then_second_is_cache_hit(
    routed_client: AsyncClient,
) -> None:
    payload = {"task": "implement feature X"}
    await routed_client.post("/route", json=payload)
    r2 = await routed_client.post("/route", json=payload)
    assert r2.status_code == 200
    assert r2.json()["cache_hit"] is True
    assert r2.json()["routing_strategy"] == "cache_hit"


async def test_given_dry_run_when_routed_then_no_db_record(
    routed_client: AsyncClient, tmp_db_path: Path
) -> None:
    r = await routed_client.post(
        "/route", json={"task": "dry run task", "options": {"dry_run": True}}
    )
    assert r.status_code == 200
    async with (
        aiosqlite.connect(tmp_db_path) as conn,
        conn.execute("SELECT COUNT(*) FROM routing_log") as cur,
    ):
        row = await cur.fetchone()
        assert row is not None and row[0] == 0


async def test_given_exclusive_rule_when_routed_then_strategy_is_rule_exclusive(
    routed_client: AsyncClient,
) -> None:
    await routed_client.put(
        "/agents/rules",
        json={
            "rule_type": "keyword_match",
            "effect": "exclusive",
            "agent_id": "coder",
            "pattern": "magic keyword",
            "priority": 1,
        },
    )
    r = await routed_client.post("/route", json={"task": "use the magic keyword here"})
    assert r.status_code == 200
    body = r.json()
    assert body["routing_strategy"] == "rule_exclusive"
    assert body["primary"]["agent_id"] == "coder"


async def test_given_prepend_rule_when_routed_then_matching_agent_moves_to_front(
    routed_client: AsyncClient,
) -> None:
    await routed_client.put(
        "/agents/rules",
        json={
            "rule_type": "keyword_match",
            "effect": "prepend",
            "agent_id": "reviewer",
            "pattern": "incident",
            "priority": 1,
        },
    )
    r = await routed_client.post("/route", json={"task": "incident triage for auth service"})
    assert r.status_code == 200
    body = r.json()
    assert body["routing_strategy"] == "rule_prepend"
    assert body["primary"]["agent_id"] == "reviewer"


async def test_given_route_logged_when_persisted_then_alternatives_are_written(
    routed_client: AsyncClient,
    tmp_db_path: Path,
) -> None:
    r = await routed_client.post("/route", json={"task": "write unit tests for auth"})
    request_id = r.json()["request_id"]
    routing_log_id: str | None = None
    for _ in range(20):
        async with (
            aiosqlite.connect(tmp_db_path) as conn,
            conn.execute("SELECT id FROM routing_log WHERE request_id = ?", (request_id,)) as cur,
        ):
            row = await cur.fetchone()
            if row is not None:
                routing_log_id = row[0]
                break
        await asyncio.sleep(0.05)
    assert routing_log_id is not None
    async with (
        aiosqlite.connect(tmp_db_path) as conn,
        conn.execute(
            "SELECT COUNT(*) FROM routing_log_alternatives WHERE routing_log_id = ?",
            (routing_log_id,),
        ) as cur,
    ):
        row = await cur.fetchone()
        assert row is not None and row[0] >= 1


async def test_given_task_over_limit_when_routed_then_422(
    routed_client: AsyncClient,
) -> None:
    r = await routed_client.post("/route", json={"task": "x" * 8193})
    assert r.status_code == 422
