"""Pydantic schemas for Agent Router."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator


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


class TaskFamily(StrEnum):
    """Task families used for advisory model assignment."""

    general = "general"
    reasoning = "reasoning"
    coding = "coding"


class ComplexityTier(StrEnum):
    """Bucketed complexity tiers for frontend display and advisory routing."""

    simple = "simple"
    standard = "standard"
    complex = "complex"
    expert = "expert"


class ReasoningLevel(StrEnum):
    """Explicit reasoning levels for advisory ChatGPT model assignments."""

    low = "low"
    medium = "medium"
    high = "high"


class ModelProvider(StrEnum):
    """Supported advisory model providers."""

    anthropic = "anthropic"
    openai = "openai"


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

    @field_validator("task", mode="before")
    @classmethod
    def strip_task(cls, value: object) -> object:
        """Normalize task text before length validation runs."""
        if isinstance(value, str):
            return value.strip()
        return value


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


class TaskProfile(BaseModel):
    """Classification metadata derived from the raw task text."""

    family: TaskFamily
    signals: list[str] = Field(default_factory=list)


class ComplexityAssessment(BaseModel):
    """Deterministic task complexity assessment."""

    score: float = Field(ge=0.0, le=1.0)
    tier: ComplexityTier
    signals: list[str] = Field(default_factory=list)


class ModelAssignment(BaseModel):
    """Advisory model assignment returned alongside the chosen agent."""

    model_id: str
    provider: ModelProvider
    reasoning_level: ReasoningLevel | None = None
    advisory: bool = True
    rationale: str
    task_family: TaskFamily


class TaskDecomposition(BaseModel):
    """Optional task decomposition for complex, multi-step prompts."""

    multi_step: bool = False
    subtasks: list[str] = Field(default_factory=list)


class RouteDecision(BaseModel):
    """Top-level response model for route decisions."""

    request_id: str
    strategy: RoutingStrategy
    recommended: AgentRecommendation
    alternatives: list[AgentRecommendation] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    """Feedback payload for model outcome learning."""

    request_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    outcome: OutcomeEnum
    latency_ms: float | None = Field(default=None, ge=0.0)
    quality_score: float | None = Field(default=None, ge=0.0, le=1.0)


class RouteResponse(BaseModel):
    """Response model for the /route endpoint."""

    request_id: str
    routing_strategy: str
    cache_hit: bool = False
    primary: AgentRecommendation
    alternatives: list[AgentRecommendation] = Field(default_factory=list)
    task_profile: TaskProfile
    complexity: ComplexityAssessment
    model_assignment: ModelAssignment
    decomposition: TaskDecomposition


class AgentUpsert(BaseModel):
    """Request body for creating or updating an agent."""

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)
    anchor_phrases: list[str] = Field(default_factory=list)


class RuleUpsert(BaseModel):
    """Request body for creating or updating a routing rule."""

    rule_type: RuleType
    effect: RuleEffect
    agent_id: str = Field(min_length=1)
    pattern: str | None = None
    priority: int = 10


class FeedbackAck(BaseModel):
    """Acknowledgement returned when feedback is accepted."""

    accepted: bool = True
    queued_for_processing: bool = True
    request_id: str


class DashboardSummary(BaseModel):
    """Frontend-friendly operational summary for the main dashboard."""

    service_status: str
    liveness_status: str
    readiness_status: str
    components: dict[str, Any] = Field(default_factory=dict)
    embed_provider: str
    throughput: dict[str, float | int | None] = Field(default_factory=dict)
    latency_ms: dict[str, float | None] = Field(default_factory=dict)
    cache: dict[str, float | int | None] = Field(default_factory=dict)
    feedback_queue_depth: int = 0
    most_common_routing_strategy: str | None = None
    top_advisory_model: str | None = None
    last_updated: str


class DashboardActivityAlternative(BaseModel):
    """Alternative recommendation entry for recent routing activity."""

    agent_id: str
    agent_name: str
    confidence: float = Field(ge=0.0, le=1.0)
    rank: int = Field(ge=2)


class RecentRoutingEvent(BaseModel):
    """One recent routing event exposed to the dashboard."""

    request_id: str
    task_preview: str
    chosen_agent_id: str
    chosen_agent_name: str
    confidence: float = Field(ge=0.0, le=1.0)
    routing_strategy: str
    task_family: TaskFamily | None = None
    complexity_tier: ComplexityTier | None = None
    complexity_score: float | None = Field(default=None, ge=0.0, le=1.0)
    assigned_model: str | None = None
    assigned_provider: ModelProvider | None = None
    assigned_reasoning_level: ReasoningLevel | None = None
    created_at: str
    alternatives: list[DashboardActivityAlternative] = Field(default_factory=list)


class DashboardActivityResponse(BaseModel):
    """Recent routing activity list for dashboard rendering."""

    total: int = Field(ge=0)
    items: list[RecentRoutingEvent] = Field(default_factory=list)


class ScalingEvidenceItem(BaseModel):
    """Curated scaling or benchmark evidence block."""

    id: str
    title: str
    status: str
    source_file: str
    timestamp: str | None = None
    stale: bool = False
    interpretation: str
    summary: dict[str, Any] = Field(default_factory=dict)


class ScalingEvidenceResponse(BaseModel):
    """Scaling evidence payload for the frontend dashboard."""

    status: str
    last_updated: str
    items: list[ScalingEvidenceItem] = Field(default_factory=list)
