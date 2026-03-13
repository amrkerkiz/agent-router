"""Application entry point for Agent Router."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import Any, cast
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from agent_router import metrics
from agent_router.bandit import LinUCBBandit
from agent_router.config import Settings, get_settings
from agent_router.db import get_db_conn, run_migrations
from agent_router.embed import build_embedder
from agent_router.feedback import feedback_processor_loop
from agent_router.router import RoutingEngine
from agent_router.schemas import (
    AgentUpsert,
    FeedbackAck,
    FeedbackRequest,
    RouteRequest,
    RouteResponse,
    RuleType,
    RuleUpsert,
)
from agent_router.semantic import SemanticScorer


def _resolve_settings(app: FastAPI) -> Settings:
    """Resolve settings, honoring FastAPI dependency overrides."""
    provider = cast(
        Callable[[], Settings],
        app.dependency_overrides.get(get_settings, get_settings),
    )
    return provider()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage startup and shutdown state for the FastAPI app."""
    app.state.ready = False
    app.state.shutting_down = False
    app.state.inflight_requests = 0
    settings = _resolve_settings(app)
    app.state.settings = settings
    await run_migrations(settings.db_path)
    embedder = build_embedder(settings)
    scorer = SemanticScorer(embedder)
    bandit = LinUCBBandit(
        alpha=settings.bandit_alpha,
        projection_dim=settings.bandit_projection_dim,
    )
    async with get_db_conn(settings.db_path) as conn:
        rows = await conn.execute_fetchall("SELECT id, anchor_phrases FROM agents")
        agents_data = [{"agent_id": row[0], "anchors": json.loads(row[1])} for row in rows]
        await bandit.load_from_db(conn)
    await scorer.load_anchors(agents_data)
    app.state.scorer = scorer
    app.state.bandit = bandit
    app.state.embedder = embedder
    app.state.routing_engine = RoutingEngine(embedder, scorer, bandit, settings)
    app.state.ready = True
    loop_task = asyncio.create_task(
        feedback_processor_loop(
            db_factory=lambda: get_db_conn(settings.db_path),
            bandit=bandit,
            embedder=embedder,
            settings=settings,
        )
    )
    try:
        yield
    finally:
        loop_task.cancel()
        app.state.ready = False


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(title="Agent Router", version="1.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Attach request IDs and emit HTTP metrics for each request."""
        request_id = request.headers.get("X-Request-ID", str(uuid4()))
        app.state.inflight_requests += 1
        start = perf_counter()
        status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception:
            metrics.requests_total.labels(
                method=request.method,
                endpoint=request.url.path,
                status=str(status_code),
            ).inc()
            metrics.request_latency_ms.observe((perf_counter() - start) * 1000)
            app.state.inflight_requests -= 1
            raise

        metrics.requests_total.labels(
            method=request.method,
            endpoint=request.url.path,
            status=str(status_code),
        ).inc()
        metrics.request_latency_ms.observe((perf_counter() - start) * 1000)
        response.headers["X-Request-ID"] = request_id
        app.state.inflight_requests -= 1
        return response

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        """Report liveness for infrastructure probes."""
        return {"status": "alive"}

    @app.get("/readyz")
    async def readyz(request: Request) -> JSONResponse:
        """Report readiness based on lifespan startup completion."""
        is_ready = bool(getattr(request.app.state, "ready", False))
        if is_ready:
            return JSONResponse({"status": "ready"}, status_code=status.HTTP_200_OK)
        return JSONResponse(
            {"status": "starting"},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    @app.post("/route", response_model=RouteResponse)
    async def route_task(payload: RouteRequest, request: Request) -> RouteResponse:
        """Route a task to the best-matching agent."""
        settings: Settings = request.app.state.settings
        engine: RoutingEngine = request.app.state.routing_engine
        async with get_db_conn(settings.db_path) as conn:
            return await engine.route(payload, conn)

    @app.post("/feedback", response_model=FeedbackAck)
    async def submit_feedback(payload: FeedbackRequest, request: Request) -> FeedbackAck:
        """Accept feedback, validate staleness, and queue for bandit update."""
        settings: Settings = request.app.state.settings
        async with get_db_conn(settings.db_path) as conn:
            log_rows = await conn.execute_fetchall(
                "SELECT created_at FROM routing_log WHERE request_id = ?",
                (payload.request_id,),
            )
            log_list = list(log_rows)
            if not log_list:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"No routing log found for request_id {payload.request_id!r}.",
                )
            created_at_str: str = log_list[0][0]
            created_at = datetime.fromisoformat(created_at_str)
            age_secs = (datetime.now(UTC) - created_at).total_seconds()
            if age_secs > settings.feedback_staleness_secs:
                raise HTTPException(
                    status_code=status.HTTP_410_GONE,
                    detail="Routing log entry is too old to accept feedback.",
                )
            cur = await conn.execute(
                """INSERT OR IGNORE INTO feedback
                   (id, request_id, agent_id, outcome, reward, latency_ms, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(uuid4()),
                    payload.request_id,
                    payload.agent_id,
                    str(payload.outcome),
                    0.0,
                    payload.latency_ms,
                    datetime.now(UTC).isoformat(),
                ),
            )
            queued = cur.rowcount > 0
            await conn.commit()
        return FeedbackAck(
            accepted=True,
            queued_for_processing=queued,
            request_id=payload.request_id,
        )

    @app.get("/agents")
    async def list_agents(request: Request) -> list[dict[str, Any]]:
        """Return the current agent catalog."""
        settings: Settings = request.app.state.settings
        async with get_db_conn(settings.db_path) as conn:
            rows = await conn.execute_fetchall(
                "SELECT id, name, description, tags, anchor_phrases FROM agents"
            )
        return [
            {
                "agent_id": row[0],
                "name": row[1],
                "description": row[2],
                "tags": json.loads(row[3]),
                "anchor_phrases": json.loads(row[4]),
            }
            for row in rows
        ]

    @app.get("/agents/rules")
    async def list_rules(request: Request) -> list[dict[str, Any]]:
        """Return the current rule set."""
        settings: Settings = request.app.state.settings
        async with get_db_conn(settings.db_path) as conn:
            rows = await conn.execute_fetchall(
                "SELECT id, rule_type, effect, agent_ids, pattern, priority FROM rule_set"
            )
        return [
            {
                "id": row[0],
                "rule_type": row[1],
                "effect": row[2],
                "agent_id": json.loads(row[3])[0] if row[3] else "",
                "pattern": row[4],
                "priority": row[5],
            }
            for row in rows
        ]

    @app.put("/agents/rules")
    async def upsert_rule(payload: RuleUpsert, request: Request) -> dict[str, str]:
        """Add or update a routing rule."""
        if payload.rule_type == RuleType.regex_match:
            if payload.pattern is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="regex_match rule requires a pattern.",
                )
            try:
                re.compile(payload.pattern)
            except re.error as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid regex pattern: {exc}",
                ) from exc
        settings: Settings = request.app.state.settings
        rule_id = str(uuid4())
        agent_ids_json = json.dumps([payload.agent_id])
        pattern_val = payload.pattern or ""
        async with get_db_conn(settings.db_path) as conn:
            await conn.execute(
                """INSERT INTO rule_set (id, name, rule_type, pattern, agent_ids, priority, effect)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    rule_id,
                    f"{payload.rule_type}-{payload.agent_id}",
                    str(payload.rule_type),
                    pattern_val,
                    agent_ids_json,
                    payload.priority,
                    str(payload.effect),
                ),
            )
            await conn.commit()
        return {"id": rule_id}

    @app.get("/agents/{agent_id}")
    async def get_agent(agent_id: str, request: Request) -> dict[str, Any]:
        """Return a single agent record."""
        settings: Settings = request.app.state.settings
        async with get_db_conn(settings.db_path) as conn:
            rows = await conn.execute_fetchall(
                "SELECT id, name, description, tags, anchor_phrases FROM agents WHERE id = ?",
                (agent_id,),
            )
        row_list = list(rows)
        if not row_list:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.")
        row = row_list[0]
        return {
            "agent_id": row[0],
            "name": row[1],
            "description": row[2],
            "tags": json.loads(row[3]),
            "anchor_phrases": json.loads(row[4]),
        }

    @app.put("/agents/{agent_id}", status_code=status.HTTP_200_OK)
    async def upsert_agent(agent_id: str, payload: AgentUpsert, request: Request) -> dict[str, str]:
        """Create or update an agent and trigger background anchor re-embedding."""
        settings: Settings = request.app.state.settings
        now = datetime.now(UTC).isoformat()
        async with get_db_conn(settings.db_path) as conn:
            await conn.execute(
                """INSERT INTO agents (id, name, description, tags, anchor_phrases, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     name=excluded.name,
                     description=excluded.description,
                     tags=excluded.tags,
                     anchor_phrases=excluded.anchor_phrases,
                     updated_at=excluded.updated_at""",
                (
                    agent_id,
                    payload.name,
                    payload.description,
                    json.dumps(payload.tags),
                    json.dumps(payload.anchor_phrases),
                    now,
                ),
            )
            await conn.commit()
        scorer: SemanticScorer = request.app.state.scorer
        asyncio.create_task(
            scorer.update_agent({"agent_id": agent_id, "anchors": payload.anchor_phrases})
        )
        return {"agent_id": agent_id}

    @app.delete("/agents/{agent_id}")
    async def delete_agent(agent_id: str) -> dict[str, str]:
        """Delete an agent placeholder response."""
        return {"deleted_agent_id": agent_id}

    @app.get("/metrics")
    async def metrics_endpoint() -> Response:
        """Expose Prometheus metrics in text format."""
        payload = generate_latest()
        return Response(content=payload, media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
