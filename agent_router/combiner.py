"""Score combination logic for Agent Router."""

from __future__ import annotations


def combine(
    semantic_scores: dict[str, float],
    bandit_scores: dict[str, float],
    alpha_semantic: float,
    alpha_bandit: float,
    exclude_agents: set[str],
) -> list[tuple[str, float]]:
    """Weighted blend returned as [(agent_id, score)] sorted descending.

    - Agents in exclude_agents are filtered first.
    - If one score dict is empty, the other is used at 100%.
    """
    all_agents = (set(semantic_scores) | set(bandit_scores)) - exclude_agents
    results: list[tuple[str, float]] = []
    for agent_id in all_agents:
        s = semantic_scores.get(agent_id, 0.0)
        b = bandit_scores.get(agent_id, 0.0)
        if not semantic_scores:
            score = b
        elif not bandit_scores:
            score = s
        else:
            score = alpha_semantic * s + alpha_bandit * b
        results.append((agent_id, score))
    return sorted(results, key=lambda x: x[1], reverse=True)
