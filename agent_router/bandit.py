"""LinUCB bandit implementation for Agent Router."""

from __future__ import annotations

import logging
import math

import numpy as np
import numpy.typing as npt

from agent_router import metrics
from agent_router.db import DatabaseConnection

_logger = logging.getLogger(__name__)

# Embedding dimension expected by this implementation.
_EMBED_DIM = 384


class LinUCBBandit:
    """Linear UCB with Johnson-Lindenstrauss random projection.

    Internals:
        _W:     (projection_dim, 384) JL projection matrix (fixed, seeded)
        _d:     int = projection_dim
        _state: dict[str, tuple[np.ndarray, np.ndarray]]
                agent_id → (A: d×d, b: d-vec)
                A initialised to identity, b to zeros.

    UCB score for agent a:
        x = _W @ task_vec           # project to d-dims
        theta = solve(A, b)         # ridge regression weights (A\\b)
        exploit = theta @ x
        explore = alpha * sqrt(x @ solve(A, x))  # x^T A^-1 x via solve
        score = exploit + explore

    DO NOT USE np.linalg.inv - it is numerically unstable.
    Use np.linalg.solve(A, x) which is equivalent to A^-1 x.
    """

    def __init__(
        self,
        alpha: float = 0.2,
        projection_dim: int = 32,
        projection_seed: int = 0,
    ) -> None:
        """Initialise the bandit with a fixed JL projection matrix."""
        self._alpha = alpha
        self._d = projection_dim
        rng = np.random.default_rng(projection_seed)
        raw: npt.NDArray[np.float64] = rng.standard_normal((projection_dim, _EMBED_DIM))
        self._W: npt.NDArray[np.float32] = (raw / np.sqrt(projection_dim)).astype(np.float32)
        self._state: dict[str, tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]] = {}

    def _get_state(self, agent_id: str) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
        """Return or initialise the (A, b) state for an agent."""
        if agent_id not in self._state:
            self._state[agent_id] = (np.eye(self._d), np.zeros(self._d))
        return self._state[agent_id]

    def _reset_state(self, agent_id: str) -> None:
        """Reset agent state to (I, 0) and increment the reset metric."""
        self._state[agent_id] = (np.eye(self._d), np.zeros(self._d))
        metrics.bandit_resets_total.inc()
        _logger.warning("Bandit state reset for agent %s due to NaN/Inf", agent_id)

    def ucb_scores(
        self,
        task_vec: npt.NDArray[np.float32],
        agent_ids: list[str],
    ) -> dict[str, float]:
        """Return UCB scores for each agent_id.

        NaN/Inf guard: if score is not finite, reset state to (I, 0),
        increment metrics.bandit_resets_total, return alpha * sqrt(d).
        """
        x: npt.NDArray[np.float64] = (self._W @ task_vec).astype(np.float64)
        result: dict[str, float] = {}
        for agent_id in agent_ids:
            A, b = self._get_state(agent_id)
            try:
                theta = np.linalg.solve(A, b)
                exploit = float(theta @ x)
                variance = float(x @ np.linalg.solve(A, x))
                explore = self._alpha * math.sqrt(max(variance, 0.0))
                score = exploit + explore
            except (np.linalg.LinAlgError, ValueError):
                score = float("nan")

            if not math.isfinite(score):
                self._reset_state(agent_id)
                score = self._alpha * math.sqrt(float(self._d))
            result[agent_id] = score
        return result

    def update(
        self,
        agent_id: str,
        task_vec: npt.NDArray[np.float32],
        reward: float,
    ) -> None:
        """Rank-1 update: A += outer(x, x), b += reward * x."""
        x: npt.NDArray[np.float64] = (self._W @ task_vec).astype(np.float64)
        A, b = self._get_state(agent_id)
        A += np.outer(x, x)
        b += reward * x

    async def persist_to_db(self, conn: DatabaseConnection, agent_id: str) -> None:
        """Upsert A and b as numpy tobytes() BLOBs into bandit_state table."""
        A, b = self._get_state(agent_id)
        dims_str = f"{A.shape[0]},{A.shape[1]}"
        await conn.execute(
            """INSERT INTO bandit_state (agent_id, a_matrix, b_vector, dims)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(agent_id) DO UPDATE SET
                 a_matrix=excluded.a_matrix,
                 b_vector=excluded.b_vector,
                 dims=excluded.dims""",
            (agent_id, A.tobytes(), b.tobytes(), dims_str),
        )
        await conn.commit()

    async def load_from_db(self, conn: DatabaseConnection) -> None:
        """Load all agent states from bandit_state table."""
        rows = await conn.execute_fetchall(
            "SELECT agent_id, a_matrix, b_vector, dims FROM bandit_state"
        )
        for row in rows:
            agent_id: str = row[0]
            a_bytes: bytes = row[1]
            b_bytes: bytes = row[2]
            dims_str: str = row[3]
            try:
                rows_n, cols_n = (int(v) for v in dims_str.split(","))
                if (rows_n, cols_n) != (self._d, self._d):
                    raise ValueError("persisted bandit matrix dimensions do not match settings")
                A = np.frombuffer(a_bytes, dtype=np.float64).reshape(rows_n, cols_n).copy()
                b = np.frombuffer(b_bytes, dtype=np.float64).copy()
                if b.shape != (self._d,):
                    raise ValueError("persisted bandit vector dimensions do not match settings")
            except ValueError:
                self._reset_state(agent_id)
                continue
            self._state[agent_id] = (A, b)

    def delete_agent(self, agent_id: str) -> None:
        """Drop all in-memory state for an agent."""
        self._state.pop(agent_id, None)
