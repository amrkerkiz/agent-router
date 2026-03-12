# Agent Router - Autonomous Build Entry Point

> **You are an autonomous agent.** Read this file, then immediately begin P00.
> You do not need to wait for user input between phases. After each phase
> is done and committed, read the next phase file and continue.
> Ask the user a question only when you genuinely cannot proceed without
> their input (e.g. a missing secret, ambiguous requirement, or blocked port).

## What you are building

A production-ready **Agent Router** microservice built **inside this existing agent-router GitHub repo**. Some copies of this repo may still contain artifacts from the Flask/Connexion starter kit (`gpt-python-restservice-20`) that originally seeded the project; other copies may already be reduced to the planning docs only. P00 reconciles the repo to the correct FastAPI scaffold in either case, deleting incompatible starter artifacts if they are still present and creating the required files if they are missing.

The service routes LLM task requests to the best agent via semantic similarity + a Linear UCB bandit that learns from feedback.

**Tech stack:** Python 3.12 • FastAPI • SQLite/aiosqlite • fastembed (ONNX) • numpy • Prometheus metrics • structlog • Alembic migrations • uv.

**Walmart network note:** `uv` uses the internal PyPI mirror configured in `[tool.uv]` in `pyproject.toml`. `pip` does **not** read `[tool.uv]`; when using `pip`, pass the Walmart mirror explicitly (for example with `--index-url` and `--trusted-host`). Do not pull from `ghcr.io`, `hub.docker.com`, or `huggingface.co` without the sysproxy env vars (`HTTP_PROXY=http://sysproxy.wal-mart.com:8080`).

**Shell note:** Unless a phase says otherwise, shell snippets are written in **bash-style syntax**. If you are operating from Windows/PowerShell, translate them to the PowerShell equivalent or run them inside a POSIX-compatible shell.

## Your workflow

Read phase file → Write failing tests → Implement → All tests pass
→ mypy --strict exits 0 → ruff exits 0
→ Update PROGRESS.md → Commit → Read NEXT phase file → repeat

**Do not** read ahead into later phase files. Each file tells you exactly what to build in that phase and which file to open next.

## The 16-phase build plan

| File | Phase |
| --- | --- |
| `P00-skeleton.md` | Project skeleton, tooling, directory structure |
| `P01-schemas.md` | Pydantic schemas + Settings |
| `P02-database.md` | SQLite layer + Alembic migrations |
| `P03-http-skeleton.md` | FastAPI skeleton, all endpoints stubbed, Prometheus |
| `P04-embeddings.md` | Embedding layer (Mock + FastEmbed + cache) |
| `P05-rules.md` | Rule engine (5 rule types, hot-reload) |
| `P06-semantic.md` | Semantic scorer (cosine similarity + anchors) |
| `P07-crud.md` | Agent + Rule CRUD endpoints |
| `P08-bandit.md` | LinUCB bandit (JL projection, NaN guard, persistence) |
| `P09-route.md` | Score combiner + full `/route` pipeline |
| `P10-feedback.md` | Feedback endpoint + async bandit update loop |
| `P11-hardening.md` | Rate limiting, graceful shutdown, timeouts, readyz |
| `P12-integration.md` | Learning loop integration test |
| `P13-acceptance.md` | Acceptance criteria suite for currently specified ACs; documents remaining AC gaps |
| `P14-docker.md` | Docker, CI, README |
| `P15-eval.md` | Eval harness + HTML presentation report |

All files are in the same directory as this file.

## PROGRESS.md - your state file

At the end of P00, copy `AGENT-ROUTER-PROGRESS-TEMPLATE.md` → `PROGRESS.md` in the repo root (same directory as `pyproject.toml`). Update it after every phase. If you restart or lose context, read it first.

Format:

```
Active Phase: P01 - Pydantic Schemas + Configuration
Last commit: feat: initialise project skeleton with tooling and empty structure
Checklist:
[x] P00 - Project Skeleton
[ ] P01 - Pydantic Schemas + Configuration
```

## Conventions (apply throughout all phases)

- **TDD strictly.** Write all tests first, confirm they fail, then implement.
- **BDD naming.** `test_given_<state>_when_<action>_then_<outcome>`
- **One commit per phase.** Use the exact commit message from each phase file.
- **No TODOs.** If it's out of scope for this phase, leave it out entirely.
- **No stubs.** Every committed function does what its signature says.
- **YAGNI.** Only implement what a failing test requires.
- **DRY.** Three or more identical assertions → extract a helper.
- **Strict types.** `uv run mypy agent_router/ --strict` must exit 0.
- **Linting.** `uv run ruff check .` && `uv run ruff format --check .` must exit 0.
- **Always `git add -A`** so `PROGRESS.md` is included in every commit.
- **Files ≤ 600 lines.** Split into submodules if a file would exceed this.

## When to ask the user

Ask a question **only** if:
1. A required secret or credential is missing (API key, DB URL, etc.)
2. A port is already in use and you cannot resolve it yourself.
3. A requirement is genuinely ambiguous and the decision affects the schema or API contract.

For everything else - version pins, implementation choices, test design - make a reasonable decision, proceed, and note it in `PROGRESS.md` under "Key Decisions & Deviations".

## Start now

Open `P00-skeleton.md` and begin.
