from __future__ import annotations

import importlib.util
import sys
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast


def _install_locust_stubs() -> dict[str, types.ModuleType | None]:
    original_modules = {
        "gevent": sys.modules.get("gevent"),
        "locust": sys.modules.get("locust"),
        "locust.env": sys.modules.get("locust.env"),
    }

    gevent_module = types.ModuleType("gevent")
    locust_module = types.ModuleType("locust")
    locust_env_module = types.ModuleType("locust.env")

    class _DummyGreenlet:
        def kill(self) -> None:
            return None

    class _DummyEventHook:
        def add_listener(self, func: Callable[..., Any]) -> Callable[..., Any]:
            return func

    class _DummyEvents:
        init_command_line_parser = _DummyEventHook()
        test_start = _DummyEventHook()
        test_stop = _DummyEventHook()

    class HttpUser:
        pass

    class Environment:
        pass

    def between(_min_wait: float, _max_wait: float) -> None:
        return None

    def sleep(_seconds: float) -> None:
        return None

    def spawn(_func: Callable[..., object], *_args: object, **_kwargs: object) -> _DummyGreenlet:
        return _DummyGreenlet()

    def task(
        weight_or_func: int | Callable[..., Any] = 1,
    ) -> Callable[..., Any]:
        if callable(weight_or_func):
            return weight_or_func

        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            return func

        return decorator

    gevent_stub = cast(Any, gevent_module)
    locust_stub = cast(Any, locust_module)
    locust_env_stub = cast(Any, locust_env_module)
    gevent_stub.sleep = sleep
    gevent_stub.spawn = spawn
    locust_stub.HttpUser = HttpUser
    locust_stub.between = between
    locust_stub.events = _DummyEvents()
    locust_stub.task = task
    locust_env_stub.Environment = Environment

    sys.modules["gevent"] = gevent_module
    sys.modules["locust"] = locust_module
    sys.modules["locust.env"] = locust_env_module
    return original_modules


def _restore_locust_stubs(original_modules: dict[str, types.ModuleType | None]) -> None:
    for module_name, original_module in original_modules.items():
        if original_module is None:
            sys.modules.pop(module_name, None)
        else:
            sys.modules[module_name] = original_module


def _load_locustfile_module() -> types.ModuleType:
    module_path = Path(__file__).resolve().parents[1] / "load" / "locustfile.py"
    original_modules = _install_locust_stubs()
    try:
        spec = importlib.util.spec_from_file_location("load_reporting_locustfile", module_path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.modules.pop("load_reporting_locustfile", None)
        _restore_locust_stubs(original_modules)


def test_parse_prometheus_metrics_keeps_labels() -> None:
    module = _load_locustfile_module()
    payload = """
# HELP agent_router_requests_total Total HTTP requests
agent_router_requests_total{method="GET",route="/healthz",status="200"} 12
agent_router_feedback_queue_depth 3
"""
    parsed = module._parse_prometheus_metrics(payload)
    assert (
        parsed[
            module._metric_key(
                "agent_router_requests_total",
                {"method": "GET", "route": "/healthz", "status": "200"},
            )
        ]
        == 12
    )
    assert parsed[module._metric_key("agent_router_feedback_queue_depth", {})] == 3


def test_stage_profile_learning_is_stage_aware() -> None:
    module = _load_locustfile_module()
    stages = module._stage_definitions_for_profile("learning", "learning", "mock", 30, 5.0, 60.0)
    assert [stage.name for stage in stages] == ["warmup", "learning", "sustain"]


def test_render_stage_rows_includes_hackathon_fields() -> None:
    module = _load_locustfile_module()
    summary = module.BenchmarkSummary(
        benchmark_mode="throughput",
        runtime_phase="mock",
        report_label="report-a",
        report_change_note="reduced DB contention",
        stage_profile="single",
        stage_definitions=module._stage_definitions_for_profile(
            "single",
            "throughput",
            "mock",
            30,
            5.0,
            60.0,
        ),
    )
    stage = summary.stage_definitions[0]
    baseline = module.MetricSnapshot(
        timestamp_s=0.0,
        values={
            module._metric_key("agent_router_requests_total", {}): 0.0,
            module._metric_key("agent_router_routings_total", {}): 0.0,
            module._metric_key("agent_router_bandit_updates_total", {}): 0.0,
            module._metric_key("agent_router_route_cache_hits_total", {}): 0.0,
            module._metric_key(
                "agent_router_request_latency_ms_bucket",
                {"le": "100.0", "method": "POST", "route": "/route"},
            ): 0.0,
            module._metric_key(
                "agent_router_request_latency_ms_bucket",
                {"le": "+Inf", "method": "POST", "route": "/route"},
            ): 0.0,
        },
    )
    final = module.MetricSnapshot(
        timestamp_s=stage.duration_s,
        values={
            module._metric_key("agent_router_requests_total", {}): 100.0,
            module._metric_key("agent_router_routings_total", {}): 90.0,
            module._metric_key("agent_router_bandit_updates_total", {}): 40.0,
            module._metric_key("agent_router_route_cache_hits_total", {}): 10.0,
            module._metric_key("agent_router_inflight_requests", {}): 4.0,
            module._metric_key("agent_router_feedback_queue_depth", {}): 2.0,
            module._metric_key("agent_router_routing_log_queue_depth", {}): 1.0,
            module._metric_key(
                "agent_router_request_latency_ms_bucket",
                {"le": "100.0", "method": "POST", "route": "/route"},
            ): 70.0,
            module._metric_key(
                "agent_router_request_latency_ms_bucket",
                {"le": "250.0", "method": "POST", "route": "/route"},
            ): 90.0,
            module._metric_key(
                "agent_router_request_latency_ms_bucket",
                {"le": "+Inf", "method": "POST", "route": "/route"},
            ): 90.0,
            module._metric_key("agent_router_request_latency_ms_bucket", {"le": "100.0"}): 80.0,
            module._metric_key("agent_router_request_latency_ms_bucket", {"le": "250.0"}): 100.0,
            module._metric_key("agent_router_request_latency_ms_bucket", {"le": "+Inf"}): 100.0,
        },
    )
    summary.snapshots = [baseline, final]
    row = module._render_stage_rows(summary, stage.duration_s)[0]
    assert "load_model" in row
    assert "bottleneck" in row
    assert "changes" in row
    assert "new_measured_limits" in row
