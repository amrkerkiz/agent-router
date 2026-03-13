# Agent Router Progress

Active Phase: P12 - Learning Loop Integration Test
Last Commit: feat: production hardening with rate limiting, timeout, graceful shutdown
Active Stream: shared-base
Branch: shared-base

## Checklist

- [x] P00 - Project Skeleton
- [x] P01 - Pydantic Schemas + Configuration
- [x] P02 - SQLite Database Layer + Alembic Migration
- [x] P03 - FastAPI Skeleton + Prometheus Metrics
- [x] P04 - Embedding Layer
- [x] P05 - Rule Engine
- [x] P06 - Semantic Scorer
- [x] P07 - Agent + Rule CRUD
- [x] P08 - LinUCB Bandit
- [x] P09 - Route Pipeline
- [x] P10 - Feedback Processing
- [x] P11 - Hardening
- [ ] P12 - Learning Loop Integration Test
- [ ] P13 - Acceptance Test Suite
- [ ] P14 - Docker, CI, and README
- [ ] P15 - Eval Harness + HTML Report

## Project Constants

| Key | Value |
| --- | --- |
| Local/default port (`Settings.port`) | 3721 |
| Container/deployment port | 8080 |
| Default embed provider (`Settings`) | mock |
| Deployment embed provider | onnx_local |
| Default DB path (`Settings.db_path`) | `./data/agent-router.db` |
| Container DB path override | `/data/agent-router.db` |

## Key Decisions & Deviations

- P00: Local/default port remains 3721 via `Settings.port`; generic deployment manifests override to port 8080 via `PORT=8080`.
- P00: Deleted Flask/Connexion starter kit artifacts if present: `app_server/`, `api-spec.yaml`, `requirements.txt`. Repo was initialised from `gpt-python-restservice-20`.
- P00: Replaced pyright/basedpyright pre-commit hook with `mypy --strict`. basedpyright was absent from dev deps and caused hook failures on every commit.
- P00: Dependency installs now use the default public package index and `uv.lock` is committed for reproducible CI/Docker builds.
- P00: Build and runtime docs now describe optional mirror/proxy overrides generically instead of assuming a vendor-specific network.

## Notes

- Update this file at the end of every phase.
- If work resumes after interruption, read this file first.
