"""Routing pipeline for Agent Router."""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from uuid import uuid4

import aiosqlite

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

    async def route(self, payload: RouteRequest, conn: aiosqlite.Connection) -> RouteResponse:
        """Execute the 12-step routing pipeline."""
        options = payload.options
        top_k = options.top_k if options else 3
        dry_run = options.dry_run if options else False

        # Step 1: cache key
        key = _cache_key(payload.task, top_k)

        # Step 2: cache check
        ttl = self._settings.route_cache_ttl_s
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

        start = time.perf_counter()
        request_id = str(uuid4())

        # Step 3: load agents and rules from DB
        agent_rows = await conn.execute_fetchall("SELECT id, name FROM agents")
        agent_map: dict[str, str] = {row[0]: row[1] for row in agent_rows}
        agent_ids = list(agent_map.keys())

        rule_engine = await RuleEngine.load_from_db(conn)
        matched_agents, rule_effect = rule_engine.evaluate(payload.task, payload.context)

        # Exclusive rule: short-circuit
        if rule_effect is not None and str(rule_effect) == "exclusive":
            primary_id = (
                matched_agents[0] if matched_agents else (agent_ids[0] if agent_ids else "unknown")
            )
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
            return response

        if not agent_ids:
            return RouteResponse(
                request_id=request_id,
                routing_strategy=RoutingStrategy.combined,
                primary=_FALLBACK_AGENT,
                alternatives=[],
            )

        # Step 4: embed task
        task_vec = await self._embedder.embed(payload.task)

        # Step 5: semantic scores
        semantic_scores = await self._scorer.score(task_vec, agent_ids)

        # Step 6: bandit UCB scores
        bandit_scores = self._bandit.ucb_scores(task_vec, agent_ids)

        # Step 7: combine
        exclude: set[str] = set()
        ranked = combine(
            semantic_scores,
            bandit_scores,
            self._settings.route_alpha_semantic,
            self._settings.route_alpha_bandit,
            exclude_agents=exclude,
        )

        # Step 8: build RouteDecision
        if not ranked:
            primary_rec = _FALLBACK_AGENT
            alternatives: list[AgentRecommendation] = []
        else:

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

            primary_rec = _make_rec(*ranked[0])
            alternatives = [_make_rec(aid, s) for aid, s in ranked[1:top_k]]

        # Step 9: strategy
        if semantic_scores and bandit_scores:
            strategy = RoutingStrategy.combined
        elif semantic_scores:
            strategy = RoutingStrategy.semantic_only
        else:
            strategy = RoutingStrategy.bandit_only

        latency_ms = (time.perf_counter() - start) * 1000
        response = RouteResponse(
            request_id=request_id,
            routing_strategy=strategy,
            primary=primary_rec,
            alternatives=alternatives,
        )

        # Step 11: DB write unless dry_run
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

        # Step 12: cache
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
