# Scaling Playbook

This playbook describes the staged capacity model for Agent Router. It is a planning model, not a
claim that the service has already handled every later-stage traffic tier in production.

## Current Evidence

The public dashboard consumes only current, canonical evidence files:

- `load_ramp_summary.json` for the local throughput ramp.
- `simulations/results/stage2_cache_isolation.json` for cache-isolation behavior.

Historical generated reports and archived timestamped simulation outputs are intentionally not
tracked. Refresh them locally when you need new capacity claims, then keep only the canonical
summary files that the API reads.

## Stage Ladder

| Stage | Traffic Shape | Main Constraint | Architecture Response | Evidence |
| --- | --- | --- | --- | --- |
| 1. Prototype | Compact single-node deployment | None material at baseline load | FastAPI, SQLite, in-process embedder and cache | Current local throughput ramp |
| 2. Early Growth | Repeated traffic and more feedback writes | Cache locality and SQLite write pressure | WAL tuning, bounded queues, shared cache before adding workers | Current cache-isolation proof |
| 3. Product-Market Fit | Multi-worker routing tier | Single-node persistence and per-worker cache misses | PostgreSQL write path, Redis cache, load-balanced workers | Architecture path |
| 4. Scale | Sustained high-volume routing | Queue backpressure and learning coordination | Centralized feedback processing, explicit queue limits, warm-started bandit state | Design target |
| 5. Hypergrowth | Regional traffic and cost pressure | Global latency, provider limits, cost control | Regional routers, model pools, fallback chains, aggregated feedback | Reference pattern |

## Operating Signals

Capacity claims should be backed by these signals:

- Throughput: achieved RPS at the highest healthy stage.
- Latency: HTTP p95 and route p95 for the selected stage.
- Queue behavior: max feedback and routing-log queue depth.
- Cache behavior: route-cache hit rate and cache-isolation miss-rate ratio.
- Errors: request error rate and rate-limited request count.

## Refresh Commands

Run the backend locally before refreshing throughput evidence. The dashboard hides unavailable or
non-current evidence from the consumer-facing view.

```bash
uv run python scripts/run_locust_ramp.py \
  --host=http://127.0.0.1:3721 \
  --runtime-phase=mock \
  --spawn-rate=5 \
  --stages=10x30,20x30,30x30 \
  --summary-json=load_ramp_summary.json

uv run python simulations/stage2_cache_isolation_proof.py
```
