from __future__ import annotations

import json
import os
import random
import re
import time
from argparse import ArgumentParser
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from threading import Lock
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

import gevent
from locust import HttpUser, between, events, task
from locust.env import Environment

DEFAULT_HOST = "http://127.0.0.1:3721"
PROMETHEUS_METRIC_PATTERN = re.compile(
    r"^(?P<name>[a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(?P<labels>[^}]*)\})?\s+(?P<value>[-+0-9.eE]+)$"
)


@dataclass(frozen=True)
class TaskFamily:
    name: str
    expected_agent_id: str
    tasks: tuple[str, ...]
    success_latency_ms: float
    failure_latency_ms: float
    success_quality_score: float
    failure_quality_score: float


@dataclass(frozen=True)
class PendingFeedback:
    request_id: str
    family_name: str
    routed_agent_id: str


@dataclass(frozen=True)
class StageDefinition:
    name: str
    target_users: int
    spawn_rate: float
    duration_s: float
    benchmark_mode: str
    runtime_phase: str


@dataclass(frozen=True)
class MetricSnapshot:
    timestamp_s: float
    values: dict[tuple[str, tuple[tuple[str, str], ...]], float]


@dataclass
class StageAccumulator:
    definition: StageDefinition
    route_successes: int = 0
    route_failures: int = 0
    feedback_successes: int = 0
    feedback_failures: int = 0
    expected_wins: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    family_totals: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    primary_counts: dict[str, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))

    def record_route(self, family_name: str, primary_agent_id: str, expected_agent_id: str) -> None:
        self.route_successes += 1
        self.family_totals[family_name] += 1
        self.primary_counts[family_name][primary_agent_id] += 1
        if primary_agent_id == expected_agent_id:
            self.expected_wins[family_name] += 1

    def record_route_failure(self) -> None:
        self.route_failures += 1

    def record_feedback(self, success: bool) -> None:
        if success:
            self.feedback_successes += 1
        else:
            self.feedback_failures += 1


@dataclass
class BenchmarkSummary:
    benchmark_mode: str
    runtime_phase: str
    report_label: str
    report_change_note: str
    stage_profile: str
    stage_definitions: list[StageDefinition]
    start_time: float = field(default_factory=time.time)
    route_successes: int = 0
    route_failures: int = 0
    feedback_successes: int = 0
    feedback_failures: int = 0
    expected_wins: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    family_totals: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    primary_counts: dict[str, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))
    rolling_outcomes: dict[str, deque[bool]] = field(default_factory=dict)
    time_to_preference_s: dict[str, float | None] = field(default_factory=dict)
    snapshots: list[MetricSnapshot] = field(default_factory=list)
    stage_data: dict[str, StageAccumulator] = field(init=False)

    def __post_init__(self) -> None:
        self.stage_data = {
            definition.name: StageAccumulator(definition=definition)
            for definition in self.stage_definitions
        }

    def register_family(self, family_name: str, window_size: int) -> None:
        if family_name not in self.rolling_outcomes:
            self.rolling_outcomes[family_name] = deque(maxlen=window_size)
            self.time_to_preference_s[family_name] = None

    def elapsed_s(self) -> float:
        return time.time() - self.start_time

    def stage_for_elapsed(self, elapsed_s: float) -> StageAccumulator:
        boundary = 0.0
        for definition in self.stage_definitions:
            boundary += definition.duration_s
            if elapsed_s <= boundary:
                return self.stage_data[definition.name]
        return self.stage_data[self.stage_definitions[-1].name]

    def record_route(
        self,
        family_name: str,
        primary_agent_id: str,
        expected_agent_id: str,
        preference_threshold: float,
    ) -> None:
        self.route_successes += 1
        self.family_totals[family_name] += 1
        self.primary_counts[family_name][primary_agent_id] += 1
        is_expected = primary_agent_id == expected_agent_id
        if is_expected:
            self.expected_wins[family_name] += 1
        outcomes = self.rolling_outcomes[family_name]
        outcomes.append(is_expected)
        if (
            self.time_to_preference_s[family_name] is None
            and len(outcomes) == outcomes.maxlen
            and sum(outcomes) / len(outcomes) >= preference_threshold
        ):
            self.time_to_preference_s[family_name] = self.elapsed_s()
        self.stage_for_elapsed(self.elapsed_s()).record_route(
            family_name=family_name,
            primary_agent_id=primary_agent_id,
            expected_agent_id=expected_agent_id,
        )

    def record_route_failure(self) -> None:
        self.route_failures += 1
        self.stage_for_elapsed(self.elapsed_s()).record_route_failure()

    def record_feedback(self, success: bool) -> None:
        if success:
            self.feedback_successes += 1
        else:
            self.feedback_failures += 1
        self.stage_for_elapsed(self.elapsed_s()).record_feedback(success)

    def add_snapshot(self, values: dict[tuple[str, tuple[tuple[str, str], ...]], float]) -> None:
        self.snapshots.append(MetricSnapshot(timestamp_s=self.elapsed_s(), values=values))


AGENT_FIXTURES: dict[str, dict[str, Any]] = {
    "backend-specialist": {
        "name": "Backend Specialist",
        "description": "Builds services, APIs, and data layers.",
        "tags": ["python", "backend", "api", "database"],
        "anchor_phrases": [
            "implement service endpoint",
            "optimize SQL query",
            "fix backend timeout",
            "review Python API code",
        ],
    },
    "frontend-specialist": {
        "name": "Frontend Specialist",
        "description": "Owns UI flows, forms, and browser behavior.",
        "tags": ["frontend", "ui", "react", "web"],
        "anchor_phrases": [
            "fix checkout form bug",
            "improve React component",
            "debug browser rendering",
            "review web UI code",
        ],
    },
    "ops-specialist": {
        "name": "Ops Specialist",
        "description": "Handles CI, incidents, observability, and deployment.",
        "tags": ["ops", "infra", "ci", "reliability"],
        "anchor_phrases": [
            "investigate production incident",
            "set up CI pipeline",
            "tune service monitoring",
            "review deployment changes",
        ],
    },
}
TASK_FAMILIES: dict[str, TaskFamily] = {
    "backend": TaskFamily(
        name="backend",
        expected_agent_id="backend-specialist",
        tasks=(
            "review the Python API refactor and fix the slow SQL path",
            "implement a backend endpoint for billing retries",
            "debug the service timeout in the checkout API",
            "optimize the database writes for routing feedback",
        ),
        success_latency_ms=120.0,
        failure_latency_ms=900.0,
        success_quality_score=0.95,
        failure_quality_score=0.15,
    ),
    "frontend": TaskFamily(
        name="frontend",
        expected_agent_id="frontend-specialist",
        tasks=(
            "fix the checkout form regression in the React app",
            "review the browser rendering bug on the pricing page",
            "improve the web UI flow for account settings",
            "debug the client-side state issue in the dashboard",
        ),
        success_latency_ms=140.0,
        failure_latency_ms=950.0,
        success_quality_score=0.9,
        failure_quality_score=0.2,
    ),
    "ops": TaskFamily(
        name="ops",
        expected_agent_id="ops-specialist",
        tasks=(
            "investigate the deployment incident and check Prometheus alerts",
            "set up CI validation for release builds",
            "review the infrastructure changes for service reliability",
            "triage the production alert storm and improve observability",
        ),
        success_latency_ms=160.0,
        failure_latency_ms=1000.0,
        success_quality_score=0.92,
        failure_quality_score=0.1,
    ),
}

_seed_lock = Lock()
_seed_complete = False
_summary_lock = Lock()
_summary: BenchmarkSummary | None = None
_metrics_greenlet: Any = None


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _parse_duration_seconds(raw_value: object, default: float) -> float:
    if isinstance(raw_value, (int, float)):
        return float(raw_value)
    if not isinstance(raw_value, str) or not raw_value:
        return default
    text = raw_value.strip().lower()
    match = re.fullmatch(r"(?P<value>\d+(?:\.\d+)?)(?P<unit>[smh]?)", text)
    if match is None:
        return default
    value = float(match.group("value"))
    unit = match.group("unit") or "s"
    multiplier = {"s": 1.0, "m": 60.0, "h": 3600.0}[unit]
    return value * multiplier


def _label_dict(raw_labels: str | None) -> dict[str, str]:
    if not raw_labels:
        return {}
    labels: dict[str, str] = {}
    for part in raw_labels.split(","):
        key, _, value = part.partition("=")
        labels[key] = value.strip('"')
    return labels


def _metric_key(name: str, labels: dict[str, str]) -> tuple[str, tuple[tuple[str, str], ...]]:
    return (name, tuple(sorted(labels.items())))


def _build_task_weights(raw_weights: str) -> dict[str, int]:
    weights = {family_name: 1 for family_name in TASK_FAMILIES}
    for part in raw_weights.split(","):
        item = part.strip()
        if not item:
            continue
        family_name, _, value = item.partition(":")
        if family_name in weights and value:
            try:
                weights[family_name] = max(1, int(value))
            except ValueError:
                continue
    return {family_name: max(1, weight) for family_name, weight in weights.items()}


def _weighted_family_names(weights: dict[str, int]) -> list[str]:
    weighted: list[str] = []
    for family_name, weight in weights.items():
        weighted.extend([family_name] * max(1, weight))
    return weighted


def _fetch_text(url: str, timeout_s: float = 2.0) -> str:
    request = Request(url, headers={"Accept": "text/plain"})
    with urlopen(request, timeout=timeout_s) as response:
        return response.read().decode("utf-8")


def _parse_prometheus_metrics(payload: str) -> dict[tuple[str, tuple[tuple[str, str], ...]], float]:
    metrics: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
    for raw_line in payload.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = PROMETHEUS_METRIC_PATTERN.match(line)
        if match is None:
            continue
        name = match.group("name")
        labels = _label_dict(match.group("labels"))
        metrics[_metric_key(name, labels)] = float(match.group("value"))
    return metrics


def _sample_prometheus_metrics(host: str) -> dict[tuple[str, tuple[tuple[str, str], ...]], float]:
    metrics_url = host.rstrip("/") + "/metrics"
    payload = _fetch_text(metrics_url)
    return _parse_prometheus_metrics(payload)


def _metric_value(
    snapshot: MetricSnapshot | None,
    name: str,
    labels: dict[str, str] | None = None,
) -> float:
    if snapshot is None:
        return 0.0
    expected_labels = labels or {}
    total = 0.0
    for (metric_name, metric_labels), value in snapshot.values.items():
        if metric_name != name:
            continue
        label_dict = dict(metric_labels)
        if all(label_dict.get(key) == expected for key, expected in expected_labels.items()):
            total += value
    return total


def _counter_delta(
    baseline: MetricSnapshot | None,
    final: MetricSnapshot | None,
    name: str,
    labels: dict[str, str] | None = None,
) -> float:
    return max(0.0, _metric_value(final, name, labels) - _metric_value(baseline, name, labels))


def _snapshot_at_or_before(
    snapshots: list[MetricSnapshot],
    timestamp_s: float,
) -> MetricSnapshot | None:
    eligible = [snapshot for snapshot in snapshots if snapshot.timestamp_s <= timestamp_s]
    return eligible[-1] if eligible else None


def _histogram_bucket_delta(
    baseline: MetricSnapshot | None,
    final: MetricSnapshot | None,
    metric_name: str,
    labels: dict[str, str] | None = None,
) -> dict[float, float]:
    if final is None:
        return {}
    label_filter = labels or {}
    baseline_values = baseline.values if baseline is not None else {}
    buckets: dict[float, float] = {}
    for (series_name, series_labels), value in final.values.items():
        if series_name != f"{metric_name}_bucket":
            continue
        label_dict = dict(series_labels)
        if not all(label_dict.get(key) == expected for key, expected in label_filter.items()):
            continue
        upper_bound = label_dict.get("le")
        if upper_bound is None:
            continue
        bucket_key = float("inf") if upper_bound == "+Inf" else float(upper_bound)
        buckets[bucket_key] = max(
            0.0, value - baseline_values.get((series_name, series_labels), 0.0)
        )
    return dict(sorted(buckets.items(), key=lambda item: item[0]))


def _histogram_quantile_ms(
    baseline: MetricSnapshot | None,
    final: MetricSnapshot | None,
    metric_name: str,
    quantile: float,
    labels: dict[str, str] | None = None,
) -> float | None:
    buckets = _histogram_bucket_delta(baseline, final, metric_name, labels)
    total = buckets.get(float("inf"), 0.0)
    if total <= 0:
        return None
    target = total * quantile
    for upper_bound, cumulative in buckets.items():
        if cumulative >= target:
            return None if upper_bound == float("inf") else upper_bound
    return None


def _gauge_max(
    snapshots: list[MetricSnapshot],
    start_s: float,
    end_s: float,
    name: str,
) -> float:
    values = [
        _metric_value(snapshot, name)
        for snapshot in snapshots
        if start_s <= snapshot.timestamp_s <= end_s
    ]
    return max(values, default=0.0)


def _stage_definitions_for_profile(
    profile: str,
    benchmark_mode: str,
    runtime_phase: str,
    single_stage_users: int,
    single_stage_spawn_rate: float,
    single_stage_duration_s: float,
) -> list[StageDefinition]:
    if profile == "learning":
        return [
            StageDefinition("warmup", 10, 5.0, 30.0, benchmark_mode, runtime_phase),
            StageDefinition("learning", 20, 5.0, 90.0, benchmark_mode, runtime_phase),
            StageDefinition("sustain", 30, 5.0, 60.0, benchmark_mode, runtime_phase),
        ]
    if profile == "ramp":
        return [
            StageDefinition("baseline", 20, 5.0, 60.0, benchmark_mode, runtime_phase),
            StageDefinition("scale_up", 40, 10.0, 60.0, benchmark_mode, runtime_phase),
            StageDefinition("ceiling", 60, 20.0, 60.0, benchmark_mode, runtime_phase),
        ]
    return [
        StageDefinition(
            "single_stage",
            single_stage_users,
            single_stage_spawn_rate,
            single_stage_duration_s,
            benchmark_mode,
            runtime_phase,
        )
    ]


def _seed_agent_catalog(user: HttpUser) -> None:
    global _seed_complete
    if _seed_complete:
        return
    with _seed_lock:
        if _seed_complete:
            return
        for agent_id, payload in AGENT_FIXTURES.items():
            with user.client.put(
                f"/agents/{agent_id}",
                json=payload,
                name="/agents/{agent_id}",
                catch_response=True,
            ) as response:
                if response.status_code != 200:
                    response.failure(f"agent seed failed for {agent_id}: {response.status_code}")
                    return
                response.success()
        _seed_complete = True


def _get_summary(environment: Environment) -> BenchmarkSummary:
    global _summary
    with _summary_lock:
        if _summary is None:
            benchmark_mode = getattr(environment.parsed_options, "benchmark_mode", "learning")
            runtime_phase = getattr(environment.parsed_options, "runtime_phase", "mock")
            stage_profile = getattr(environment.parsed_options, "stage_profile", "single")
            summary = BenchmarkSummary(
                benchmark_mode=benchmark_mode,
                runtime_phase=runtime_phase,
                report_label=getattr(environment.parsed_options, "report_label", benchmark_mode),
                report_change_note=getattr(
                    environment.parsed_options,
                    "report_change_note",
                    "baseline configuration",
                ),
                stage_profile=stage_profile,
                stage_definitions=_stage_definitions_for_profile(
                    stage_profile,
                    benchmark_mode,
                    runtime_phase,
                    int(getattr(environment.parsed_options, "users", 30) or 30),
                    float(getattr(environment.parsed_options, "spawn_rate", 5.0) or 5.0),
                    _parse_duration_seconds(
                        getattr(environment.parsed_options, "run_time", None),
                        _env_float("LOCUST_STAGE_DURATION_S", 60.0),
                    ),
                ),
            )
            window_size = getattr(environment.parsed_options, "preference_window", 20)
            for family_name in TASK_FAMILIES:
                summary.register_family(family_name, window_size)
            _summary = summary
        return _summary


def _record_prometheus_snapshot(environment: Environment) -> None:
    try:
        snapshot = _sample_prometheus_metrics(environment.host or DEFAULT_HOST)
    except (OSError, URLError, TimeoutError):
        return
    _get_summary(environment).add_snapshot(snapshot)


def _metrics_poll_loop(environment: Environment) -> None:
    poll_interval = max(1.0, getattr(environment.parsed_options, "metrics_poll_interval", 5.0))
    while True:
        _record_prometheus_snapshot(environment)
        gevent.sleep(poll_interval)


def _family_summary(
    totals: dict[str, int],
    expected_wins: dict[str, int],
    primary_counts: dict[str, Counter[str]],
) -> dict[str, Any]:
    rows: dict[str, Any] = {}
    for family_name, total in sorted(totals.items()):
        counts = primary_counts[family_name]
        rows[family_name] = {
            "expected_agent_id": TASK_FAMILIES[family_name].expected_agent_id,
            "routes": total,
            "expected_agent_win_rate": expected_wins[family_name] / total if total else 0.0,
            "primary_distribution": dict(counts),
            "dominant_agent_id": counts.most_common(1)[0][0] if counts else None,
        }
    return rows


def _infer_bottleneck(
    error_rate: float,
    rate_limited_requests: float,
    max_feedback_queue_depth: float,
    max_routing_log_queue_depth: float,
    route_p95_ms: float | None,
) -> str:
    if rate_limited_requests > 0 and error_rate >= 0.05:
        return "rate_limit"
    if max_feedback_queue_depth >= 5 or max_routing_log_queue_depth >= 5:
        return "sqlite_write_pressure"
    if route_p95_ms is not None and route_p95_ms >= 500:
        return "embedding"
    if error_rate >= 0.05:
        return "mixed"
    return "unknown"


def _measured_limit_statement(
    stage_name: str,
    achieved_rps: float,
    route_p95_ms: float | None,
    error_rate: float,
    queue_depth: float,
) -> str:
    if error_rate <= 0.02 and (route_p95_ms or 0.0) <= 250 and queue_depth <= 3:
        return f"{stage_name} stayed healthy at {achieved_rps:.2f} RPS with bounded backlog."
    return (
        f"{stage_name} approached its limit near {achieved_rps:.2f} RPS "
        f"with route p95 {(route_p95_ms or 0.0):.1f} ms and queue peak {queue_depth:.1f}."
    )


def _render_stage_rows(summary: BenchmarkSummary, run_duration_s: float) -> list[dict[str, Any]]:
    stage_rows: list[dict[str, Any]] = []
    stage_start = 0.0
    for definition in summary.stage_definitions:
        stage_end = min(run_duration_s, stage_start + definition.duration_s)
        if stage_end <= stage_start:
            break
        baseline = _snapshot_at_or_before(summary.snapshots, stage_start)
        final = _snapshot_at_or_before(summary.snapshots, stage_end)
        accumulator = summary.stage_data[definition.name]
        duration_s = max(0.001, stage_end - stage_start)
        total_requests = _counter_delta(baseline, final, "agent_router_requests_total")
        route_requests = _counter_delta(
            baseline,
            final,
            "agent_router_requests_total",
            {"method": "POST", "route": "/route"},
        )
        route_decisions = _counter_delta(baseline, final, "agent_router_routings_total")
        bandit_updates = _counter_delta(baseline, final, "agent_router_bandit_updates_total")
        route_cache_hits = _counter_delta(baseline, final, "agent_router_route_cache_hits_total")
        requests_429 = _counter_delta(
            baseline,
            final,
            "agent_router_requests_total",
            {"status": "429"},
        )
        requests_5xx = sum(
            _counter_delta(baseline, final, "agent_router_requests_total", {"status": status_code})
            for status_code in ["500", "502", "503", "504"]
        )
        error_count = requests_429 + requests_5xx
        error_rate = error_count / total_requests if total_requests else 0.0
        route_p95_ms = _histogram_quantile_ms(
            baseline,
            final,
            "agent_router_request_latency_ms",
            0.95,
            {"method": "POST", "route": "/route"},
        )
        http_p95_ms = _histogram_quantile_ms(
            baseline,
            final,
            "agent_router_request_latency_ms",
            0.95,
        )
        max_inflight = _gauge_max(
            summary.snapshots, stage_start, stage_end, "agent_router_inflight_requests"
        )
        max_feedback_queue = _gauge_max(
            summary.snapshots, stage_start, stage_end, "agent_router_feedback_queue_depth"
        )
        max_routing_log_queue = _gauge_max(
            summary.snapshots, stage_start, stage_end, "agent_router_routing_log_queue_depth"
        )
        stage_rows.append(
            {
                "stage": definition.name,
                "start_s": round(stage_start, 3),
                "end_s": round(stage_end, 3),
                "duration_s": round(duration_s, 3),
                "load_model": {
                    "target_users": definition.target_users,
                    "spawn_rate": definition.spawn_rate,
                    "duration_s": definition.duration_s,
                    "benchmark_mode": definition.benchmark_mode,
                    "runtime_phase": definition.runtime_phase,
                    "observed_rps": total_requests / duration_s,
                    "route_requests": route_requests,
                    "max_inflight_requests": max_inflight,
                },
                "bottleneck": _infer_bottleneck(
                    error_rate,
                    requests_429,
                    max_feedback_queue,
                    max_routing_log_queue,
                    route_p95_ms,
                ),
                "changes": summary.report_change_note,
                "new_measured_limits": _measured_limit_statement(
                    definition.name,
                    total_requests / duration_s,
                    route_p95_ms,
                    error_rate,
                    max(max_feedback_queue, max_routing_log_queue),
                ),
                "measured": {
                    "achieved_rps": total_requests / duration_s,
                    "request_error_rate": error_rate,
                    "http_p95_ms": http_p95_ms,
                    "route_p95_ms": route_p95_ms,
                    "max_inflight_requests": max_inflight,
                    "max_routing_log_queue_depth": max_routing_log_queue,
                    "max_feedback_queue_depth": max_feedback_queue,
                    "route_decisions_per_second": route_decisions / duration_s,
                    "bandit_updates_per_second": bandit_updates / duration_s,
                    "route_cache_hit_rate": route_cache_hits / route_decisions
                    if route_decisions
                    else 0.0,
                    "rate_limited_requests": requests_429,
                },
                "families": _family_summary(
                    accumulator.family_totals,
                    accumulator.expected_wins,
                    accumulator.primary_counts,
                ),
            }
        )
        stage_start += definition.duration_s
    return stage_rows


def _render_summary(summary: BenchmarkSummary, environment: Environment) -> dict[str, Any]:
    run_duration_s = round(summary.elapsed_s(), 3)
    return {
        "report_label": summary.report_label,
        "report_change_note": summary.report_change_note,
        "benchmark_mode": summary.benchmark_mode,
        "runtime_phase": summary.runtime_phase,
        "stage_profile": summary.stage_profile,
        "host": environment.host,
        "duration_s": run_duration_s,
        "route_successes": summary.route_successes,
        "route_failures": summary.route_failures,
        "feedback_successes": summary.feedback_successes,
        "feedback_failures": summary.feedback_failures,
        "families": _family_summary(
            summary.family_totals, summary.expected_wins, summary.primary_counts
        ),
        "stages": _render_stage_rows(summary, run_duration_s),
    }


def _format_summary(summary: dict[str, Any]) -> str:
    lines = [
        "",
        "Agent Router benchmark summary",
        f"  report_label: {summary['report_label']}",
        f"  benchmark_mode: {summary['benchmark_mode']}",
        f"  runtime_phase: {summary['runtime_phase']}",
        f"  duration_s: {summary['duration_s']}",
    ]
    for stage in summary["stages"]:
        lines.extend(
            [
                f"  stage={stage['stage']}",
                f"    observed_rps={stage['measured']['achieved_rps']:.2f}",
                f"    route_p95_ms={stage['measured']['route_p95_ms']}",
                f"    max_feedback_queue_depth={stage['measured']['max_feedback_queue_depth']:.2f}",
                f"    bottleneck={stage['bottleneck']}",
            ]
        )
    return "\n".join(lines)


def _select_feedback_payload(family: TaskFamily, routed_agent_id: str) -> dict[str, Any]:
    success = routed_agent_id == family.expected_agent_id
    return {
        "agent_id": routed_agent_id,
        "outcome": "success" if success else "failure",
        "latency_ms": family.success_latency_ms if success else family.failure_latency_ms,
        "quality_score": (
            family.success_quality_score if success else family.failure_quality_score
        ),
    }


@events.init_command_line_parser.add_listener
def _(parser: ArgumentParser) -> None:
    parser.add_argument(
        "--benchmark-mode",
        type=str,
        env_var="LOCUST_BENCHMARK_MODE",
        default=os.getenv("LOCUST_BENCHMARK_MODE", "learning"),
        choices=["learning", "throughput"],
        help="Select learning-sensitive or throughput-oriented workload behavior.",
    )
    parser.add_argument(
        "--runtime-phase",
        type=str,
        env_var="LOCUST_RUNTIME_PHASE",
        default=os.getenv("LOCUST_RUNTIME_PHASE", "mock"),
        choices=["mock", "onnx_local"],
        help="Annotate the benchmark run with the backend runtime phase under test.",
    )
    parser.add_argument(
        "--task-family-weights",
        type=str,
        env_var="LOCUST_TASK_FAMILY_WEIGHTS",
        default=os.getenv("LOCUST_TASK_FAMILY_WEIGHTS", "backend:4,frontend:3,ops:3"),
        help="Comma-separated family weights, for example backend:4,frontend:3,ops:3.",
    )
    parser.add_argument(
        "--preference-threshold",
        type=float,
        env_var="LOCUST_PREFERENCE_THRESHOLD",
        default=_env_float("LOCUST_PREFERENCE_THRESHOLD", 0.8),
        help="Win-rate threshold used to record time-to-preference for a family.",
    )
    parser.add_argument(
        "--preference-window",
        type=int,
        env_var="LOCUST_PREFERENCE_WINDOW",
        default=_env_int("LOCUST_PREFERENCE_WINDOW", 20),
        help="Rolling route window used to detect preference convergence.",
    )
    parser.add_argument(
        "--metrics-poll-interval",
        type=float,
        env_var="LOCUST_METRICS_POLL_INTERVAL",
        default=_env_float("LOCUST_METRICS_POLL_INTERVAL", 5.0),
        help="How often to scrape /metrics during the benchmark, in seconds.",
    )
    parser.add_argument(
        "--summary-json",
        type=str,
        env_var="LOCUST_SUMMARY_JSON",
        default=os.getenv("LOCUST_SUMMARY_JSON", ""),
        help="Optional file path for the benchmark JSON summary.",
    )
    parser.add_argument(
        "--report-label",
        type=str,
        env_var="LOCUST_REPORT_LABEL",
        default=os.getenv("LOCUST_REPORT_LABEL", "baseline"),
        help="Short label used to name this benchmark report.",
    )
    parser.add_argument(
        "--report-change-note",
        type=str,
        env_var="LOCUST_REPORT_CHANGE_NOTE",
        default=os.getenv("LOCUST_REPORT_CHANGE_NOTE", "baseline configuration"),
        help="Short free-text note describing what changed in this run.",
    )
    parser.add_argument(
        "--stage-profile",
        type=str,
        env_var="LOCUST_STAGE_PROFILE",
        default=os.getenv("LOCUST_STAGE_PROFILE", "single"),
        choices=["single", "learning", "ramp"],
        help="Stage breakdown profile used in the benchmark summary.",
    )
    parser.add_argument(
        "--stack",
        type=str,
        env_var="LOCUST_STACK",
        default=os.getenv("LOCUST_STACK", "sqlite_mem"),
        help="Infrastructure stack tag used to name the output summary JSON (e.g. redis_postgres).",
    )


@events.test_start.add_listener
def _(environment: Environment, **_kwargs: object) -> None:
    global _metrics_greenlet
    if not environment.host:
        environment.host = DEFAULT_HOST
    _get_summary(environment)
    _record_prometheus_snapshot(environment)
    if _metrics_greenlet is None:
        _metrics_greenlet = gevent.spawn(_metrics_poll_loop, environment)


@events.test_stop.add_listener
def _(environment: Environment, **_kwargs: object) -> None:
    global _metrics_greenlet
    _record_prometheus_snapshot(environment)
    if _metrics_greenlet is not None:
        _metrics_greenlet.kill()
        _metrics_greenlet = None
    summary = _render_summary(_get_summary(environment), environment)
    print(_format_summary(summary))
    summary_json = getattr(environment.parsed_options, "summary_json", "")
    if not summary_json:
        stack = getattr(environment.parsed_options, "stack", "sqlite_mem")
        summary_json = f"load_ramp_{stack}_summary.json"
    with open(summary_json, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, sort_keys=True)
        handle.write("\n")


class CatalogUser(HttpUser):
    wait_time = between(0.05, 0.2)

    def on_start(self) -> None:
        _seed_agent_catalog(self)

    @task(5)
    def health(self) -> None:
        self.client.get("/healthz", name="/healthz")

    @task(3)
    def ready(self) -> None:
        self.client.get("/readyz", name="/readyz")

    @task(2)
    def metrics(self) -> None:
        self.client.get("/metrics", name="/metrics")

    @task(2)
    def list_agents(self) -> None:
        self.client.get("/agents", name="/agents")

    @task(1)
    def list_rules(self) -> None:
        self.client.get("/agents/rules", name="/agents/rules")


class RoutingUser(HttpUser):
    wait_time = between(0.05, 0.15)

    def on_start(self) -> None:
        _seed_agent_catalog(self)
        self.pending_feedback: deque[PendingFeedback] = deque(maxlen=256)
        options = self.environment.parsed_options
        self.preference_threshold = options.preference_threshold
        self.family_weights = _weighted_family_names(
            _build_task_weights(options.task_family_weights)
        )
        benchmark_mode = getattr(options, "benchmark_mode", "learning")
        self.feedback_probability = 0.95 if benchmark_mode == "learning" else 0.35

    def _choose_family(self) -> TaskFamily:
        family_name = random.choice(self.family_weights)
        return TASK_FAMILIES[family_name]

    @task(6)
    def route(self) -> None:
        family = self._choose_family()
        with self.client.post(
            "/route",
            json={"task": random.choice(family.tasks)},
            name=f"/route [{family.name}]",
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                _get_summary(self.environment).record_route_failure()
                response.failure(f"unexpected status: {response.status_code}")
                return
            body = response.json()
            request_id = body.get("request_id")
            primary = body.get("primary") or {}
            agent_id = primary.get("agent_id")
            if not request_id or not agent_id:
                _get_summary(self.environment).record_route_failure()
                response.failure("200 response missing routing payload")
                return
            self.pending_feedback.append(PendingFeedback(request_id, family.name, agent_id))
            _get_summary(self.environment).record_route(
                family_name=family.name,
                primary_agent_id=agent_id,
                expected_agent_id=family.expected_agent_id,
                preference_threshold=self.preference_threshold,
            )
            response.success()

    @task(2)
    def feedback(self) -> None:
        if not self.pending_feedback or random.random() > self.feedback_probability:
            return
        pending = self.pending_feedback.popleft()
        family = TASK_FAMILIES[pending.family_name]
        payload = _select_feedback_payload(family, pending.routed_agent_id)
        payload["request_id"] = pending.request_id
        with self.client.post(
            "/feedback", json=payload, name=f"/feedback [{family.name}]", catch_response=True
        ) as response:
            if response.status_code in (200, 410):
                _get_summary(self.environment).record_feedback(True)
                response.success()
                return
            _get_summary(self.environment).record_feedback(False)
            response.failure(f"unexpected status: {response.status_code}")
