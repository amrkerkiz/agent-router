"""Routing pipeline for Agent Router."""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from uuid import uuid4

import aiosqlite

from agent_router import metrics
from agent_router.bandit import LinUCBBandit
from agent_router.combiner import combine
from agent_router.config import Settings
from agent_router.embed import CachedEmbedder
from agent_router.rules import RuleEngine
from agent_router.schemas import (
    AgentRecommendation,
    AgentScores,
    RouteRequest,
    RouteResponse,
    RoutingStrategy,
)
from agent_router.semantic import SemanticScorer

_FALLBACK_AGENT = AgentRecommendation(
    agent_id="unknown",
    agent_name="Unknown",
    confidence=0.0,
    reasoning="No agents registered.",
)


def _cache_key(task: str, top_k: int) -> str:
    raw = f"{task}|{top_k}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _determine_strategy(
    semantic_scores: dict[str, float], bandit_scores: dict[str, float]
) -> RoutingStrategy:
    """Pick routing strategy based on which score sets are populated."""
    if semantic_scores and bandit_scores:
        return RoutingStrategy.combined
    if semantic_scores:
        return RoutingStrategy.semantic_only
    return RoutingStrategy.bandit_only


class RoutingEngine:
    """Full routing pipeline: rules → embed → semantic → bandit → combine."""

    def __init__(
        self,
        embedder: CachedEmbedder,
        scorer: SemanticScorer,
        bandit: LinUCBBandit,
        settings: Settings,
    ) -> None:
        """Initialise the routing engine."""
        self._embedder = embedder
        self._scorer = scorer
        self._bandit = bandit
        self._settings = settings
        # key → (expires_at, response)
        self._cache: dict[str, tuple[float, RouteResponse]] = {}

    def _get_cached(self, key: str, ttl: float) -> RouteResponse | None:
        """Return a cached response if still valid, otherwise None."""
        if ttl > 0 and key in self._cache:
            expires_at, cached = self._cache[key]
            if time.monotonic() < expires_at:
                return RouteResponse(
                    request_id=str(uuid4()),
                    routing_strategy=RoutingStrategy.cache_hit,
                    cache_hit=True,
                    primary=cached.primary,
                    alternatives=cached.alternatives,
                )
        return None

    def _build_recs(
        self,
        ranked: list[tuple[str, float]],
        agent_map: dict[str, str],
        semantic_scores: dict[str, float],
        bandit_scores: dict[str, float],
        top_k: int,
    ) -> tuple[AgentRecommendation, list[AgentRecommendation]]:
        """Build primary and alternative recommendations from ranked scores."""
        if not ranked:
            return _FALLBACK_AGENT, []

        def _make_rec(agent_id: str, score: float) -> AgentRecommendation:
            return AgentRecommendation(
                agent_id=agent_id,
                agent_name=agent_map.get(agent_id, agent_id),
                confidence=min(1.0, max(0.0, score)),
                reasoning="Combined semantic + bandit score.",
                scores=AgentScores(
                    semantic=semantic_scores.get(agent_id),
                    bandit=bandit_scores.get(agent_id),
                    combined=score,
                ),
            )

        return _make_rec(*ranked[0]), [_make_rec(aid, s) for aid, s in ranked[1:top_k]]

    async def _route_exclusive(
        self,
        matched_agents: list[str],
        agent_ids: list[str],
        agent_map: dict[str, str],
        request_id: str,
        payload: RouteRequest,
        start: float,
        dry_run: bool,
        key: str,
        ttl: float,
        conn: aiosqlite.Connection,
    ) -> RouteResponse:
        """Short-circuit and return an exclusive rule response."""
        if matched_agents:
            primary_id = matched_agents[0]
        elif agent_ids:
            primary_id = agent_ids[0]
        else:
            primary_id = "unknown"
        primary_name = agent_map.get(primary_id, primary_id)
        response = RouteResponse(
            request_id=request_id,
            routing_strategy=RoutingStrategy.rule_exclusive,
            primary=AgentRecommendation(
                agent_id=primary_id,
                agent_name=primary_name,
                confidence=1.0,
                reasoning="Exclusive rule match.",
            ),
            alternatives=[],
        )
        if not dry_run:
            await _log_routing(
                conn,
                request_id,
                payload.task,
                primary_id,
                "rule_exclusive",
                1.0,
                (time.perf_counter() - start) * 1000,
            )
        if ttl > 0:
            self._cache[key] = (time.monotonic() + ttl, response)
        metrics.routings_total.labels(
            strategy=RoutingStrategy.rule_exclusive.value,
            agent_id=primary_id,
        ).inc()
        return response

    async def route(self, payload: RouteRequest, conn: aiosqlite.Connection) -> RouteResponse:
        """Execute the routing pipeline."""
        options = payload.options
        top_k = options.top_k if options else 3
        dry_run = options.dry_run if options else False
        ttl = self._settings.route_cache_ttl_s
        key = _cache_key(payload.task, top_k)

        cached = self._get_cached(key, ttl)
        if cached is not None:
            return cached

        start = time.perf_counter()
        request_id = str(uuid4())

        agent_rows = await conn.execute_fetchall("SELECT id, name FROM agents")
        agent_map: dict[str, str] = {row[0]: row[1] for row in agent_rows}
        agent_ids = list(agent_map.keys())

        rule_engine = await RuleEngine.load_from_db(conn)
        matched_agents, rule_effect = rule_engine.evaluate(payload.task, payload.context)

        if rule_effect is not None and str(rule_effect) == "exclusive":
            return await self._route_exclusive(
                matched_agents,
                agent_ids,
                agent_map,
                request_id,
                payload,
                start,
                dry_run,
                key,
                ttl,
                conn,
            )

        if not agent_ids:
            return RouteResponse(
                request_id=request_id,
                routing_strategy=RoutingStrategy.combined,
                primary=_FALLBACK_AGENT,
                alternatives=[],
            )

        task_vec = await self._embedder.embed(payload.task)
        semantic_scores = await self._scorer.score(task_vec, agent_ids)
        bandit_scores = self._bandit.ucb_scores(task_vec, agent_ids)
        ranked = combine(
            semantic_scores,
            bandit_scores,
            self._settings.route_alpha_semantic,
            self._settings.route_alpha_bandit,
            exclude_agents=set(),
        )

        primary_rec, alternatives = self._build_recs(
            ranked, agent_map, semantic_scores, bandit_scores, top_k
        )
        strategy = _determine_strategy(semantic_scores, bandit_scores)
        latency_ms = (time.perf_counter() - start) * 1000
        response = RouteResponse(
            request_id=request_id,
            routing_strategy=strategy,
            primary=primary_rec,
            alternatives=alternatives,
        )
        metrics.routings_total.labels(
            strategy=strategy.value,
            agent_id=primary_rec.agent_id,
        ).inc()

        if not dry_run:
            await _log_routing(
                conn,
                request_id,
                payload.task,
                primary_rec.agent_id,
                str(strategy),
                primary_rec.confidence,
                latency_ms,
            )

        if ttl > 0:
            self._cache[key] = (time.monotonic() + ttl, response)

        return response


async def _log_routing(
    conn: aiosqlite.Connection,
    request_id: str,
    task: str,
    chosen_agent_id: str,
    strategy: str,
    confidence: float,
    latency_ms: float,
) -> None:
    """Write a routing decision to the routing_log table."""
    await conn.execute(
        """INSERT OR IGNORE INTO routing_log
           (id, request_id, task, chosen_agent_id, strategy, confidence, latency_ms, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            str(uuid4()),
            request_id,
            task,
            chosen_agent_id,
            strategy,
            confidence,
            latency_ms,
            datetime.now(UTC).isoformat(),
        ),
    )
    await conn.commit()
