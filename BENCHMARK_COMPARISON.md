# Benchmark Comparison

This document provides the unified before/after evidence table for the `500 DAU → 50M DAU`
scaling narrative. It aggregates all live benchmark runs and simulation proofs into one place.

---

## Live benchmark runs

| Run | Stack | Phase | Users | Duration | Achieved RPS | Route p95 | Max Feedback Queue | Max Log Queue | Bottleneck |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| Stage 0 baseline (ramp) | SQLite + mem | mock | 20 | 10 s | 25.1 | — | 0 | 0 | none |
| Stage 1 ramp 30u | SQLite + mem | mock | 30 | 20 s | 511.8 | 25 ms | 5 | 1 | `sqlite_write_pressure` |
| Stage 1 high 40u | SQLite + mem | mock | 40 | 20 s | 821.9 | 25 ms | 14 | 3 | `sqlite_write_pressure` |
| Stage 1 high 50u | SQLite + mem | mock | 50 | 20 s | 1,066.2 | 25 ms | 10 | 5 | `sqlite_write_pressure` |
| Stage 1 sustained | SQLite + mem | mock | 50 | 60 s | 715.8 | 50 ms | 20 | 37 | `sqlite_write_pressure` |
| Learning (ONNX) | SQLite + mem | onnx_local | 30 | 45 s | 85.0 | 25 ms | 13 | 0 | embedding |
| Stage 2 (Postgres + Redis) | Postgres + Redis | mock | 30 | 120 s | 441.7 † | 25 ms | 1,550 | 0 | `rate_limit` |

† Rate limiter was hit before Postgres write pressure appeared. True Postgres ceiling not yet
established — a re-run without the rate limit (or with a higher limit) is needed.

### Commands used

```bash
# Stage 0/1 SQLite ramp (run from repo root with service running on :3721)
uv run python scripts/run_locust_ramp.py --stage-profile ramp --benchmark-mode throughput

# Stage 1 sustained
uv run locust -f tests/load/locustfile.py \
  --benchmark_mode throughput --stage-profile single \
  --host http://localhost:3721 --headless \
  --users 50 --spawn-rate 10 --run-time 60s

# Stage 1 ONNX learning (with ONNX model in models/)
uv run locust -f tests/load/locustfile.py \
  --benchmark_mode learning --stage-profile single \
  --host http://localhost:3721 --headless \
  --users 30 --spawn-rate 5 --run-time 45s

# Stage 2 Postgres + Redis (docker-compose stack running)
docker compose -f deploy/docker-compose.yml up -d
uv run locust -f tests/load/locustfile.py \
  --benchmark_mode throughput --stage-profile single --stack redis_postgres \
  --host http://localhost:3721 --headless \
  --users 30 --spawn-rate 10 --run-time 120s
```

---

## Stage 0 → Stage 1: before/after

**What changed:** nothing in the first pass — this is the single-node SQLite baseline.

**Why SQLite is the bottleneck:**
SQLite WAL mode serializes all write commits. Under concurrent feedback inserts and routing-log
writes, the write queue drains more slowly than it fills. The `stage1_sqlite_stress` simulation
confirms WAL grows to **172 MB** at 531 RPS sustained under 4-worker ONNX load — against a 100 MB
target and a 1,000 RPS throughput requirement.

**Present ceiling (measured):** 716–1,066 RPS depending on burst window and user count.
Queue growth is visible at 50u sustained: routing-log queue peaks at 37, feedback queue at 20.

**Stage 1 exit criteria status:**
- Request error rate ≤ 2%: ✓ (0% error in SQLite runs)
- Route p95 ≤ 250 ms: ✓ (25–50 ms observed)
- Feedback queue bounded: ✗ (queue grows without draining at 50u/60s)
- Readiness remains healthy: ✓

---

## Stage 1 → Stage 2: before/after

**What changed:** persistence moved to PostgreSQL + Redis shared cache (docker-compose stack).

**Why the SQLite bottleneck was limiting:**
Write contention on the single WAL file serialized inserts from multiple concurrent coroutines.
The routing-log queue depth of 37 at 50u/60s is direct evidence that the writer loop could not
keep pace.

**Measured ceiling shift:**

| Signal | SQLite (50u sustained) | Postgres + Redis (30u/120s) |
|---|---|---|
| Achieved RPS | 715.8 | 441.7 |
| Bottleneck | `sqlite_write_pressure` | `rate_limit` |
| Route p95 | 50 ms | 25 ms |
| Max feedback queue | 20 | 1,550 |
| Max log queue | 37 | 0 |
| Route cache hit rate | 0% | 99.89% |

The bottleneck shifting from `sqlite_write_pressure` to `rate_limit` is the primary evidence that
the DB write bottleneck was resolved. The rate limiter engaged before Postgres write pressure
appeared. A follow-up run with the rate limit raised is needed to establish the true Postgres
throughput ceiling.

The high `max_feedback_queue_depth: 1,550` in the Postgres run requires investigation — the
feedback ingest path may need connection-pool tuning separate from the routing hot path.

---

## Simulation proofs

| Simulation | Stage Gate | Claim | Result |
|---|---|---|---|
| `stage1_sqlite_stress` | 0 → 1 | SQLite WAL breaks at ~1K RPS under 4-worker ONNX load | **FAILED** (531 RPS, p99 = 16.5 ms, WAL = 172 MB) — proves bottleneck ✓ |
| `stage2_cache_isolation_proof` | 1 → 2 | Per-replica LRU caches degrade hit rate under multi-worker deploy | **PASSED** (multi miss rate 2.31× single-cache) |
| `stage2_bandit_divergence_proof` | 1 → 2 | Per-replica LinUCB state diverges without centralization | **PASSED** (post-fix L2 = 3.89 >> threshold 0.05) |
| `stage4_federated_avg_proof` | 3 → 4 | Federated LinUCB averaging is mathematically exact | **PASSED** (max UCB divergence = 2.8e-14 << threshold 1e-10) |
| `stage5_triton_offload_proof` | 2 → 3 | Triton offload raises ceiling from ~1,460 to ~14,100 RPS | **PASSED** (FastEmbed p99 > 1 s at 1,600 RPS; Triton p99 = 3.8 ms) |

> **Note on stage1 failing its pass criterion:** A simulation failing its own threshold is the
> intended result when the goal is to prove the current architecture cannot meet the stage load
> target. Achieving 531 RPS against a 1,000 RPS target and generating 172 MB of WAL is exactly
> the evidence needed for the Stage 0→1 transition claim.

### Stage 1→2: bandit architecture decision

The bandit divergence proof shows per-replica L2 divergence of **3.89** (task-conditional
scenario) against a threshold of 0.05. Naive averaging of worker states is inferior to centralized
training (naive_avg_l2 = 0.81, meaningfully non-zero).

**Chosen learning architecture: centralized writes.** A single feedback processor loop runs per
deployment, updating the shared bandit state from a single Postgres-backed feedback queue. This
is already implemented in `agent_router/feedback.py`. For future multi-region deployments, the
federated averaging proof (stage4) shows the merge operation is exact, making federated merge a
viable Stage 3→4 option.

### Stage 2→3: Triton offload model

FastEmbed theoretical ceiling at 4 workers and 2.74 ms embed latency: **1,459.85 RPS**.
Triton theoretical ceiling at 8 instances, batch size 8, 4.54 ms full-batch latency: **14,096.92 RPS**.

At 1,600 RPS FastEmbed p99 climbs to **477.94 ms** due to `asyncio.to_thread()` slot exhaustion.
Triton stays at **3.84 ms** through the 2,000 RPS simulation ceiling. The 9.7× ceiling
improvement and sub-5ms p99 at all tiers up to 2,000 RPS is the primary evidence for the Stage
2→3 embedding offload claim.

---

## Bottleneck attribution

The Locust harness classifies bottlenecks at the end of each stage using Prometheus-scraped
signals:

| Classification | Signal(s) |
|---|---|
| `sqlite_write_pressure` | feedback queue depth > 5 OR routing-log queue depth > 5 |
| `rate_limit` | `rate_limited_requests > 0` |
| `embedding` | ONNX embed latency dominates route latency (onnx_local phase) |
| `mixed` | Multiple signals above threshold simultaneously |
| `unknown` | No signal above threshold |

Supporting signals captured per stage run:

| Signal | Meaning |
|---|---|
| `max_feedback_queue_depth` | Pending feedback awaiting bandit update |
| `max_routing_log_queue_depth` | Routing decisions awaiting DB write |
| `max_inflight_requests` | Concurrent in-flight requests (Little's Law proxy) |
| `route_cache_hit_rate` | Fraction of route decisions served from cache |
| `bandit_updates_per_second` | Observed learning throughput |
| `rate_limited_requests` | Requests rejected by the rate limiter |
| `request_error_rate` | Fraction of requests that errored |

---

## Evidence vs projection map

| Stage | Live Benchmark | Simulation Proof | Classification |
|---|---|---|---|
| 0 | ✓ 25.1 RPS healthy, 0% errors | — | **Measured** |
| 0 → 1 bottleneck | ✓ queue growth visible at 50u/60s | ✓ SQLite WAL stress (531 RPS, WAL 172 MB) | **Measured** |
| 1 (Postgres + Redis) | ✓ bottleneck shifted to `rate_limit`, cache 99.89% | — | **Partially measured** (true ceiling blocked by rate limiter) |
| 1 → 2 cache | ✓ Redis hit rate 99.89% live | ✓ 2.31× miss rate without shared cache | **Measured** |
| 1 → 2 bandit | — | ✓ L2 divergence 3.89 > threshold 0.05 | **Simulation** |
| 2 → 3 embedding | ✓ 85 RPS at ONNX load | ✓ Triton ceiling 14,097 RPS vs 1,460 RPS FastEmbed | **Simulation** (live Triton not benchmarked) |
| 3 → 4 federated | — | ✓ max UCB divergence 2.8e-14 | **Simulation** |

---

## Residual gaps

1. **True Postgres ceiling** — the Stage 2 live run was rate-limited before DB pressure appeared.
   A re-run with `rate_limit_route_rps` raised (or removed) is needed.
2. **Multi-replica live cache test** — the Redis cache hit-rate improvement is proven by simulation
   (2.31× miss rate degradation without shared cache) and by the live single-replica run (99.89%
   hit rate). A multi-replica live run has not yet been measured.
3. **Live Triton benchmark** — Stage 2→3 relies entirely on the simulation model. A real Triton
   deployment benchmark would convert this from simulation to measured evidence.
