# Prometheus and Locust Setup

This repository now includes the files needed to run **Prometheus scraping** and **Locust load testing** against the Agent Router service on a Mac mini.

## What changed

### Added files

- [./deploy/prometheus.yml](./deploy/prometheus.yml)
- [./tests/load/locustfile.py](./tests/load/locustfile.py)

### Updated files

- [./deploy/docker-compose.yml](./deploy/docker-compose.yml)
- [./pyproject.toml](./pyproject.toml)
- [./Makefile](./Makefile)

## Why these changes were needed

- **Prometheus config** was missing, so there was no repo-managed scrape definition.
- **Locust test file** was missing, so there was no repo-managed load test entrypoint.
- **Dependency wiring** for Locust was missing from [./pyproject.toml](./pyproject.toml).
- **Compose** only started the app and did not include Prometheus.
- **Make targets** did not include shortcuts for Prometheus or Locust.

## Files in detail

## [./deploy/prometheus.yml](./deploy/prometheus.yml)

This is the Prometheus scrape configuration used by Docker Compose.

- **Job name**: `agent-router`
- **Metrics path**: `/metrics`
- **Scrape target**: `agent-router:3721`

That target is correct when Prometheus runs in the same Compose network as the app.

## [./tests/load/locustfile.py](./tests/load/locustfile.py)

This Locust file is designed for the current API behavior.

It includes:

- **`CatalogUser`**: exercises `GET /healthz`, `GET /readyz`, `GET /metrics`, `GET /agents`, and `GET /agents/rules`
- **`RoutingUser`**: upserts a test agent, calls `POST /route`, stores returned `request_id` values, and submits `POST /feedback`

The file seeds an agent so route requests have a valid catalog to work with.
It also validates startup seeding, verifies routed responses include a `request_id` and `primary.agent_id`, and treats stale feedback (`410`) as an expected outcome instead of a load-test failure.

## [./pyproject.toml](./pyproject.toml)

A new dependency group was added:

```toml
[dependency-groups]
load = [
    "locust>=2.37,<3",
]
```

This allows Locust to run with:

```bash
uv run --group load locust --help
```

## [./deploy/docker-compose.yml](./deploy/docker-compose.yml)

Compose now starts:

1. **`agent-router`** on port `3721`
2. **`prometheus`** on port `9090`

Prometheus mounts [./deploy/prometheus.yml](./deploy/prometheus.yml) and stores its data in a named volume.

The Compose service also now:

- waits for `agent-router` to become healthy before Prometheus starts
- retains Prometheus data for `15d`
- binds the app to `127.0.0.1:3721` and Prometheus to `127.0.0.1:9090` so both are reachable through SSH tunneling but not exposed to the whole network by default

## [./Makefile](./Makefile)

New targets:

```makefile
monitoring-up
load-test
load-test-ui
```

## Mac mini deployment options

## Option 1: Docker Compose for app + Prometheus, Locust on demand

This is the most convenient setup for a Mac mini you SSH into.

### Start the stack

```bash
docker compose -f deploy/docker-compose.yml up -d --build
```

Or with the Makefile shortcut:

```bash
make monitoring-up
```

### Verify it

```bash
curl http://127.0.0.1:3721/healthz
curl http://127.0.0.1:3721/metrics | head
curl http://127.0.0.1:9090/-/healthy
```

### Open Prometheus

- **UI**: `http://<mac-mini>:9090`
- If using SSH tunneling:

```bash
ssh -L 9090:127.0.0.1:9090 -L 3721:127.0.0.1:3721 <user>@<mac-mini>
```

## Option 2: Run app directly with `uv`, run Prometheus separately

If you do not want Docker for the app:

```bash
uv sync
export EMBED_PROVIDER=mock
uv run uvicorn agent_router.main:app --host 0.0.0.0 --port 3721
```

If Prometheus runs outside Compose, the scrape target in [./deploy/prometheus.yml](./deploy/prometheus.yml) should be changed from `agent-router:3721` to either:

- `127.0.0.1:3721` when Prometheus runs directly on the Mac mini
- `host.docker.internal:3721` when Prometheus runs in Docker and the app runs on the host

## Running Locust on the Mac mini

Install dependencies:

```bash
uv sync
```

Run Locust headless:

```bash
uv run --group load locust -f tests/load/locustfile.py \
  --headless -u 50 -r 5 -t 60s \
  --html=load_report.html --host=http://127.0.0.1:3721
```

Run Locust with the web UI:

```bash
uv run --group load locust -f tests/load/locustfile.py --host=http://127.0.0.1:3721
```

Then access:

- **Locust UI**: `http://<mac-mini>:8089`

Or use SSH tunneling:

```bash
ssh -L 8089:127.0.0.1:8089 <user>@<mac-mini>
```

## Recommended workflow for your Mac mini

1. Clone the repo
2. Run `uv sync`
3. Start `docker compose -f deploy/docker-compose.yml up -d --build`
4. Confirm the app at `127.0.0.1:3721` and Prometheus at `127.0.0.1:9090`
5. Use SSH port forwarding when connecting from another machine
6. Run Locust from the repo only when you want load

## Notes

- **`EMBED_PROVIDER=mock`** is the easiest setup for Prometheus and Locust validation.
- If you later switch to `onnx_local`, download the model with `make download-model`.
- The existing application already exposes Prometheus metrics at `GET /metrics`; this change adds the missing repo-managed runtime files around that endpoint.
