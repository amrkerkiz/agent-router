"""Prometheus metrics for Agent Router."""

from prometheus_client import Counter, Gauge, Histogram

requests_total = Counter(
    "agent_router_requests",
    "Total HTTP requests",
    ["method", "route", "status"],
)
request_latency_ms = Histogram(
    "agent_router_request_latency_ms",
    "HTTP request latency in milliseconds",
    ["method", "route"],
    buckets=[1, 5, 10, 25, 50, 100, 250, 500, 1000, 5000],
)
cache_hits_total = Counter(
    "agent_router_cache_hits",
    "Embedding cache hits",
)
route_cache_hits_total = Counter(
    "agent_router_route_cache_hits",
    "Route cache hits",
)
route_cache_lookups_total = Counter(
    "agent_router_route_cache_lookups_total",
    "Route-cache lookups grouped by outcome",
    ["result"],
)
embed_latency_ms = Histogram(
    "agent_router_embed_latency_ms",
    "Embedding inference latency in milliseconds",
    buckets=[1, 5, 10, 25, 50, 100, 250, 500],
)
routings_total = Counter(
    "agent_router_routings",
    "Routing decisions made",
    ["strategy", "agent_id"],
)
bandit_updates_total = Counter(
    "agent_router_bandit_updates",
    "LinUCB bandit weight updates applied",
)
feedback_queue_depth = Gauge(
    "agent_router_feedback_queue_depth",
    "Number of feedback items pending processing",
)
inflight_requests = Gauge(
    "agent_router_inflight_requests",
    "Number of in-flight HTTP requests",
)
routing_log_queue_depth = Gauge(
    "agent_router_routing_log_queue_depth",
    "Number of routing log items queued for persistence",
)
bandit_resets_total = Counter(
    "agent_router_bandit_resets",
    "Number of times bandit state was reset due to NaN/Inf",
)
