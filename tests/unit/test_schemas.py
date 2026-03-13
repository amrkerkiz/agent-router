import pytest
from pydantic import ValidationError

from agent_router.schemas import (
    AgentRecommendation,
    FeedbackRequest,
    OutcomeEnum,
    RouteOptions,
    RouteRequest,
    RoutingStrategy,
)


def test_given_valid_task_when_building_route_request_then_succeeds() -> None:
    req = RouteRequest(task="implement OAuth2 PKCE")
    assert req.task == "implement OAuth2 PKCE"
    assert req.context is None
    assert req.options is None


def test_given_empty_task_when_building_route_request_then_raises() -> None:
    with pytest.raises(ValidationError):
        RouteRequest(task="")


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
