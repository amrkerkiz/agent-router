"""Prometheus metrics for Agent Router."""

from prometheus_client import Counter, Gauge, Histogram

requests_total = Counter(
    "agent_router_requests_total_total",
    "Total HTTP requests",
    ["method", "endpoint", "status"],
)
request_latency_ms = Histogram(
    "agent_router_request_latency_ms",
    "HTTP request latency in milliseconds",
    buckets=[1, 5, 10, 25, 50, 100, 250, 500, 1000, 5000],
)
cache_hits_total = Counter(
    "agent_router_cache_hits_total_total",
    "Embedding cache hits",
)
route_cache_lookups_total = Counter(
    "agent_router_route_cache_lookups_total_total",
    "Route-cache lookups grouped by outcome",
    ["result"],
)
embed_latency_ms = Histogram(
    "agent_router_embed_latency_ms",
    "Embedding inference latency in ms",
    buckets=[1, 5, 10, 25, 50, 100, 250, 500],
)
routings_total = Counter(
    "agent_router_routings_total_total",
    "Routing decisions made",
    ["strategy", "agent_id"],
)
bandit_updates_total = Counter(
    "agent_router_bandit_updates_total_total",
    "LinUCB bandit weight updates applied",
)
feedback_queue_depth = Gauge(
    "agent_router_feedback_queue_depth",
    "Number of feedback items pending processing",
)
bandit_resets_total = Counter(
    "agent_router_bandit_resets_total",
    "Number of times bandit state was reset due to NaN/Inf",
)
