"""Tests for agent and rule CRUD endpoints."""

from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from agent_router.config import Settings, get_settings
from agent_router.db import get_db_conn
from agent_router.main import app


@pytest.fixture
async def test_client(tmp_db_path: Path) -> AsyncGenerator[AsyncClient, None]:
    settings = Settings(embed_provider="mock", db_path=tmp_db_path)
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        async with (
            LifespanManager(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
        ):
            yield c
    finally:
        app.dependency_overrides.clear()


async def test_given_no_agents_when_get_agents_called_then_empty_list(
    test_client: AsyncClient,
) -> None:
    r = await test_client.get("/agents")
    assert r.status_code == 200
    assert r.json() == []


async def test_given_agent_upserted_when_get_agents_called_then_agent_returned(
    test_client: AsyncClient,
) -> None:
    agent = {
        "name": "coder",
        "description": "Writes and refactors code",
        "tags": ["code", "impl"],
        "anchor_phrases": ["implement feature", "write function"],
    }
    r = await test_client.put("/agents/coder", json=agent)
    assert r.status_code in (200, 201)
    r2 = await test_client.get("/agents")
    names = [a["name"] for a in r2.json()]
    assert "coder" in names


async def test_given_agent_upserted_twice_when_get_agents_called_then_one_record(
    test_client: AsyncClient,
) -> None:
    agent = {
        "name": "tester",
        "description": "writes tests",
        "tags": [],
        "anchor_phrases": ["write tests"],
    }
    await test_client.put("/agents/tester", json=agent)
    await test_client.put("/agents/tester", json=agent)
    r = await test_client.get("/agents")
    count = sum(1 for a in r.json() if a["name"] == "tester")
    assert count == 1


async def test_given_agent_deleted_when_get_agent_called_then_404(
    test_client: AsyncClient,
) -> None:
    agent = {
        "name": "temp",
        "description": "temporary agent",
        "tags": [],
        "anchor_phrases": ["temporary task"],
    }
    await test_client.put("/agents/temp", json=agent)
    deleted = await test_client.delete("/agents/temp")
    assert deleted.status_code == 200
    r = await test_client.get("/agents/temp")
    assert r.status_code == 404


async def test_given_rules_when_put_and_get_then_rules_persisted(
    test_client: AsyncClient,
) -> None:
    await test_client.put(
        "/agents/sec",
        json={
            "name": "Security",
            "description": "Security review agent",
            "tags": ["security"],
            "anchor_phrases": ["security review"],
        },
    )
    rules = {
        "rule_type": "keyword_match",
        "effect": "exclusive",
        "agent_id": "sec",
        "pattern": "security",
        "priority": 1,
    }
    r = await test_client.put("/agents/rules", json=rules)
    assert r.status_code == 200
    r2 = await test_client.get("/agents/rules")
    assert len(r2.json()) == 1


async def test_given_invalid_regex_in_rules_when_put_then_422_and_old_rules_preserved(
    test_client: AsyncClient,
) -> None:
    for agent_id in ["a", "b"]:
        await test_client.put(
            f"/agents/{agent_id}",
            json={
                "name": agent_id,
                "description": f"{agent_id} agent",
                "tags": [],
                "anchor_phrases": [agent_id],
            },
        )
    good = {
        "rule_type": "keyword_match",
        "effect": "exclusive",
        "agent_id": "a",
        "pattern": "good",
        "priority": 1,
    }
    await test_client.put("/agents/rules", json=good)
    bad = {
        "rule_type": "regex_match",
        "effect": "exclusive",
        "agent_id": "b",
        "pattern": "[invalid",
        "priority": 2,
    }
    r = await test_client.put("/agents/rules", json=bad)
    assert r.status_code == 422
    r2 = await test_client.get("/agents/rules")
    assert len(r2.json()) == 1
    # good rule preserved


async def test_given_rule_for_unknown_agent_when_put_then_404(
    test_client: AsyncClient,
) -> None:
    r = await test_client.put(
        "/agents/rules",
        json={
            "rule_type": "keyword_match",
            "effect": "exclusive",
            "agent_id": "missing",
            "pattern": "security",
            "priority": 1,
        },
    )
    assert r.status_code == 404


async def test_given_keyword_rule_without_pattern_when_put_then_422(
    test_client: AsyncClient,
) -> None:
    await test_client.put(
        "/agents/coder",
        json={
            "name": "Coder",
            "description": "Writes code",
            "tags": [],
            "anchor_phrases": ["write code"],
        },
    )
    r = await test_client.put(
        "/agents/rules",
        json={
            "rule_type": "keyword_match",
            "effect": "exclusive",
            "agent_id": "coder",
            "priority": 1,
        },
    )
    assert r.status_code == 422


async def test_given_always_prepend_rule_when_put_then_422(
    test_client: AsyncClient,
) -> None:
    await test_client.put(
        "/agents/coder",
        json={
            "name": "Coder",
            "description": "Writes code",
            "tags": [],
            "anchor_phrases": ["write code"],
        },
    )
    r = await test_client.put(
        "/agents/rules",
        json={
            "rule_type": "always",
            "effect": "prepend",
            "agent_id": "coder",
            "priority": 1,
        },
    )
    assert r.status_code == 422


async def test_given_legacy_always_prepend_rule_when_get_rules_then_rule_is_hidden(
    test_client: AsyncClient,
) -> None:
    settings = app.state.settings
    async with get_db_conn(settings) as conn:
        await conn.execute(
            """INSERT INTO agents (id, name, description, tags, anchor_phrases, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("coder", "Coder", "Writes code", "[]", '["write code"]', "2026-04-12T00:00:00+00:00"),
        )
        await conn.execute(
            """INSERT INTO rule_set (id, name, rule_type, pattern, agent_ids, priority, effect)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                "legacy-always-prepend",
                "legacy fallback",
                "always",
                "",
                '["coder"]',
                99,
                "prepend",
            ),
        )
        await conn.commit()

    r = await test_client.get("/agents/rules")
    assert r.status_code == 200
    assert r.json() == []
