# P14 - Docker, CI, and README

**Commit message:** `feat: add Dockerfile, docker-compose, CI pipeline, and README`

## Recovery check
Read `PROGRESS.md` – If Active Phase is P14, check your Todo tool and continue from the first unchecked item.

## Todos – create these before writing any code
- [ ] Write `deploy/Dockerfile` (multi-stage, gunicorn/uvicorn, `/data` volume)
- [ ] Write `deploy/docker-compose.yml`
- [ ] Write `.github/workflows/ci.yml` (Lint → unit → integration → docker)
- [ ] Write `README.md` (8 sections, each ≤30 lines)
- [ ] Write `Makefile` with test/lint/typecheck/docker-build/download-model targets
- [ ] `docker build -f deploy/Dockerfile -t agent-router:local .` succeeds
- [ ] Smoke test: `docker run ... curl /healthz` returns 200
- [ ] `uv run pytest tests/ -v --timeout=60` all green on final run
- [ ] Update `PROGRESS.md` → P14 [x], Active Phase → P15
- [ ] Commit

## What you are building
A shippable Docker image, docker-compose for local dev, a CI pipeline, and a README a new developer can follow from zero to running in under 10 minutes.

**Dockerfile split:** P00 owns the **root `Dockerfile`** used for the primary container deployment path on port 8080. This phase adds **`deploy/Dockerfile`** as a separate local-dev/CI image that runs on port 3721.

### `deploy/Dockerfile`

> **Package index note:** install `uv` from the default package index. If your
> environment requires a private mirror or proxy, pass the relevant
> `PIP_INDEX_URL`, `PIP_TRUSTED_HOST`, and proxy variables during the build.

```dockerfile
FROM python:3.12-slim
WORKDIR /app
# Install uv from the default package index.
RUN python -m pip install --no-cache-dir uv
# Application code
COPY pyproject.toml uv.lock ./
COPY agent_router/ ./agent_router/
COPY migrations/ ./migrations/
COPY alembic.ini ./
# Project source is present before uv installs the local package.
RUN uv sync --frozen --no-dev
RUN mkdir -p /data
VOLUME ["/data"]
ENV DB_PATH=/data/agent-router.db
# Local dev port (NB: production uses port 8080 via the root Dockerfile and deployment manifest)
EXPOSE 3721

# gunicorn manages worker lifecycle; uvicorn workers handle async
CMD ["uv", "run", "gunicorn",
     "-w", "2",
     "-K", "uvicorn.workers.UvicornWorker",
     "--bind", "0.0.0.0:3721",
     "--timeout", "30",
     "--graceful-timeout", "10",
     "--access-logfile", "-",
     "agent_router.main:app"]
```

### `deploy/docker-compose.yml`
```yaml
services:
  agent-router:
    build:
      context: ..
      dockerfile: deploy/Dockerfile
    ports:
      - "3721:3721"
    volumes:
      - ../data:/data
      - ../models:/app/models:ro
    environment:
      EMBED_PROVIDER: mock
      LOG_LEVEL: info
      LOG_FORMAT: json
    healthcheck:
      test:
        - "CMD"
        - "python"
        - "-c"
        - "import urllib.request; urllib.request.urlopen('http://localhost:3721/healthz')"
      interval: 10s
      timeout: 2s
      retries: 3
      start_period: 15s
    restart: unless-stopped
```

### `.github/workflows/ci.yml`

> **CI package index note:** the `uv sync` commands below assume the runner can
> reach public PyPI. If your CI environment requires a mirror or proxy, set the
> appropriate environment variables for that runner.
```yaml
name: CI
on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

jobs:
  lint-and-type-check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv sync
      - run: uv run ruff check .
      - run: uv run ruff format --check .
      - run: uv run mypy agent_router/ --strict

  unit-tests:
    runs-on: ubuntu-latest
    needs: lint-and-type-check
    env:
      EMBED_PROVIDER: mock
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv sync
      - run: uv run pytest tests/unit/ -v --tb=short

  integration-tests:
    runs-on: ubuntu-latest
    needs: unit-tests
    env:
      EMBED_PROVIDER: mock
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv sync
      - run: uv run pytest tests/integration/ -v --tb=short --timeout=60

  docker:
    runs-on: ubuntu-latest
    needs: integration-tests
    steps:
      - uses: actions/checkout@v4
      - name: Build Docker image
        run: docker build -f deploy/Dockerfile -t agent-router:ci .
      - name: Smoke test
        run: |
          docker run -d --name ar-test \
            -e EMBED_PROVIDER=mock \
            -p 3721:3721 \
            agent-router:ci
          for i in $(seq 1 20); do
            if curl -fsS http://localhost:3721/healthz; then
              break
            fi
            sleep 2
          done
          curl -f http://localhost:3721/healthz
          docker stop ar-test
```

## `README.md`
Write 8 sections (each under 30 lines):
1. **What it is** – one paragraph: problem it solves, not marketing.
2. **Quickstart** – `docker compose -f deploy/docker-compose.yml up -d` → `curl localhost:3721/healthz`.
3. **Register an agent** – complete `curl PUT /agents/:id` example.
4. **Make a routing decision** – complete `curl POST /route` example.
5. **Submit feedback** – complete `curl POST /feedback` example.
6. **Configuration** – table of the 10 most commonly changed env vars.
7. **Development** – `uv sync`, `uv run pytest`, `uv run ruff check .`
8. **Download the ONNX model** – `make download-model` command.

## `Makefile`
```makefile
.PHONY: test lint typecheck docker-build download-model

test:
	uv run pytest tests/ -v --timeout=60

lint:
	uv run ruff check . && uv run ruff format --check .

typecheck:
	uv run mypy agent_router/ --strict

docker-build:
	docker build -f deploy/Dockerfile -t agent-router:local .

download-model:
	# Set proxy or mirror environment variables here if your network requires them.
	uv run python -c "\
	import huggingface_hub; huggingface_hub.snapshot_download(\
	repo_id='BAAI/bge-small-en-v1.5', local_dir='models/bge-small-en-v1.5')"
```

## Verify and commit
```bash
# Build
docker build -f deploy/Dockerfile -t agent-router:local .
# Smoke test
docker run -d --name ar-smoke -e EMBED_PROVIDER=mock -p 3721:3721 agent-router:local
for i in $(seq 1 20); do
  if curl -fsS http://localhost:3721/healthz; then
    break
  fi
  sleep 2
done
curl -f http://localhost:3721/healthz
curl -f http://localhost:3721/readyz
docker stop ar-smoke && docker rm ar-smoke

# Final full suite
EMBED_PROVIDER=mock uv run pytest tests/ -v --timeout=60
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add Dockerfile, docker-compose, CI pipeline, and README"
```

## Done when
- `docker build` succeeds.
- `curl /healthz` inside a running container returns 200.
- `EMBED_PROVIDER=mock uv run pytest tests/ -v --timeout=60` is all green.
- `README.md` exists with all 8 sections.

## Next
In Stream 3, continue with `P15-eval.md`.
