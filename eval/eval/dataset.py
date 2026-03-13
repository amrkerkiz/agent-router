from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class BenchmarkTask:
    id: str
    prompt: str
    agent_id: str
    input_tokens: int
    output_tokens: int
    difficulty: float


_SCENARIOS: tuple[str, ...] = (
    "for the billing service before Friday's release",
    "for a production bugfix that is blocking onboarding",
    "for a multi-team initiative with explicit acceptance criteria",
    "for a customer escalation that needs a concise handoff",
    "for an internal platform migration with observability requirements",
    "for a fast-moving incident review with incomplete documentation",
    "for a legacy code path that still serves enterprise tenants",
    "for a launch checklist that spans API and worker components",
    "for a post-release cleanup task with rollback constraints",
    "for a dashboard update requested by product leadership",
)


def _rewrite_anchor(anchor: str, index: int) -> str:
    verbs = (
        "Need help to",
        "Please",
        "Can you",
        "We should",
        "Looking for someone to",
        "I need a teammate to",
        "Could you",
        "Please help us",
        "We need to",
        "Looking to",
    )
    suffixes = (
        "while keeping the existing API stable.",
        "and note any risks before merging.",
        "with enough detail for another engineer to pick it up.",
        "without increasing the response-time budget.",
        "and capture the follow-up work we should track.",
        "while preserving the current deployment window.",
        "and explain the tradeoffs in plain language.",
        "under the current compliance guardrails.",
        "with a lightweight validation plan for staging.",
        "and package the result for an engineering review.",
    )
    scenario = _SCENARIOS[index]
    return f"{verbs[index]} {anchor} {scenario} {suffixes[index]}"


def build_dataset() -> list[BenchmarkTask]:
    from .agents import AGENTS

    dataset: list[BenchmarkTask] = []
    for agent in AGENTS:
        for index, anchor in enumerate(agent.anchors):
            prompt = _rewrite_anchor(anchor, index)
            input_tokens = 700 + index * 90 + int(agent.expected_latency_ms // 50)
            output_tokens = 280 + index * 40 + int(agent.expected_latency_ms // 120)
            difficulty = round(0.35 + index * 0.05, 2)
            dataset.append(
                BenchmarkTask(
                    id=f"{agent.id}-{index + 1:02d}",
                    prompt=prompt,
                    agent_id=agent.id,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    difficulty=min(difficulty, 0.95),
                )
            )
    return dataset


def tasks_by_agent(tasks: list[BenchmarkTask] | None = None) -> dict[str, list[BenchmarkTask]]:
    grouped: dict[str, list[BenchmarkTask]] = defaultdict(list)
    for task in tasks or build_dataset():
        grouped[task.agent_id].append(task)
    return dict(grouped)
