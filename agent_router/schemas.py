"""Pydantic schemas for Agent Router."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class OutcomeEnum(StrEnum):
    """Supported feedback outcomes."""

    success = "success"
    failure = "failure"
    escalated = "escalated"
    skipped = "skipped"


class RoutingStrategy(StrEnum):
    """High-level routing strategies surfaced by the API."""

    rule_exclusive = "rule_exclusive"
    rule_prepend = "rule_prepend"
    semantic_only = "semantic_only"
    bandit_only = "bandit_only"
    combined = "combined"
    cache_hit = "cache_hit"


class RuleType(StrEnum):
    """Supported rule matching strategies."""

    keyword_match = "keyword_match"
    regex_match = "regex_match"
    metadata_equals = "metadata_equals"
    tag_any = "tag_any"
    always = "always"


class RuleEffect(StrEnum):
    """Effect applied when a rule matches."""

    exclusive = "exclusive"
    prepend = "prepend"


class RouteContext(BaseModel):
    """Optional request context sent by clients."""

    user_id: str | None = None
    session_id: str | None = None
    metadata: dict[str, Any] | None = None
    tags: list[str] = Field(default_factory=list)


class RouteOptions(BaseModel):
    """Options that tune route selection behavior."""

    top_k: int = Field(default=3, ge=1, le=10)
    dry_run: bool = False


class RouteRequest(BaseModel):
    """Request body for the routing endpoint."""

    task: str = Field(min_length=1, max_length=8192)
    context: RouteContext | None = None
    options: RouteOptions | None = None


class AgentScores(BaseModel):
    """Per-agent score breakdown used in route decisions."""

    rule: float | None = None
    semantic: float | None = None
    bandit: float | None = None
    combined: float | None = None


class AgentRecommendation(BaseModel):
    """Recommended agent payload returned by the API."""

    agent_id: str
    agent_name: str
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    scores: AgentScores | None = None


class RouteDecision(BaseModel):
    """Top-level response model for route decisions."""

    request_id: str
    strategy: RoutingStrategy
    recommended: AgentRecommendation
    alternatives: list[AgentRecommendation] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    """Feedback payload for model outcome learning."""

    request_id: str
    agent_id: str
    outcome: OutcomeEnum
    latency_ms: float | None = None
    quality_score: float | None = None


class RouteResponse(BaseModel):
    """Response model for the /route endpoint."""

    request_id: str
    routing_strategy: str
    cache_hit: bool = False
    primary: AgentRecommendation
    alternatives: list[AgentRecommendation] = Field(default_factory=list)


class AgentUpsert(BaseModel):
    """Request body for creating or updating an agent."""

    name: str
    description: str
    tags: list[str] = Field(default_factory=list)
    anchor_phrases: list[str] = Field(default_factory=list)


class RuleUpsert(BaseModel):
    """Request body for creating or updating a routing rule."""

    rule_type: RuleType
    effect: RuleEffect
    agent_id: str
    pattern: str | None = None
    priority: int = 10


class FeedbackAck(BaseModel):
    """Acknowledgement returned when feedback is accepted."""

    accepted: bool = True
    queued_for_processing: bool = True
    request_id: str
