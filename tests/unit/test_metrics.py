from prometheus_client import REGISTRY

import agent_router.main  # noqa: F401


def test_all_required_metrics_are_registered() -> None:
    metric_names = {metric.name for metric in REGISTRY.collect()}
    required = {
        "agent_router_requests",
        "agent_router_request_latency_ms",
        "agent_router_cache_hits",
        "agent_router_route_cache_hits",
        "agent_router_route_cache_lookups",
        "agent_router_embed_latency_ms",
        "agent_router_routings",
        "agent_router_bandit_updates",
        "agent_router_feedback_queue_depth",
        "agent_router_inflight_requests",
        "agent_router_routing_log_queue_depth",
        "agent_router_bandit_resets",
    }
    assert required.issubset(metric_names)
