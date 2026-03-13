"""Semantic scoring for Agent Router."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt

from agent_router.embed import CachedEmbedder

_EPS = 1e-8


class SemanticScorer:
    """Scores agents by cosine similarity between task and anchor embeddings."""

    def __init__(self, embedder: CachedEmbedder) -> None:
        """Initialise with a cached embedder."""
        self._embedder = embedder
        self._anchor_matrix: dict[str, npt.NDArray[np.float32]] = {}

    async def load_anchors(self, agents: list[dict[str, Any]]) -> None:
        """Embed all anchor phrases for each agent."""
        for agent in agents:
            agent_id: str = agent["agent_id"]
            anchors: list[str] = agent["anchors"]
            if not anchors:
                self._anchor_matrix.pop(agent_id, None)
                continue
            vecs = [await self._embedder.embed(a) for a in anchors]
            self._anchor_matrix[agent_id] = np.stack(vecs)

    async def score(
        self, task_vec: npt.NDArray[np.float32], agent_ids: list[str]
    ) -> dict[str, float]:
        """Return min-max normalised cosine similarity scores for each agent.

        Raw score = max cosine similarity over all anchors.
        Agents with no anchors score 0.0 and are excluded from normalisation.
        """
        raw: dict[str, float] = {}
        for agent_id in agent_ids:
            matrix = self._anchor_matrix.get(agent_id)
            if matrix is None or matrix.shape[0] == 0:
                raw[agent_id] = 0.0
            else:
                sims: npt.NDArray[np.float32] = matrix @ task_vec
                raw[agent_id] = float(np.max(sims))

        # Separate agents-with-anchors for normalisation
        scored = {aid: v for aid, v in raw.items() if self._anchor_matrix.get(aid) is not None}
        if not scored:
            return {aid: 0.0 for aid in agent_ids}

        lo = min(scored.values())
        hi = max(scored.values())

        result: dict[str, float] = {}
        if hi - lo < _EPS:
            # All scored agents are identical — normalise to 1.0 per spec.
            for agent_id in agent_ids:
                result[agent_id] = 1.0 if agent_id in scored else 0.0
        else:
            span = hi - lo
            for agent_id in agent_ids:
                if agent_id in scored:
                    result[agent_id] = (raw[agent_id] - lo) / span
                else:
                    result[agent_id] = 0.0
        return result

    async def update_agent(self, agent: dict[str, Any]) -> None:
        """Re-embed anchors for a single agent."""
        await self.load_anchors([agent])
