"""Tests for hybrid task profiling and advisory model assignment."""

from agent_router.hybrid import analyse_task
from agent_router.schemas import ComplexityTier, ReasoningLevel, TaskFamily


def test_given_coding_task_when_analysed_then_family_is_coding() -> None:
    analysis = analyse_task("Debug the Python API error in server.py and add a failing test.")
    assert analysis.task_profile.family == TaskFamily.coding
    assert analysis.model_assignment.model_id in {"claude-haiku-4-5-20251001", "gpt-5.4"}


def test_given_reasoning_task_when_analysed_then_reasoning_model_is_assigned() -> None:
    analysis = analyse_task("Analyze the tradeoffs, compare options, and recommend a rollout plan.")
    assert analysis.task_profile.family == TaskFamily.reasoning
    assert analysis.model_assignment.model_id == "gpt-5.4"
    assert analysis.model_assignment.reasoning_level == ReasoningLevel.low


def test_given_simple_general_task_when_analysed_then_haiku_is_assigned() -> None:
    analysis = analyse_task("Summarize this message for me.")
    assert analysis.task_profile.family == TaskFamily.general
    assert analysis.complexity.tier == ComplexityTier.simple
    assert analysis.model_assignment.model_id == "claude-haiku-4-5-20251001"


def test_given_multistep_complex_task_when_analysed_then_decomposition_is_returned() -> None:
    analysis = analyse_task(
        "1. Research the current architecture. 2. Compare three migration options. "
        "3. Recommend the best path and explain the tradeoffs in detail."
    )
    assert analysis.decomposition.multi_step is True
    assert len(analysis.decomposition.subtasks) >= 2


def test_given_expert_coding_task_when_analysed_then_high_reasoning_is_used() -> None:
    analysis = analyse_task(
        "Refactor the TypeScript API gateway, debug the stack trace, update the schema, "
        "compare migration strategies, and produce a rollout plan with risks and tests."
    )
    assert analysis.task_profile.family == TaskFamily.coding
    assert analysis.complexity.tier in {ComplexityTier.complex, ComplexityTier.expert}
    if analysis.complexity.tier == ComplexityTier.expert:
        assert analysis.model_assignment.reasoning_level == ReasoningLevel.high
