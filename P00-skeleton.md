# P00 - Project Skeleton (Pre-flight + Scaffold)
**Commit message:** `feat: initialise project skeleton with tooling and empty structure`

---

## Recovery check
If resuming after a context reset:
Open `PROGRESS.md` at the top and continue from the first unchecked item. If `PROGRESS.md` does not exist yet, start from step 0.

> **Context:** You are working **inside the `agent-router` GitHub repo**.
> The repo was initialised from a Flask/Connexion starter kit that is entirely
> incompatible with this FastAPI project. P00 removes it and replaces it with
> the correct scaffold. There is already one git commit.

## Todos
- [ ] Delete `app_server/`, `api-spec.yaml`, `requirements.txt`
- [ ] Rewrite `pyproject.toml` (all deps, tool config, Walmart uv index)
- [ ] Update `.gitignore` (add `models/**`, `.env`, `.mypy_cache/`, db files)
- [ ] Update `.pre-commit-config.yaml` (fix all `app_server/` refs, swap pyright → mypy)
- [ ] Update `Dockerfile` (Python 3.12, uv, `/data` volume, fix coverage target)
- [ ] Update `kitt.yml` (probes `/health` → `/healthz` + `/readyz`, memory/cpu, entrypoint)
- [ ] Update `sr.yaml` (replace file/products URIs with agent-router API paths)
- [ ] Replace `sonar-project.properties` (correct source paths and Python version)
- [ ] Update `ccm/NON-PROD-1.0-ccm.yml` (replace `defaultFileStorage` config)
- [ ] Scaffold `agent_router/` package and all directory structure
- [ ] Write `agent_router/main.py`, `agent_router/__init__.py`, `conftest.py`, `.env.example`
- [ ] `uv sync` (generates `uv.lock`), `uv run pre-commit install`
- [ ] Toolchain validation — ruff, mypy, pytest all exit 0
- [ ] Create `PROGRESS.md`, record port-8080 deviation
- [ ] `git add -A && git commit`


## What you are building
A clean, runnable scaffold with no business logic - only correct structure, verified tooling, and aligned infrastructure. The Flask starter kit is gone.
**Key architectural decision (record in PROGRESS.md):** The SDD defaults to port **3721**. WCNP (`kitt.yml`, `sr.yaml`, Istio) is already wired for **8080**.
Port **8080 wins**. `Settings.port` keeps its default of 3721 so the design doc stays accurate; `kitt.yml` passes `PORT=8080` as an env var.

## Steps

### Step 0 - Delete starter kit artifacts
```bash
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
    "ruff>=0.4",
    "mypy>=1.10",
    "freezegun>=1.5",
    "pre-commit>=3.7",
    "pre-commit-hooks>=4.6",
    "bandit>=1.7",
    "interrogate>=1.7",
    "xenon>=0.9",
    "vulture>=2.11",
]


[tool.uv]
index-url = "https://pypi.ci.artifacts.walmart.com/artifactory/api/pypi/external-pypi/simple"
allow-insecure-host = ["pypi.ci.artifacts.walmart.com"]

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

### Step 4 - Update `Dockerfile`

Apply these targeted replacements.

**a)** Change Python version tag: `python:3.11-slim-bullseye` → `python:3.12-slim-bullseye`.

**b)** Insert uv installation and `/data` creation **before** `USER 10000`.
Find the line `USER 10000` and insert above it:
```dockerfile
# Install uv via Walmart PyPI mirror (must run as root before USER drop).
RUN pip install uv
# Create SQLite data volume mount point with correct ownership.
RUN mkdir -p /data && chown 10000:10001 /data
```

**c)** Replace the entire block from `COPY . /opt/app` through `RUN chown -R 10000:10001 /opt/app/files` with:
```dockerfile
COPY . /opt/app
WORKDIR /opt/app
# pyproject.toml [tool.uv] configures the Walmart PyPI mirror.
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

### Step 5 - Update `kitt.yml`
**a)** `pythonEntryPointFile: app_server` → `pythonEntryPointFile: agent_router`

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

**d)** After `apmId: "0000"` add an inline comment:
```yaml
apmId: "0000"  # TODO: replace with real APM ID before first WCNP deployment
```

### Step 6 - Update `sr.yaml`

Replace the entire `passthroughURIs:` list (from the first `- uri: "/ui/*` through the last entry before `# Uncomment below section`) with:
```yaml
passthroughURIs:
  - uri: "/route"
    methods: [POST]
  - uri: "/feedback"
    methods: [POST]
  - uri: "/agents"
    methods: [GET]
  - uri: "/agents/.*"
    methods: [GET, PUT, DELETE]
  - uri: "/agents/rules"
    methods: [GET, PUT]
  - uri: "/healthz"
    methods: [GET]
  - uri: "/readyz"
    methods: [GET]
  - uri: "/metrics"
    methods: [GET]
  - uri: "/docs"
    methods: [GET]
  - uri: "/openapi.json"
    methods: [GET]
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

### Step 8 - Update `ccm/NON-PROD-1.0-ccm.yml`

**a)** Under `configDefinitions.application.properties`, replace the `defaultFileStorage:` property block with:

```yaml
embedProvider:
  description: "Embedding backend: onnx_local (production) or mock (testing)"
  type: "STRING"
  kind: "SINGLE"
  defaultValue: "onnx_local"
embedModelPath:
  description: "Path to ONNX model directory (bge-small-en-v1.5)"
  type: "STRING"
  kind: "SINGLE"
  defaultValue: "/opt/app/models/bge-small-en-v1.5"
banditAlpha:
  description: "LinUCB exploration coefficient (0.0=greedy, higher=explore)"
  type: "STRING"
  kind: "SINGLE"
  defaultValue: "0.2"
```

**b)** Under `configOverrides.application`, replace `defaultFileStorage: "/opt/app/files"` with:
```yaml
embedProvider: "onnx_local"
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

import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def tmp_db_path() -> Path:
    """Return a path to a fresh, empty temporary SQLite database file."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        return Path(f.name)
```

### Step 13 - Write `.env.example`
```bash
# Agent Router - local development environment variables.
# Copy to .env and fill in values. Never commit .env to git!

LOG_LEVEL=info
LOG_FORMAT=console
PORT=8080
EMBED_PROVIDER=mock
DB_PATH=./data/agent-router.db
EMBED_MODEL_PATH=./models/bge-small-en-v1.5
```

### Step 14 - Install and validate
```bash
uv sync                         # reads [tool.uv] index; generates uv.lock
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
4. "Project Constants" table: `Service port | 3721` → `Service port | 8080`
5. "Key Decisions & Deviations" - replace `_none yet_` with:
   - P00: Port 8080 chosen over SDD default 3721. WCNP/kitt.yml/sr.yaml are wired for 8080. Settings port default stays at 3721 so the design doc stays accurate; kitt.yml passes PORT=8080 at deploy time.
   - P00: Deleted Flask/Connexion starter kit: app_server/, api-spec.yaml, requirements.txt. Repo was initialised from gtp-python-restservice-20.
   - P00: Replaced pyright/basedpyright pre-commit hook with mypy --strict. basedpyright was absent from dev deps and caused hook failures on every commit.
   - P00: uv index configured in [tool.uv] pointing at Walmart external-pypi mirror. uv.lock committed for reproducible CI/Docker builds.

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
- `PROGRESS.md` exists with `Active Phase: P01` and port-8080 deviation recorded.
- `uv.lock` exists and is included in the git commit.
- `git log --oneline` shows exactly 2 commits.

---

## Next
Open **P01-schemas.md** and begin immediately.
