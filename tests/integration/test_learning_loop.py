"""Integration test: validates the full route → feedback → learning cycle.

Given two agents (agent-a: positive history, agent-b: negative history),
When /route is called for the same task class,
Then agent-a should rank above agent-b in >80% of trials.
Covers: AC3, AC4, AC8.
"""

import asyncio
from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from agent_router.config import Settings, get_settings
from agent_router.main import app, create_app


@pytest.fixture
async def learning_client(tmp_db_path: Path) -> AsyncClient:
    s = Settings(
        embed_provider="mock",
        db_path=tmp_db_path,
        bandit_update_interval_s=0.05,
        bandit_update_batch_size=100,
        route_cache_ttl_s=0,
    )
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with (
            LifespanManager(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
        ):
            yield c
    finally:
        app.dependency_overrides.clear()


async def test_given_positive_history_for_a_and_negative_for_b_then_a_wins(
    learning_client: AsyncClient,
) -> None:
    """AC3: After feedback, preferred agent wins >80% of routing trials."""
    c = learning_client

    await c.put(
        "/agents/agent-a",
        json={
            "name": "Agent A",
            "description": "Preferred agent",
            "tags": [],
            "anchor_phrases": ["code review task"],
        },
    )
    await c.put(
        "/agents/agent-b",
        json={
            "name": "Agent B",
            "description": "Disfavoured agent",
            "tags": [],
            "anchor_phrases": ["code review task"],
        },
    )

    # Use the same task text for training and testing so the bandit learns
    # the reward signal for exactly the query vector used at eval time.
    for _i in range(12):
        r_a = await c.post("/route", json={"task": "code review task"})
        await c.post(
            "/feedback",
            json={
                "request_id": r_a.json()["request_id"],
                "agent_id": "agent-a",
                "outcome": "success",
                "latency_ms": 200.0,
            },
        )
        r_b = await c.post("/route", json={"task": "code review task"})
        await c.post(
            "/feedback",
            json={
                "request_id": r_b.json()["request_id"],
                "agent_id": "agent-b",
                "outcome": "failure",
            },
        )

    await asyncio.sleep(0.3)

    wins = 0
    for _i in range(10):
        r = await c.post("/route", json={"task": "code review task"})
        if r.json()["primary"]["agent_id"] == "agent-a":
            wins += 1
    assert wins >= 8, f"Expected agent-a to win >=8/10 trials, got {wins}/10"


async def test_given_duplicate_feedback_when_submitted_twice_then_not_queued_again(
    learning_client: AsyncClient,
) -> None:
    """AC4: Duplicate feedback is idempotent – bandit not updated twice."""
    c = learning_client
    await c.put(
        "/agents/agent-c",
        json={
            "name": "C",
            "description": "Test agent",
            "tags": [],
            "anchor_phrases": ["unique task"],
        },
    )
    r = await c.post("/route", json={"task": "unique task for idempotency"})
    request_id = r.json()["request_id"]
    payload = {"request_id": request_id, "agent_id": "agent-c", "outcome": "success"}
    r1 = await c.post("/feedback", json=payload)
    r2 = await c.post("/feedback", json=payload)
    assert r1.json()["queued_for_processing"] is True
    assert r2.json()["queued_for_processing"] is False


async def test_given_feedback_with_cache_ttl_when_processed_then_route_cache_invalidates(
    tmp_db_path: Path,
) -> None:
    s = Settings(
        embed_provider="mock",
        db_path=tmp_db_path,
        bandit_update_interval_s=0.05,
        bandit_update_batch_size=100,
        route_cache_ttl_s=3600,
    )
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with (
            LifespanManager(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
        ):
            for agent_id in ["cache-a", "cache-b"]:
                await c.put(
                    f"/agents/{agent_id}",
                    json={
                        "name": agent_id,
                        "description": agent_id,
                        "tags": [],
                        "anchor_phrases": ["cache learning task"],
                    },
                )

            first = await c.post("/route", json={"task": "cache learning task"})
            second = await c.post("/route", json={"task": "cache learning task"})
            assert second.json()["cache_hit"] is True

            await c.post(
                "/feedback",
                json={
                    "request_id": first.json()["request_id"],
                    "agent_id": "cache-b",
                    "outcome": "success",
                },
            )
            await asyncio.sleep(0.2)

            after_feedback = await c.post("/route", json={"task": "cache learning task"})
    finally:
        app.dependency_overrides.clear()

    assert after_feedback.status_code == 200
    assert after_feedback.json()["cache_hit"] is False


async def test_given_bandit_state_persisted_when_reloaded_then_learning_preserved(
    tmp_db_path: Path,
) -> None:
    """AC8: Restarting preserves bandit weights."""
    s = Settings(
        embed_provider="mock",
        db_path=tmp_db_path,
        bandit_update_interval_s=0.05,
        route_cache_ttl_s=0,
    )
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with (
            LifespanManager(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
        ):
            await c.put(
                "/agents/persist-a",
                json={
                    "name": "A",
                    "description": "",
                    "tags": [],
                    "anchor_phrases": ["persistence test"],
                },
            )
            for i in range(5):
                r = await c.post("/route", json={"task": f"persistence task {i}"})
                await c.post(
                    "/feedback",
                    json={
                        "request_id": r.json()["request_id"],
                        "agent_id": "persist-a",
                        "outcome": "success",
                    },
                )
            await asyncio.sleep(0.3)
            r_before = await c.post("/route", json={"task": "persistence test"})
            score_before = r_before.json()["primary"]["confidence"]
    finally:
        app.dependency_overrides.clear()

    fresh_app = create_app()
    fresh_app.dependency_overrides[get_settings] = lambda: Settings(
        embed_provider="mock",
        db_path=tmp_db_path,
        bandit_update_interval_s=0.05,
        bandit_update_batch_size=100,
        route_cache_ttl_s=0,
    )
    try:
        async with (
            LifespanManager(fresh_app),
            AsyncClient(transport=ASGITransport(app=fresh_app), base_url="http://test") as c2,
        ):
            r_after = await c2.post("/route", json={"task": "persistence test"})
            score_after = r_after.json()["primary"]["confidence"]
    finally:
        fresh_app.dependency_overrides.clear()

    assert abs(score_before - score_after) < 0.15, (
        f"Scores diverged after restart: before={score_before:.3f} after={score_after:.3f}"
    )


async def test_given_higher_quality_feedback_when_processed_then_agent_score_improves_more(
    tmp_db_path: Path,
) -> None:
    s = Settings(
        embed_provider="mock",
        db_path=tmp_db_path,
        bandit_update_interval_s=0.05,
        bandit_update_batch_size=100,
        route_cache_ttl_s=0,
    )
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with (
            LifespanManager(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
        ):
            for agent_id in ["quality-high", "quality-low"]:
                await c.put(
                    f"/agents/{agent_id}",
                    json={
                        "name": agent_id,
                        "description": agent_id,
                        "tags": [],
                        "anchor_phrases": ["quality test task"],
                    },
                )
            for agent_id, quality_score in [("quality-high", 1.0), ("quality-low", 0.0)]:
                route_r = await c.post("/route", json={"task": "quality test task"})
                await c.post(
                    "/feedback",
                    json={
                        "request_id": route_r.json()["request_id"],
                        "agent_id": agent_id,
                        "outcome": "success",
                        "quality_score": quality_score,
                    },
                )
            await asyncio.sleep(0.3)
            result = await c.post("/route", json={"task": "quality test task"})
    finally:
        app.dependency_overrides.clear()

    assert result.status_code == 200
    assert result.json()["primary"]["agent_id"] == "quality-high"
