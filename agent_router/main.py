"""Application entry point for Agent Router."""

import asyncio
import json
import logging
import re
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from time import perf_counter
from typing import Any, cast
from uuid import uuid4

from cashews import cache
from fastapi import Body, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from agent_router import metrics
from agent_router.bandit import LinUCBBandit
from agent_router.config import Settings, get_settings
from agent_router.dashboard import (
    build_dashboard_activity,
    build_dashboard_summary,
    build_scaling_evidence,
)
from agent_router.db import DatabaseConnection, close_all_engines, get_db_conn, run_migrations
from agent_router.default_catalog import seed_default_catalog
from agent_router.embed import build_embedder, configure_cache
from agent_router.feedback import feedback_processor_loop
from agent_router.router import (
    RouteLogEntry,
    RoutingEngine,
    build_route_log_entry,
    persist_routing_log,
)
from agent_router.rules import RuleEngine
from agent_router.schemas import (
    AgentUpsert,
    DashboardActivityResponse,
    DashboardSummary,
    FeedbackAck,
    FeedbackRequest,
    RouteRequest,
    RouteResponse,
    RuleEffect,
    RuleType,
    RuleUpsert,
    ScalingEvidenceResponse,
)
from agent_router.semantic import SemanticScorer

_RECENT_ROUTE_LIMIT = 2048
_ROUTING_LOG_ACK_TIMEOUT_S = 0.1
_CORS_ALLOW_METHODS = "DELETE, GET, HEAD, OPTIONS, PATCH, POST, PUT"
_CORS_ALLOW_HEADERS = "Accept, Authorization, Content-Type, X-Request-ID"
_logger = logging.getLogger(__name__)


def _resolve_settings(app: FastAPI) -> Settings:
    """Resolve settings, honoring FastAPI dependency overrides."""
    provider = cast(
        Callable[[], Settings],
        app.dependency_overrides.get(get_settings, get_settings),
    )
    return provider()


def _remember_recent_route(app: FastAPI, entry: RouteLogEntry) -> None:
    """Keep a bounded in-memory index of recent routing decisions."""
    recent_routes: dict[str, RouteLogEntry] = app.state.recent_routes
    recent_routes[entry.request_id] = entry
    while len(recent_routes) > _RECENT_ROUTE_LIMIT:
        oldest_request_id = next(iter(recent_routes))
        recent_routes.pop(oldest_request_id, None)


def _allowed_cors_origin(settings: Settings, origin: str | None) -> str | None:
    """Return the CORS origin to echo for this request, if allowed."""
    if origin is None:
        return None
    allowed_origins = settings.resolved_cors_allow_origins
    if "*" in allowed_origins:
        return "*"
    if origin in allowed_origins:
        return origin
    return None


def _add_cors_headers(response: Response, allowed_origin: str | None) -> Response:
    """Attach CORS headers for an allowed browser origin."""
    if allowed_origin is None:
        return response
    vary_header = response.headers.get("Vary")
    response.headers["Access-Control-Allow-Origin"] = allowed_origin
    response.headers["Access-Control-Allow-Methods"] = _CORS_ALLOW_METHODS
    response.headers["Access-Control-Allow-Headers"] = _CORS_ALLOW_HEADERS
    response.headers["Access-Control-Max-Age"] = "600"
    if vary_header is None:
        response.headers["Vary"] = "Origin"
    elif "origin" not in {value.strip().lower() for value in vary_header.split(",")}:
        response.headers["Vary"] = f"{vary_header}, Origin"
    return response


def _record_http_request_metrics(
    method: str,
    route: str,
    status_code: int,
    started_at: float,
) -> None:
    """Record HTTP request count and latency."""
    metrics.requests_total.labels(
        method=method,
        route=route,
        status=str(status_code),
    ).inc()
    metrics.request_latency_ms.labels(
        method=method,
        route=route,
    ).observe((perf_counter() - started_at) * 1000)


async def _database_component_status(settings: Settings) -> dict[str, str]:
    """Return live database readiness details for the current settings."""
    component = {"backend": settings.database_backend, "status": "ok"}
    try:
        async with get_db_conn(settings) as conn:
            row = await conn.execute_fetchone("SELECT 1")
        if row != (1,):
            component["status"] = "error"
    except Exception:
        component["status"] = "error"
    return component


async def _cache_component_status(settings: Settings) -> dict[str, str]:
    """Return live cache readiness details for the current settings."""
    component = {"backend": settings.cache_backend, "status": "ok"}
    try:
        await cache.get("health:readyz", default=None)
    except Exception:
        component["status"] = "error"
    return component


async def _build_ready_payload(request: Request) -> tuple[dict[str, Any], int]:
    """Return the readiness payload and its matching HTTP status code."""
    is_ready = bool(getattr(request.app.state, "ready", False))
    embed_provider = getattr(
        getattr(request.app.state, "settings", None), "embed_provider", "unknown"
    )
    settings: Settings | None = getattr(request.app.state, "settings", None)
    embedding_status = "ok" if is_ready else "starting"
    database_component = (
        await _database_component_status(settings)
        if is_ready and settings is not None
        else {"backend": "unknown", "status": "starting"}
    )
    cache_component = (
        await _cache_component_status(settings)
        if is_ready and settings is not None
        else {"backend": "unknown", "status": "starting"}
    )
    components: dict[str, Any] = {
        "embedding": {"provider": embed_provider, "status": embedding_status},
        "database": database_component,
        "cache": cache_component,
    }
    if not is_ready:
        overall = "starting"
    elif database_component["status"] != "ok" or cache_component["status"] != "ok":
        overall = "error"
    else:
        overall = "ok"
    payload = {"status": overall, "components": components}
    status_code = status.HTTP_200_OK if overall == "ok" else status.HTTP_503_SERVICE_UNAVAILABLE
    return payload, status_code


def _resolve_log_batch(
    first_item: tuple[RouteLogEntry, asyncio.Future[None] | None],
    queue: asyncio.Queue[tuple[RouteLogEntry, asyncio.Future[None] | None]],
    limit: int = 100,
) -> list[tuple[RouteLogEntry, asyncio.Future[None] | None]]:
    """Drain up to *limit* queued routing logs into a batch."""
    batch = [first_item]
    while len(batch) < limit:
        try:
            batch.append(queue.get_nowait())
        except asyncio.QueueEmpty:
            break
    return batch


def _update_routing_log_queue_depth(
    queue: asyncio.Queue[tuple[RouteLogEntry, asyncio.Future[None] | None]],
) -> None:
    """Sync the queued-routing-log gauge to the current queue size."""
    metrics.routing_log_queue_depth.set(float(queue.qsize()))


def _resolve_route_template(request: Request) -> str:
    """Return a normalized route label for Prometheus series."""
    route = request.scope.get("route")
    path = getattr(route, "path_format", None) or getattr(route, "path", None)
    normalized = path if isinstance(path, str) else request.url.path
    path_params = request.path_params
    for key, value in path_params.items():
        normalized = normalized.replace(str(value), f"{{{key}}}")
    return normalized


async def _persist_log_batch(
    app: FastAPI, batch: list[tuple[RouteLogEntry, asyncio.Future[None] | None]]
) -> None:
    """Persist one batch of routing logs in a single transaction."""
    settings: Settings = app.state.settings
    async with get_db_conn(settings) as conn:
        for entry, _ack in batch:
            await persist_routing_log(conn, entry)
        await conn.commit()


def _resolve_log_batch_success(
    batch: list[tuple[RouteLogEntry, asyncio.Future[None] | None]],
) -> None:
    """Resolve success acknowledgements for a flushed batch."""
    for _entry, ack in batch:
        if ack is not None and not ack.done():
            ack.set_result(None)


def _resolve_log_batch_failure(
    batch: list[tuple[RouteLogEntry, asyncio.Future[None] | None]],
) -> None:
    """Resolve failure acknowledgements for a failed batch."""
    for _entry, ack in batch:
        if ack is not None and not ack.done():
            ack.set_exception(RuntimeError("routing log persistence failed"))


def _parse_created_at_utc(created_at: str) -> datetime:
    """Parse persisted timestamps and normalize older naive rows to UTC."""
    parsed = datetime.fromisoformat(created_at)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


async def _load_feedback_route_metadata(
    conn: DatabaseConnection,
    request_id: str,
) -> tuple[str, set[str]] | None:
    """Load route timestamp and candidate agents for feedback validation."""
    route_rows = await conn.execute_fetchall(
        "SELECT id, created_at, chosen_agent_id FROM routing_log WHERE request_id = ?",
        (request_id,),
    )
    if not route_rows:
        return None

    routing_log_id = str(route_rows[0][0])
    created_at = str(route_rows[0][1])
    candidate_agent_ids = {str(route_rows[0][2])}
    alternative_rows = await conn.execute_fetchall(
        "SELECT agent_id FROM routing_log_alternatives WHERE routing_log_id = ?",
        (routing_log_id,),
    )
    candidate_agent_ids.update(str(row[0]) for row in alternative_rows)
    return created_at, candidate_agent_ids


def _recent_feedback_route_metadata(entry: RouteLogEntry) -> tuple[str, set[str]]:
    """Return feedback validation metadata from the in-memory recent-route cache."""
    candidate_agent_ids = {entry.chosen_agent_id}
    candidate_agent_ids.update(alternative.agent_id for alternative in entry.alternatives)
    return entry.created_at, candidate_agent_ids


def _validate_feedback_agent_id(
    payload: FeedbackRequest,
    candidate_agent_ids: set[str],
) -> None:
    """Ensure feedback cannot create learning state for unrelated agents."""
    if payload.agent_id not in candidate_agent_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="agent_id was not returned for this request_id.",
        )


def _validated_rule_pattern(payload: RuleUpsert) -> str:
    """Return a normalized rule pattern or raise a 422 for malformed rules."""
    pattern = (payload.pattern or "").strip()
    if payload.rule_type == RuleType.always:
        if payload.effect == RuleEffect.prepend:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="always rules cannot use the prepend effect.",
            )
        return pattern
    if not pattern:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{payload.rule_type.value} rule requires a non-empty pattern.",
        )
    if payload.rule_type == RuleType.regex_match:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid regex pattern: {exc}",
            ) from exc
    if payload.rule_type == RuleType.metadata_equals:
        key, separator, value = pattern.partition("=")
        if not separator or not key.strip() or not value.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="metadata_equals rule pattern must use key=value.",
            )
    if payload.rule_type == RuleType.tag_any and not any(tag.strip() for tag in pattern.split(",")):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="tag_any rule requires at least one tag.",
        )
    return pattern


async def _ensure_rule_agent_exists(conn: DatabaseConnection, agent_id: str) -> None:
    """Reject routing rules that point at unknown agents."""
    rows = await conn.execute_fetchall("SELECT 1 FROM agents WHERE id = ? LIMIT 1", (agent_id,))
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id!r} does not exist.",
        )


async def _routing_log_writer_loop(app: FastAPI) -> None:
    """Persist queued routing logs without blocking the request path."""
    queue: asyncio.Queue[tuple[RouteLogEntry, asyncio.Future[None] | None]] = (
        app.state.routing_log_queue
    )
    while True:
        item = await queue.get()
        _update_routing_log_queue_depth(queue)
        batch = _resolve_log_batch(item, queue)
        try:
            await _persist_log_batch(app, batch)
            _resolve_log_batch_success(batch)
        except Exception:
            _logger.exception("Failed to persist routing log batch")
            _resolve_log_batch_failure(batch)
        finally:
            for _item in batch:
                queue.task_done()
            _update_routing_log_queue_depth(queue)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage startup and shutdown state for the FastAPI app."""
    app.state.ready = False
    app.state.shutting_down = False
    app.state.inflight_requests = 0
    app.state.recent_routes = {}
    app.state.routing_log_queue = asyncio.Queue()
    metrics.inflight_requests.set(0)
    metrics.routing_log_queue_depth.set(0)
    metrics.feedback_queue_depth.set(0)
    settings = _resolve_settings(app)
    if settings.resolved_embed_provider != settings.embed_provider:
        settings = settings.model_copy(update={"embed_provider": settings.resolved_embed_provider})
    app.state.settings = settings
    await run_migrations(settings)
    if settings.seed_default_catalog:
        async with get_db_conn(settings) as conn:
            await seed_default_catalog(conn)
    await configure_cache(settings)
    embedder = build_embedder(settings)
    scorer = SemanticScorer(embedder)
    bandit = LinUCBBandit(
        alpha=settings.bandit_alpha,
        projection_dim=settings.bandit_projection_dim,
    )
    async with get_db_conn(settings) as conn:
        rows = await conn.execute_fetchall("SELECT id, anchor_phrases FROM agents")
        agents_data = [{"agent_id": row[0], "anchors": json.loads(row[1])} for row in rows]
        agent_rows = await conn.execute_fetchall("SELECT id, name FROM agents")
        rule_engine = await RuleEngine.load_from_db(conn)
        await bandit.load_from_db(conn)
    await scorer.load_anchors(agents_data)
    app.state.scorer = scorer
    app.state.bandit = bandit
    app.state.embedder = embedder
    app.state.routing_engine = RoutingEngine(embedder, scorer, bandit, settings)
    app.state.routing_engine.replace_agents({row[0]: row[1] for row in agent_rows})
    app.state.routing_engine.replace_rule_engine(rule_engine)
    await app.state.routing_engine.ensure_cache_namespace()
    app.state.ready = True
    loop_task = asyncio.create_task(
        feedback_processor_loop(
            db_factory=lambda: get_db_conn(settings),
            bandit=bandit,
            embedder=embedder,
            settings=settings,
            on_bandit_update=app.state.routing_engine.invalidate_route_cache,
        )
    )
    app.state.feedback_loop_task = loop_task
    routing_log_task = asyncio.create_task(_routing_log_writer_loop(app))
    app.state.routing_log_task = routing_log_task
    try:
        yield
    finally:
        await app.state.routing_log_queue.join()
        loop_task.cancel()
        routing_log_task.cancel()
        with suppress(asyncio.CancelledError):
            await loop_task
        with suppress(asyncio.CancelledError):
            await routing_log_task
        await cache.close()
        await close_all_engines()
        app.state.ready = False


async def begin_graceful_shutdown(app: FastAPI) -> None:
    """Set shutting_down flag and drain in-flight requests up to the configured timeout."""
    app.state.ready = False
    app.state.shutting_down = True
    loop = asyncio.get_running_loop()
    deadline = loop.time() + app.state.settings.graceful_shutdown_timeout_s
    while app.state.inflight_requests > 0 and loop.time() < deadline:
        await asyncio.sleep(0.05)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    limiter = Limiter(key_func=get_remote_address)
    app = FastAPI(title="Agent Router", version="1.0.0", lifespan=lifespan)
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]

    @app.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Attach request IDs and emit HTTP metrics for each request."""
        if getattr(request.app.state, "shutting_down", False):
            return JSONResponse({"detail": "Server shutting down"}, status_code=503)
        settings = getattr(request.app.state, "settings", None)
        if settings is None:
            settings = _resolve_settings(request.app)
        allowed_origin = _allowed_cors_origin(
            settings,
            request.headers.get("origin"),
        )
        request_id = request.headers.get("X-Request-ID", str(uuid4()))
        route_label = request.url.path
        track_inflight = route_label != "/metrics"
        if track_inflight:
            app.state.inflight_requests += 1
            metrics.inflight_requests.set(float(app.state.inflight_requests))
        start = perf_counter()
        status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        try:
            if (
                request.method == "OPTIONS"
                and request.headers.get("access-control-request-method") is not None
            ):
                status_code = status.HTTP_204_NO_CONTENT
                response = Response(status_code=status_code)
            else:
                response = await call_next(request)
                status_code = response.status_code
                route_label = _resolve_route_template(request)
        except Exception:
            _record_http_request_metrics(
                method=request.method,
                route=route_label,
                status_code=status_code,
                started_at=start,
            )
            raise
        finally:
            if track_inflight:
                app.state.inflight_requests -= 1
                metrics.inflight_requests.set(float(app.state.inflight_requests))

        _record_http_request_metrics(
            method=request.method,
            route=route_label,
            status_code=status_code,
            started_at=start,
        )
        response.headers["X-Request-ID"] = request_id
        return _add_cors_headers(response, allowed_origin)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        """Report liveness for infrastructure probes."""
        return {"status": "alive"}

    @app.get("/readyz")
    async def readyz(request: Request) -> JSONResponse:
        """Report readiness with component status breakdown."""
        payload, status_code = await _build_ready_payload(request)
        return JSONResponse(payload, status_code=status_code)

    @app.post("/route", response_model=RouteResponse)
    @limiter.limit(
        lambda: (
            f"{app.state.settings.rate_limit_route_rps}/second"
            if hasattr(app.state, "settings")
            else "100/second"
        )
    )
    async def route_task(
        request: Request,
        payload: RouteRequest = Body(),  # noqa: B008
    ) -> RouteResponse:
        """Route a task to the best-matching agent."""
        settings: Settings = request.app.state.settings
        engine: RoutingEngine = request.app.state.routing_engine
        start = perf_counter()
        try:
            response = await asyncio.wait_for(
                engine.route(payload),
                timeout=settings.request_timeout_secs,
            )
        except TimeoutError as exc:
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Routing timed out.",
            ) from exc
        if payload.options is None or not payload.options.dry_run:
            created_at = datetime.now(UTC).isoformat()
            latency_ms = (perf_counter() - start) * 1000
            entry = build_route_log_entry(
                payload,
                response,
                latency_ms=latency_ms,
                created_at=created_at,
            )
            _remember_recent_route(request.app, entry)
            ack: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            request.app.state.routing_log_queue.put_nowait((entry, ack))
            _update_routing_log_queue_depth(request.app.state.routing_log_queue)
            with suppress(TimeoutError, RuntimeError):
                await asyncio.wait_for(ack, timeout=_ROUTING_LOG_ACK_TIMEOUT_S)
        return response

    @app.post("/feedback", response_model=FeedbackAck)
    async def submit_feedback(payload: FeedbackRequest, request: Request) -> FeedbackAck:
        """Accept feedback, validate staleness, and queue for bandit update."""
        settings: Settings = request.app.state.settings
        async with get_db_conn(settings) as conn:
            route_metadata = await _load_feedback_route_metadata(conn, payload.request_id)
            recent_entry: RouteLogEntry | None = None
            if route_metadata is None:
                recent_entry = request.app.state.recent_routes.get(payload.request_id)
                if recent_entry is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"No routing log found for request_id {payload.request_id!r}.",
                    )
                route_metadata = _recent_feedback_route_metadata(recent_entry)
            created_at_str, candidate_agent_ids = route_metadata
            _validate_feedback_agent_id(payload, candidate_agent_ids)
            if recent_entry is not None:
                await persist_routing_log(conn, recent_entry)
                await conn.commit()
            created_at = _parse_created_at_utc(created_at_str)
            age_secs = (datetime.now(UTC) - created_at).total_seconds()
            if age_secs > settings.feedback_staleness_secs:
                raise HTTPException(
                    status_code=status.HTTP_410_GONE,
                    detail="Routing log entry is too old to accept feedback.",
                )
            result = await conn.execute(
                """INSERT INTO feedback
                   (id, request_id, agent_id, outcome, reward, latency_ms,
                    quality_score, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(request_id) DO NOTHING""",
                (
                    str(uuid4()),
                    payload.request_id,
                    payload.agent_id,
                    str(payload.outcome),
                    0.0,
                    payload.latency_ms,
                    payload.quality_score,
                    datetime.now(UTC).isoformat(),
                ),
            )
            queued = result.rowcount > 0
            await conn.commit()
            pending_rows = list(
                await conn.execute_fetchall(
                    "SELECT COUNT(*) FROM feedback WHERE processed_at IS NULL"
                )
            )
            if pending_rows:
                metrics.feedback_queue_depth.set(float(pending_rows[0][0]))
            else:
                metrics.feedback_queue_depth.set(0)
        return FeedbackAck(
            accepted=True,
            queued_for_processing=queued,
            request_id=payload.request_id,
        )

    @app.get("/dashboard/summary", response_model=DashboardSummary)
    async def dashboard_summary(request: Request) -> DashboardSummary:
        """Return a frontend-friendly operational summary."""
        ready_payload, _status_code = await _build_ready_payload(request)
        settings: Settings = request.app.state.settings
        components = cast(dict[str, Any], ready_payload["components"])
        return await build_dashboard_summary(
            settings,
            liveness_status="alive",
            readiness_status=cast(str, ready_payload["status"]),
            components=components,
            embed_provider=cast(str, components["embedding"]["provider"]),
        )

    @app.get("/dashboard/activity", response_model=DashboardActivityResponse)
    async def dashboard_activity(
        request: Request,
        limit: int = Query(default=10, ge=1, le=50),
    ) -> DashboardActivityResponse:
        """Return recent routing activity for dashboard rendering."""
        settings: Settings = request.app.state.settings
        return await build_dashboard_activity(settings, limit)

    @app.get("/dashboard/scaling", response_model=ScalingEvidenceResponse)
    async def dashboard_scaling(request: Request) -> ScalingEvidenceResponse:
        """Return curated scaling evidence with freshness metadata."""
        settings: Settings = request.app.state.settings
        return await build_scaling_evidence(settings)

    @app.get("/agents")
    async def list_agents(request: Request) -> list[dict[str, Any]]:
        """Return the current agent catalog."""
        settings: Settings = request.app.state.settings
        async with get_db_conn(settings) as conn:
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
        async with get_db_conn(settings) as conn:
            rows = await conn.execute_fetchall(
                "SELECT id, rule_type, effect, agent_ids, pattern, priority FROM rule_set "
                "WHERE NOT (rule_type = ? AND effect = ?)",
                (RuleType.always.value, RuleEffect.prepend.value),
            )
        rules: list[dict[str, Any]] = []
        for row in rows:
            agent_ids = json.loads(row[3]) if row[3] else []
            rules.append(
                {
                    "id": row[0],
                    "rule_type": row[1],
                    "effect": row[2],
                    "agent_id": agent_ids[0] if agent_ids else "",
                    "pattern": row[4],
                    "priority": row[5],
                }
            )
        return rules

    @app.put("/agents/rules")
    async def upsert_rule(payload: RuleUpsert, request: Request) -> dict[str, str]:
        """Add or update a routing rule."""
        pattern_val = _validated_rule_pattern(payload)
        settings: Settings = request.app.state.settings
        rule_id = str(uuid4())
        agent_ids_json = json.dumps([payload.agent_id])
        async with get_db_conn(settings) as conn:
            await _ensure_rule_agent_exists(conn, payload.agent_id)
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
        engine: RoutingEngine = request.app.state.routing_engine
        engine.replace_rule_engine(await _load_rule_engine(settings))
        await engine.invalidate_route_cache()
        return {"id": rule_id}

    @app.get("/agents/{agent_id}")
    async def get_agent(agent_id: str, request: Request) -> dict[str, Any]:
        """Return a single agent record."""
        settings: Settings = request.app.state.settings
        async with get_db_conn(settings) as conn:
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
        """Create or update an agent and refresh its routing anchors."""
        settings: Settings = request.app.state.settings
        now = datetime.now(UTC).isoformat()
        async with get_db_conn(settings) as conn:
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
        engine: RoutingEngine = request.app.state.routing_engine
        engine.upsert_agent(agent_id, payload.name)
        await engine.invalidate_route_cache()
        scorer: SemanticScorer = request.app.state.scorer
        await scorer.update_agent({"agent_id": agent_id, "anchors": payload.anchor_phrases})
        return {"agent_id": agent_id}

    @app.delete("/agents/{agent_id}")
    async def delete_agent(agent_id: str, request: Request) -> dict[str, str]:
        """Delete an agent and remove its in-memory routing state."""
        settings: Settings = request.app.state.settings
        async with get_db_conn(settings) as conn:
            await conn.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
            await conn.execute("DELETE FROM bandit_state WHERE agent_id = ?", (agent_id,))
            await conn.execute(
                "DELETE FROM rule_set WHERE agent_ids = ?",
                (json.dumps([agent_id]),),
            )
            await conn.commit()
        engine: RoutingEngine = request.app.state.routing_engine
        engine.delete_agent(agent_id)
        engine.replace_rule_engine(await _load_rule_engine(settings))
        await engine.invalidate_route_cache()
        scorer: SemanticScorer = request.app.state.scorer
        scorer.remove_agent(agent_id)
        bandit: LinUCBBandit = request.app.state.bandit
        bandit.delete_agent(agent_id)
        return {"deleted_agent_id": agent_id}

    @app.get("/metrics")
    async def metrics_endpoint() -> Response:
        """Expose Prometheus metrics in text format."""
        payload = generate_latest()
        return Response(content=payload, media_type=CONTENT_TYPE_LATEST)

    return app


async def _load_rule_engine(settings: Settings) -> RuleEngine:
    """Load a fresh rule engine from the database."""
    async with get_db_conn(settings) as conn:
        return await RuleEngine.load_from_db(conn)


app = create_app()
