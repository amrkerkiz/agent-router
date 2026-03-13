"""Application entry point for Agent Router."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from time import perf_counter
from typing import cast
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from agent_router import metrics
from agent_router.config import Settings, get_settings
from agent_router.db import run_migrations
from agent_router.schemas import FeedbackAck, FeedbackRequest, RouteRequest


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
    app.state.settings = _resolve_settings(app)
    await run_migrations(app.state.settings.db_path)
    app.state.ready = True
    yield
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

    @app.post("/route")
    async def route_task(_: RouteRequest) -> Response:
        """Accept route requests until the routing pipeline is implemented."""
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Route pipeline not implemented yet.",
        )

    @app.post("/feedback", response_model=FeedbackAck)
    async def submit_feedback(payload: FeedbackRequest) -> FeedbackAck:
        """Accept feedback payloads until async processing is implemented."""
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"Feedback handling not implemented for request {payload.request_id}.",
        )

    @app.get("/agents")
    async def list_agents() -> list[dict[str, str]]:
        """Return the current agent catalog."""
        return []

    @app.get("/agents/rules")
    async def list_rules() -> list[dict[str, str]]:
        """Return the current rule set."""
        return []

    @app.put("/agents/rules")
    async def replace_rules() -> Response:
        """Replace rules once the rule engine lands in a later phase."""
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Rule replacement not implemented yet.",
        )

    @app.get("/agents/{agent_id}")
    async def get_agent(agent_id: str) -> dict[str, str]:
        """Return a placeholder agent record."""
        return {"agent_id": agent_id}

    @app.put("/agents/{agent_id}")
    async def upsert_agent(agent_id: str) -> Response:
        """Upsert an agent once CRUD wiring lands in a later phase."""
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"Agent update not implemented for {agent_id}.",
        )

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
