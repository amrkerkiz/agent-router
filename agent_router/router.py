"""Routing pipeline for Agent Router."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from uuid import uuid4

from cashews import cache

from agent_router import metrics
from agent_router.bandit import LinUCBBandit
from agent_router.combiner import combine
from agent_router.config import Settings
from agent_router.db import DatabaseConnection
from agent_router.embed import CachedEmbedder
from agent_router.hybrid import TaskAnalysis, analyse_task
from agent_router.rules import RuleEngine
from agent_router.schemas import (
    AgentRecommendation,
    AgentScores,
    ComplexityTier,
    ModelProvider,
    ReasoningLevel,
    RouteContext,
    RouteRequest,
    RouteResponse,
    RoutingStrategy,
    RuleEffect,
    TaskFamily,
)
from agent_router.semantic import SemanticScorer

_FALLBACK_AGENT = AgentRecommendation(
    agent_id="unknown",
    agent_name="Unknown",
    confidence=0.0,
    reasoning="No agents registered.",
)
_ROUTE_CACHE_NAMESPACE_KEY = "route-cache:catalog-namespace"
_ROUTE_CACHE_SCHEMA_VERSION = "v2"


@dataclass(frozen=True)
class RouteLogEntry:
    """Persisted representation of a routing decision."""

    request_id: str
    task: str
    chosen_agent_id: str
    strategy: str
    confidence: float
    latency_ms: float
    created_at: str
    alternatives: list[AgentRecommendation]
    task_family: TaskFamily
    complexity_score: float
    complexity_tier: ComplexityTier
    assigned_model: str
    assigned_provider: ModelProvider
    assigned_reasoning_level: ReasoningLevel | None


def _serialise_context(context: RouteContext | None) -> str:
    """Return a canonical context representation for cache key construction."""
    if context is None:
        return "null"
    payload = context.model_dump(mode="json")
    payload["tags"] = sorted(payload.get("tags", []))
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _cache_key(task: str, top_k: int, context: RouteContext | None) -> str:
    raw = f"{task}|{top_k}|{_serialise_context(context)}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _determine_strategy(
    semantic_scores: dict[str, float],
    bandit_scores: dict[str, float],
    rule_effect: RuleEffect | None,
) -> RoutingStrategy:
    """Pick routing strategy based on the score sources and rule effect."""
    if rule_effect == RuleEffect.prepend:
        return RoutingStrategy.rule_prepend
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
        self._agent_map: dict[str, str] = {}
        self._rule_engine = RuleEngine([])

    def replace_agents(self, agent_map: dict[str, str]) -> None:
        """Replace the in-memory agent catalog used by the hot path."""
        self._agent_map = dict(agent_map)

    def upsert_agent(self, agent_id: str, agent_name: str) -> None:
        """Upsert one agent in the in-memory catalog."""
        self._agent_map[agent_id] = agent_name

    def delete_agent(self, agent_id: str) -> None:
        """Remove one agent from the in-memory catalog."""
        self._agent_map.pop(agent_id, None)

    def replace_rule_engine(self, rule_engine: RuleEngine) -> None:
        """Replace the in-memory rule engine."""
        self._rule_engine = rule_engine

    async def ensure_cache_namespace(self) -> str:
        """Return the shared cache namespace used to isolate route-cache generations."""
        namespace = await cache.get(_ROUTE_CACHE_NAMESPACE_KEY, default=None)
        if namespace is None:
            namespace = f"{_ROUTE_CACHE_SCHEMA_VERSION}:{uuid4()}"
            await cache.set(_ROUTE_CACHE_NAMESPACE_KEY, namespace)
        return str(namespace)

    async def invalidate_route_cache(self) -> None:
        """Advance the shared route-cache namespace after catalog or rule changes."""
        await cache.set(_ROUTE_CACHE_NAMESPACE_KEY, f"{_ROUTE_CACHE_SCHEMA_VERSION}:{uuid4()}")

    async def _get_cached(
        self,
        key: str,
        ttl: float,
        *,
        record_metrics: bool,
    ) -> RouteResponse | None:
        """Return a cached response if still valid, otherwise None."""
        if ttl <= 0:
            return None
        cached = await cache.get(key, default=None)
        if cached is not None:
            if record_metrics:
                metrics.route_cache_lookups_total.labels(result="hit").inc()
                metrics.route_cache_hits_total.inc()
            cached_response = RouteResponse.model_validate(cached)
            if record_metrics:
                metrics.routings_total.labels(
                    strategy=RoutingStrategy.cache_hit.value,
                    agent_id=cached_response.primary.agent_id,
                ).inc()
            return RouteResponse(
                request_id=str(uuid4()),
                routing_strategy=RoutingStrategy.cache_hit,
                cache_hit=True,
                primary=cached_response.primary,
                alternatives=cached_response.alternatives,
                task_profile=cached_response.task_profile,
                complexity=cached_response.complexity,
                model_assignment=cached_response.model_assignment,
                decomposition=cached_response.decomposition,
            )
        if record_metrics:
            metrics.route_cache_lookups_total.labels(result="miss").inc()
        return None

    def _build_recommendation(
        self,
        agent_id: str,
        score: float,
        semantic_scores: dict[str, float],
        bandit_scores: dict[str, float],
        reason: str,
    ) -> AgentRecommendation:
        """Build one recommendation object."""
        return AgentRecommendation(
            agent_id=agent_id,
            agent_name=self._agent_map.get(agent_id, agent_id),
            confidence=min(1.0, max(0.0, score)),
            reasoning=reason,
            scores=AgentScores(
                semantic=semantic_scores.get(agent_id),
                bandit=bandit_scores.get(agent_id),
                combined=score,
            ),
        )

    def _build_recs(
        self,
        ranked: list[tuple[str, float]],
        semantic_scores: dict[str, float],
        bandit_scores: dict[str, float],
        top_k: int,
        reason: str,
    ) -> tuple[AgentRecommendation, list[AgentRecommendation]]:
        """Build primary and alternative recommendations from ranked scores."""
        if not ranked:
            return _FALLBACK_AGENT, []
        primary = self._build_recommendation(
            ranked[0][0], ranked[0][1], semantic_scores, bandit_scores, reason
        )
        alternatives = [
            self._build_recommendation(agent_id, score, semantic_scores, bandit_scores, reason)
            for agent_id, score in ranked[1:top_k]
        ]
        return primary, alternatives

    def _apply_prepend(
        self,
        ranked: list[tuple[str, float]],
        matched_agents: list[str],
        semantic_scores: dict[str, float],
        bandit_scores: dict[str, float],
    ) -> list[tuple[str, float]]:
        """Move prepend-matched agents to the front while preserving score data."""
        if not matched_agents:
            return ranked
        score_map = {agent_id: score for agent_id, score in ranked}
        preferred = self._preferred_agents(ranked, matched_agents, score_map)
        preferred_ids = {agent_id for agent_id, _score in preferred}
        if not preferred:
            return ranked
        self._ensure_prepend_scores(preferred, semantic_scores, bandit_scores, score_map)
        return preferred + [
            (agent_id, score) for agent_id, score in ranked if agent_id not in preferred_ids
        ]

    def _preferred_agents(
        self,
        ranked: list[tuple[str, float]],
        matched_agents: list[str],
        score_map: dict[str, float],
    ) -> list[tuple[str, float]]:
        """Build the ordered list of prepend-preferred agents."""
        default_score = max((score for _agent_id, score in ranked), default=1.0)
        return [
            (agent_id, score_map.get(agent_id, default_score))
            for agent_id in matched_agents
            if agent_id in self._agent_map
        ]

    def _ensure_prepend_scores(
        self,
        preferred: list[tuple[str, float]],
        semantic_scores: dict[str, float],
        bandit_scores: dict[str, float],
        score_map: dict[str, float],
    ) -> None:
        """Make sure prepended agents still have complete score payloads."""
        for agent_id, score in preferred:
            semantic_scores.setdefault(agent_id, semantic_scores.get(agent_id, 0.0))
            bandit_scores.setdefault(agent_id, bandit_scores.get(agent_id, 0.0))
            score_map[agent_id] = score

    async def _route_exclusive(
        self,
        matched_agents: list[str],
        request_id: str,
        key: str,
        ttl: float,
        record_metrics: bool,
        analysis: TaskAnalysis,
    ) -> RouteResponse:
        """Short-circuit and return an exclusive rule response."""
        primary_id = matched_agents[0] if matched_agents else "unknown"
        response = RouteResponse(
            request_id=request_id,
            routing_strategy=RoutingStrategy.rule_exclusive,
            primary=AgentRecommendation(
                agent_id=primary_id,
                agent_name=self._agent_map.get(primary_id, primary_id),
                confidence=1.0,
                reasoning="Exclusive rule match.",
            ),
            alternatives=[],
            task_profile=analysis.task_profile,
            complexity=analysis.complexity,
            model_assignment=analysis.model_assignment,
            decomposition=analysis.decomposition,
        )
        if ttl > 0:
            await cache.set(key, response.model_dump(mode="json"), expire=ttl)
        if record_metrics:
            metrics.routings_total.labels(
                strategy=RoutingStrategy.rule_exclusive.value,
                agent_id=primary_id,
            ).inc()
        return response

    async def route(self, payload: RouteRequest) -> RouteResponse:
        """Execute the routing pipeline."""
        options = payload.options
        top_k = options.top_k if options else 3
        dry_run = options.dry_run if options else False
        record_routing_metrics = not dry_run
        ttl = self._settings.route_cache_ttl_s if not dry_run else 0
        namespace = await self.ensure_cache_namespace()
        key = _cache_key(f"{namespace}:{payload.task}", top_k, payload.context)

        cached = await self._get_cached(key, ttl, record_metrics=record_routing_metrics)
        if cached is not None:
            return cached

        request_id = str(uuid4())
        agent_ids = list(self._agent_map.keys())
        analysis = analyse_task(payload.task)
        matched_agents, rule_effect = self._rule_engine.evaluate(payload.task, payload.context)

        if rule_effect == RuleEffect.exclusive:
            return await self._route_exclusive(
                matched_agents=matched_agents,
                request_id=request_id,
                key=key,
                ttl=ttl,
                record_metrics=record_routing_metrics,
                analysis=analysis,
            )

        if not agent_ids:
            return RouteResponse(
                request_id=request_id,
                routing_strategy=RoutingStrategy.combined,
                primary=_FALLBACK_AGENT,
                alternatives=[],
                task_profile=analysis.task_profile,
                complexity=analysis.complexity,
                model_assignment=analysis.model_assignment,
                decomposition=analysis.decomposition,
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
        ranked = self._apply_prepend(ranked, matched_agents, semantic_scores, bandit_scores)

        strategy = _determine_strategy(semantic_scores, bandit_scores, rule_effect)
        reasoning = (
            "Prepend rule match with semantic + bandit scoring."
            if strategy == RoutingStrategy.rule_prepend
            else "Combined semantic + bandit score."
        )
        primary_rec, alternatives = self._build_recs(
            ranked,
            semantic_scores,
            bandit_scores,
            top_k,
            reasoning,
        )
        response = RouteResponse(
            request_id=request_id,
            routing_strategy=str(strategy),
            primary=primary_rec,
            alternatives=alternatives,
            task_profile=analysis.task_profile,
            complexity=analysis.complexity,
            model_assignment=analysis.model_assignment,
            decomposition=analysis.decomposition,
        )
        if record_routing_metrics:
            metrics.routings_total.labels(
                strategy=strategy.value,
                agent_id=primary_rec.agent_id,
            ).inc()

        if ttl > 0:
            await cache.set(key, response.model_dump(mode="json"), expire=ttl)

        return response


def build_route_log_entry(
    payload: RouteRequest,
    response: RouteResponse,
    latency_ms: float,
    created_at: str,
) -> RouteLogEntry:
    """Convert a route response into a persisted routing-log payload."""
    return RouteLogEntry(
        request_id=response.request_id,
        task=payload.task,
        chosen_agent_id=response.primary.agent_id,
        strategy=response.routing_strategy,
        confidence=response.primary.confidence,
        latency_ms=latency_ms,
        created_at=created_at,
        alternatives=response.alternatives,
        task_family=response.task_profile.family,
        complexity_score=response.complexity.score,
        complexity_tier=response.complexity.tier,
        assigned_model=response.model_assignment.model_id,
        assigned_provider=response.model_assignment.provider,
        assigned_reasoning_level=response.model_assignment.reasoning_level,
    )


async def persist_routing_log(
    conn: DatabaseConnection,
    entry: RouteLogEntry,
) -> None:
    """Write a routing decision and its alternatives to the database."""
    routing_log_id = str(uuid4())
    result = await conn.execute(
        """INSERT INTO routing_log
           (id, request_id, task, chosen_agent_id, strategy, confidence, latency_ms, created_at,
            complexity_score, complexity_tier, task_family, assigned_model, assigned_provider,
            assigned_reasoning_level)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(request_id) DO NOTHING""",
        (
            routing_log_id,
            entry.request_id,
            entry.task,
            entry.chosen_agent_id,
            entry.strategy,
            entry.confidence,
            entry.latency_ms,
            entry.created_at,
            entry.complexity_score,
            str(entry.complexity_tier),
            str(entry.task_family),
            entry.assigned_model,
            str(entry.assigned_provider),
            str(entry.assigned_reasoning_level)
            if entry.assigned_reasoning_level is not None
            else None,
        ),
    )
    if result.rowcount <= 0:
        return
    for rank, alternative in enumerate(entry.alternatives, start=2):
        await conn.execute(
            """INSERT INTO routing_log_alternatives (id, routing_log_id, agent_id, score, rank)
               VALUES (?, ?, ?, ?, ?)""",
            (
                str(uuid4()),
                routing_log_id,
                alternative.agent_id,
                alternative.confidence,
                rank,
            ),
        )
