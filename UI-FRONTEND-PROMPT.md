# Agent Router Frontend UI Prompt

Design and implement a polished frontend dashboard for the Agent Router service in this repository.

The UI should answer three questions immediately:

1. Is the router currently running and healthy?
2. What do the scaling-plan simulations show right now?
3. Which parts of the system have been scaled or upgraded so far?

Build this as a modern responsive frontend for desktop first, but make it work well on mobile too. Avoid generic admin-dashboard visuals. The interface should feel operational, deliberate, and technical, with strong hierarchy and clear status signaling.

## Product Context

This repo contains a FastAPI service called Agent Router. It routes tasks to the best AI agent using:

- rules
- semantic similarity
- a LinUCB bandit
- caching
- feedback-driven learning

Relevant backend signals already exist:

- `GET /healthz` returns liveness
- `GET /readyz` returns readiness and component status
- `GET /metrics` exposes Prometheus metrics
- `GET /agents` returns the current agent catalog
- `GET /agents/rules` returns routing rules
- `POST /route` returns the chosen agent, confidence, alternatives, and routing strategy
- `POST /feedback` submits outcome feedback

Relevant Prometheus metrics include:

- `agent_router_requests_total_total`
- `agent_router_request_latency_ms`
- `agent_router_cache_hits_total_total`
- `agent_router_embed_latency_ms`
- `agent_router_routings_total_total`
- `agent_router_bandit_updates_total_total`
- `agent_router_feedback_queue_depth`
- `agent_router_bandit_resets_total`

## Scaling Plan Context

The dashboard must visualize results from the repo's simulation scripts and turn them into understandable operational evidence.

### Simulation 1

File: `simulations/stage1_sqlite_stress.py`

Purpose:
- prove when SQLite WAL write throughput becomes the bottleneck
- test whether the system can sustain around `1,000 req/s`
- track p50, p95, p99, max latency
- track peak WAL file size
- return an overall pass/fail gate

Key gate:
- pass if p99 full-path latency is under `5 ms` at target throughput and WAL stays under threshold

### Simulation 2

File: `simulations/stage2_cache_isolation_proof.py`

Purpose:
- prove that in-process cache isolation gets worse when multiple replicas are used
- compare a shared-cache baseline vs isolated per-worker caches
- show hit rate, miss rate, and ratio
- justify whether a shared distributed cache such as Redis is needed

Key gate:
- pass when multi-worker miss rate is meaningfully worse than single shared cache

## Core Dashboard Requirements

Design one primary dashboard page with these sections:

### 1. Live Router Status

Top hero section showing:

- service status: alive / degraded / down
- readiness status
- embed provider
- current request throughput
- request latency snapshot
- cache activity
- feedback queue depth
- most common routing strategy right now

This section should feel "live" and operational, with visual urgency when unhealthy.

### 2. Scaling Plan Simulations

Create a strong section that displays simulation evidence as first-class product information, not buried logs.

For each simulation, show:

- stage name
- what bottleneck it tests
- latest result status
- timestamp of latest run
- key metrics
- pass/fail gate
- short plain-English interpretation

Simulation 1 should include:

- target RPS
- achieved RPS
- p50 / p95 / p99 / max latency
- peak WAL MB
- pass/fail checks

Simulation 2 should include:

- number of workers
- cache size
- total requests
- unique tasks
- single-cache hit/miss rates
- multi-worker hit/miss rates
- miss-rate ratio
- pass/fail interpretation

Use charts, comparison bars, and bold status cards so a user can tell in seconds whether the current architecture is near a scaling boundary.

### 3. Current Scaling Coverage

Show which areas are scaled right now and which are still bottlenecks or pending upgrades.

Represent this as a roadmap/status board with areas such as:

- Router service replicas / workers
- Request logging write path
- SQLite persistence layer
- Embedding cache layer
- Feedback processing loop
- Metrics and observability
- Routing engine hot path

Each area should show:

- current state
- confidence level
- reason or evidence
- next recommended action

Suggested statuses:

- Stable
- Near Limit
- Bottleneck
- Scaled
- Planned

### 4. Recent Routing Activity

Show recent routing behavior with:

- total routing decisions
- distribution by routing strategy
- top selected agents
- recent confidence trend
- latest route examples with chosen agent and alternatives

### 5. Agent and Rule Snapshot

Compact operational inventory showing:

- total agents
- total rules
- agent list
- rule summary by type

## Data Design

Assume the frontend can use mocked data first, but structure it so it can later connect to live endpoints and simulation-result JSON files.

Define TypeScript-friendly shapes for:

- service health
- readiness components
- Prometheus-derived KPIs
- simulation run summaries
- scaling area status entries
- recent routing events
- agent catalog summary
- rule summary

Also design a clean state for:

- loading
- partial data available
- stale simulation data
- simulation failed to run
- backend unavailable

## Interaction Requirements

- auto-refresh live status and KPIs on an interval
- allow manual refresh for simulations
- allow filtering recent routing activity by strategy or agent
- allow collapsing and expanding simulation details
- show timestamps for every live or simulated data block

## Visual Direction

Create a purposeful operational look:

- technical but premium
- brighter control-room feel, not dark-mode-only
- strong use of status color semantics
- intentional typography
- distinct cards, panels, and data modules
- subtle motion for live updates and section reveals

Use a background treatment with depth, such as layered gradients or a restrained grid pattern. Avoid default purple SaaS styling.

## Implementation Preference

If you need to choose a stack, use:

- React
- TypeScript
- a clean charting approach
- componentized layout

Keep the code organized and production-friendly.

## Output Goal

Produce the frontend code for this dashboard, including:

- the main dashboard page
- reusable status and metric components
- mock data wired to the real domain concepts in this repo
- a structure that can later swap mocks for live API calls

The most important outcome is clarity: a user should be able to open the UI and instantly understand whether the router is healthy, what the scaling simulations proved, and which areas have already been scaled versus which still need work.
