"""Tests for the feedback API endpoint."""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiosqlite
import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from agent_router.config import Settings, get_settings
from agent_router.main import app


@pytest.fixture
async def feedback_client(tmp_db_path: Path) -> AsyncGenerator[AsyncClient, None]:
    s = Settings(embed_provider="mock", db_path=tmp_db_path)
    app.dependency_overrides[get_settings] = lambda: s
    try:
        async with (
            LifespanManager(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
        ):
            await c.put(
                "/agents/coder",
                json={
                    "name": "Coder",
                    "description": "Writes code",
                    "tags": [],
                    "anchor_phrases": ["write code"],
                },
            )
            yield c
    finally:
        app.dependency_overrides.clear()


async def test_given_unknown_request_id_when_feedback_submitted_then_404(
    feedback_client: AsyncClient,
) -> None:
    r = await feedback_client.post(
        "/feedback",
        json={"request_id": "does-not-exist", "agent_id": "coder", "outcome": "success"},
    )
    assert r.status_code == 404


async def test_given_valid_request_id_when_feedback_submitted_then_accepted(
    feedback_client: AsyncClient,
) -> None:
    route_r = await feedback_client.post("/route", json={"task": "write a test"})
    request_id = route_r.json()["request_id"]
    r = await feedback_client.post(
        "/feedback",
        json={"request_id": request_id, "agent_id": "coder", "outcome": "success"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["accepted"] is True
    assert body["queued_for_processing"] is True


async def test_given_duplicate_feedback_when_submitted_twice_then_idempotent(
    feedback_client: AsyncClient,
) -> None:
    route_r = await feedback_client.post("/route", json={"task": "idempotency test"})
    request_id = route_r.json()["request_id"]
    payload = {"request_id": request_id, "agent_id": "coder", "outcome": "success"}
    await feedback_client.post("/feedback", json=payload)
    r2 = await feedback_client.post("/feedback", json=payload)
    assert r2.status_code == 200
    assert r2.json()["queued_for_processing"] is False


async def test_given_stale_routing_log_when_feedback_submitted_then_410(
    feedback_client: AsyncClient, tmp_db_path: Path
) -> None:
    route_r = await feedback_client.post("/route", json={"task": "old task"})
    request_id = route_r.json()["request_id"]
    old_ts = (datetime.now(UTC) - timedelta(hours=25)).isoformat()
    async with aiosqlite.connect(tmp_db_path) as conn:
        await conn.execute(
            "UPDATE routing_log SET created_at = ? WHERE request_id = ?",
            (old_ts, request_id),
        )
        await conn.commit()
    r = await feedback_client.post(
        "/feedback",
        json={"request_id": request_id, "agent_id": "coder", "outcome": "success"},
    )
    assert r.status_code == 410


async def test_given_quality_score_when_feedback_submitted_then_value_persisted(
    feedback_client: AsyncClient,
    tmp_db_path: Path,
) -> None:
    route_r = await feedback_client.post("/route", json={"task": "quality feedback task"})
    request_id = route_r.json()["request_id"]
    r = await feedback_client.post(
        "/feedback",
        json={
            "request_id": request_id,
            "agent_id": "coder",
            "outcome": "success",
            "quality_score": 0.8,
        },
    )
    assert r.status_code == 200
    async with (
        aiosqlite.connect(tmp_db_path) as conn,
        conn.execute(
            "SELECT quality_score FROM feedback WHERE request_id = ?",
            (request_id,),
        ) as cur,
    ):
        row = await cur.fetchone()
        assert row is not None
        assert row[0] == pytest.approx(0.8)
