from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.preprocessing import normalize

from .agents import AGENTS


class RouterBase(Protocol):
    def route(self, task: str) -> str:
        """Return the chosen agent id."""

    def update(self, agent_id: str, task: str, reward: float) -> None:
        """Update the router after observing a reward."""


@dataclass(frozen=True)
class RouteResult:
    agent_id: str
    confidence: float
    scores: dict[str, float]


def _confidence_from_scores(scores: dict[str, float]) -> float:
    ordered = sorted(scores.values(), reverse=True)
    if not ordered:
        return 0.0
    top = ordered[0]
    second = ordered[1] if len(ordered) > 1 else 0.0
    shifted = [max(0.0, value - min(0.0, ordered[-1])) for value in ordered]
    total = sum(shifted) or 1.0
    margin = max(0.0, top - second)
    confidence = 0.65 * (shifted[0] / total) + 0.35 * (1.0 / (1.0 + math.exp(-4 * margin)))
    return float(min(0.99, max(0.01, confidence)))


class RandomRouter:
    def __init__(self, seed: int = 0) -> None:
        self._rng = np.random.default_rng(seed)
        self._agent_ids = [agent.id for agent in AGENTS]

    def route(self, task: str) -> str:
        return self.route_with_details(task).agent_id

    def route_with_details(self, task: str) -> RouteResult:
        agent_id = self._agent_ids[int(self._rng.integers(0, len(self._agent_ids)))]
        scores = {candidate: 1.0 / len(self._agent_ids) for candidate in self._agent_ids}
        return RouteResult(agent_id=agent_id, confidence=1.0 / len(self._agent_ids), scores=scores)

    def update(self, agent_id: str, task: str, reward: float) -> None:
        return None


class SemanticRouter:
    """TF-IDF cosine similarity against agent anchor phrases."""

    def __init__(self) -> None:
        anchor_corpus = [anchor for agent in AGENTS for anchor in agent.anchors]
        self._vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        self._vectorizer.fit(anchor_corpus)
        self._centroids: dict[str, np.ndarray] = {}
        self._score_cache: dict[str, dict[str, float]] = {}
        for agent in AGENTS:
            anchor_matrix = self._vectorizer.transform(agent.anchors)
            centroid = np.asarray(anchor_matrix.mean(axis=0))
            self._centroids[agent.id] = normalize(centroid)

    def score_all(self, task: str) -> dict[str, float]:
        if task in self._score_cache:
            return self._score_cache[task]
        task_vector = self._vectorizer.transform([task])
        scores = {
            agent.id: float(cosine_similarity(task_vector, self._centroids[agent.id])[0, 0])
            for agent in AGENTS
        }
        self._score_cache[task] = scores
        return scores

    def route(self, task: str) -> str:
        return self.route_with_details(task).agent_id

    def route_with_details(self, task: str) -> RouteResult:
        scores = self.score_all(task)
        agent_id = max(scores, key=scores.get)
        return RouteResult(
            agent_id=agent_id,
            confidence=_confidence_from_scores(scores),
            scores=scores,
        )

    def update(self, agent_id: str, task: str, reward: float) -> None:
        return None


class LinUCBRouter:
    """Self-contained LinUCB over compact TF-IDF features."""

    def __init__(self, alpha: float = 0.6, seed: int = 0) -> None:
        anchor_corpus = [anchor for agent in AGENTS for anchor in agent.anchors]
        self._vectorizer = TfidfVectorizer(
            ngram_range=(1, 2),
            stop_words="english",
            max_features=64,
        )
        self._vectorizer.fit(anchor_corpus)
        self._alpha = alpha
        self._seed = seed
        self._feature_dim = len(self._vectorizer.get_feature_names_out())
        self._feature_cache: dict[str, np.ndarray] = {}
        self._state = {
            agent.id: (np.eye(self._feature_dim, dtype=np.float64), np.zeros(self._feature_dim))
            for agent in AGENTS
        }

    def _features(self, task: str) -> np.ndarray:
        if task not in self._feature_cache:
            vector = self._vectorizer.transform([task]).toarray()[0].astype(np.float64)
            self._feature_cache[task] = vector
        return self._feature_cache[task]

    def score_all(self, task: str) -> dict[str, float]:
        x = self._features(task)
        scores: dict[str, float] = {}
        for agent in AGENTS:
            a_inv, b = self._state[agent.id]
            theta = a_inv @ b
            projected = a_inv @ x
            exploit = float(theta @ x)
            explore = self._alpha * math.sqrt(max(float(x @ projected), 0.0))
            scores[agent.id] = exploit + explore
        return scores

    def route(self, task: str) -> str:
        return self.route_with_details(task).agent_id

    def route_with_details(self, task: str) -> RouteResult:
        scores = self.score_all(task)
        agent_id = max(scores, key=scores.get)
        return RouteResult(
            agent_id=agent_id,
            confidence=_confidence_from_scores(scores),
            scores=scores,
        )

    def update(self, agent_id: str, task: str, reward: float) -> None:
        x = self._features(task)
        a_inv, b = self._state[agent_id]
        projected = a_inv @ x
        denominator = 1.0 + float(x @ projected)
        a_inv -= np.outer(projected, projected) / denominator
        b += reward * x
