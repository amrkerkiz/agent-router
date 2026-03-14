"""
Stage 3 -> 4 gate: Federated LinUCB averaging correctness proof (Simulation I).

Validates the mathematical claim in the scaling plan:
  "Federated averaging is mathematically exact for linear models - the
   LinUCB A/b update rule is additive, so averaging across independently
   accumulated matrices is equivalent to having seen all the data centrally."

This script has two independent checks over the same synthetic feedback stream:
  1. Pure NumPy proof over explicit LinUCB sufficient statistics.
  2. Repo-backed replay through agent_router.bandit.LinUCBBandit.

Usage:
  python simulations/stage4_federated_avg_proof.py

Pass criterion:
  proof_max_ucb_divergence < 1e-10
  repo_max_ucb_divergence  < 1e-10
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import numpy.typing as npt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_router.bandit import LinUCBBandit

_RESULTS_DIR = Path(__file__).resolve().parent / "results"

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_TOTAL_EVENTS = 3_000
_REGION_COUNTS = {
    "US-East": 1_500,
    "EU-West": 900,
    "APAC": 600,
}
_PASS_THRESHOLD = 1e-10
_ALPHA = 0.2
_PROOF_DIM = 8
_EMBED_DIM = 384
_PROJECTION_DIM = 16
_N_AGENTS = 4
_N_FEATURE_IDS = 24
_N_EVAL_FEATURE_IDS = 12


# ---------------------------------------------------------------------------
# Synthetic data
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Event:
    region: str
    agent_id: str
    feature_id: int
    reward: float


def _agent_ids(n_agents: int) -> list[str]:
    return [f"agent-{idx:02d}" for idx in range(n_agents)]


def _reward_for(index: int, feature_id: int, agent_idx: int) -> float:
    # Dyadic rationals keep the pure proof path exactly reproducible.
    base = ((index * 5 + feature_id * 3 + agent_idx) % 17) - 8
    return base / 8.0


def _generate_events(total_events: int, n_agents: int, seed: int) -> list[_Event]:
    if total_events != sum(_REGION_COUNTS.values()):
        raise ValueError(
            f"total_events must be {sum(_REGION_COUNTS.values())} "
            f"to preserve the exact 50/30/20 region split"
        )

    agent_ids = _agent_ids(n_agents)
    events: list[_Event] = []
    for idx in range(total_events):
        feature_id = (seed + idx * 7) % _N_FEATURE_IDS
        agent_idx = (seed * 3 + idx * 11 + feature_id) % n_agents
        events.append(
            _Event(
                region="",
                agent_id=agent_ids[agent_idx],
                feature_id=feature_id,
                reward=_reward_for(idx, feature_id, agent_idx),
            )
        )

    rng = np.random.default_rng(seed)
    order = rng.permutation(total_events)
    shuffled = [events[idx] for idx in order]

    offset = 0
    assigned: list[_Event] = []
    for region, count in _REGION_COUNTS.items():
        for event in shuffled[offset : offset + count]:
            assigned.append(
                _Event(
                    region=region,
                    agent_id=event.agent_id,
                    feature_id=event.feature_id,
                    reward=event.reward,
                )
            )
        offset += count

    return assigned


def _proof_feature_vector(feature_id: int, dim: int) -> npt.NDArray[np.float64]:
    x = np.zeros(dim, dtype=np.float64)
    x[feature_id % dim] = 1.0
    x[(feature_id * 3 + 1) % dim] += 0.5
    x[(feature_id * 5 + 2) % dim] += 0.25
    return x


def _embed_feature_vector(feature_id: int) -> npt.NDArray[np.float32]:
    x = np.zeros(_EMBED_DIM, dtype=np.float32)
    x[feature_id % _EMBED_DIM] = np.float32(1.0)
    return x


def _evaluation_feature_ids() -> list[int]:
    return list(range(_N_EVAL_FEATURE_IDS))


# ---------------------------------------------------------------------------
# Pure NumPy proof helpers
# ---------------------------------------------------------------------------


def _empty_proof_state(
    agent_ids: list[str], dim: int
) -> dict[str, tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]]:
    return {agent_id: (np.eye(dim), np.zeros(dim, dtype=np.float64)) for agent_id in agent_ids}


def _proof_update(
    state: dict[str, tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]],
    event: _Event,
    dim: int,
) -> None:
    x = _proof_feature_vector(event.feature_id, dim)
    A, b = state[event.agent_id]
    A += np.outer(x, x)
    b += event.reward * x


def _merge_proof_states(
    regional_states: list[dict[str, tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]]],
    agent_ids: list[str],
    dim: int,
) -> dict[str, tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]]:
    merged = _empty_proof_state(agent_ids, dim)
    identity = np.eye(dim)
    for agent_id in agent_ids:
        merged_A, merged_b = merged[agent_id]
        merged_A[:] = identity
        merged_b[:] = 0.0
        for region_state in regional_states:
            regional_A, regional_b = region_state[agent_id]
            merged_A += regional_A - identity
            merged_b += regional_b
    return merged


def _proof_ucb_score(
    A: npt.NDArray[np.float64], b: npt.NDArray[np.float64], x: npt.NDArray[np.float64], alpha: float
) -> float:
    theta = np.linalg.solve(A, b)
    exploit = float(theta @ x)
    variance = float(x @ np.linalg.solve(A, x))
    return exploit + alpha * math.sqrt(max(variance, 0.0))


def _proof_max_ucb_divergence(
    central: dict[str, tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]],
    federated: dict[str, tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]],
    agent_ids: list[str],
    dim: int,
    alpha: float,
) -> float:
    max_divergence = 0.0
    for feature_id in _evaluation_feature_ids():
        x = _proof_feature_vector(feature_id, dim)
        for agent_id in agent_ids:
            central_A, central_b = central[agent_id]
            federated_A, federated_b = federated[agent_id]
            central_score = _proof_ucb_score(central_A, central_b, x, alpha)
            federated_score = _proof_ucb_score(federated_A, federated_b, x, alpha)
            max_divergence = max(max_divergence, abs(central_score - federated_score))
    return max_divergence


def _run_proof_path(events: list[_Event], agent_ids: list[str], dim: int, alpha: float) -> float:
    central = _empty_proof_state(agent_ids, dim)
    regional = {region: _empty_proof_state(agent_ids, dim) for region in _REGION_COUNTS}

    for event in events:
        _proof_update(central, event, dim)
        _proof_update(regional[event.region], event, dim)

    federated = _merge_proof_states(list(regional.values()), agent_ids, dim)
    return _proof_max_ucb_divergence(central, federated, agent_ids, dim, alpha)


# ---------------------------------------------------------------------------
# Repo-backed LinUCB helpers
# ---------------------------------------------------------------------------


def _make_bandit(alpha: float, projection_dim: int, seed: int) -> LinUCBBandit:
    return LinUCBBandit(alpha=alpha, projection_dim=projection_dim, projection_seed=seed)


def _merge_repo_bandits(
    regional_bandits: list[LinUCBBandit],
    agent_ids: list[str],
    alpha: float,
    projection_dim: int,
    seed: int,
) -> LinUCBBandit:
    merged = _make_bandit(alpha=alpha, projection_dim=projection_dim, seed=seed)
    identity = np.eye(projection_dim)

    for agent_id in agent_ids:
        merged_A = np.eye(projection_dim)
        merged_b = np.zeros(projection_dim, dtype=np.float64)
        for bandit in regional_bandits:
            regional_A, regional_b = bandit._get_state(agent_id)
            merged_A += regional_A - identity
            merged_b += regional_b
        merged._state[agent_id] = (merged_A, merged_b)

    return merged


def _repo_max_ucb_divergence(
    central: LinUCBBandit,
    federated: LinUCBBandit,
    agent_ids: list[str],
) -> float:
    max_divergence = 0.0
    for feature_id in _evaluation_feature_ids():
        task_vec = _embed_feature_vector(feature_id)
        central_scores = central.ucb_scores(task_vec, agent_ids)
        federated_scores = federated.ucb_scores(task_vec, agent_ids)
        for agent_id in agent_ids:
            max_divergence = max(
                max_divergence,
                abs(central_scores[agent_id] - federated_scores[agent_id]),
            )
    return max_divergence


def _run_repo_path(
    events: list[_Event],
    agent_ids: list[str],
    alpha: float,
    projection_dim: int,
    seed: int,
) -> float:
    central = _make_bandit(alpha=alpha, projection_dim=projection_dim, seed=seed)
    regional = {
        region: _make_bandit(alpha=alpha, projection_dim=projection_dim, seed=seed)
        for region in _REGION_COUNTS
    }

    for event in events:
        task_vec = _embed_feature_vector(event.feature_id)
        central.update(event.agent_id, task_vec, event.reward)
        regional[event.region].update(event.agent_id, task_vec, event.reward)

    federated = _merge_repo_bandits(list(regional.values()), agent_ids, alpha, projection_dim, seed)
    return _repo_max_ucb_divergence(central, federated, agent_ids)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def _print_report(
    *,
    total_events: int,
    n_agents: int,
    proof_dim: int,
    projection_dim: int,
    proof_divergence: float,
    repo_divergence: float,
) -> None:
    sep = "-" * 62
    proof_passed = proof_divergence < _PASS_THRESHOLD
    repo_passed = repo_divergence < _PASS_THRESHOLD
    overall_passed = proof_passed and repo_passed

    print()
    print("Stage 3 -> 4 gate: Federated LinUCB averaging correctness proof")
    print("=" * 62)
    print(f"  Total events:         {total_events:,}")
    print(
        "  Region split:         "
        f"US-East={_REGION_COUNTS['US-East']:,} "
        f"EU-West={_REGION_COUNTS['EU-West']:,} "
        f"APAC={_REGION_COUNTS['APAC']:,}"
    )
    print(f"  Agents:               {n_agents}")
    print(f"  Proof feature dim:    {proof_dim}")
    print(f"  Repo projection dim:  {projection_dim}")
    print(sep)
    print("  Pure NumPy proof:")
    print(f"    max_ucb_divergence: {proof_divergence:.12e}")
    print(f"    threshold:          {_PASS_THRESHOLD:.1e}")
    print(f"    result:             {'PASS' if proof_passed else 'FAIL'}")
    print(sep)
    print("  Repo-backed LinUCBBandit replay:")
    print(f"    max_ucb_divergence: {repo_divergence:.12e}")
    print(f"    threshold:          {_PASS_THRESHOLD:.1e}")
    print(f"    result:             {'PASS' if repo_passed else 'FAIL'}")
    print(sep)
    print(f"  RESULT: {'PASS' if overall_passed else 'FAIL'}")
    if overall_passed:
        print("  Federated aggregation matches centralized LinUCB in both validations.")
    print()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _write_results_json(
    proof_divergence: float,
    repo_divergence: float,
    *,
    passed: bool,
    total_events: int,
    n_agents: int,
    proof_dim: int,
    projection_dim: int,
) -> None:
    data: dict = {
        "simulation": "stage4_federated_avg",
        "passed": passed,
        "timestamp": datetime.now(UTC).isoformat(),
        "config": {
            "events": total_events,
            "agents": n_agents,
            "proof_dim": proof_dim,
            "projection_dim": projection_dim,
            "alpha": _ALPHA,
        },
        "metrics": {
            "proof_max_ucb_divergence": proof_divergence,
            "repo_max_ucb_divergence": repo_divergence,
            "pass_threshold": _PASS_THRESHOLD,
            "proof_passed": proof_divergence < _PASS_THRESHOLD,
            "repo_passed": repo_divergence < _PASS_THRESHOLD,
        },
    }
    out = _RESULTS_DIR / "stage4_federated_avg.json"
    if out.exists():
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        out = out.with_name(f"{out.stem}_{ts}{out.suffix}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"Results written to {out}")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed (default: 42)")
    parser.add_argument(
        "--events",
        type=int,
        default=_TOTAL_EVENTS,
        help=f"Total events; must remain {_TOTAL_EVENTS} for the exact 50/30/20 split",
    )
    parser.add_argument(
        "--agents",
        type=int,
        default=_N_AGENTS,
        help=f"Number of synthetic agents (default: {_N_AGENTS})",
    )
    parser.add_argument(
        "--dim",
        type=int,
        default=_PROOF_DIM,
        help=f"Pure proof feature dimension (default: {_PROOF_DIM})",
    )
    parser.add_argument(
        "--projection-dim",
        type=int,
        default=_PROJECTION_DIM,
        dest="projection_dim",
        help=f"LinUCBBandit projection dimension (default: {_PROJECTION_DIM})",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    events = _generate_events(args.events, args.agents, args.seed)
    agent_ids = _agent_ids(args.agents)

    proof_divergence = _run_proof_path(events, agent_ids, args.dim, _ALPHA)
    repo_divergence = _run_repo_path(
        events,
        agent_ids,
        alpha=_ALPHA,
        projection_dim=args.projection_dim,
        seed=args.seed,
    )

    _print_report(
        total_events=args.events,
        n_agents=args.agents,
        proof_dim=args.dim,
        projection_dim=args.projection_dim,
        proof_divergence=proof_divergence,
        repo_divergence=repo_divergence,
    )

    passed = proof_divergence < _PASS_THRESHOLD and repo_divergence < _PASS_THRESHOLD
    _write_results_json(
        proof_divergence,
        repo_divergence,
        passed=passed,
        total_events=args.events,
        n_agents=args.agents,
        proof_dim=args.dim,
        projection_dim=args.projection_dim,
    )
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
