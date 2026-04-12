"""Tests for the full /route pipeline."""

import asyncio
import re
from collections.abc import AsyncGenerator
from pathlib import Path

import aiosqlite
import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from agent_router.bandit import LinUCBBandit
from agent_router.config import Settings, get_settings
from agent_router.embed import build_embedder, cache, configure_cache
from agent_router.main import app
from agent_router.router import RouteRequest, RoutingEngine
from agent_router.rules import Rule, RuleEngine
from agent_router.schemas import RouteContext, RuleEffect, RuleType
from agent_router.semantic import SemanticScorer


def _metric_value(body: str, metric_name: str, labels: dict[str, str] | None = None) -> float:
    pattern = rf"^{re.escape(metric_name)}(?:\{{(?P<labels>[^}}]*)\}})?\s+(?P<value>[0-9.eE+-]+)$"
    total = 0.0
    for match in re.finditer(pattern, body, re.MULTILINE):
        if labels is None:
            total += float(match.group("value"))
            continue
        raw_labels = match.group("labels") or ""
        parsed_labels = {}
        for part in raw_labels.split(","):
            if not part:
                continue
            key, _, value = part.partition("=")
            parsed_labels[key] = value.strip('"')
        if all(parsed_labels.get(key) == expected for key, expected in labels.items()):
            total += float(match.group("value"))
    return total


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
    assert body["task_profile"]["family"] == "coding"
    assert "complexity" in body
    assert "model_assignment" in body
    assert "decomposition" in body


async def test_given_same_task_repeated_when_routed_then_second_is_cache_hit(
    routed_client: AsyncClient,
) -> None:
    from agent_router import metrics

    payload = {"task": "implement feature X"}
    before = metrics.route_cache_lookups_total.labels(result="hit")._value.get()
    await routed_client.post("/route", json=payload)
    r2 = await routed_client.post("/route", json=payload)
    after = metrics.route_cache_lookups_total.labels(result="hit")._value.get()
    assert r2.status_code == 200
    assert r2.json()["cache_hit"] is True
    assert r2.json()["routing_strategy"] == "cache_hit"
    assert "model_assignment" in r2.json()
    assert after > before


async def test_given_same_task_repeated_when_metrics_checked_then_route_cache_hit_metric_increments(
    routed_client: AsyncClient,
) -> None:
    before = await routed_client.get("/metrics")
    before_value = _metric_value(before.text, "agent_router_route_cache_hits_total")
    payload = {"task": "implement feature X"}
    await routed_client.post("/route", json=payload)
    await routed_client.post("/route", json=payload)
    after = await routed_client.get("/metrics")
    after_value = _metric_value(after.text, "agent_router_route_cache_hits_total")
    assert after_value == before_value + 1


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


async def test_given_dry_run_when_metrics_checked_then_routing_counter_does_not_increment(
    routed_client: AsyncClient,
) -> None:
    before = await routed_client.get("/metrics")
    before_value = _metric_value(before.text, "agent_router_routings_total")
    response = await routed_client.post(
        "/route", json={"task": "dry run task", "options": {"dry_run": True}}
    )
    assert response.status_code == 200
    after = await routed_client.get("/metrics")
    after_value = _metric_value(after.text, "agent_router_routings_total")
    assert after_value == before_value


async def test_given_cached_task_when_dry_run_then_cache_and_routing_metrics_are_skipped(
    routed_client: AsyncClient,
) -> None:
    payload = {"task": "implement feature X"}
    await routed_client.post("/route", json=payload)
    before = await routed_client.get("/metrics")
    before_value = _metric_value(before.text, "agent_router_routings_total")

    response = await routed_client.post(
        "/route",
        json={"task": payload["task"], "options": {"dry_run": True}},
    )

    after = await routed_client.get("/metrics")
    after_value = _metric_value(after.text, "agent_router_routings_total")
    assert response.status_code == 200
    assert response.json()["cache_hit"] is False
    assert response.json()["routing_strategy"] != "cache_hit"
    assert after_value == before_value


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


async def test_given_successful_route_when_metrics_checked_then_routing_counter_increments_once(
    routed_client: AsyncClient,
) -> None:
    before = await routed_client.get("/metrics")
    before_value = _metric_value(before.text, "agent_router_routings_total")
    response = await routed_client.post("/route", json={"task": "implement feature in Python"})
    assert response.status_code == 200
    after = await routed_client.get("/metrics")
    after_value = _metric_value(after.text, "agent_router_routings_total")
    assert after_value == before_value + 1


async def test_given_exclusive_rule_route_when_metrics_checked_then_counter_increments_once(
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
    before = await routed_client.get("/metrics")
    before_value = _metric_value(before.text, "agent_router_routings_total")
    response = await routed_client.post("/route", json={"task": "use the magic keyword here"})
    assert response.status_code == 200
    after = await routed_client.get("/metrics")
    after_value = _metric_value(after.text, "agent_router_routings_total")
    assert after_value == before_value + 1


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


async def test_given_rule_for_unknown_agent_when_put_then_404(
    routed_client: AsyncClient,
) -> None:
    response = await routed_client.put(
        "/agents/rules",
        json={
            "rule_type": "keyword_match",
            "effect": "exclusive",
            "agent_id": "missing-agent",
            "pattern": "magic keyword",
            "priority": 1,
        },
    )

    assert response.status_code == 404
    assert "does not exist" in response.json()["detail"]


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


async def test_given_route_logged_when_persisted_then_hybrid_metadata_is_written(
    routed_client: AsyncClient,
    tmp_db_path: Path,
) -> None:
    response = await routed_client.post(
        "/route",
        json={"task": "Analyze the API schema, compare options, and recommend a migration plan."},
    )
    request_id = response.json()["request_id"]
    row: tuple[object, ...] | None = None
    for _ in range(20):
        async with (
            aiosqlite.connect(tmp_db_path) as conn,
            conn.execute(
                "SELECT complexity_score, complexity_tier, task_family, assigned_model, "
                "assigned_provider, assigned_reasoning_level "
                "FROM routing_log WHERE request_id = ?",
                (request_id,),
            ) as cur,
        ):
            row = await cur.fetchone()
        if row is not None:
            break
        await asyncio.sleep(0.05)
    assert row is not None
    assert row[0] is not None
    assert row[1] in {"standard", "complex", "expert"}
    assert row[2] == "reasoning"
    assert row[3] == "gpt-5.4"
    assert row[4] == "openai"


async def test_given_task_over_limit_when_routed_then_422(
    routed_client: AsyncClient,
) -> None:
    r = await routed_client.post("/route", json={"task": "x" * 8193})
    assert r.status_code == 422


async def test_shared_cache_namespace_prevents_cross_instance_stale_route_hits() -> None:
    settings = Settings(embed_provider="mock")
    await configure_cache(settings)
    await cache.clear()

    embedder1 = build_embedder(settings)
    scorer1 = SemanticScorer(embedder1)
    engine1 = RoutingEngine(embedder1, scorer1, LinUCBBandit(), settings)
    engine1.replace_agents({"coder": "Coder"})
    engine1.replace_rule_engine(RuleEngine([]))
    await scorer1.load_anchors([{"agent_id": "coder", "anchors": ["write code"]}])
    await engine1.invalidate_route_cache()
    first = await engine1.route(RouteRequest(task="write code"))
    assert first.primary.agent_id == "coder"

    embedder2 = build_embedder(settings)
    scorer2 = SemanticScorer(embedder2)
    engine2 = RoutingEngine(embedder2, scorer2, LinUCBBandit(), settings)
    engine2.replace_agents({"reviewer": "Reviewer"})
    engine2.replace_rule_engine(RuleEngine([]))
    await scorer2.load_anchors([{"agent_id": "reviewer", "anchors": ["write code"]}])
    await engine2.invalidate_route_cache()
    second = await engine2.route(RouteRequest(task="write code"))

    assert second.cache_hit is False
    assert second.primary.agent_id == "reviewer"


async def test_route_cache_key_includes_request_context() -> None:
    settings = Settings(embed_provider="mock")
    await configure_cache(settings)
    await cache.clear()

    embedder = build_embedder(settings)
    scorer = SemanticScorer(embedder)
    engine = RoutingEngine(embedder, scorer, LinUCBBandit(), settings)
    engine.replace_agents({"coder": "Coder", "reviewer": "Reviewer"})
    engine.replace_rule_engine(
        RuleEngine(
            [
                Rule(
                    id="rule-code",
                    rule_type=RuleType.metadata_equals,
                    effect=RuleEffect.exclusive,
                    agent_id="coder",
                    pattern="kind=code",
                    priority=1,
                ),
                Rule(
                    id="rule-review",
                    rule_type=RuleType.metadata_equals,
                    effect=RuleEffect.exclusive,
                    agent_id="reviewer",
                    pattern="kind=review",
                    priority=2,
                ),
            ]
        )
    )
    await engine.invalidate_route_cache()

    first = await engine.route(
        RouteRequest(task="triage request", context=RouteContext(metadata={"kind": "code"}))
    )
    second = await engine.route(
        RouteRequest(task="triage request", context=RouteContext(metadata={"kind": "review"}))
    )

    assert first.primary.agent_id == "coder"
    assert second.cache_hit is False
    assert second.primary.agent_id == "reviewer"
