# Agent Router Progress

Active Phase: P00 - Project Skeleton (Pre-flight + Scaffold)
Last Commit: _none yet_
Active Stream: shared-base
Branch: _fill in current branch name_

## Checklist

- [ ] P00 - Project Skeleton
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
| Container/deployment port | 8080 |
| Default embed provider (`Settings`) | mock |
| Deployment embed provider | onnx_local |
| Default DB path (`Settings.db_path`) | `./data/agent-router.db` |
| Container DB path override | `/data/agent-router.db` |

## Key Decisions & Deviations

_none yet_

## Notes

- Update this file at the end of every phase.
- If work resumes after interruption, read this file first.
