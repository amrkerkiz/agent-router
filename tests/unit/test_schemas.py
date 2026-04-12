import pytest
from pydantic import ValidationError

from agent_router.schemas import (
    AgentRecommendation,
    ComplexityAssessment,
    ComplexityTier,
    FeedbackRequest,
    ModelAssignment,
    ModelProvider,
    OutcomeEnum,
    ReasoningLevel,
    RouteOptions,
    RouteRequest,
    RoutingStrategy,
    TaskDecomposition,
    TaskFamily,
    TaskProfile,
)


def test_given_valid_task_when_building_route_request_then_succeeds() -> None:
    req = RouteRequest(task="implement OAuth2 PKCE")
    assert req.task == "implement OAuth2 PKCE"
    assert req.context is None
    assert req.options is None


def test_given_task_with_surrounding_whitespace_when_building_route_request_then_strips() -> None:
    req = RouteRequest(task="  implement OAuth2 PKCE  ")
    assert req.task == "implement OAuth2 PKCE"


def test_given_empty_task_when_building_route_request_then_raises() -> None:
    with pytest.raises(ValidationError):
        RouteRequest(task="")


def test_given_whitespace_task_when_building_route_request_then_raises() -> None:
    with pytest.raises(ValidationError):
        RouteRequest(task="   \n\t")


def test_given_task_over_8192_chars_when_building_route_request_then_raises() -> None:
    with pytest.raises(ValidationError):
        RouteRequest(task="x" * 8193)


def test_given_task_of_exactly_8192_chars_when_building_route_request_then_succeeds() -> None:
    RouteRequest(task="x" * 8192)


def test_given_route_options_when_top_k_zero_then_raises() -> None:
    with pytest.raises(ValidationError):
        RouteOptions(top_k=0)


def test_given_route_options_when_top_k_over_ten_then_raises() -> None:
    with pytest.raises(ValidationError):
        RouteOptions(top_k=11)


def test_given_confidence_out_of_range_when_building_recommendation_then_raises() -> None:
    with pytest.raises(ValidationError):
        AgentRecommendation(
            agent_id="a",
            agent_name="A",
            confidence=1.1,
            reasoning="ok",
        )


def test_given_valid_feedback_when_building_request_then_succeeds() -> None:
    req = FeedbackRequest(
        request_id="abc-123",
        agent_id="coder",
        outcome=OutcomeEnum.success,
    )
    assert req.outcome == OutcomeEnum.success


def test_given_invalid_outcome_when_building_feedback_then_raises() -> None:
    with pytest.raises(ValidationError):
        FeedbackRequest(request_id="x", agent_id="y", outcome="unknown")


def test_given_optional_feedback_fields_when_building_request_then_succeeds() -> None:
    req = FeedbackRequest(
        request_id="abc-123",
        agent_id="coder",
        outcome=OutcomeEnum.success,
        latency_ms=123.4,
        quality_score=0.8,
    )
    assert req.latency_ms == 123.4
    assert req.quality_score == 0.8


def test_given_invalid_feedback_quality_score_when_building_request_then_raises() -> None:
    with pytest.raises(ValidationError):
        FeedbackRequest(
            request_id="abc-123",
            agent_id="coder",
            outcome=OutcomeEnum.success,
            quality_score=1.1,
        )


def test_given_negative_latency_when_building_feedback_request_then_raises() -> None:
    with pytest.raises(ValidationError):
        FeedbackRequest(
            request_id="abc-123",
            agent_id="coder",
            outcome=OutcomeEnum.success,
            latency_ms=-1.0,
        )


def test_routing_strategy_enum_contains_all_six_values() -> None:
    values = {strategy.value for strategy in RoutingStrategy}
    assert values == {
        "rule_exclusive",
        "rule_prepend",
        "semantic_only",
        "bandit_only",
        "combined",
        "cache_hit",
    }


def test_task_family_enum_contains_expected_values() -> None:
    values = {family.value for family in TaskFamily}
    assert values == {"general", "reasoning", "coding"}


def test_given_valid_complexity_when_building_assessment_then_succeeds() -> None:
    assessment = ComplexityAssessment(score=0.6, tier=ComplexityTier.complex, signals=["technical"])
    assert assessment.tier == ComplexityTier.complex


def test_given_reasoning_model_assignment_when_built_then_reasoning_level_is_preserved() -> None:
    assignment = ModelAssignment(
        model_id="chatgpt-5.4",
        provider=ModelProvider.openai,
        reasoning_level=ReasoningLevel.medium,
        advisory=True,
        rationale="reasoning task with complex complexity.",
        task_family=TaskFamily.reasoning,
    )
    assert assignment.reasoning_level == ReasoningLevel.medium


def test_given_task_decomposition_when_subtasks_provided_then_succeeds() -> None:
    decomposition = TaskDecomposition(multi_step=True, subtasks=["Collect data", "Write summary"])
    assert decomposition.multi_step is True
    assert decomposition.subtasks[0] == "Collect data"


def test_given_task_profile_when_created_then_signals_are_retained() -> None:
    profile = TaskProfile(family=TaskFamily.coding, signals=["coding_keywords", "filename"])
    assert profile.signals == ["coding_keywords", "filename"]
