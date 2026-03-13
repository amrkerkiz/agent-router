# Prometheus & Locust - Implementation Guide

Everything needed to wire Prometheus instrumentation and Locust load testing for this repo, written in the fuller guide style of the original file but corrected to match the current codebase.

## Table of Contents

1. [Overview](#overview)
2. [Dependencies](#dependencies)
3. [Model Download (fastembed/onnx_local only)](#model-download-fastembedonnx_local-only)
4. [Prometheus](#prometheus)
   - [Metric Definitions](#metric-definitions)
   - [Middleware (auto-instrumentation)](#middleware-auto-instrumentation)
   - [Metrics Endpoint](#metrics-endpoint)
   - [Unit Test](#unit-test)
   - [Scraping the Endpoint](#scraping-the-endpoint)
5. [Locust](#locust)
   - [Load Test File](#load-test-file)
   - [Running Locust](#running-locust)
   - [User Classes](#user-classes)
6. [Makefile Targets](#makefile-targets)
7. [Docker Compose](#docker-compose)
8. [Stage-Gate Prometheus Queries](#stage-gate-prometheus-queries)
9. [Configuration Reference](#configuration-reference)
10. [What Does Not Exist in This Repo](#what-does-not-exist-in-this-repo)

## Overview

| Tool | Purpose | How it is used |
| --- | --- | --- |
| `prometheus-client` | Instrument the FastAPI app | Metrics are registered at import time and exposed at `GET /metrics` |
| `Prometheus` | Scrape and store metrics | Scrapes the application using `deploy/prometheus.yml` |
| `locust` | HTTP load testing | Generates traffic against the running app using two user classes |

Prometheus scraping is **passive**: the app exposes `GET /metrics` and Prometheus scrapes it. Locust is **active**: it generates HTTP traffic so Prometheus has counters and latency histograms to collect.

In this repo, the Prometheus wiring already existed in application code, but the runtime startup dependency and the Locust pieces were incomplete. Those gaps are now addressed below.

## Dependencies

### `pyproject.toml`

The relevant entries in `pyproject.toml` are:

```toml
[project]
dependencies = [
    # ... other deps ...
    "prometheus-client>=0.20,<0.21",
    "greenlet>=3.1,<4",
]

[dependency-groups]
load = ["locust>=2.28,<3"]
```

Why these matter:

- **`prometheus-client`**: exports the Prometheus registry and text response format.
- **`greenlet`**: required by SQLAlchemy's async migration path during FastAPI startup in this repo.
- **`locust`**: only needed for load testing.

Install dependencies with:

```bash
uv sync
```

Run Locust without a separate install step:

```bash
uv run --group load locust --help
```

## Model Download (fastembed/onnx_local only)

You can skip this section entirely if you use `EMBED_PROVIDER=mock`, which is the easiest way to run Prometheus and Locust locally.

The embedding model `BAAI/bge-small-en-v1.5` is only needed when running with a real embedding backend.

Download with Python:

```bash
uv run python -c "import huggingface_hub; huggingface_hub.snapshot_download(repo_id='BAAI/bge-small-en-v1.5', local_dir='models/bge-small-en-v1.5')"
```

Or with the Hugging Face CLI:

```bash
huggingface-cli download BAAI/bge-small-en-v1.5 --local-dir models/bge-small-en-v1.5
```

For Prometheus and Locust verification alone, `EMBED_PROVIDER=mock` is sufficient.

## Prometheus

### Metric Definitions

**File:** [./agent_router/metrics.py](./agent_router/metrics.py)

The current metrics in this repo are:

```python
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
```

#### Registered metrics summary

| Metric family name | Variable | Type | Labels | Buckets |
| --- | --- | --- | --- | --- |
| `agent_router_requests_total` | `requests_total` | Counter | `method`, `endpoint`, `status` | - |
| `agent_router_request_latency_ms` | `request_latency_ms` | Histogram | none | `1, 5, 10, 25, 50, 100, 250, 500, 1000, 5000` |
| `agent_router_cache_hits_total` | `cache_hits_total` | Counter | none | - |
| `agent_router_embed_latency_ms` | `embed_latency_ms` | Histogram | none | `1, 5, 10, 25, 50, 100, 250, 500` |
| `agent_router_routings_total` | `routings_total` | Counter | `strategy`, `agent_id` | - |
| `agent_router_bandit_updates_total` | `bandit_updates_total` | Counter | none | - |
| `agent_router_feedback_queue_depth` | `feedback_queue_depth` | Gauge | none | - |

`prometheus_client` strips the counter suffix from family names in `REGISTRY.collect()`, so the family names above are the ones you will see in the registry even though the source declarations use names ending in `_total_total`.

### Middleware (auto-instrumentation)

**File:** [./agent_router/main.py](./agent_router/main.py)

The import of `metrics` at module scope registers the metrics. The HTTP middleware records request counts and request latency for every request path.

Relevant behavior in [./agent_router/main.py:47](./agent_router/main.py:47):

```python
metrics.requests_total.labels(
    method=request.method,
    endpoint=request.url.path,
    status=str(status_code),
).inc()
metrics.request_latency_ms.observe((perf_counter() - start) * 1000)
```

This applies to both normal responses and exception paths.

### Metrics Endpoint

**File:** [./agent_router/main.py:148](./agent_router/main.py:148)

```python
@app.get("/metrics")
async def metrics_endpoint() -> Response:
    payload = generate_latest()
    return Response(content=payload, media_type=CONTENT_TYPE_LATEST)
```

- **URL:** `GET /metrics`
- **Default local port:** `3721`
- **Authentication:** none
- **Runtime toggle:** none; the endpoint is always enabled in the current app

### Unit Test

**Files:** [./tests/unit/test_metrics.py](./tests/unit/test_metrics.py), [./tests/unit/test_main.py](./tests/unit/test_main.py)

The registry test verifies that the metric families are registered:

```python
from prometheus_client import REGISTRY

import agent_router.main  # noqa: F401


def test_all_required_metrics_are_registered() -> None:
    metric_names = {metric.name for metric in REGISTRY.collect()}
    required = {
        "agent_router_requests_total",
        "agent_router_request_latency_ms",
        "agent_router_cache_hits_total",
        "agent_router_embed_latency_ms",
        "agent_router_routings_total",
        "agent_router_bandit_updates_total",
        "agent_router_feedback_queue_depth",
    }
    assert required.issubset(metric_names)
```

Run the Prometheus-related tests with:

```bash
uv run pytest tests/unit/test_main.py tests/unit/test_metrics.py -v
```

### Scraping the Endpoint

**File:** [./deploy/prometheus.yml](./deploy/prometheus.yml)

This repo now includes a basic local scrape config:

```yaml
global:
  scrape_interval: 15s
  evaluation_interval: 15s

scrape_configs:
  - job_name: "agent-router"
    metrics_path: /metrics
    static_configs:
      - targets:
          - "localhost:3721"
```

Run the app locally:

```bash
uv run uvicorn agent_router.main:app --host 0.0.0.0 --port 3721
```

Verify the endpoint directly:

```bash
curl -s http://localhost:3721/metrics | head -40
curl -s http://localhost:3721/metrics | grep agent_router
```

If Prometheus itself runs in Docker instead of on the host, replace `localhost:3721` with `host.docker.internal:3721`.

## Locust

### Load Test File

**File:** [./tests/load/locustfile.py](./tests/load/locustfile.py)

This repo now includes a working Locust file that matches the app's current behavior.

```python
from __future__ import annotations

import random
from uuid import uuid4

from locust import HttpUser, between, task

ROUTE_TASKS = [
    "implement a new feature in Python",
    "write unit tests for the auth module",
    "review the checkout refactor",
    "fix the null pointer exception in checkout",
    "design the event-driven architecture",
    "audit the API for vulnerabilities",
    "set up CI for the repository",
    "analyze the conversion rate drop",
]

OUTCOMES = ["success", "failure", "escalated", "skipped"]


class ReadEndpointsUser(HttpUser):
    wait_time = between(0.05, 0.2)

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

    @task(2)
    def list_rules(self) -> None:
        self.client.get("/agents/rules", name="/agents/rules")


class RouteAndFeedbackUser(HttpUser):
    wait_time = between(0.1, 0.4)

    @task(4)
    def route(self) -> None:
        with self.client.post(
            "/route",
            json={"task": random.choice(ROUTE_TASKS)},
            name="/route",
            catch_response=True,
        ) as response:
            if response.status_code in (200, 501):
                response.success()
            else:
                response.failure(f"unexpected status: {response.status_code}")

    @task(1)
    def feedback(self) -> None:
        with self.client.post(
            "/feedback",
            json={
                "request_id": str(uuid4()),
                "agent_id": "coder",
                "outcome": random.choice(OUTCOMES),
                "latency_ms": 125.0,
                "quality_score": 0.8,
            },
            name="/feedback",
            catch_response=True,
        ) as response:
            if response.status_code in (200, 202, 501):
                response.success()
            else:
                response.failure(f"unexpected status: {response.status_code}")
```

### Running Locust

Start the service first:

```bash
uv run uvicorn agent_router.main:app --host 0.0.0.0 --port 3721
```

Headless run:

```bash
uv run --group load locust -f tests/load/locustfile.py \
  --headless -u 50 -r 5 -t 60s \
  --html=load_report.html --host=http://localhost:3721
```

Web UI run:

```bash
uv run --group load locust -f tests/load/locustfile.py --host=http://localhost:3721
```

Then open [http://localhost:8089](http://localhost:8089).

### User Classes

The Locust file uses two classes:

- **`ReadEndpointsUser`**: hits `GET /healthz`, `GET /readyz`, `GET /metrics`, `GET /agents`, and `GET /agents/rules`.
- **`RouteAndFeedbackUser`**: exercises `POST /route` and `POST /feedback` using payloads that are valid for the current schemas.

Because `/route` and `/feedback` are still intentionally stubbed in the current application, the Locust file treats `501 Not Implemented` as an expected response rather than a test failure.

## Makefile Targets

This repo still does not include a `Makefile`, but if you want parity with the original workflow, add:

```makefile
load-test:
	uv run --group load locust -f tests/load/locustfile.py \
	    --html=load_report.html --host=http://localhost:3721 \
	    --headless -u 50 -r 5 -t 60s
```

## Docker Compose

This repo still does not include `deploy/docker-compose.yml`.

If you want a one-command local stack later, you can add a Compose file that starts:

1. the FastAPI app on `3721`
2. Prometheus with [./deploy/prometheus.yml](./deploy/prometheus.yml)
3. optionally Grafana

For now, Prometheus and Locust both work without Compose by running the app locally and pointing each tool at `localhost:3721`.

## Stage-Gate Prometheus Queries

Useful starter queries once traffic is flowing:

```promql
sum(rate(agent_router_requests_total_total[5m]))
```

```promql
sum by (endpoint, status) (rate(agent_router_requests_total_total[5m]))
```

```promql
histogram_quantile(0.95, sum(rate(agent_router_request_latency_ms_bucket[5m])) by (le))
```

```promql
sum(agent_router_feedback_queue_depth)
```

If you run Locust while Prometheus is scraping, request volume and latency histograms should move immediately.

## Configuration Reference

Current repo-relevant settings:

- **`PORT`**: defaults to `3721`
- **`DB_PATH`**: defaults to `./data/agent-router.db`
- **`EMBED_PROVIDER`**: defaults to `mock`
- **`EMBED_MODEL_PATH`**: defaults to `./models/bge-small-en-v1.5`

The easiest local path for Prometheus and Locust is:

```bash
PORT=3721 EMBED_PROVIDER=mock uv run uvicorn agent_router.main:app --host 0.0.0.0 --port 3721
```

## What Does Not Exist in This Repo

The following still do not exist after these fixes:

- `deploy/docker-compose.yml`
- a committed `Makefile`
- a full Grafana dashboard setup
- a completed `/route` implementation
- a completed `/feedback` implementation

Those omissions do not block Prometheus scraping or Locust load generation for the current service state.
