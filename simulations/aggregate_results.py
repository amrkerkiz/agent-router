"""
Aggregate simulation and load-test results into a single infra_benchmark.json.

Reads:
  simulations/results/stage1_sqlite_stress.json
  simulations/results/stage2_cache_isolation.json
  simulations/results/stage2_bandit_divergence.json
  simulations/results/stage4_federated_avg.json
  simulations/results/stage5_triton_offload.json
  load_ramp_redis_postgres_summary.json  (project root, or --results-dir)

Writes:
  simulations/results/infra_benchmark.json  (or --out)

Usage:
  python simulations/aggregate_results.py
  python simulations/aggregate_results.py --results-dir simulations/results \
      --out simulations/results/infra_benchmark.json
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

_DEFAULT_RESULTS_DIR = Path(__file__).parent / "results"


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _highest_healthy_rps(stages: list[dict]) -> float:
    """Return highest observed RPS across stages where error rate <= 5%."""
    best = 0.0
    for stage in stages:
        measured = stage.get("measured", {})
        if measured.get("request_error_rate", 1.0) <= 0.05:
            best = max(best, measured.get("achieved_rps", 0.0))
    return round(best, 2)


def _extract_locust_metrics(locust_data: dict | None) -> tuple[dict, dict]:
    """Return (redis_metrics, postgres_metrics) extracted from a locust summary."""
    redis_metrics: dict = {
        "highest_healthy_rps": 0,
        "route_p95_ms": 0,
        "route_cache_hit_rate": 0,
    }
    postgres_metrics: dict = {
        "highest_healthy_rps": 0,
        "route_p95_ms": 0,
        "bottleneck": "unknown",
    }
    if locust_data is None:
        return redis_metrics, postgres_metrics

    stages = locust_data.get("stages", [])
    highest_rps = _highest_healthy_rps(stages)

    # Use the last stage as the primary measurement point.
    last_stage = stages[-1] if stages else {}
    measured = last_stage.get("measured", {})
    route_p95 = measured.get("route_p95_ms") or 0
    cache_hit_rate = measured.get("route_cache_hit_rate", 0)
    bottleneck = last_stage.get("bottleneck", "unknown")

    redis_metrics = {
        "highest_healthy_rps": highest_rps,
        "route_p95_ms": route_p95,
        "route_cache_hit_rate": round(cache_hit_rate, 4),
    }
    postgres_metrics = {
        "highest_healthy_rps": highest_rps,
        "route_p95_ms": route_p95,
        "bottleneck": bottleneck,
    }
    return redis_metrics, postgres_metrics


def aggregate(results_dir: Path, out_path: Path) -> None:
    stage1 = _load_json(results_dir / "stage1_sqlite_stress.json")
    stage2 = _load_json(results_dir / "stage2_cache_isolation.json")
    bandit = _load_json(results_dir / "stage2_bandit_divergence.json")
    federated = _load_json(results_dir / "stage4_federated_avg.json")
    triton = _load_json(results_dir / "stage5_triton_offload.json")

    # Search for locust redis_postgres summary in project root then results_dir.
    locust_data = None
    for candidate in [
        Path("load_ramp_redis_postgres_summary.json"),
        results_dir / "load_ramp_redis_postgres_summary.json",
    ]:
        locust_data = _load_json(candidate)
        if locust_data is not None:
            break

    redis_metrics, postgres_metrics = _extract_locust_metrics(locust_data)

    sqlite_metrics = stage1["metrics"] if stage1 else {}
    cache_metrics = stage2["metrics"] if stage2 else {}
    bandit_scenarios = bandit["scenarios"] if bandit and "scenarios" in bandit else []
    federated_metrics = federated["metrics"] if federated else {}
    triton_metrics = triton["metrics"] if triton and "metrics" in triton else {}

    benchmark = {
        "generated_at": datetime.now(UTC).isoformat(),
        "sections": {
            "sqlite_bottleneck": {
                "title": "SQLite Write Throughput",
                "description": (
                    "Proves SQLite WAL write throughput breaks at ~1K req/s sustained "
                    "under concurrent worker load with real ONNX embedding latency."
                ),
                "passed": stage1["passed"] if stage1 else None,
                "source": "stage1_sqlite_stress",
                "metrics": {
                    "achieved_rps": sqlite_metrics.get("achieved_rps", 0),
                    "p50_ms": sqlite_metrics.get("p50_ms", 0),
                    "p95_ms": sqlite_metrics.get("p95_ms", 0),
                    "p99_ms": sqlite_metrics.get("p99_ms", 0),
                    "peak_wal_mb": sqlite_metrics.get("peak_wal_mb", 0),
                },
            },
            "cache_isolation": {
                "title": "In-Memory Cache Isolation",
                "description": (
                    "Proves per-replica LRU cache isolation degrades hit rate under "
                    "multi-worker deployment, motivating a shared Redis cache."
                ),
                "passed": stage2["passed"] if stage2 else None,
                "source": "stage2_cache_isolation",
                "metrics": {
                    "single_cache_hit_rate": cache_metrics.get("single_cache_hit_rate", 0),
                    "multi_cache_hit_rate": cache_metrics.get("multi_cache_hit_rate", 0),
                    "miss_rate_ratio": cache_metrics.get("miss_rate_ratio", 0),
                },
            },
            "redis_caching": {
                "title": "Redis Cache Performance",
                "description": (
                    "Live load test against the full docker-compose stack measuring "
                    "Redis-backed cache hit rate and routing latency."
                ),
                "source": "locust_redis_postgres",
                "metrics": redis_metrics,
            },
            "postgres_db": {
                "title": "PostgreSQL DB Performance",
                "description": (
                    "Live load test against the full docker-compose stack measuring "
                    "PostgreSQL-backed routing throughput and observed bottleneck."
                ),
                "source": "locust_redis_postgres",
                "metrics": postgres_metrics,
            },
            "bandit_divergence": {
                "title": "LinUCB Bandit State Divergence",
                "description": (
                    "Proves per-replica LinUCB state diverges under task-conditional "
                    "feedback, motivating centralized or federated bandit coordination."
                ),
                "passed": bandit["passed"] if bandit else None,
                "source": "stage2_bandit_divergence",
                "metrics": {
                    "post_fix_max_l2_worker_a": next(
                        (
                            s["max_l2_worker_a_to_central"]
                            for s in bandit_scenarios
                            if s["name"] == "post_fix_task_conditional_vectors"
                        ),
                        None,
                    ),
                    "post_fix_pass_threshold_met": next(
                        (
                            s["pass_threshold_met"]
                            for s in bandit_scenarios
                            if s["name"] == "post_fix_task_conditional_vectors"
                        ),
                        None,
                    ),
                    "naive_avg_inferior_to_central": next(
                        (
                            s["naive_avg_inferior_to_central"]
                            for s in bandit_scenarios
                            if s["name"] == "post_fix_task_conditional_vectors"
                        ),
                        None,
                    ),
                },
            },
            "federated_avg": {
                "title": "Federated LinUCB Averaging Correctness",
                "description": (
                    "Proves federated averaging is mathematically exact for LinUCB: "
                    "merging regional A/b matrices is equivalent to centralized training."
                ),
                "passed": federated["passed"] if federated else None,
                "source": "stage4_federated_avg",
                "metrics": {
                    "proof_max_ucb_divergence": federated_metrics.get("proof_max_ucb_divergence"),
                    "repo_max_ucb_divergence": federated_metrics.get("repo_max_ucb_divergence"),
                    "pass_threshold": federated_metrics.get("pass_threshold"),
                },
            },
            "triton_offload": {
                "title": "Triton Embedding Offload Throughput Ceiling",
                "description": (
                    "Proves offloading embedding inference to Triton shifts the ceiling "
                    "from ~1,460 RPS (in-process ONNX) to ~14,000 RPS through dynamic "
                    "batching."
                ),
                "passed": triton["passed"] if triton else None,
                "source": "stage5_triton_offload",
                "metrics": {
                    "fast_theoretical_ceiling_rps": triton_metrics.get(
                        "fast_theoretical_ceiling_rps"
                    ),
                    "triton_theoretical_ceiling_rps": triton_metrics.get(
                        "triton_theoretical_ceiling_rps"
                    ),
                    "triton_beats_fast_at_fast_failure_tiers": triton_metrics.get(
                        "triton_beats_fast_at_fast_failure_tiers"
                    ),
                    "triton_under_5ms_upto_2000": triton_metrics.get("triton_under_5ms_upto_2000"),
                },
            },
        },
    }

    results_dir.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(benchmark, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"infra_benchmark.json written to {out_path}")


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--results-dir",
        type=Path,
        default=_DEFAULT_RESULTS_DIR,
        dest="results_dir",
        help=f"Directory containing simulation result JSON files (default: {_DEFAULT_RESULTS_DIR})",
    )
    p.add_argument(
        "--out",
        type=Path,
        default=_DEFAULT_RESULTS_DIR / "infra_benchmark.json",
        help="Output path for infra_benchmark.json",
    )
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    aggregate(args.results_dir, args.out)


if __name__ == "__main__":
    main()
