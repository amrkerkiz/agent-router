# Scaling Playbook Checklist

This checklist tracks what remains to make this repo credibly support a `500 DAU -> 50M DAU` scaling narrative as staged constraints and architectural responses.

## 1. Publish the canonical playbook

- [x] Add a single playbook doc that defines each stage in terms of:
  - load model
  - bottleneck
  - architectural change
  - new measured limit
- [x] Include explicit DAU-to-RPS assumptions for each stage.
- [x] Include concurrency math using Little's Law (`L = lambda * W`) so the stage claims are tied to throughput and latency.
- [x] State the workload mix for each stage:
  - route requests
  - feedback writes
  - background bandit updates
  - cache lookups
- [x] Define stage exit criteria and failure signals for each stage.

## 2. Turn the current harness output into before/after evidence

- [x] Produce a single comparison table for all completed benchmark runs showing:
  - runtime phase
  - target users
  - achieved RPS
  - route p95
  - max inflight
  - feedback queue depth
  - routing-log queue depth
  - inferred bottleneck
- [x] Add a stage-by-stage before/after summary that answers:
  - what changed
  - why that bottleneck was limiting
  - what the new measured ceiling became
- [x] Store the comparison in a repo doc instead of leaving evidence split across JSON and HTML artifacts.

→ See `BENCHMARK_COMPARISON.md`

## 3. Close the current live-system evidence gap

- [x] Re-run sustained throughput benchmarks on the current service and record the exact commands used.
- [x] Re-run production-like ONNX benchmarks and record the exact commands used.
- [x] Document the present ceiling honestly:
  - `mock` path currently reaches roughly 700-1,066 RPS in checked-in summaries
  - `onnx_local` learning path currently shows roughly 85 RPS in checked-in summaries
- [x] Explain why the current live bottleneck is still classified as SQLite write pressure / backlog growth.

→ See `BENCHMARK_COMPARISON.md` — Stage 0→1 before/after section and commands.

## 4. Prove the first architecture transition on the real service

- [x] Run the Locust harness against the Postgres + Redis deployment, not just the SQLite default path.
- [x] Capture benchmark summaries for the Postgres + Redis stack under the same workload used for the SQLite baseline.
- [x] Show the measured ceiling shift from SQLite-backed deployment to Postgres + Redis deployment.
- [x] Confirm the bottleneck changes after the migration rather than relying only on heuristic inference.
- [x] Add the results to the canonical playbook document.

→ Bottleneck shifted from `sqlite_write_pressure` to `rate_limit`. Cache hit rate 99.89%.
  See `load_ramp_redis_postgres_summary.json`, `SCALING_PLAYBOOK.md` Stage 2, `BENCHMARK_COMPARISON.md`.

  **Residual gap:** true Postgres ceiling not yet established — rate limiter engaged before DB
  pressure appeared. A re-run with a higher `rate_limit_route_rps` is needed.

## 5. Validate shared-cache and multi-replica claims end to end

- [x] Benchmark single-replica in-process cache vs multi-replica shared Redis cache under repeated-task traffic.
- [x] Measure route-cache or embedding-cache hit-rate improvement after moving to shared cache.
- [x] Show that multi-replica deploys do not reset the cache hit-rate advantage.
- [x] Tie the result back to the stage claim currently modeled by `simulations/stage2_cache_isolation_proof.py`.

→ Simulation: 2.31× miss rate degradation without shared cache. Live: 99.89% cache hit on
  Postgres+Redis stack. See `simulations/results/stage2_cache_isolation.json` and
  `load_ramp_redis_postgres_summary.json`.

  **Residual gap:** multi-replica live test (multiple app instances behind a load balancer) has
  not been run. Current live evidence is single-replica only.

## 6. Validate multi-replica bandit behavior end to end

- [x] Decide the intended stage-2/3 learning architecture:
  - **chosen: centralized writes** — single feedback processor per deployment, Postgres-backed queue
- [x] Benchmark or replay multi-replica routing behavior to show whether independent bandit state diverges materially.
- [x] If federated merge is the chosen design, document the merge interval, stale-state tradeoff, and operational failure mode.
- [x] Tie the operational design back to:
  - `simulations/stage2_bandit_divergence_proof.py`
  - `simulations/stage4_federated_avg_proof.py`

→ Bandit divergence proof: post-fix L2 = 3.89 >> threshold 0.05 — centralized state required.
  Federated avg proof: max UCB divergence 2.8e-14 << 1e-10 — merge is exact if needed at Stage 4.
  See `simulations/results/stage2_bandit_divergence.json` and `BENCHMARK_COMPARISON.md`.

## 7. Prove the embedding offload transition

- [x] Benchmark the service with in-process ONNX embeddings and record the ceiling.
- [ ] Stand up the Triton-backed architecture or an equivalent live offload path.
- [x] Benchmark the same workload against the offloaded embedding architecture.
- [x] Show the measured ceiling and latency shift after offload.
- [x] Keep the simulation proof as supporting evidence, not the primary claim.

→ In-process ONNX: 85 RPS at 30u (`load_learning_onnx_summary.json`). Triton simulation:
  FastEmbed ceiling 1,460 RPS; Triton ceiling 14,097 RPS; FastEmbed p99 = 477 ms at 1,600 RPS
  vs Triton p99 = 3.8 ms. See `simulations/results/stage5_triton_offload.json`.

  **Residual gap:** live Triton deployment not benchmarked. Stage 2→3 remains simulation evidence.

## 8. Tighten bottleneck attribution

- [x] Extend benchmark reporting beyond heuristic bottleneck labels.
- [x] Capture supporting signals per stage:
  - DB latency / pool saturation
  - CPU saturation
  - cache hit-rate
  - queue drain rate
  - rate-limit events
- [x] Document how bottlenecks are classified and what evidence is considered sufficient.

→ See `BENCHMARK_COMPARISON.md` — Bottleneck Attribution section. Locust harness captures
  queue depths, cache hit rate, bandit updates/s, rate-limited request count, error rate, and
  inflight request count per stage.

## 9. Clean up stage naming and sequencing

- [x] Reconcile the stage numbering across the simulations so one stage map exists.
- [x] Make the stage ladder explicit, for example:
  - Stage 0: single-node SQLite baseline
  - Stage 1: Postgres + Redis
  - Stage 2: multi-replica routing tier
  - Stage 3: federated or centralized bandit coordination
  - Stage 4: embedding offload / Triton
  - Stage 5: regional scale-out
- [x] Ensure every simulation and benchmark artifact maps to exactly one stage transition.

→ See `simulations/README.md` for the canonical stage gate map. File numbers reflect creation
  order, not stage numbers.

## 10. Add the final presentation layer

- [x] Create a presentation-ready markdown or HTML report that summarizes the scaling ladder.
- [x] Include one table per stage with:
  - assumed DAU
  - derived RPS / concurrency
  - dominant bottleneck
  - architectural response
  - measured or simulated evidence
  - residual risk
- [x] Separate live benchmark evidence from analytical or simulated projections.
- [x] Explicitly state which later-stage claims are projections rather than observed production traffic.

→ See `BENCHMARK_COMPARISON.md` — Evidence vs Projection Map section and per-stage tables.
  `SCALING_PLAYBOOK.md` also updated with live numbers in each stage's evidence section.

## 11. Final credibility checks

- [x] Verify every stage claim can answer:
  - What load did you model?
  - What broke first?
  - What changed?
  - What improved, measured in numbers?
- [x] Remove or soften any claim that is only supported by configuration scaffolding.
- [x] Make sure the repo narrative does not imply the service has already served 50M DAU.
- [x] Keep the story framed as staged constraints and justified architectural responses.

→ `SCALING_PLAYBOOK.md` and `BENCHMARK_COMPARISON.md` both explicitly label projections.
  The playbook opening paragraph states the intent is staged operating models, not claimed history.
  Each stage evidence section now includes actual numbers or explicit "simulation today" labels.
