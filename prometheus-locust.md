# Prometheus and Locust Load-Test Runbook

This repository now includes a benchmark-oriented Locust harness for measuring both throughput and online bandit learning.

The harness is designed to answer three questions:

- Is the bandit learning the intended agent preference under repeated feedback?
- What sustained RPS can the service hold before latency, errors, or backlog become unhealthy?
- How much of the limit appears to come from SQLite WAL write pressure versus embedding cost?

## What the Locust harness does

The workload in [tests/load/locustfile.py](./tests/load/locustfile.py) now:

- seeds three competing agents with overlapping anchor phrases
- generates repeated task families for `backend`, `frontend`, and `ops`
- routes requests through `POST /route`
- submits deterministic feedback through `POST /feedback`
- treats the routed agent as correct or incorrect based on the task family, so the bandit gets a stable learning signal
- scrapes `GET /metrics` during the run and captures key Prometheus counters
- prints a benchmark summary at the end of the run
- can optionally write a JSON summary file for later comparison

The same harness works against SQLite today and can be pointed at a future Postgres-backed deployment without changing the workload.

## Benchmark modes

Use `--benchmark-mode` or `LOCUST_BENCHMARK_MODE`:

- `learning`: high feedback rate so the bandit can converge quickly
- `throughput`: lower feedback rate so route throughput dominates more of the test

Use `--runtime-phase` or `LOCUST_RUNTIME_PHASE` only as run metadata:

- `mock`: use when the app is started with `EMBED_PROVIDER=mock`
- `onnx_local`: use when the app is started with `EMBED_PROVIDER=onnx_local`

## Useful Locust options

The Locust file adds these options:

- `--benchmark-mode=learning|throughput`
- `--runtime-phase=mock|onnx_local`
- `--task-family-weights=backend:4,frontend:3,ops:3`
- `--preference-threshold=0.8`
- `--preference-window=20`
- `--metrics-poll-interval=5`
- `--summary-json=load_summary.json`

## Metrics captured

The end-of-run summary includes:

- route success and failure counts
- feedback success and failure counts
- observed primary-agent distribution for each task family
- expected-agent win rate for each family
- time-to-preference for each family once the rolling win rate crosses the threshold
- Locust total RPS and p95 latency
- Prometheus snapshots for:
  - `agent_router_requests_total`
  - `agent_router_request_latency_ms_sum`
  - `agent_router_request_latency_ms_count`
  - `agent_router_routings_total`
  - `agent_router_bandit_updates_total`
  - `agent_router_feedback_queue_depth`
  - `agent_router_cache_hits_total`
  - `agent_router_route_cache_hits_total`
  - `agent_router_inflight_requests`
  - `agent_router_routing_log_queue_depth`

## Recommended app settings

For learning-sensitive benchmarks, disable route caching so cache hits do not hide the bandit signal:

```bash
export ROUTE_CACHE_TTL_S=0
```

For the current SQLite-focused benchmark phase:

```bash
export EMBED_PROVIDER=mock
export ROUTE_CACHE_TTL_S=0
```

For the production-like inference phase:

```bash
export EMBED_PROVIDER=onnx_local
export ROUTE_CACHE_TTL_S=0
```

## Start the stack

### Option 1: Docker Compose for app + Prometheus

```bash
docker compose -f deploy/docker-compose.yml up -d --build
```

Or:

```bash
make monitoring-up
```

### Option 2: Run the app directly

```bash
uv sync
export EMBED_PROVIDER=mock
export ROUTE_CACHE_TTL_S=0
uv run uvicorn agent_router.main:app --host 0.0.0.0 --port 3721
```

If Prometheus runs outside Compose, update [deploy/prometheus.yml](./deploy/prometheus.yml) to scrape the correct host:

- `agent-router:3721` for same-network Compose
- `127.0.0.1:3721` when Prometheus runs directly on the host
- `host.docker.internal:3721` when Prometheus runs in Docker and the app runs on the host

## Smoke checks

Run these before load:

```bash
curl http://127.0.0.1:3721/healthz
curl http://127.0.0.1:3721/readyz
curl http://127.0.0.1:3721/metrics | head
curl http://127.0.0.1:9090/-/healthy
```

## Steady-state learning benchmark

This run is intended to prove the bandit is learning while the system stays healthy.

```bash
make load-test-learning
```

Equivalent direct command:

```bash
uv run --group load locust -f tests/load/locustfile.py \
  --headless -u 30 -r 5 -t 180s \
  --benchmark-mode=learning \
  --runtime-phase=mock \
  --preference-threshold=0.8 \
  --preference-window=20 \
  --summary-json=load_learning_summary.json \
  --html=load_learning_report.html \
  --host=http://127.0.0.1:3721
```

What to expect in a healthy run:

- `agent_router_bandit_updates_total` increases throughout the test
- `agent_router_feedback_queue_depth` stays bounded and ideally returns near zero between cycles
- each task family trends toward its expected agent
- time-to-preference is recorded for at least one family

## Ramp-to-failure benchmark

This run is intended to find the practical ceiling and expose contention.

```bash
make load-test-ramp
```

Equivalent direct command:

```bash
uv run python scripts/run_locust_ramp.py \
  --host=http://127.0.0.1:3721 \
  --runtime-phase=mock \
  --spawn-rate=5 \
  --stages=10x30,20x30,30x30 \
  --summary-json=load_ramp_summary.json
```

Suggested stop conditions:

- p95 latency breaches your acceptable limit
- non-2xx rate begins climbing materially
- `agent_router_feedback_queue_depth` keeps growing instead of draining
- `/readyz` starts returning non-200 under sustained pressure

## Switching from mock to ONNX

The workload does not change. Only restart the app with the ONNX embedder and annotate the Locust run:

```bash
export EMBED_PROVIDER=onnx_local
export ROUTE_CACHE_TTL_S=0
make load-test-learning LOCUST_RUNTIME_PHASE=onnx_local
make load-test-ramp LOCUST_RUNTIME_PHASE=onnx_local
```

Interpretation guidance:

- If p95 jumps sharply but feedback backlog stays manageable, embedding cost is likely dominating.
- If backlog and request latency grow together even with `mock`, SQLite write contention is likely dominating.

## Reading the outputs

Artifacts written by the suggested commands:

- `load_learning_report.html`
- `load_learning_summary.json`
- `load_ramp_stage_01.html` and matching per-stage artifacts
- `load_ramp_summary.json`

Use the HTML report for request-level latency and error charts.
Use the JSON summary to compare:

- RPS between runs
- p95 latency between runs
- win rate by task family
- time-to-preference by task family
- maximum feedback queue depth
- stage-by-stage load model, bottleneck classification, changes, and measured limit statement

## Current limitations

- This harness measures the current SQLite-backed app; it does not migrate the service to Postgres.
- `runtime_phase` is metadata only; the app must still be started with the matching `EMBED_PROVIDER`.
- The harness reports Prometheus snapshots from the app under test, not from a separate long-term storage system.
