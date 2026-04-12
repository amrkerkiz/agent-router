"""Hybrid task profiling and advisory model assignment."""

from __future__ import annotations

import re
from dataclasses import dataclass

from agent_router.schemas import (
    ComplexityAssessment,
    ComplexityTier,
    ModelAssignment,
    ModelProvider,
    ReasoningLevel,
    TaskDecomposition,
    TaskFamily,
    TaskProfile,
)

_CODING_KEYWORDS = (
    "api",
    "bug",
    "build",
    "class",
    "code",
    "codex",
    "compile",
    "debug",
    "endpoint",
    "exception",
    "function",
    "migration",
    "patch",
    "refactor",
    "schema",
    "sql",
    "stack trace",
    "test",
    "traceback",
    "typescript",
    "python",
    "javascript",
)
_REASONING_KEYWORDS = (
    "analyze",
    "compare",
    "decide",
    "evaluate",
    "explain",
    "outline",
    "plan",
    "prioritize",
    "recommend",
    "research",
    "strategy",
    "tradeoff",
)
_FILENAME_PATTERN = re.compile(r"\b[\w-]+\.(?:py|ts|tsx|js|jsx|json|yaml|yml|sql|md)\b", re.I)
_STACKTRACE_PATTERN = re.compile(r"\b(?:traceback|exception|error:|line \d+)\b", re.I)
_CODE_FENCE_PATTERN = re.compile(r"```|@@|\bdiff\b", re.I)
_MULTISTEP_PATTERN = re.compile(
    r"(?im)^\s*(?:[-*]|\d+[.)])\s+|\b(?:first|second|third|then|finally|after that)\b"
)
_ADVISORY_MODEL_MATRIX: dict[
    TaskFamily, dict[ComplexityTier, tuple[str, ModelProvider, ReasoningLevel | None]]
] = {
    TaskFamily.coding: {
        ComplexityTier.simple: (
            "claude-haiku-4-5-20251001",
            ModelProvider.anthropic,
            None,
        ),
        ComplexityTier.standard: ("gpt-5.4", ModelProvider.openai, ReasoningLevel.low),
        ComplexityTier.complex: (
            "gpt-5.4",
            ModelProvider.openai,
            ReasoningLevel.medium,
        ),
        ComplexityTier.expert: ("gpt-5.4", ModelProvider.openai, ReasoningLevel.high),
    },
    TaskFamily.reasoning: {
        ComplexityTier.simple: ("claude-sonnet-4-5-20250929", ModelProvider.anthropic, None),
        ComplexityTier.standard: ("gpt-5.4", ModelProvider.openai, ReasoningLevel.low),
        ComplexityTier.complex: ("gpt-5.4", ModelProvider.openai, ReasoningLevel.medium),
        ComplexityTier.expert: ("gpt-5.4", ModelProvider.openai, ReasoningLevel.high),
    },
    TaskFamily.general: {
        ComplexityTier.simple: (
            "claude-haiku-4-5-20251001",
            ModelProvider.anthropic,
            None,
        ),
        ComplexityTier.standard: ("claude-sonnet-4-5-20250929", ModelProvider.anthropic, None),
        ComplexityTier.complex: ("claude-sonnet-4-5-20250929", ModelProvider.anthropic, None),
        ComplexityTier.expert: ("claude-opus-4-6", ModelProvider.anthropic, None),
    },
}


@dataclass(frozen=True)
class TaskAnalysis:
    """Combined task analysis returned for each routed request."""

    task_profile: TaskProfile
    complexity: ComplexityAssessment
    model_assignment: ModelAssignment
    decomposition: TaskDecomposition


def analyse_task(task: str) -> TaskAnalysis:
    """Build the full hybrid routing analysis for *task*."""
    profile = _classify_task_family(task)
    complexity = _assess_complexity(task, profile)
    decomposition = _decompose_task(task, complexity)
    model_assignment = _assign_model(profile, complexity)
    return TaskAnalysis(
        task_profile=profile,
        complexity=complexity,
        model_assignment=model_assignment,
        decomposition=decomposition,
    )


def _classify_task_family(task: str) -> TaskProfile:
    lowered = task.lower()
    coding_hits = _keyword_hits(lowered, _CODING_KEYWORDS)
    reasoning_hits = _keyword_hits(lowered, _REASONING_KEYWORDS)
    signals, hard_coding_signal = _classification_signals(task, coding_hits, reasoning_hits)
    family = _resolve_task_family(
        signals=signals,
        coding_hits=coding_hits,
        reasoning_hits=reasoning_hits,
        hard_coding_signal=hard_coding_signal,
    )
    return TaskProfile(family=family, signals=signals)


def _assess_complexity(task: str, profile: TaskProfile) -> ComplexityAssessment:
    lowered = task.lower()
    signals = list(profile.signals)
    length_score = min(len(task) / 1200.0, 1.0) * 0.25
    multistep_markers = _multistep_marker_count(task)
    multi_step_score = min(multistep_markers / 4.0, 1.0) * 0.25
    reasoning_hits = _keyword_hits(lowered, _REASONING_KEYWORDS)
    cognitive_score = min(reasoning_hits / 5.0, 1.0) * 0.30
    technical_hits = _keyword_hits(lowered, _CODING_KEYWORDS)
    technical_score = min(technical_hits / 5.0, 1.0) * 0.20
    if (
        _FILENAME_PATTERN.search(task)
        or _STACKTRACE_PATTERN.search(task)
        or _CODE_FENCE_PATTERN.search(task)
    ):
        technical_score = min(0.20, technical_score + 0.10)

    if length_score >= 0.15:
        signals.append("long_prompt")
    if multi_step_score > 0:
        signals.append("multi_step")
    if cognitive_score >= 0.12:
        signals.append("analytical")
    if technical_score >= 0.08:
        signals.append("technical")
    if profile.family == TaskFamily.coding and technical_hits >= 3:
        signals.append("coding_heavy")

    score = min(1.0, length_score + multi_step_score + cognitive_score + technical_score)
    return ComplexityAssessment(score=score, tier=_tier_for_score(score), signals=_unique(signals))


def _decompose_task(task: str, complexity: ComplexityAssessment) -> TaskDecomposition:
    should_split = complexity.score >= 0.65 or _multistep_marker_count(task) > 0
    if not should_split:
        return TaskDecomposition(multi_step=False, subtasks=[])

    parts = _split_task(task)
    if len(parts) <= 1:
        return TaskDecomposition(multi_step=False, subtasks=[])
    return TaskDecomposition(multi_step=True, subtasks=parts[:5])


def _assign_model(profile: TaskProfile, complexity: ComplexityAssessment) -> ModelAssignment:
    tier = complexity.tier
    model_id, provider, reasoning_level = _ADVISORY_MODEL_MATRIX[profile.family][tier]
    rationale = f"{profile.family.value} task with {tier.value} complexity."
    return ModelAssignment(
        model_id=model_id,
        provider=provider,
        reasoning_level=reasoning_level,
        advisory=True,
        rationale=rationale,
        task_family=profile.family,
    )


def _classification_signals(
    task: str,
    coding_hits: int,
    reasoning_hits: int,
) -> tuple[list[str], bool]:
    signals: list[str] = []
    hard_coding_signal = False
    signal_checks = (
        ("code_fence", _CODE_FENCE_PATTERN.search(task)),
        ("filename", _FILENAME_PATTERN.search(task)),
        ("stack_trace", _STACKTRACE_PATTERN.search(task)),
    )
    for signal_name, matched in signal_checks:
        if matched:
            signals.append(signal_name)
            hard_coding_signal = True
    if coding_hits:
        signals.append("coding_keywords")
    if reasoning_hits:
        signals.append("reasoning_keywords")
    if _multistep_marker_count(task) > 0:
        signals.append("multi_step_markers")
    return signals, hard_coding_signal


def _resolve_task_family(
    *,
    signals: list[str],
    coding_hits: int,
    reasoning_hits: int,
    hard_coding_signal: bool,
) -> TaskFamily:
    if hard_coding_signal or coding_hits >= 4 or (coding_hits >= 1 and reasoning_hits == 0):
        return TaskFamily.coding
    if (reasoning_hits >= 2 and reasoning_hits >= coding_hits) or (
        reasoning_hits >= 1 and "multi_step_markers" in signals
    ):
        return TaskFamily.reasoning
    if coding_hits >= 1:
        return TaskFamily.coding
    return TaskFamily.general


def _keyword_hits(lowered: str, keywords: tuple[str, ...]) -> int:
    return sum(1 for keyword in keywords if keyword in lowered)


def _multistep_marker_count(task: str) -> int:
    lowered = task.lower()
    explicit_markers = len(_MULTISTEP_PATTERN.findall(lowered))
    sentence_markers = task.count(". ")
    comma_markers = 2 if task.count(",") >= 2 else 0
    conjunction_markers = 1 if " and " in lowered and len(task) > 80 else 0
    return explicit_markers + min(sentence_markers, 2) + comma_markers + conjunction_markers


def _tier_for_score(score: float) -> ComplexityTier:
    if score < 0.25:
        return ComplexityTier.simple
    if score < 0.50:
        return ComplexityTier.standard
    if score < 0.75:
        return ComplexityTier.complex
    return ComplexityTier.expert


def _split_task(task: str) -> list[str]:
    raw_parts = re.split(
        r"(?im)^\s*(?:[-*]|\d+[.)])\s+|(?<=\.)\s+|\bthen\b|(?<=:)\s+",
        task,
    )
    cleaned = [_clean_subtask(part) for part in raw_parts if _clean_subtask(part)]
    return _unique(cleaned)


def _clean_subtask(part: str) -> str:
    cleaned = re.sub(r"\s+", " ", part).strip(" -:\n\t")
    if len(cleaned) < 8:
        return ""
    return cleaned


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
