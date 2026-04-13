"""Default agent catalog for public demo and first-run deployments."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from agent_router.db import DatabaseConnection
from agent_router.schemas import RuleEffect, RuleType


@dataclass(frozen=True)
class DefaultAgent:
    """Seedable agent definition."""

    agent_id: str
    name: str
    description: str
    tags: tuple[str, ...]
    anchor_phrases: tuple[str, ...]


@dataclass(frozen=True)
class DefaultRule:
    """Seedable rule definition."""

    rule_id: str
    name: str
    rule_type: RuleType
    effect: RuleEffect
    agent_id: str
    pattern: str
    priority: int


DEFAULT_AGENTS: tuple[DefaultAgent, ...] = (
    DefaultAgent(
        agent_id="coder",
        name="Coder",
        description="Writes and debugs code",
        tags=(),
        anchor_phrases=(
            "write code",
            "debug frontend",
            "fix tests",
            "implement endpoint",
        ),
    ),
    DefaultAgent(
        agent_id="reviewer",
        name="Reviewer",
        description="Reviews code and designs",
        tags=(),
        anchor_phrases=(
            "review pull request",
            "audit architecture",
            "check edge cases",
            "find regression risks",
        ),
    ),
    DefaultAgent(
        agent_id="frontend",
        name="Frontend Engineer",
        description=(
            "Builds polished React interfaces, responsive layouts, accessibility "
            "improvements, and client-side integrations."
        ),
        tags=(),
        anchor_phrases=(
            "build a React component",
            "fix responsive layout",
            "improve accessibility",
            "polish UI",
            "debug Vite frontend",
            "integrate frontend API",
        ),
    ),
    DefaultAgent(
        agent_id="backend",
        name="Backend Engineer",
        description=(
            "Designs APIs, data models, queues, persistence, and service-side "
            "reliability for Python and FastAPI systems."
        ),
        tags=(),
        anchor_phrases=(
            "implement FastAPI endpoint",
            "debug API error",
            "design database schema",
            "improve service reliability",
            "fix async backend bug",
        ),
    ),
    DefaultAgent(
        agent_id="security",
        name="Security Reviewer",
        description=(
            "Reviews authentication, authorization, dependency risk, secret handling, "
            "input validation, and public-release security posture."
        ),
        tags=(),
        anchor_phrases=(
            "audit for secrets",
            "review authentication flow",
            "check authorization bug",
            "scan dependency vulnerabilities",
            "harden input validation",
        ),
    ),
    DefaultAgent(
        agent_id="devops",
        name="DevOps Engineer",
        description=(
            "Handles deployment, CI, Docker, observability, runtime configuration, "
            "and infrastructure readiness."
        ),
        tags=(),
        anchor_phrases=(
            "write Dockerfile",
            "fix CI failure",
            "configure deployment",
            "add Prometheus metrics",
            "debug production config",
        ),
    ),
    DefaultAgent(
        agent_id="data",
        name="Data Analyst",
        description=(
            "Analyzes metrics, experiments, routing history, feedback trends, and performance data."
        ),
        tags=(),
        anchor_phrases=(
            "analyze product metrics",
            "summarize routing history",
            "evaluate experiment results",
            "investigate latency trend",
            "build performance report",
        ),
    ),
    DefaultAgent(
        agent_id="planner",
        name="Technical Planner",
        description=(
            "Breaks ambiguous work into steps, identifies risks, plans implementation, "
            "and coordinates multi-part engineering tasks."
        ),
        tags=(),
        anchor_phrases=(
            "make an implementation plan",
            "break down a complex feature",
            "identify project risks",
            "design technical approach",
            "coordinate next steps",
        ),
    ),
    DefaultAgent(
        agent_id="writer",
        name="Technical Writer",
        description=(
            "Writes documentation, release notes, README updates, API guides, and "
            "user-facing technical explanations."
        ),
        tags=(),
        anchor_phrases=(
            "write README docs",
            "draft release notes",
            "explain API usage",
            "improve user-facing copy",
            "document setup steps",
        ),
    ),
    DefaultAgent(
        agent_id="qa",
        name="QA Engineer",
        description=(
            "Designs test plans, catches regressions, validates edge cases, and "
            "verifies product behavior across workflows."
        ),
        tags=(),
        anchor_phrases=(
            "write test plan",
            "find regression risks",
            "verify edge cases",
            "add integration tests",
            "test browser workflow",
        ),
    ),
    DefaultAgent(
        agent_id="backend-specialist",
        name="Backend Specialist",
        description="Builds services, APIs, and data layers.",
        tags=("python", "backend", "api", "database"),
        anchor_phrases=(
            "implement service endpoint",
            "optimize SQL query",
            "fix backend timeout",
            "review Python API code",
        ),
    ),
    DefaultAgent(
        agent_id="frontend-specialist",
        name="Frontend Specialist",
        description="Owns UI flows, forms, and browser behavior.",
        tags=("frontend", "ui", "react", "web"),
        anchor_phrases=(
            "fix checkout form bug",
            "improve React component",
            "debug browser rendering",
            "review web UI code",
        ),
    ),
    DefaultAgent(
        agent_id="ops-specialist",
        name="Ops Specialist",
        description="Handles CI, incidents, observability, and deployment.",
        tags=("ops", "infra", "ci", "reliability"),
        anchor_phrases=(
            "investigate production incident",
            "set up CI pipeline",
            "tune service monitoring",
            "review deployment changes",
        ),
    ),
)

DEFAULT_RULES: tuple[DefaultRule, ...] = (
    DefaultRule(
        rule_id="default-rule-security-keyword",
        name="Default security keyword",
        rule_type=RuleType.keyword_match,
        effect=RuleEffect.exclusive,
        agent_id="security",
        pattern="security",
        priority=10,
    ),
    DefaultRule(
        rule_id="default-rule-frontend-ui",
        name="Default frontend UI keyword",
        rule_type=RuleType.keyword_match,
        effect=RuleEffect.prepend,
        agent_id="frontend",
        pattern="ui",
        priority=20,
    ),
    DefaultRule(
        rule_id="default-rule-backend-systems",
        name="Default backend systems regex",
        rule_type=RuleType.regex_match,
        effect=RuleEffect.prepend,
        agent_id="backend",
        pattern="api|database|server",
        priority=30,
    ),
    DefaultRule(
        rule_id="default-rule-devops-tags",
        name="Default deployment tags",
        rule_type=RuleType.tag_any,
        effect=RuleEffect.prepend,
        agent_id="devops",
        pattern="deploy,infra,ops",
        priority=40,
    ),
)


async def seed_default_catalog(conn: DatabaseConnection) -> None:
    """Ensure the built-in catalog exists without duplicating operator-defined rules."""
    now = datetime.now(UTC).isoformat()
    for agent in DEFAULT_AGENTS:
        await conn.execute(
            """INSERT INTO agents (id, name, description, tags, anchor_phrases, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 name=excluded.name,
                 description=excluded.description,
                 tags=excluded.tags,
                 anchor_phrases=excluded.anchor_phrases,
                 updated_at=excluded.updated_at""",
            (
                agent.agent_id,
                agent.name,
                agent.description,
                json.dumps(list(agent.tags)),
                json.dumps(list(agent.anchor_phrases)),
                now,
            ),
        )

    for rule in DEFAULT_RULES:
        await _ensure_default_rule(conn, rule)
    await conn.commit()


async def _ensure_default_rule(conn: DatabaseConnection, rule: DefaultRule) -> None:
    """Insert or update one default rule, reusing an equivalent existing rule if present."""
    agent_ids_json = json.dumps([rule.agent_id])
    exact_rule = await conn.execute_fetchone(
        """SELECT id FROM rule_set
           WHERE rule_type = ?
             AND effect = ?
             AND pattern = ?
             AND agent_ids = ?
             AND priority = ?
           LIMIT 1""",
        (
            rule.rule_type.value,
            rule.effect.value,
            rule.pattern,
            agent_ids_json,
            rule.priority,
        ),
    )
    if exact_rule is not None:
        return

    await conn.execute(
        """INSERT INTO rule_set (id, name, rule_type, pattern, agent_ids, priority, effect)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
             name=excluded.name,
             rule_type=excluded.rule_type,
             pattern=excluded.pattern,
             agent_ids=excluded.agent_ids,
             priority=excluded.priority,
             effect=excluded.effect""",
        (
            rule.rule_id,
            rule.name,
            rule.rule_type.value,
            rule.pattern,
            agent_ids_json,
            rule.priority,
            rule.effect.value,
        ),
    )
