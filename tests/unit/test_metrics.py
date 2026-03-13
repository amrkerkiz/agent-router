from prometheus_client import REGISTRY

import agent_router.main  # noqa: F401


def test_all_required_metrics_are_registered() -> None:
    metric_names = {metric.name for metric in REGISTRY.collect()}
    required = {
        "agent_router_requests_total",
        "agent_router_request_latency_ms",
        "agent_router_cache_hits_total",
        "agent_router_route_cache_lookups_total",
        "agent_router_embed_latency_ms",
        "agent_router_routings_total",
        "agent_router_bandit_updates_total",
        "agent_router_feedback_queue_depth",
    }
    assert required.issubset(metric_names)
