# Agent Router - Autonomous Build Entry Point

> **You are an autonomous agent.** Read this file, then plan the shared base
> branch and the three execution streams before writing code.
> The root prompt files are a dependency graph, not a strict one-file queue.
> Multiple people or agents may work in parallel on separate branches once
> the prerequisite phases are complete.
> Ask the user a question only when you genuinely cannot proceed without
> their input (e.g. a missing secret, ambiguous requirement, or blocked port).

## What you are building

A production-ready **Agent Router** microservice built **inside this existing agent-router GitHub repo**. Some copies of this repo may still contain artifacts from the Flask/Connexion starter kit (`gpt-python-restservice-20`) that originally seeded the project; other copies may already be reduced to the planning docs only. P00 reconciles the repo to the correct FastAPI scaffold in either case, deleting incompatible starter artifacts if they are still present and creating the required files if they are missing.

The service routes LLM task requests to the best agent via semantic similarity + a Linear UCB bandit that learns from feedback.

**Tech stack:** Python 3.12 • FastAPI • SQLite/aiosqlite • fastembed (ONNX) • numpy • Prometheus metrics • structlog • Alembic migrations • uv.

**Walmart network note:** `uv` uses the internal PyPI mirror configured in `[tool.uv]` in `pyproject.toml`. `pip` does **not** read `[tool.uv]`; when using `pip`, pass the Walmart mirror explicitly (for example with `--index-url` and `--trusted-host`). Do not pull from `ghcr.io`, `hub.docker.com`, or `huggingface.co` without the sysproxy env vars (`HTTP_PROXY=http://sysproxy.wal-mart.com:8080`).

**Shell note:** Unless a phase says otherwise, shell snippets are written in **bash-style syntax**. If you are operating from Windows/PowerShell, translate them to the PowerShell equivalent or run them inside a POSIX-compatible shell.

## Your workflow

Choose the ready phase for your stream → Write failing tests → Implement
→ All tests pass → mypy --strict exits 0 → ruff exits 0
→ Update PROGRESS.md → Commit → Hand off or merge at the next checkpoint

You may read ahead across the root prompt files for planning. Do not start a
phase until its prerequisite phases have landed in the branch you are working on.

## Three-stream execution plan

Use this branch plan unless the user explicitly requests a different split:

| Branch | Phases | Notes |
| --- | --- | --- |
| Shared base | `P00 -> P01 -> P02 -> P03` | Build the common scaffold all other streams branch from. |
| Stream 1 - foundation-serving | `P09 -> P10` | Starts after Streams 2 and 3 are merged into a shared integration branch. |
| Stream 2 - routing-intelligence | `P04 -> P06 -> P08` | Owns embeddings, semantic scoring, and the bandit. |
| Stream 3 - rules-delivery | `P05 -> P07`, then `P11 -> P12 -> P13 -> P14 -> P15` | Starts with rules and CRUD, then resumes after Stream 1 lands. |

Important merge checkpoints:

1. Land `P00` through `P03` on the shared base branch first.
2. Fan out into Stream 2 and Stream 3 from that base.
3. Merge Streams 2 and 3 into an integration branch, then run Stream 1 (`P09`, `P10`).
4. Merge Stream 1, then finish Stream 3 (`P11` through `P15`).

Do not wait for one branch to finish all 16 prompts before integrating. `P09`
and later phases require intermediate work from the other streams.

## The 16-phase build plan

| File | Phase | Recommended branch |
| --- | --- | --- |
| `P00-skeleton.md` | Project skeleton, tooling, directory structure | Shared base |
| `P01-schemas.md` | Pydantic schemas + Settings | Shared base |
| `P02-database.md` | SQLite layer + Alembic migrations | Shared base |
| `P03-http-skeleton.md` | FastAPI skeleton, all endpoints stubbed, Prometheus | Shared base |
| `P04-embeddings.md` | Embedding layer (Mock + FastEmbed + cache) | Stream 2 |
| `P05-rules.md` | Rule engine (5 rule types, hot-reload) | Stream 3 |
| `P06-semantic.md` | Semantic scorer (cosine similarity + anchors) | Stream 2 |
| `P07-crud.md` | Agent + Rule CRUD endpoints | Stream 3 |
| `P08-bandit.md` | LinUCB bandit (JL projection, NaN guard, persistence) | Stream 2 |
| `P09-route.md` | Score combiner + full `/route` pipeline | Stream 1 |
| `P10-feedback.md` | Feedback endpoint + async bandit update loop | Stream 1 |
| `P11-hardening.md` | Rate limiting, graceful shutdown, timeouts, readyz | Stream 3 |
| `P12-integration.md` | Learning loop integration test | Stream 3 |
| `P13-acceptance.md` | Acceptance criteria suite for currently specified ACs; documents remaining AC gaps | Stream 3 |
| `P14-docker.md` | Docker, CI, README | Stream 3 |
| `P15-eval.md` | Eval harness + HTML presentation report | Stream 3 |

All files are in the same directory as this file.

## PROGRESS.md - your state file

At the end of P00, copy `AGENT-ROUTER-PROGRESS-TEMPLATE.md` → `PROGRESS.md` in the repo root (same directory as `pyproject.toml`). Update it after every phase. If you are working on a stream branch, keep the branch name and stream name current there too. If you restart or lose context, read it first.

Format:

```
Active Phase: P01 - Pydantic Schemas + Configuration
Last commit: feat: initialise project skeleton with tooling and empty structure
Active Stream: shared-base
Branch: your-branch-name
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

Start with `P00-skeleton.md` on the shared base branch.
