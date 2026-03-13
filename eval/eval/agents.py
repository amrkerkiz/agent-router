from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelTier:
    name: str
    input_cost_per_mtok: float
    output_cost_per_mtok: float

    def task_cost(self, input_tok: int = 1_000, output_tok: int = 500) -> float:
        return (
            input_tok * self.input_cost_per_mtok + output_tok * self.output_cost_per_mtok
        ) / 1_000_000


TIERS: dict[str, ModelTier] = {
    "haiku": ModelTier("haiku", input_cost_per_mtok=0.25, output_cost_per_mtok=1.25),
    "sonnet": ModelTier("sonnet", input_cost_per_mtok=3.0, output_cost_per_mtok=15.0),
    "opus": ModelTier("opus", input_cost_per_mtok=15.0, output_cost_per_mtok=75.0),
}


@dataclass(frozen=True)
class Agent:
    id: str
    name: str
    tier: str
    anchors: tuple[str, ...]
    expected_latency_ms: float

    def task_cost(self, input_tok: int = 1_000, output_tok: int = 500) -> float:
        return TIERS[self.tier].task_cost(input_tok=input_tok, output_tok=output_tok)


NATURAL_DISTRIBUTION: dict[str, float] = {
    "coder": 0.30,
    "tester": 0.25,
    "reviewer": 0.15,
    "debugger": 0.15,
    "architect": 0.05,
    "security": 0.03,
    "devops": 0.05,
    "analyst": 0.02,
}


AGENTS: list[Agent] = [
    Agent(
        "coder",
        "Coder",
        "haiku",
        (
            "implement feature",
            "write function",
            "build api endpoint",
            "refactor module",
            "add database query",
            "integrate third party sdk",
            "write migration script",
            "optimize hot path",
            "add cli command",
            "update business logic",
        ),
        800.0,
    ),
    Agent(
        "tester",
        "Tester",
        "haiku",
        (
            "write unit tests",
            "add test coverage",
            "create integration test",
            "reproduce failing case",
            "write regression test",
            "test edge cases",
            "mock external api",
            "verify bug fix",
            "create fixture data",
            "improve assertions",
        ),
        600.0,
    ),
    Agent(
        "reviewer",
        "Reviewer",
        "sonnet",
        (
            "review pull request",
            "code review",
            "review architecture diff",
            "check correctness",
            "spot regression risks",
            "review refactor",
            "audit design tradeoffs",
            "inspect interface changes",
            "review migration plan",
            "validate implementation approach",
        ),
        2_000.0,
    ),
    Agent(
        "debugger",
        "Debugger",
        "sonnet",
        (
            "fix bug",
            "debug issue",
            "trace stack trace",
            "diagnose failing request",
            "find root cause",
            "investigate crash",
            "debug memory leak",
            "reproduce intermittent failure",
            "analyze logs",
            "fix flaky behavior",
        ),
        1_500.0,
    ),
    Agent(
        "architect",
        "Architect",
        "opus",
        (
            "design system",
            "architecture review",
            "plan service decomposition",
            "define platform strategy",
            "design event driven workflow",
            "choose persistence architecture",
            "review system boundaries",
            "propose scaling plan",
            "design multi tenant platform",
            "define long term roadmap",
        ),
        5_000.0,
    ),
    Agent(
        "security",
        "Security",
        "opus",
        (
            "security audit",
            "penetration test",
            "threat model service",
            "review auth flow",
            "analyze secret handling",
            "investigate vulnerability",
            "review dependency risk",
            "assess attack surface",
            "validate encryption design",
            "write security recommendations",
        ),
        4_000.0,
    ),
    Agent(
        "devops",
        "DevOps",
        "sonnet",
        (
            "deploy service",
            "kubernetes config",
            "fix ci pipeline",
            "write terraform module",
            "tune autoscaling",
            "debug deployment failure",
            "set up monitoring",
            "configure ingress",
            "manage release rollout",
            "improve build caching",
        ),
        2_000.0,
    ),
    Agent(
        "analyst",
        "Analyst",
        "haiku",
        (
            "analyse data",
            "write report",
            "summarize findings",
            "compare experiment results",
            "identify trends",
            "build metric summary",
            "explain dashboard movement",
            "review product signals",
            "produce stakeholder brief",
            "document business insights",
        ),
        700.0,
    ),
]

AGENT_MAP: dict[str, Agent] = {agent.id: agent for agent in AGENTS}
