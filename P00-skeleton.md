# P00 - Project Skeleton (Pre-flight + Scaffold)
**Commit message:** `feat: initialise project skeleton with tooling and empty structure`

---

## Recovery check
If resuming after a context reset:
Open `PROGRESS.md` at the top and continue from the first unchecked item. If `PROGRESS.md` does not exist yet, start from step 0.

> **Context:** You are working **inside the `agent-router` GitHub repo**.
> Some copies of the repo may still contain a Flask/Connexion starter kit that
> is entirely incompatible with this FastAPI project. Other copies may already
> be reduced to the planning documents only. P00 reconciles the repo to the
> correct scaffold in either case by deleting incompatible artifacts if present
> and creating the required files if they are missing. There is already one git
> commit.

## Todos
- [ ] Delete `app_server/`, `api-spec.yaml`, `requirements.txt` if present
- [ ] Create or rewrite `pyproject.toml` (all deps, tool config, portable package index defaults)
- [ ] Update `.gitignore` (add `models/**`, `.env`, `.mypy_cache/`, db files)
- [ ] Update `.pre-commit-config.yaml` (fix all `app_server/` refs, swap pyright → mypy)
- [ ] Create or update `Dockerfile` (Python 3.12, uv, `/data` volume, fix coverage target)
- [ ] Create or update `deploy/deployment.yaml` (probes `/health` → `/healthz` + `/readyz`, memory/cpu, entrypoint)
- [ ] Create or update `deploy/ingress-routes.yaml` (publish the agent-router API paths)
- [ ] Create or replace `sonar-project.properties` (correct source paths and Python version)
- [ ] Create or update `config/runtime-config.example.yaml` (document runtime overrides for deployment)
- [ ] Scaffold `agent_router/` package and all directory structure
- [ ] Write `agent_router/main.py`, `agent_router/__init__.py`, `conftest.py`, `.env.example`
- [ ] `uv sync` (generates `uv.lock`), `uv run pre-commit install`
- [ ] Toolchain validation — ruff, mypy, pytest all exit 0
- [ ] Create `PROGRESS.md`, record the local-vs-deployment port split
- [ ] `git add -A && git commit`


## What you are building
A clean, runnable scaffold with no business logic - only correct structure, verified tooling, and aligned infrastructure. The Flask starter kit is gone.
**Key architectural decision (record in PROGRESS.md):** `Settings.port` remains **3721** for local/default execution. Generic deployment manifests expose the service on **8080** via environment override.
The docs should consistently treat **3721** as the local/default port and **8080** as the container/deployment port.

## Steps

### Step 0 - Delete starter kit artifacts
```bash
# If these artifacts exist in your copy of the repo, remove them.
rm -rf app_server/
rm -f api-spec.yaml requirements.txt
```

### Step 1 - Rewrite `pyproject.toml`
Replace the entire file (version pins matter):
```toml
[project]
name = "agent-router"
version = "1.0.0"
description = "Semantic + bandit-based agent routing microservice"
requires-python = ">=3.12"

dependencies = [
    "fastapi>=0.115,<0.116",
    "uvicorn[standard]>=0.30,<0.31",
    "gunicorn>=22,<23",
    "pydantic>=2.7,<3",
    "pydantic-settings>=2.3,<3",
    "fastembed>=0.7,<0.8",
    "numpy>=2.0,<3",
    "aiosqlite>=0.20,<0.21",
    "alembic>=1.13,<2",
    "structlog>=24,<25",
    "prometheus-client>=0.20,<0.21",
    "cashews>=1,<8",
    "slowapi>=0.1,<0.2",
]


[dependency-groups]
dev = [
    "pytest>=8",
    "pytest-asyncio>=0.23",
    "pytest-timeout>=2.3",
    "pytest-cov>=5",
    "httpx>=0.27",
    "asgi-lifespan>=2.1",
    "ruff>=0.4",
    "mypy>=1.10",
    "freezegun>=1.5",
    "pre-commit>=3.7",
    "pre-commit-hooks>=4.6",
    "huggingface-hub>=0.24",
    "bandit>=1.7",
    "interrogate>=1.7",
    "xenon>=0.9",
    "vulture>=2.11",
]


[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
python_files = ["test_*.py"]
python_classes = ["Test*"]
python_functions = ["test_*"]

[tool.ruff]
line-length = 100
target-version = "py312"
exclude = [".git", ".venv", "__pycache__", "build", "dist", "migrations"]

[tool.ruff.lint]
select = ["E", "F", "I", "UP", "B", "SIM", "ANN"]
ignore = ["ANN101", "ANN102"]

[tool.mypy]
python_version = "3.12"
strict = true
ignore_missing_imports = false

[tool.bandit]
exclude_dirs = ["tests", ".venv"]
skips = []

[tool.interrogate]
ignore-init-module = true
ignore-init-method = true
ignore-magic = true
fail-under = 80
verbose = 1
color = true


[tool.coverage.run]
source = ["agent_router"]
omit = ["tests/**", ".venv/*"]

[tool.coverage.report]
fail_under = 80
show_missing = true
```

### Step 2 - Update `.gitignore`
Append to the existing file:
```gitignore
# Agent Router additions
models/**
!models/.gitkeep
*.db
*.db-wal
*.db-shm
.env
.mypy_cache/
data/
```
> Use `models/**` (not `models/`) so `models/.gitkeep` is still tracked.
> Never gitignore `uv.lock` - it makes Docker builds reproducible.

### Step 3 - Update `.pre-commit-config.yaml`
Apply these targeted replacements. Do not rewrite the whole file.

**a)** Update the `# Setup:` comment block to:
```
# Setup: uv sync && pre-commit install
```

**b)** Find the hook with `id: pyright` and replace the **entire hook block** with:
```yaml
# — Type Checking
- id: mypy
  name: mypy (strict type checking)
  description: Static type checking with mypy in strict mode.
  entry: .venv/bin/mypy
  language: system
  types: [python]
  always_run: true
  pass_filenames: false
  args: [agent_router/, --strict]
```
> Rationale: `basedpyright` is not in dev deps and causes hook failures.
> `mypy --strict` is the type checker mandated by the implementation plan.

**c)** In the `pytest-cov` hook `entry:` line, change `--cov=app_server` → `--cov=agent_router`.

**d)** In each of the four hooks below, change the `entry:` path from `app_server/` → `agent_router/`:

| Hook ID       | Anchor text to find             |
|---------------|---------------------------------|
| `xenon`       | `max-average A app_server/`     |
| `bandit`      | `-s app_server/ -c`             |
| `interrogate` | `-y app_server/`                |
| `vulture`     | `app_server/ --min-confidence`  |

### Step 4 - Create or update the root `Dockerfile`

Apply these targeted replacements.

**a)** Change Python version tag: `python:3.11-slim-bullseye` → `python:3.12-slim-bullseye`.

**b)** Insert uv installation and `/data` creation **before** `USER 10000`.
Find the line `USER 10000` and insert above it:
```dockerfile
# Install uv from the default package index.
RUN python -m pip install --no-cache-dir uv
# Create SQLite data volume mount point with correct ownership.
RUN mkdir -p /data && chown 10000:10001 /data
```

**c)** Replace the entire block from `COPY . /opt/app` through `RUN chown -R 10000:10001 /opt/app/files` with:
```dockerfile
COPY . /opt/app
WORKDIR /opt/app
RUN uv sync --frozen --no-dev
```

**d)** Replace the test stage body (from `FROM build as test` through the pytest line) with:
```dockerfile
FROM build as test

WORKDIR /opt/app
# Add dev dependencies (pytest, coverage, etc.) into the inherited venv.
RUN uv sync --frozen
RUN .venv/bin/pytest -v \
    --cov-report=term \
    --cov-report=html \
    --cov-report=xml:coverage.xml \
    --cov=agent_router
```

**e)** In the `FROM build as run` stage, add `VOLUME` and `ENV` before `EXPOSE`:
```dockerfile
VOLUME ["/data"]
ENV DB_PATH=/data/agent-router.db
```

### Step 5 - Create or update `deploy/deployment.yaml`
Create a generic deployment manifest for the service:

**b)** Bump resource limits (fastembed loads 67MB ONNX model; 128Mi OOMKills):
```yaml
min:
  cpu: 100m
  memory: 256Mi
max:
  cpu: 500m
  memory: 512Mi
```

**c)** Fix the three health probe paths (startup, liveness, readiness):
```yaml
startupProbe:
  headers: "*/*"
  enabled: "true"
  path: "/healthz"
  port: 8080
  probeInterval: 20
  failureThreshold: 30
livenessProbe:
  path: "/healthz"
  port: 8080
  wait: 15
readinessProbe:
  path: "/readyz"
  port: 8080
  wait: 15
```

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: agent-router
spec:
  replicas: 1
  selector:
    matchLabels:
      app: agent-router
  template:
    metadata:
      labels:
        app: agent-router
    spec:
      containers:
        - name: agent-router
          image: agent-router:latest
          # Set additional environment variables directly here, or load them
          # from a ConfigMap generated from config/runtime-config.example.yaml.
          ports:
            - containerPort: 8080
          env:
            - name: PORT
              value: "8080"
            - name: DB_PATH
              value: /data/agent-router.db
          volumeMounts:
            - name: data
              mountPath: /data
          startupProbe:
            httpGet:
              path: /healthz
              port: 8080
            periodSeconds: 20
            failureThreshold: 30
          livenessProbe:
            httpGet:
              path: /healthz
              port: 8080
            initialDelaySeconds: 15
          readinessProbe:
            httpGet:
              path: /readyz
              port: 8080
            initialDelaySeconds: 15
          resources:
            requests:
              cpu: 100m
              memory: 256Mi
            limits:
              cpu: 500m
              memory: 512Mi
      volumes:
        - name: data
          persistentVolumeClaim:
            claimName: agent-router-data
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: agent-router-data
spec:
  # Set storageClassName to a class available in your cluster.
  # Omitting it uses the cluster default, which may not exist everywhere.
  # storageClassName: standard
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 1Gi
---
apiVersion: v1
kind: Service
metadata:
  name: agent-router
spec:
  selector:
    app: agent-router
  ports:
    - port: 8080
      targetPort: 8080
```

### Step 6 - Create or update `deploy/ingress-routes.yaml`

Create a generic ingress manifest that publishes the API paths:
```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: agent-router
spec:
  ingressClassName: nginx
  tls:
    - hosts:
        - agent-router.example.com
      secretName: agent-router-tls
  rules:
    - host: agent-router.example.com
      http:
        paths:
          - path: /route
            pathType: Prefix
            backend:
              service:
                name: agent-router
                port:
                  number: 8080
          - path: /feedback
            pathType: Prefix
            backend:
              service:
                name: agent-router
                port:
                  number: 8080
          - path: /agents
            pathType: Prefix
            backend:
              service:
                name: agent-router
                port:
                  number: 8080
          - path: /healthz
            pathType: Prefix
            backend:
              service:
                name: agent-router
                port:
                  number: 8080
          - path: /readyz
            pathType: Prefix
            backend:
              service:
                name: agent-router
                port:
                  number: 8080
          # /metrics is intentionally excluded from the external Ingress.
          # Scrape it through an internal service or a ServiceMonitor.
          - path: /docs
            pathType: Prefix
            backend:
              service:
                name: agent-router
                port:
                  number: 8080
          - path: /openapi.json
            pathType: Exact
            backend:
              service:
                name: agent-router
                port:
                  number: 8080
```

### Step 7 - Replace `sonar-project.properties`
```properties
sonar.projectKey=agent-router
sonar.projectName=agent-router
sonar.sources=agent_router
sonar.tests=tests
sonar.test.inclusions=tests/**/*.py
sonar.projectVersion=1.0
sonar.exclusions=agent_router/__init__.py,agent_router/main.py
sonar.python.version=3.12
sonar.python.coverage.reportPaths=coverage.xml
```

### Step 8 - Create or update `config/runtime-config.example.yaml`

```yaml
# Deployment overrides. Local development uses PORT=3721 from .env.example;
# container deployments typically expose the app on port 8080 instead.
# This file is a reference example only. Copy these keys into your ConfigMap,
# secret manager, or CI/CD environment variables; it is not auto-loaded.
PORT: "8080"
DB_PATH: "/data/agent-router.db"
EMBED_PROVIDER: "mock"
BANDIT_ALPHA: "0.2"
# To use local ONNX embeddings instead of the mock provider:
# EMBED_PROVIDER: "onnx_local"
# EMBED_MODEL_PATH: "/opt/app/models/bge-small-en-v1.5"
```

### Step 9 - Scaffold directory tree

```bash
mkdir -p agent_router migrations/versions models \
         tests/unit tests/integration tests/load
touch agent_router/__init__.py \
      agent_router/main.py \
      agent_router/config.py
touch agent_router/db.py \
      agent_router/metrics.py \
      agent_router/schemas.py
touch agent_router/embed.py \
      agent_router/rules.py \
      agent_router/semantic.py
touch agent_router/bandit.py \
      agent_router/combiner.py \
      agent_router/router.py
touch agent_router/feedback.py
touch tests/__init__.py tests/unit/__init__.py tests/integration/__init__.py
touch migrations/__init__.py
# Preserve the directory in git; the 67MB ONNX binary is gitignored.
touch models/.gitkeep
```

### Step 10 - Write `agent_router/main.py`

```python
"""Agent Router FastAPI application entry point."""
from fastapi import FastAPI

app = FastAPI(title="Agent Router", version="1.0.0")
```

### Step 11 - Write `agent_router/__init__.py`
```python
"""Agent Router package - configures structured logging on import."""
import logging
import os

import structlog


def configure_logging() -> None:
    """Configure structlog with JSON (prod) or console (dev) output."""
    level = os.getenv("LOG_LEVEL", "info").upper()
    shared: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
    ]
    if os.getenv("LOG_FORMAT", "json") == "console":
        processors = [*shared, structlog.dev.ConsoleRenderer()]
    else:
        processors = [*shared, structlog.processors.JSONRenderer()]
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelName(level)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
    )


configure_logging()
```

### Step 12 - Write `conftest.py`
```python
"""Shared pytest fixtures for the agent-router test suite."""

from pathlib import Path
from typing import Iterator

import pytest


@pytest.fixture
def tmp_db_path(tmp_path: Path) -> Iterator[Path]:
    """Return a path to a fresh temporary SQLite database under pytest cleanup."""
    yield tmp_path / "agent-router-test.db"
```

### Step 13 - Write `.env.example`
```bash
# Agent Router - local development environment variables.
# Copy to .env and fill in values. Never commit .env to git!

LOG_LEVEL=info
LOG_FORMAT=console
PORT=3721
EMBED_PROVIDER=mock
DB_PATH=./data/agent-router.db
EMBED_MODEL_PATH=./models/bge-small-en-v1.5
BANDIT_ALPHA=0.2
```

### Step 14 - Install and validate
```bash
uv sync                         # resolves from the default package index; generates uv.lock
uv run pre-commit install       # installs git hook
uv run ruff check .
uv run ruff format --check .
uv run mypy agent_router/ --strict
uv run pytest
```

`pytest` collects **0 tests** - expected and correct.
`uv.lock` is generated by `uv sync`; **commit it** for reproducible Docker builds.
If `mypy` reports missing stubs for `structlog` or `fastapi`, add
`ignore_missing_imports = true` temporarily and record the deviation in `PROGRESS.md`.

---

### Step 15 - Create `PROGRESS.md`
Copy `AGENT-ROUTER-PROGRESS-TEMPLATE.md` → `PROGRESS.md`, then edit:
1. "Active Phase" → `P01 - Pydantic Schemas + Configuration`
2. Check `[x]` P00 - Project Skeleton
3. Update "Last Commit" message
4. Confirm the "Project Constants" table reflects the split between local/default values and container deployment overrides.
5. "Key Decisions & Deviations" - replace `_none yet_` with:
   - P00: Local/default port remains 3721 via `Settings.port`; generic deployment manifests expose port 8080 via `PORT=8080`.
   - P00: Deleted Flask/Connexion starter kit artifacts if present: app_server/, api-spec.yaml, requirements.txt. Repo was initialised from gpt-python-restservice-20.
   - P00: Replaced pyright/basedpyright pre-commit hook with mypy --strict. basedpyright was absent from dev deps and caused hook failures on every commit.
   - P00: Dependency installs use the default public package index, with optional mirror/proxy overrides documented for constrained environments. uv.lock committed for reproducible CI/Docker builds.

### Step 16 - Commit
```bash
git add -A
git commit -m "feat: initialise project skeleton with tooling and empty structure"
```

## Done when
- `ls app_server/ 2>&1` → "No such file or directory".
- `ls agent_router/` → shows all 12 module stubs.
- `grep fastapi pyproject.toml` → shows the pinned dep.
- `uv run ruff check .` exits 0.
- `uv run mypy agent_router/ --strict` exits 0.
- `uv run pytest` → 0 tests collected, exits 0.
- `PROGRESS.md` exists with `Active Phase: P01` and the local-vs-container-deployment port split recorded.
- `uv.lock` exists and is included in the git commit.
- `git log --oneline` shows exactly 2 commits.

---

## Next
Land P00 on the shared base branch, then continue the shared base stream with
**P01-schemas.md**.
