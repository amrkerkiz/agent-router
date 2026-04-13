# Agent Router

A FastAPI microservice that routes tasks to the best-matching AI agent using semantic similarity and contextual bandits. It combines embedding-based scoring, rule evaluation, and online learning from feedback to continuously improve routing decisions — no model retraining required.

---

## Quickstart

```bash
make download-model
docker compose -f deploy/docker-compose.yml up -d
curl http://localhost:3721/healthz
# {"status":"alive"}
curl http://localhost:3721/readyz
# {"status":"ok","components":{"embedding":{"provider":"onnx_local","status":"ok"},...}}
```

---

## Register an agent

```bash
curl -X PUT http://localhost:3721/agents/code-reviewer \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Code Reviewer",
    "description": "Reviews pull requests and suggests improvements",
    "tags": ["code", "review"],
    "anchor_phrases": ["code review", "pull request", "review my code"]
  }'
```

---

## Make a routing decision

```bash
curl -X POST http://localhost:3721/route \
  -H "Content-Type: application/json" \
  -d '{"task": "Can you review my pull request for the auth module?"}'
# {"request_id":"...","routing_strategy":"combined","primary":{"agent_id":"code-reviewer","confidence":0.87},"alternatives":[...],"model_assignment":{...}}
```

---

## Submit feedback

```bash
curl -X POST http://localhost:3721/feedback \
  -H "Content-Type: application/json" \
  -d '{
    "request_id": "<request_id from /route response>",
    "agent_id": "code-reviewer",
    "outcome": "success",
    "latency_ms": 320.0
  }'
```

Outcomes: `success`, `failure`, `escalated`, `skipped`. The bandit updates its weights in the background.

---

## Configuration

| Variable | Default | Description |
|---|---|---|
| `EMBED_PROVIDER` | auto-detects `onnx_local` when the local model is present, otherwise `mock` | `mock` (tests) or `onnx_local` (production) |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/agent-router.db` | Async database URL; use `postgresql+asyncpg://...` for PostgreSQL |
| `DB_PATH` | `./data/agent-router.db` | Legacy SQLite path fallback when `DATABASE_URL` is unset |
| `REDIS_URL` | `mem://` | Cache backend URL; use `redis://...` for shared Redis caching |
| `PORT` | `3721` | HTTP port |
| `ROUTE_ALPHA_SEMANTIC` | `0.5` | Weight for semantic score in routing blend |
| `ROUTE_ALPHA_BANDIT` | `0.5` | Weight for bandit UCB score in routing blend |
| `BANDIT_ALPHA` | `0.2` | LinUCB exploration coefficient |
| `RATE_LIMIT_ROUTE_RPS` | `100` | Max requests/second to POST /route |
| `FEEDBACK_STALENESS_SECS` | `86400` | Reject feedback older than this many seconds |
| `BANDIT_UPDATE_INTERVAL_S` | `5.0` | Seconds between bandit background update cycles |
| `ROUTE_CACHE_TTL_S` | `3600` | Route response cache TTL (0 = disabled) |
| `CORS_ALLOW_ORIGINS` | empty | Comma-separated browser origins allowed to call the API directly, for example `http://localhost:8080` |
| `SEED_DEFAULT_CATALOG` | `false` | Seed the built-in demo agent catalog and routing rules at startup; enabled by the Docker images and compose stack |

---

## Development

```bash
# Install dependencies
uv sync

# Run tests
uv run pytest tests/ -v --timeout=60

# Lint and format check
uv run ruff check . && uv run ruff format --check .

# Type check
uv run mypy agent_router/ --strict

# Or use make
make test
make lint
make typecheck
```

---

## Production deployment

The root `Dockerfile` is the production image entrypoint. It runs on port `8080`, uses the
real ONNX embedder by default, and downloads `BAAI/bge-small-en-v1.5` during image build so a
hosted service does not need a runtime model download.

See [DEPLOYMENT_AWS.md](DEPLOYMENT_AWS.md) for an AWS deployment path using ECR, App Runner or
ECS/Fargate, RDS PostgreSQL, ElastiCache Redis OSS, and Amplify Hosting for the frontend.

---

## Download the ONNX model

Required when you want `onnx_local` explicitly, or when you want the default auto-detect path to pick the real embedder because the model directory is present:

```bash
make download-model
```

This downloads `BAAI/bge-small-en-v1.5` (~25 MB) into `./models/bge-small-en-v1.5/`. If `EMBED_PROVIDER` is left unset, the app auto-detects `onnx_local` when that directory exists and otherwise falls back to `mock`. The Docker Compose stack mounts this directory into the container and sets `EMBED_PROVIDER=onnx_local`, so `make download-model` is required before `docker compose -f deploy/docker-compose.yml up -d`. Set proxy or mirror environment variables before running if your network requires them.

---

## Architecture notes

- **Routing pipeline**: rule check → embed → semantic score → bandit UCB → weighted blend → cache
- **Default catalog**: optional startup seeding keeps first-run and public demo deployments populated with the built-in reviewer, coder, frontend, backend, security, DevOps, data, planner, writer, QA, and specialist agents
- **Learning**: async background loop drains feedback rows every 5 s, updates per-agent LinUCB state, and invalidates route-cache generations so fresh feedback can affect repeated tasks
- **Persistence**: SQLAlchemy async connections with Alembic migrations; SQLite remains the default local fallback and PostgreSQL is supported via `DATABASE_URL`
- **Caching**: Cashews-backed embedding and route caches with `mem://` by default or Redis via `REDIS_URL`
- **Metrics**: Prometheus counters and histograms at `GET /metrics`
- **Frontend integration**: Vite proxying works without CORS; set `CORS_ALLOW_ORIGINS` when a browser should call the API directly from another origin
