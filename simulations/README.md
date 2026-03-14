# Simulations

Each simulation proves a specific stage gate in the `500 DAU → 50M DAU` scaling ladder.
File numbers reflect creation order, not stage numbers — use the **Stage Gate** column as the authoritative mapping.

## Stage gate map

| File | Stage Gate | What It Proves | Pass Criterion |
|---|---|---|---|
| `stage1_sqlite_stress.py` | 0 → 1 | SQLite WAL throughput breaks under concurrent ONNX load at ~1K RPS | p99 < 5 ms AND ≥1K RPS AND WAL < 100 MB |
| `stage2_cache_isolation_proof.py` | 1 → 2 | Per-replica in-process LRU caches degrade hit rate as replica count grows | multi-worker miss rate ≥ 1.0× single-cache miss rate |
| `stage2_bandit_divergence_proof.py` | 1 → 2 | Per-replica LinUCB bandit state diverges without centralization | post-fix L2 divergence > 0.05 |
| `stage4_federated_avg_proof.py` | 3 → 4 | Federated LinUCB averaging is mathematically exact (merging A/b matrices equals centralized training) | max UCB divergence < 1e-10 |
| `stage5_triton_offload_proof.py` | 2 → 3 | Offloading embedding inference to Triton raises the throughput ceiling ~10× through dynamic batching | Triton p99 < FastEmbed p99 at tiers where FastEmbed p99 ≥ 5 ms; Triton p99 < 5 ms up to 2K RPS |

## Note on simulation intent

A simulation **failing its own pass threshold** is expected evidence when the goal is to prove that
the current architecture cannot meet the stage's load target. `stage1_sqlite_stress.py` failing at
531 RPS is the correct result — it demonstrates the bottleneck, not a test defect.

## Results

Structured JSON outputs are written to `results/` on each run:

```
results/
  stage1_sqlite_stress.json
  stage2_cache_isolation.json
  stage2_bandit_divergence.json
  stage4_federated_avg.json
  stage5_triton_offload.json
  infra_benchmark.json          ← aggregated from all of the above + live locust runs
```

Run the aggregator after updating any source:

```bash
uv run python simulations/aggregate_results.py
```

## Running the simulations

```bash
# Stage 0→1: SQLite WAL stress (requires ONNX model in models/)
uv run python simulations/stage1_sqlite_stress.py

# Stage 1→2: Cache isolation proof (pure Python, no deps)
uv run python simulations/stage2_cache_isolation_proof.py

# Stage 1→2: Bandit divergence proof (pure Python, no deps)
uv run python simulations/stage2_bandit_divergence_proof.py

# Stage 3→4: Federated averaging correctness (pure Python, no deps)
uv run python simulations/stage4_federated_avg_proof.py

# Stage 2→3: Triton offload throughput model (pure Python, no deps)
uv run python simulations/stage5_triton_offload_proof.py
```
