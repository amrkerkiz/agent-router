from __future__ import annotations

from collections import defaultdict
from statistics import mean
from time import perf_counter_ns
from typing import Any

import numpy as np

from .agents import AGENT_MAP, AGENTS, NATURAL_DISTRIBUTION, TIERS
from .calibration import pareto_curve, recommend_threshold
from .dataset import BenchmarkTask, build_dataset, tasks_by_agent
from .routers import LinUCBRouter, RandomRouter, RouteResult, SemanticRouter

_ROUTER_LABELS = {
    "random": "Random",
    "semantic": "Semantic",
    "linucb": "LinUCB",
}


def _split_dataset(
    grouped_tasks: dict[str, list[BenchmarkTask]],
    rng: np.random.Generator,
) -> tuple[list[BenchmarkTask], list[BenchmarkTask]]:
    train: list[BenchmarkTask] = []
    test: list[BenchmarkTask] = []
    for agent_id in grouped_tasks:
        tasks = grouped_tasks[agent_id]
        order = rng.permutation(len(tasks))
        train.extend(tasks[int(index)] for index in order[:7])
        test.extend(tasks[int(index)] for index in order[7:])
    rng.shuffle(train)
    rng.shuffle(test)
    return train, test


def _evaluate(router: Any, tasks: list[BenchmarkTask]) -> dict[str, Any]:
    confusion = np.zeros((len(AGENTS), len(AGENTS)), dtype=int)
    agent_index = {agent.id: index for index, agent in enumerate(AGENTS)}
    latencies: list[float] = []
    accuracy_hits = 0
    costs: list[float] = []
    confidences: list[float] = []
    predictions: list[dict[str, float | bool | str]] = []
    for task in tasks:
        start = perf_counter_ns()
        result: RouteResult = router.route_with_details(task.prompt)
        latencies.append((perf_counter_ns() - start) / 1_000_000)
        accuracy_hits += int(result.agent_id == task.agent_id)
        confusion[agent_index[task.agent_id], agent_index[result.agent_id]] += 1
        predicted_agent = AGENT_MAP[result.agent_id]
        cost = predicted_agent.task_cost(task.input_tokens, task.output_tokens)
        costs.append(cost)
        confidences.append(result.confidence)
        predictions.append(
            {
                "task_id": task.id,
                "true_agent": task.agent_id,
                "predicted_agent": result.agent_id,
                "correct": result.agent_id == task.agent_id,
                "confidence": result.confidence,
                "cost": cost,
            }
        )
    return {
        "accuracy": accuracy_hits / (len(tasks) or 1),
        "latencies_ms": latencies,
        "confusion": confusion,
        "avg_cost": mean(costs) if costs else 0.0,
        "avg_confidence": mean(confidences) if confidences else 0.0,
        "predictions": predictions,
    }


def _train_linucb(router: LinUCBRouter, tasks: list[BenchmarkTask], epochs: int = 1) -> None:
    for _ in range(epochs):
        for task in tasks:
            result = router.route_with_details(task.prompt)
            reward = 1.0 if result.agent_id == task.agent_id else 0.0
            router.update(result.agent_id, task.prompt, reward)


def _aggregate_static_results(tasks: list[BenchmarkTask], reps: int) -> dict[str, Any]:
    grouped_tasks = tasks_by_agent(tasks)
    semantic_router = SemanticRouter()
    confusion_sums = {
        router_name: np.zeros((len(AGENTS), len(AGENTS)), dtype=int)
        for router_name in _ROUTER_LABELS
    }
    latency_samples = {router_name: [] for router_name in _ROUTER_LABELS}
    accuracies = defaultdict(list)
    avg_costs = defaultdict(list)
    avg_confidences = defaultdict(list)
    semantic_predictions: list[dict[str, float | bool | str]] = []
    for rep in range(reps):
        rng = np.random.default_rng(rep)
        train_tasks, test_tasks = _split_dataset(grouped_tasks, rng)
        routers = {
            "random": RandomRouter(seed=rep),
            "semantic": semantic_router,
            "linucb": LinUCBRouter(seed=rep),
        }
        _train_linucb(routers["linucb"], train_tasks)
        for router_name, router in routers.items():
            result = _evaluate(router, test_tasks)
            confusion_sums[router_name] += result["confusion"]
            latency_samples[router_name].extend(result["latencies_ms"])
            accuracies[router_name].append(result["accuracy"])
            avg_costs[router_name].append(result["avg_cost"])
            avg_confidences[router_name].append(result["avg_confidence"])
            if router_name == "semantic":
                semantic_predictions.extend(result["predictions"])
    return {
        "accuracy": {
            router_name: {
                "label": _ROUTER_LABELS[router_name],
                "mean": float(np.mean(values)),
                "std": float(np.std(values)),
            }
            for router_name, values in accuracies.items()
        },
        "confusion": {
            router_name: confusion_sums[router_name].tolist() for router_name in confusion_sums
        },
        "latency": {
            router_name: {
                "p50": float(np.percentile(samples, 50)),
                "p95": float(np.percentile(samples, 95)),
                "p99": float(np.percentile(samples, 99)),
            }
            for router_name, samples in latency_samples.items()
        },
        "avg_cost": {
            router_name: float(np.mean(values)) for router_name, values in avg_costs.items()
        },
        "avg_confidence": {
            router_name: float(np.mean(values)) for router_name, values in avg_confidences.items()
        },
        "semantic_predictions": semantic_predictions,
    }


def _sample_natural_task(
    rng: np.random.Generator,
    grouped_tasks: dict[str, list[BenchmarkTask]],
) -> BenchmarkTask:
    agent_ids = list(NATURAL_DISTRIBUTION)
    weights = np.array([NATURAL_DISTRIBUTION[agent_id] for agent_id in agent_ids], dtype=float)
    chosen_agent = agent_ids[int(rng.choice(len(agent_ids), p=weights / weights.sum()))]
    candidates = grouped_tasks[chosen_agent]
    return candidates[int(rng.integers(0, len(candidates)))]


def _simulate_online(tasks: list[BenchmarkTask], rounds: int, reps: int) -> dict[str, Any]:
    grouped_tasks = tasks_by_agent(tasks)
    semantic_router = SemanticRouter()
    cumulative_accuracy = {
        router_name: np.zeros(rounds, dtype=float) for router_name in _ROUTER_LABELS
    }
    for rep in range(reps):
        rng = np.random.default_rng(10_000 + rep)
        routers = {
            "random": RandomRouter(seed=rep),
            "semantic": semantic_router,
            "linucb": LinUCBRouter(seed=rep),
        }
        correct_counts = {router_name: 0 for router_name in _ROUTER_LABELS}
        for round_index in range(rounds):
            task = _sample_natural_task(rng, grouped_tasks)
            for router_name, router in routers.items():
                result = router.route_with_details(task.prompt)
                reward = 1.0 if result.agent_id == task.agent_id else 0.0
                correct_counts[router_name] += int(reward)
                cumulative_accuracy[router_name][round_index] += correct_counts[router_name] / (
                    round_index + 1
                )
                if router_name == "linucb":
                    router.update(result.agent_id, task.prompt, reward)
    return {
        "rounds": list(range(1, rounds + 1)),
        "cumulative_accuracy": {
            router_name: (values / reps).tolist()
            for router_name, values in cumulative_accuracy.items()
        },
    }


def _cost_profile(tasks: list[BenchmarkTask]) -> dict[str, Any]:
    grouped = tasks_by_agent(tasks)
    routers = {
        "random": RandomRouter(seed=123),
        "semantic": SemanticRouter(),
        "linucb": LinUCBRouter(seed=123),
    }
    _train_linucb(routers["linucb"], tasks, epochs=3)
    expected_costs: dict[str, float] = {}
    for router_name, router in routers.items():
        weighted_cost = 0.0
        for agent_id, weight in NATURAL_DISTRIBUTION.items():
            task_costs = []
            for task in grouped[agent_id]:
                result = router.route_with_details(task.prompt)
                predicted_agent = AGENT_MAP[result.agent_id]
                task_costs.append(predicted_agent.task_cost(task.input_tokens, task.output_tokens))
            weighted_cost += weight * float(np.mean(task_costs))
        expected_costs[router_name] = weighted_cost
    baseline = 0.0
    for agent_id, weight in NATURAL_DISTRIBUTION.items():
        baseline_costs = [
            TIERS["opus"].task_cost(task.input_tokens, task.output_tokens)
            for task in grouped[agent_id]
        ]
        baseline += weight * float(np.mean(baseline_costs))
    volume_per_day = 1_000
    periods = {"daily": volume_per_day, "monthly": volume_per_day * 30, "annual": volume_per_day * 365}
    savings_table: list[dict[str, float | str]] = []
    for strategy_name, cost_per_task in {"always_opus": baseline, **expected_costs}.items():
        row: dict[str, float | str] = {"strategy": strategy_name}
        for period_name, task_volume in periods.items():
            row[f"{period_name}_cost"] = cost_per_task * task_volume
        row["annual_savings"] = (
            0.0 if strategy_name == "always_opus" else (baseline - cost_per_task) * periods["annual"]
        )
        savings_table.append(row)
    return {
        "baseline_cost_per_task": baseline,
        "expected_cost_per_task": expected_costs,
        "savings_table": savings_table,
        "volume_per_day": volume_per_day,
    }


def run_all(rounds: int = 300, reps: int = 200, langfuse_enabled: bool = False) -> dict[str, Any]:
    tasks = build_dataset()
    static_results = _aggregate_static_results(tasks, reps=reps)
    online_results = _simulate_online(tasks, rounds=rounds, reps=reps)
    cost_results = _cost_profile(tasks)
    fallback_cost = TIERS["opus"].task_cost(2_000, 1_200)
    calibration_points = pareto_curve(
        predictions=static_results["semantic_predictions"],
        fallback_cost=fallback_cost,
    )
    recommended = recommend_threshold(calibration_points)
    best_router = max(
        static_results["accuracy"],
        key=lambda router_name: static_results["accuracy"][router_name]["mean"],
    )
    return {
        "metadata": {
            "rounds": rounds,
            "reps": reps,
            "tasks": len(tasks),
            "agents": [agent.id for agent in AGENTS],
            "langfuse_enabled": langfuse_enabled,
            "best_router": best_router,
        },
        "static": static_results,
        "online": online_results,
        "cost": cost_results,
        "calibration": {
            "points": [point.to_dict() for point in calibration_points],
            "recommended": recommended.to_dict(),
            "fallback_cost": fallback_cost,
        },
    }
