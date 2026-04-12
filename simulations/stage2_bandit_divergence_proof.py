"""Stage 1 -> 2 gate: LinUCB bandit state divergence proof.

Usage:
    python simulations/stage2_bandit_divergence_proof.py
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import types
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import numpy.typing as npt

REPO_ROOT = Path(__file__).resolve().parents[1]
_RESULTS_DIR = REPO_ROOT / "simulations" / "results"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

EMBEDDING_DIM = 384


def _load_linucb_bandit_class() -> type:
    try:
        from agent_router.bandit import LinUCBBandit as imported_class

        return imported_class
    except ModuleNotFoundError as err:
        metrics_module = types.ModuleType("agent_router.metrics")

        class _Counter:
            def inc(self) -> None:
                return None

        metrics_module.bandit_resets_total = _Counter()
        package_module = types.ModuleType("agent_router")
        package_module.__path__ = [str(REPO_ROOT / "agent_router")]  # type: ignore[attr-defined]
        package_module.metrics = metrics_module
        sys.modules["agent_router"] = package_module
        sys.modules["agent_router.metrics"] = metrics_module

        if "aiosqlite" not in sys.modules:
            aiosqlite_module = types.ModuleType("aiosqlite")
            aiosqlite_module.Connection = object  # type: ignore[attr-defined]
            sys.modules["aiosqlite"] = aiosqlite_module

        bandit_path = REPO_ROOT / "agent_router" / "bandit.py"
        spec = importlib.util.spec_from_file_location("agent_router.bandit", bandit_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Unable to load LinUCB bandit module from {bandit_path}") from err
        module = importlib.util.module_from_spec(spec)
        sys.modules["agent_router.bandit"] = module
        spec.loader.exec_module(module)
        return module.LinUCBBandit


LinUCBBandit = _load_linucb_bandit_class()

AGENT_COUNT = 8
DEFAULT_ALPHA = 0.25
DEFAULT_EVENTS = 500
DEFAULT_PROJECTION_DIM = 32
DEFAULT_SEED = 20260310
PROOF_THRESHOLD = 0.05


@dataclass(frozen=True)
class ScenarioResult:
    """Deterministic output for one divergence scenario."""

    scenario_name: str
    max_l2_worker_a_to_central: float
    max_l2_worker_b_to_central: float
    max_l2_naive_avg_to_central: float
    pass_threshold: bool
    naive_avg_inferior_to_central: bool


def deterministic_unit_vector(label: str) -> npt.NDArray[np.float32]:
    """Mirror MockEmbedder's deterministic sha256-seeded unit vector behavior."""
    digest = hashlib.sha256(label.encode()).digest()
    seed = int.from_bytes(digest[:4], "big")
    rng = np.random.default_rng(seed)
    vec: npt.NDArray[np.float32] = rng.standard_normal(EMBEDDING_DIM).astype(np.float32)
    norm = float(np.linalg.norm(vec))
    return vec / norm


def _context_for_event(
    scenario_name: str,
    event_index: int,
    agent_id: str,
) -> npt.NDArray[np.float32]:
    if scenario_name == "state_fixed_agent_identity_vectors":
        return deterministic_unit_vector(f"agent:{agent_id}")
    if scenario_name == "post_fix_task_conditional_vectors":
        return deterministic_unit_vector(f"task:{event_index}:agent:{agent_id}")
    raise ValueError(f"Unknown scenario: {scenario_name}")


def _theta_for(bandit: LinUCBBandit, agent_id: str) -> npt.NDArray[np.float64]:
    A, b = bandit._get_state(agent_id)
    return np.linalg.solve(A, b)


def _naive_average_theta(
    worker_a: LinUCBBandit,
    worker_b: LinUCBBandit,
    agent_id: str,
) -> npt.NDArray[np.float64]:
    A_a, b_a = worker_a._get_state(agent_id)
    A_b, b_b = worker_b._get_state(agent_id)
    return np.linalg.solve((A_a + A_b) / 2.0, (b_a + b_b) / 2.0)


def _l2(left: npt.NDArray[np.float64], right: npt.NDArray[np.float64]) -> float:
    return float(np.linalg.norm(left - right))


def run_scenario(
    scenario_name: str,
    *,
    alpha: float = DEFAULT_ALPHA,
    events: int = DEFAULT_EVENTS,
    seed: int = DEFAULT_SEED,
    agent_count: int = AGENT_COUNT,
    projection_dim: int = DEFAULT_PROJECTION_DIM,
) -> ScenarioResult:
    """Run one deterministic divergence scenario."""
    central = LinUCBBandit(alpha=alpha, projection_dim=projection_dim, projection_seed=seed)
    worker_a = LinUCBBandit(alpha=alpha, projection_dim=projection_dim, projection_seed=seed)
    worker_b = LinUCBBandit(alpha=alpha, projection_dim=projection_dim, projection_seed=seed)
    reward_rng = np.random.default_rng(seed + 1)
    latent_thetas = {
        f"agent-{idx}": reward_rng.standard_normal(projection_dim).astype(np.float64)
        for idx in range(agent_count)
    }

    for event_index in range(events):
        agent_id = f"agent-{event_index % agent_count}"
        task_vec = _context_for_event(scenario_name, event_index, agent_id)
        x = (central._W @ task_vec).astype(np.float64)
        reward = float(np.clip(latent_thetas[agent_id] @ x, -2.0, 2.0))

        central.update(agent_id, task_vec, reward)
        if event_index % 2 == 0:
            worker_a.update(agent_id, task_vec, reward)
        else:
            worker_b.update(agent_id, task_vec, reward)

    worker_a_distances: list[float] = []
    worker_b_distances: list[float] = []
    naive_avg_distances: list[float] = []
    for idx in range(agent_count):
        agent_id = f"agent-{idx}"
        theta_central = _theta_for(central, agent_id)
        theta_worker_a = _theta_for(worker_a, agent_id)
        theta_worker_b = _theta_for(worker_b, agent_id)
        theta_naive_avg = _naive_average_theta(worker_a, worker_b, agent_id)
        worker_a_distances.append(_l2(theta_worker_a, theta_central))
        worker_b_distances.append(_l2(theta_worker_b, theta_central))
        naive_avg_distances.append(_l2(theta_naive_avg, theta_central))

    max_worker_a = max(worker_a_distances)
    max_worker_b = max(worker_b_distances)
    max_naive_avg = max(naive_avg_distances)
    return ScenarioResult(
        scenario_name=scenario_name,
        max_l2_worker_a_to_central=max_worker_a,
        max_l2_worker_b_to_central=max_worker_b,
        max_l2_naive_avg_to_central=max_naive_avg,
        pass_threshold=max_worker_a > PROOF_THRESHOLD,
        naive_avg_inferior_to_central=max_naive_avg > 0.0,
    )


def run_all_scenarios(
    *,
    alpha: float = DEFAULT_ALPHA,
    events: int = DEFAULT_EVENTS,
    seed: int = DEFAULT_SEED,
) -> list[ScenarioResult]:
    """Run the fixed-context and task-conditional scenarios."""
    return [
        run_scenario(
            "state_fixed_agent_identity_vectors",
            alpha=alpha,
            events=events,
            seed=seed,
        ),
        run_scenario(
            "post_fix_task_conditional_vectors",
            alpha=alpha,
            events=events,
            seed=seed,
        ),
    ]


def _render_results(results: list[ScenarioResult], *, alpha: float, events: int, seed: int) -> str:
    lines = [
        "Stage 1 -> 2 gate: LinUCB bandit state divergence proof",
        (
            f"Defaults: alpha={alpha:.2f}, projection_dim={DEFAULT_PROJECTION_DIM}, "
            f"events={events}, seed={seed}"
        ),
        (
            "Note: live repo defaults differ: agent_router/config.py currently sets "
            "bandit_alpha=0.2 and agent_router/feedback.py updates on embed(task). "
            "The fixed-agent scenario below is an explicit proof mode."
        ),
        "",
        (
            "scenario                              worker_a_l2  worker_b_l2  "
            "naive_avg_l2  threshold  naive<central"
        ),
        (
            "------------------------------------  -----------  -----------  "
            "------------  ---------  -------------"
        ),
    ]
    for result in results:
        lines.append(
            f"{result.scenario_name:<36}  "
            f"{result.max_l2_worker_a_to_central:>11.6f}  "
            f"{result.max_l2_worker_b_to_central:>11.6f}  "
            f"{result.max_l2_naive_avg_to_central:>12.6f}  "
            f"{str(result.pass_threshold):>9}  "
            f"{str(result.naive_avg_inferior_to_central):>13}"
        )
    return "\n".join(lines)


def _proof_succeeds(results: list[ScenarioResult]) -> bool:
    by_name = {result.scenario_name: result for result in results}
    post_fix = by_name["post_fix_task_conditional_vectors"]
    return post_fix.pass_threshold and post_fix.naive_avg_inferior_to_central


def _write_results_json(
    results: list[ScenarioResult],
    *,
    passed: bool,
    alpha: float,
    events: int,
    seed: int,
    output_path: Path | None = None,
) -> None:
    data: dict = {
        "simulation": "stage2_bandit_divergence",
        "passed": passed,
        "timestamp": datetime.now(UTC).isoformat(),
        "config": {"events": events, "alpha": alpha, "seed": seed},
        "scenarios": [
            {
                "name": r.scenario_name,
                "max_l2_worker_a_to_central": round(r.max_l2_worker_a_to_central, 6),
                "max_l2_worker_b_to_central": round(r.max_l2_worker_b_to_central, 6),
                "max_l2_naive_avg_to_central": round(r.max_l2_naive_avg_to_central, 6),
                "pass_threshold_met": r.pass_threshold,
                "naive_avg_inferior_to_central": r.naive_avg_inferior_to_central,
            }
            for r in results
        ],
    }
    out = output_path or _RESULTS_DIR / "stage2_bandit_divergence.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"Results written to {out}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, default=DEFAULT_EVENTS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--alpha", type=float, default=DEFAULT_ALPHA)
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON output path.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    results = run_all_scenarios(alpha=args.alpha, events=args.events, seed=args.seed)
    passed = _proof_succeeds(results)
    _write_results_json(
        results,
        passed=passed,
        alpha=args.alpha,
        events=args.events,
        seed=args.seed,
        output_path=args.output,
    )
    print(_render_results(results, alpha=args.alpha, events=args.events, seed=args.seed))
    if passed:
        print(
            "\nPASS: post-fix divergence exceeds the proof threshold; "
            "centralized bandit state is needed."
        )
        return 0
    print(
        "\nFAIL: post-fix divergence did not exceed the proof threshold "
        "or naive averaging looked centralized."
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
