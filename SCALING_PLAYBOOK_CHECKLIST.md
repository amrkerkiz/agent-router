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

## 3. Close the current live-system evidence gap

- [ ] Re-run sustained throughput benchmarks on the current service and record the exact commands used.
- [ ] Re-run production-like ONNX benchmarks and record the exact commands used.
- [ ] Document the present ceiling honestly:
  - `mock` path currently reaches roughly 700-1,066 RPS in checked-in summaries
  - `onnx_local` learning path currently shows roughly 85 RPS in checked-in summaries
- [ ] Explain why the current live bottleneck is still classified as SQLite write pressure / backlog growth.

## 4. Prove the first architecture transition on the real service

- [ ] Run the Locust harness against the Postgres + Redis deployment, not just the SQLite default path.
- [ ] Capture benchmark summaries for the Postgres + Redis stack under the same workload used for the SQLite baseline.
- [ ] Show the measured ceiling shift from SQLite-backed deployment to Postgres + Redis deployment.
- [ ] Confirm the bottleneck changes after the migration rather than relying only on heuristic inference.
- [ ] Add the results to the canonical playbook document.

## 5. Validate shared-cache and multi-replica claims end to end

- [ ] Benchmark single-replica in-process cache vs multi-replica shared Redis cache under repeated-task traffic.
- [ ] Measure route-cache or embedding-cache hit-rate improvement after moving to shared cache.
- [ ] Show that multi-replica deploys do not reset the cache hit-rate advantage.
- [ ] Tie the result back to the stage claim currently modeled by `simulations/stage2_cache_isolation_proof.py`.

## 6. Validate multi-replica bandit behavior end to end

- [ ] Decide the intended stage-2/3 learning architecture:
  - single writer
  - centralized online updates
  - federated merge cadence
- [ ] Benchmark or replay multi-replica routing behavior to show whether independent bandit state diverges materially.
- [ ] If federated merge is the chosen design, document the merge interval, stale-state tradeoff, and operational failure mode.
- [ ] Tie the operational design back to:
  - `simulations/stage2_bandit_divergence_proof.py`
  - `simulations/stage4_federated_avg_proof.py`

## 7. Prove the embedding offload transition

- [ ] Benchmark the service with in-process ONNX embeddings and record the ceiling.
- [ ] Stand up the Triton-backed architecture or an equivalent live offload path.
- [ ] Benchmark the same workload against the offloaded embedding architecture.
- [ ] Show the measured ceiling and latency shift after offload.
- [ ] Keep the simulation proof as supporting evidence, not the primary claim.

## 8. Tighten bottleneck attribution

- [ ] Extend benchmark reporting beyond heuristic bottleneck labels.
- [ ] Capture supporting signals per stage:
  - DB latency / pool saturation
  - CPU saturation
  - cache hit-rate
  - queue drain rate
  - rate-limit events
- [ ] Document how bottlenecks are classified and what evidence is considered sufficient.

## 9. Clean up stage naming and sequencing

- [ ] Reconcile the stage numbering across the simulations so one stage map exists.
- [ ] Make the stage ladder explicit, for example:
  - Stage 0: single-node SQLite baseline
  - Stage 1: Postgres + Redis
  - Stage 2: multi-replica routing tier
  - Stage 3: federated or centralized bandit coordination
  - Stage 4: embedding offload / Triton
  - Stage 5: regional scale-out
- [ ] Ensure every simulation and benchmark artifact maps to exactly one stage transition.

## 10. Add the final presentation layer

- [ ] Create a presentation-ready markdown or HTML report that summarizes the scaling ladder.
- [ ] Include one table per stage with:
  - assumed DAU
  - derived RPS / concurrency
  - dominant bottleneck
  - architectural response
  - measured or simulated evidence
  - residual risk
- [ ] Separate live benchmark evidence from analytical or simulated projections.
- [ ] Explicitly state which later-stage claims are projections rather than observed production traffic.

## 11. Final credibility checks

- [ ] Verify every stage claim can answer:
  - What load did you model?
  - What broke first?
  - What changed?
  - What improved, measured in numbers?
- [ ] Remove or soften any claim that is only supported by configuration scaffolding.
- [ ] Make sure the repo narrative does not imply the service has already served 50M DAU.
- [ ] Keep the story framed as staged constraints and justified architectural responses.
