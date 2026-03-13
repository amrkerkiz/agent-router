# Scaling Baseline Evidence

This document consolidates the checked-in benchmark artifacts that currently support the scaling playbook.

It is intentionally narrow:

- it only summarizes evidence already checked into the repo
- it does not claim any unmeasured architecture transition
- it establishes the current baseline that later steps will compare against

## Sources

- `load_ramp_summary.json`
- `load_ramp_sustained_summary.json`
- `load_ramp_high_summary.json`
- `load_learning_summary.json`
- `load_learning_onnx_summary.json`

## Comparison table

| Run label | Source artifact | Benchmark mode | Runtime phase | Target users | Spawn rate | Duration | Achieved RPS | Route p95 ms | Max inflight | Feedback queue max | Routing-log queue max | Inferred bottleneck | Measured limit statement |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Ramp baseline stage 1 | `load_ramp_summary.json` / `10u_10s` | throughput | mock | 10 | 5.0 | 10s | 0.30 | n/a | 0.0 | 0.0 | 0.0 | unknown | stayed healthy at `0.30 RPS` |
| Ramp baseline stage 2 | `load_ramp_summary.json` / `20u_10s` | throughput | mock | 20 | 5.0 | 10s | 25.10 | 25.0 | 0.0 | 0.0 | 0.0 | unknown | stayed healthy at `25.10 RPS` |
| Sustained throughput | `load_ramp_sustained_summary.json` / `50u_60s` | throughput | mock | 50 | 10.0 | 60s | 715.83 | 50.0 | 34.0 | 20.0 | 37.0 | sqlite_write_pressure | approached limit near `715.83 RPS` |
| High throughput stage 1 | `load_ramp_high_summary.json` / `40u_20s` | throughput | mock | 40 | 10.0 | 20s | 821.86 | 25.0 | 12.0 | 14.0 | 3.0 | sqlite_write_pressure | approached limit near `821.86 RPS` |
| High throughput stage 2 | `load_ramp_high_summary.json` / `50u_20s` | throughput | mock | 50 | 10.0 | 20s | 1066.17 | 25.0 | 11.0 | 10.0 | 5.0 | sqlite_write_pressure | approached limit near `1066.17 RPS` |
| Learning verification | `load_learning_summary.json` / `single_stage` | learning | mock | 30 | 5.0 | 60s configured, `44.42s` observed | 1028.73 | 50.0 | 3.0 | 12.0 | 0.0 | sqlite_write_pressure | approached limit near `1028.73 RPS` |
| Learning verification | `load_learning_onnx_summary.json` / `single_stage` | learning | onnx_local | 30 | 2.0 | 45s configured, `44.76s` observed | 85.03 | 25.0 | 1.0 | 13.0 | 1.0 | sqlite_write_pressure | approached limit near `85.03 RPS` |

## What the checked-in runs say today

### Baseline health

- The repo contains one low-load ramp artifact that stayed healthy through `25.10 RPS` in `mock` mode with no queue buildup.
- This is enough to support the Stage 0 baseline in the playbook.

### Current practical ceiling in mock mode

- The strongest checked-in `mock` throughput and learning runs cluster in the `715-1,066 RPS` range.
- At those loads, request error rate stays at `0`, but queue depth becomes the limiting signal:
  - feedback queue reaches `10-20`
  - routing-log queue reaches `3-37`
- The harness classifies those runs as `sqlite_write_pressure`.

### Current practical ceiling in ONNX mode

- The checked-in production-like learning run with `onnx_local` reaches about `85.03 RPS`.
- That run is still classified as `sqlite_write_pressure`, which means the current repo evidence does not yet isolate embedding inference as the sole live bottleneck.
- The ONNX path is therefore much slower in the checked-in evidence, but the repo does not yet contain the post-offload benchmark needed to move beyond this ceiling.

## Stage-by-stage before/after summaries

These are constrained to the artifact transitions already present in the repo.

### Baseline ramp: `10u_10s -> 20u_10s`

**What changed**

- target users increased from `10` to `20`
- run duration stayed at `10s`
- runtime phase remained `mock`

**Why the system was not yet limiting**

- no queue buildup was recorded
- no route p95 regression beyond the configured healthy threshold
- no rate limiting or request errors were recorded

**What the new measured ceiling became**

- the checked-in healthy result rose from `0.30 RPS` to `25.10 RPS`
- bottleneck classification remained `unknown`, which is consistent with the service still being well below saturation in this artifact

### Throughput pressure: `20u_10s -> 50u_60s`

**What changed**

- target users increased from `20` to `50`
- spawn rate increased from `5.0` to `10.0`
- duration increased from `10s` to `60s`
- runtime phase remained `mock`

**Why that bottleneck became limiting**

- the long sustained run introduced enough write pressure for backlog to appear
- feedback queue depth grew to `20`
- routing-log queue depth grew to `37`
- the harness therefore classified the limit as `sqlite_write_pressure`

**What the new measured ceiling became**

- the run approached its limit near `715.83 RPS`
- p95 stayed at `50.0 ms`, so queue growth rather than outright latency explosion is the main visible limit in the checked-in summary

### Higher-pressure mock runs: `50u_60s -> 40u_20s -> 50u_20s`

**What changed**

- the high-run artifact set kept `mock` mode but varied stage shape:
  - `40 users` for `20s`
  - `50 users` for `20s`
- spawn rate remained `10.0`

**Why that bottleneck stayed limiting**

- both runs still showed queue growth rather than clean steady-state behavior
- feedback queue stayed elevated at `14` and `10`
- routing-log queue reached `3` and `5`
- the bottleneck classification stayed `sqlite_write_pressure`

**What the new measured ceiling became**

- `40u_20s` approached `821.86 RPS`
- `50u_20s` approached `1066.17 RPS`
- these artifacts raise the observed ceiling of the current mock-backed configuration, but they do not demonstrate a new architecture stage

### Runtime change: `mock learning -> onnx_local learning`

**What changed**

- runtime phase changed from `mock` to `onnx_local`
- target users stayed at `30`
- the ONNX run used a lower spawn rate: `2.0` instead of `5.0`

**Why the system remained limiting**

- the ONNX run still showed backlog:
  - feedback queue max `13`
  - routing-log queue max `1`
- the harness still classified the run as `sqlite_write_pressure`
- because of that, the checked-in repo evidence cannot yet claim that embedding inference has been isolated as the only live bottleneck

**What the new measured ceiling became**

- achieved RPS dropped from `1028.73` in `mock` learning to `85.03` in `onnx_local` learning
- this is the current checked-in production-like baseline for the in-process ONNX path

## Why this document matters for the playbook

- It gives the repo one baseline comparison page instead of leaving the evidence split across JSON files.
- It makes the current ceiling explicit before any new architecture claim is introduced.
- It separates measured baseline evidence from later projected stages in `SCALING_PLAYBOOK.md`.

## Current limit statement

Based on the benchmark artifacts currently checked into the repo:

- the service has measured low-load health comfortably above the Stage 0 requirement
- the current `mock`-mode implementation reaches roughly `715-1,066 RPS` before queue growth becomes the dominant limit signal
- the current in-process `onnx_local` path reaches roughly `85 RPS` in the checked-in learning run
- the dominant live bottleneck in the checked-in evidence remains `sqlite_write_pressure`
