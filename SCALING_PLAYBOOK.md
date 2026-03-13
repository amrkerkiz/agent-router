# Scaling Playbook

This document defines the canonical `500 DAU -> 50M DAU` story for this repo.

The point is not to claim that the service has already handled `50M DAU` in production. The point is to show a staged operating model:

1. the assumed load at each stage
2. the first bottleneck at that stage
3. the architectural response
4. the new measured or projected limit after that change

Later stages are projections unless this repo contains live benchmark evidence for them.

## Framing assumptions

### DAU to load

These stages use a simple, explicit traffic model so every claim can be recomputed:

- Daily route requests per active user: `12`
- Feedback writes as a share of route requests: `25%`
- Background bandit update cadence: every `5s`
- Peak-hour share of daily traffic: `10%`
- Peak-minute burst factor over average peak-hour rate: `4x`

Derived formulas:

- `daily_requests = dau * 12`
- `avg_rps = daily_requests / 86_400`
- `peak_hour_rps = daily_requests * 0.10 / 3_600`
- `peak_rps = peak_hour_rps * 4`
- `feedback_rps = peak_rps * 0.25`

### Concurrency model

Concurrency is estimated with Little's Law:

- `L = lambda * W`
- `L`: average in-flight concurrency
- `lambda`: arrival rate in requests per second
- `W`: average request time in seconds

Example:

- At `1,000 RPS` and `50 ms` average latency, expected in-flight concurrency is `1,000 * 0.05 = 50`.
- At `10,000 RPS` and `20 ms` average latency, expected in-flight concurrency is `10,000 * 0.02 = 200`.

This is why the playbook treats latency reduction and queue isolation as throughput work, not just user-experience work.

## Stage ladder

| Stage | Assumed DAU | Derived peak RPS | Approx. concurrency at target latency | Dominant bottleneck | Architectural response | Evidence type | Target outcome |
| --- | ---: | ---: | ---: | --- | --- | --- | --- |
| 0 | 500 | 0.3 | `<1` at `100 ms` | None material | Single service, SQLite, in-process caches | Measured | Functional baseline |
| 1 | 100K | 55.6 | `~3` at `50 ms` | SQLite write pressure and backlog growth | Move persistence off the single-file path and bound queues | Partially measured | Stable sustained throughput with bounded queues |
| 2 | 2M | 1,111.1 | `~56` at `50 ms` | Replica-local cache misses and replica-local bandit state | Shared Redis cache and explicit multi-replica learning design | Mixed: measured + simulation | Scale replicas without losing cache efficiency or learning correctness |
| 3 | 10M | 5,555.6 | `~111` at `20 ms` | In-process embedding inference burns router CPU | Offload embeddings to Triton or equivalent shared inference tier | Simulation today | Move the router bottleneck away from embedding CPU |
| 4 | 50M | 27,777.8 | `~556` at `20 ms` | Cross-region learning coordination and operational isolation | Federated or centralized bandit coordination, regional scale-out | Simulation today | Regionally scalable control plane with bounded drift |

## Stage definitions

### Stage 0: single-node baseline

**Load model**

- `500 DAU`
- `6,000` route requests/day
- `0.07` average RPS
- `0.3` peak RPS
- `0.08` peak feedback writes/s

**Workload mix**

- route requests dominate
- feedback writes are sparse
- bandit updates are background and low volume
- cache lookups stay local to one process

**Bottleneck**

- none material at this scale

**Architecture**

- one FastAPI service
- SQLite
- in-process caches
- in-process embedder

**Measured / current limit**

- The checked-in ramp summary shows the service staying healthy at about `25.1 RPS` in a small mock-mode run, well above the stage load requirement.

**Exit criteria**

- request error rate `<= 2%`
- route p95 `<= 250 ms`
- feedback queue remains bounded
- ready endpoint remains healthy

**Failure signals**

- queue depth grows continuously
- route p95 breaches threshold
- readiness fails under sustained load

### Stage 1: remove the single-node write bottleneck

**Load model**

- `100K DAU`
- `1.2M` route requests/day
- `13.9` average RPS
- `55.6` peak RPS
- `13.9` peak feedback writes/s

**Workload mix**

- route volume is still modest
- feedback writes become continuous rather than sporadic
- write amplification from route logs and feedback becomes visible
- background learning must keep draining during traffic

**Bottleneck**

- SQLite write pressure and queue buildup

**Architecture**

- move to a networked transactional store for sustained write concurrency
- keep Prometheus-visible queue and latency signals
- preserve the same Locust workload for before/after comparison

**Measured / current limit**

- Current checked-in mock-mode summaries show the service approaching its limit near `716-1,066 RPS`, with queue growth still classed as `sqlite_write_pressure`.
- This is enough evidence to identify the first real bottleneck, but not enough to claim the post-SQLite architecture has been proven.

**Exit criteria**

- same SLA thresholds as Stage 0
- queue depth stays bounded during sustained runs
- bottleneck classification no longer points to SQLite backlog growth

**Failure signals**

- feedback queue or routing-log queue grows without draining
- sustained write latency dominates route latency

### Stage 2: scale replicas without cache or learning collapse

**Load model**

- `2M DAU`
- `24M` route requests/day
- `277.8` average RPS
- `1,111.1` peak RPS
- `277.8` peak feedback writes/s

**Workload mix**

- repeated route lookups should benefit from shared caching
- multiple replicas process overlapping traffic
- learning correctness depends on how per-replica bandit state is handled

**Bottlenecks**

- in-process cache isolation across replicas
- divergent per-replica bandit state

**Architecture**

- shared Redis cache
- explicit learning topology:
  - centralized updates, or
  - federated merge cadence, or
  - another documented coordination scheme

**Measured / projected limit**

- The repo has simulation support for cache isolation and bandit divergence, but not a checked-in live benchmark proving the production service after this change.

**Exit criteria**

- multi-replica cache hit-rate remains materially above isolated-cache baseline
- multi-replica routing behavior matches the intended learning design
- route latency scales sublinearly with replica count

**Failure signals**

- cache hit-rate regresses after adding replicas
- expected-agent win rate diverges by replica
- central metrics suggest replicas are learning incompatible policies

### Stage 3: offload embedding inference

**Load model**

- `10M DAU`
- `120M` route requests/day
- `1,388.9` average RPS
- `5,555.6` peak RPS
- `1,388.9` peak feedback writes/s

**Workload mix**

- embedding cost dominates route CPU time
- routing logic should become cheaper than inference
- batching becomes important to keep per-request latency bounded

**Bottleneck**

- in-process ONNX embedding inference saturates router workers

**Architecture**

- offload embeddings to Triton or an equivalent shared inference service
- keep routing logic on the service tier
- use dynamic batching to move the throughput ceiling up

**Measured / projected limit**

- The repo contains a Triton offload proof model but not a checked-in live service benchmark for the offloaded path.

**Exit criteria**

- live benchmark shows higher sustained throughput than in-process ONNX
- route p95 remains inside target latency
- router CPU headroom increases after offload

**Failure signals**

- gRPC or network overhead cancels batching gains
- offloaded p95 grows sharply before throughput improves materially

### Stage 4: regional scale-out and learning coordination

**Load model**

- `50M DAU`
- `600M` route requests/day
- `6,944.4` average RPS
- `27,777.8` peak RPS
- `6,944.4` peak feedback writes/s

**Workload mix**

- traffic is naturally regional
- write, cache, and feedback paths must survive regional isolation
- learning updates must be coordinated without turning the whole system into a single hot control plane

**Bottleneck**

- cross-region state coordination and regional isolation boundaries

**Architecture**

- regional routing tiers
- regional cache and persistence boundaries
- federated or centralized learning coordination with an explicit merge model

**Measured / projected limit**

- The repo contains a federated LinUCB averaging proof, but not a checked-in regional benchmark.

**Exit criteria**

- regional outages do not take down global routing
- merged learning state stays within the documented correctness bound
- per-region latency budgets remain intact

**Failure signals**

- learning lag produces materially different routing quality by region
- merge jobs or global state distribution become the new bottleneck

## Current repo evidence map

### Live benchmark evidence

- `load_ramp_summary.json`
- `load_ramp_sustained_summary.json`
- `load_ramp_high_summary.json`
- `load_learning_summary.json`
- `load_learning_onnx_summary.json`

### Service-side benchmark harness

- `tests/load/locustfile.py`
- `scripts/run_locust_ramp.py`
- `prometheus-locust.md`

### Supporting simulations

- `simulations/stage1_sqlite_stress.py`
- `simulations/stage2_cache_isolation_proof.py`
- `simulations/stage2_bandit_divergence_proof.py`
- `simulations/stage4_federated_avg_proof.py`
- `simulations/stage5_triton_offload_proof.py`

## Interpretation rules

- A stage can be called **measured** only when the running service was benchmarked under the claimed architecture.
- A stage can be called **projected** when it is justified by queueing math, simulation, or configuration scaffolding but not yet measured live.
- Later-stage claims must be written as architectural readiness, not historical traffic served.
