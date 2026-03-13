# Agent Router Progress

Active Phase: P01 - Pydantic Schemas + Configuration
Last Commit: feat: initialise project skeleton with tooling and empty structure
Active Stream: shared-base
Branch: shared-base

## Checklist

- [x] P00 - Project Skeleton
- [ ] P01 - Pydantic Schemas + Configuration
- [ ] P02 - SQLite Database Layer + Alembic Migration
- [ ] P03 - FastAPI Skeleton + Prometheus Metrics
- [ ] P04 - Embedding Layer
- [ ] P05 - Rule Engine
- [ ] P06 - Semantic Scorer
- [ ] P07 - Agent + Rule CRUD
- [ ] P08 - LinUCB Bandit
- [ ] P09 - Route Pipeline
- [ ] P10 - Feedback Processing
- [ ] P11 - Hardening
- [ ] P12 - Learning Loop Integration Test
- [ ] P13 - Acceptance Test Suite
- [ ] P14 - Docker, CI, and README
- [ ] P15 - Eval Harness + HTML Report

## Project Constants

| Key | Value |
| --- | --- |
| Local/default port (`Settings.port`) | 3721 |
| Deployment/WCNP port | 8080 |
| Default embed provider (`Settings`) | mock |
| Deployment embed provider | onnx_local |
| Default DB path (`Settings.db_path`) | `./data/agent-router.db` |
| Container DB path override | `/data/agent-router.db` |

## Key Decisions & Deviations

- P00: Local/default port remains 3721 via `Settings.port`; WCNP/kitt.yml/sr.yaml deploy on 8080 via `PORT=8080`.
- P00: Deleted Flask/Connexion starter kit artifacts if present: `app_server/`, `api-spec.yaml`, `requirements.txt`. Repo was initialised from `gpt-python-restservice-20`.
- P00: Replaced pyright/basedpyright pre-commit hook with `mypy --strict`. basedpyright was absent from dev deps and caused hook failures on every commit.
- P00: `uv` index is configured in `[tool.uv]` for the Walmart mirror and `uv.lock` is committed for reproducible CI/Docker builds.
- P00: Local setup required a temporary `UV_INDEX_URL=https://pypi.org/simple` override because the configured Walmart mirror hostname was unreachable from this environment.

## Notes

- Update this file at the end of every phase.
- If work resumes after interruption, read this file first.
