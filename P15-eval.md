# P15 - Eval Harness + HTML Presentation Report

**Commit message:** `feat: add eval harness and HTML presentation report`

## Recovery check
Read `PROGRESS.md` – If Active Phase is P15, check your Todo tool and continue from the first unchecked item.

## Todos – create these before writing any code
- [ ] Create `eval/` directory **inside the repo root** (`mkdir -p eval`)
- [ ] Write `eval/pyproject.toml`, then run `cd eval && uv venv --python 3.11 && uv sync`
- [ ] Implement `eval/eval/agents.py` (`ModelTier`, `Agent`, `AGENTS` registry)
- [ ] Implement `eval/eval/dataset.py` (80-task benchmark, 10 per agent)
- [ ] Implement `eval/eval/routers.py` (`RandomRouter`, `SemanticRouter`, `LinUCBRouter`)
- [ ] Implement `eval/eval/calibration.py` (Pareto curve, `recommend_threshold()`)
- [ ] Implement `eval/eval/benchmark.py` (static eval, online sim, wall-clock profiler)
- [ ] Implement `eval/eval/report.py` (self-contained HTML, all 10 sections)
- [ ] Implement `eval/run_eval.py` (CLI with `--rounds`, `--reps`, `--out`)
- [ ] `uv run python run_eval.py --rounds 300 --reps 200` exits 0 in < 60s
- [ ] HTML report opens in browser with all 10 sections populated
- [ ] Add `tests/bench/test_router_perf.py` and `tests/load/locustfile.py` to service repo
- [ ] Update `PROGRESS.md` → P15 [x], Active Phase → complete
- [ ] Commit

## What you are building
A standalone `eval/` package under the repo root (no imports from `agent_router/`) that:
1. Simulates three routing strategies offline
2. Produces a single self-contained HTML report with empirical evidence: accuracy comparison, bandit learning curve, cost-savings analysis, routing latency percentiles, per-agent confusion matrix
3. Adds `pytest-benchmark` and `locust` targets to the main service

> **Scope constraints:**
> - `eval/` must NOT import anything from `agent_router/`
> - No `routell` dependency – adapt calibration methodology locally
> - Langfuse is opt-in via `--langfuse` flag; harness must work fully offline
> - `pytest-benchmark` and `locust` live in the **main service repo**, not in `eval/`

## File layout
```
agent-router/
  agent_router/
  tests/bench/
  └── test_router_perf.py   # pytest-benchmark for production router
  tests/load/
  └── locustfile.py         # Locust HTTP load test
  eval/                     # standalone eval package (kept in-repo for versioning)
    pyproject.toml
    run_eval.py
    eval/
      __init__.py
      agents.py
      dataset.py
      routers.py
      calibration.py
      benchmark.py
      report.py
```

### `eval/pyproject.toml`
```toml
[project]
name = "agent-router-eval"
version = "0.2.0"
requires-python = ">=3.11"
dependencies = [
    "numpy>=2.0",
    "scikit-learn>=1.5",
    "rich>=13",
]

[project.optional-dependencies]
langfuse = ["langfuse>=3"]

[build-system]
requires = ["setuptools>=68", "wheel"]
build-backend = "setuptools.build_meta"

# Walmart internal PyPI mirror - required on Walmart's network.
[tool.uv]
index-url = "https://pypi.ci.artifacts.walmart.com/artifactory/api/pypi/external-pypi/simple"
allow-insecure-host = ["pypi.ci.artifacts.walmart.com"]
```

> **Note:** No `fastembed`, `fastapi`, `sqlalchemy`, or `aiosqlite`. If any appear, the harness is broken.

### `eval/eval/agents.py`
```python
from dataclasses import dataclass

@dataclass(frozen=True)
class ModelTier:
    name: str
    input_cost_per_mtok: float
    output_cost_per_mtok: float

    def task_cost(self, input_tok: int = 1_000, output_tok: int = 500) -> float:
        return (input_tok * self.input_cost_per_mtok
                + output_tok * self.output_cost_per_mtok) / 1_000_000

TIERS: dict[str, ModelTier] = {
    "haiku": ModelTier("haiku",
        input_cost_per_mtok=0.25, output_cost_per_mtok=1.25),
    "sonnet": ModelTier("sonnet", input_cost_per_mtok=3.0, output_cost_per_mtok=15.0),
    "opus": ModelTier("opus",
        input_cost_per_mtok=15.0,
        output_cost_per_mtok=75.0),
}

@dataclass(frozen=True)
class Agent:
    id: str
    name: str
    tier: str
    anchors: tuple[str, ...]  # 10 representative task phrases
    expected_latency_ms: float

    def task_cost(self) -> float:
        return TIERS[self.tier].task_cost()

# Define 8 agents across 3 tiers with realistic anchor phrases
NATURAL_DISTRIBUTION = {
    "coder": 0.30, "tester": 0.25, "reviewer": 0.15,
    "debugger": 0.15, "architect": 0.05, "security": 0.03,
    "devops": 0.05, "analyst": 0.02,
}

AGENTS: list[Agent] = [
    Agent("coder", "Coder", "haiku",
        (
            "implement feature",
            "write function",
            "build api endpoint",
            "refactor module",
            "add database query",
            "integrate third party sdk",
            "write migration script",
            "optimize hot path",
            "add cli command",
            "update business logic",
        ), 800.0),
    Agent("tester", "Tester", "haiku",
        (
            "write unit tests",
            "add test coverage",
            "create integration test",
            "reproduce failing case",
            "write regression test",
            "test edge cases",
            "mock external api",
            "verify bug fix",
            "create fixture data",
            "improve assertions",
        ), 600.0),
    Agent("reviewer", "Reviewer", "sonnet",
        (
            "review pull request",
            "code review",
            "review architecture diff",
            "check correctness",
            "spot regression risks",
            "review refactor",
            "audit design tradeoffs",
            "inspect interface changes",
            "review migration plan",
            "validate implementation approach",
        ), 2000.0),
    Agent("debugger", "Debugger", "sonnet",
        (
            "fix bug",
            "debug issue",
            "trace stack trace",
            "diagnose failing request",
            "find root cause",
            "investigate crash",
            "debug memory leak",
            "reproduce intermittent failure",
            "analyze logs",
            "fix flaky behavior",
        ), 1500.0),
    Agent("architect", "Architect", "opus",
        (
            "design system",
            "architecture review",
            "plan service decomposition",
            "define platform strategy",
            "design event driven workflow",
            "choose persistence architecture",
            "review system boundaries",
            "propose scaling plan",
            "design multi tenant platform",
            "define long term roadmap",
        ), 5000.0),
    Agent("security", "Security", "opus",
        (
            "security audit",
            "penetration test",
            "threat model service",
            "review auth flow",
            "analyze secret handling",
            "investigate vulnerability",
            "review dependency risk",
            "assess attack surface",
            "validate encryption design",
            "write security recommendations",
        ), 4000.0),
    Agent("devops", "DevOps", "sonnet",
        (
            "deploy service",
            "kubernetes config",
            "fix ci pipeline",
            "write terraform module",
            "tune autoscaling",
            "debug deployment failure",
            "set up monitoring",
            "configure ingress",
            "manage release rollout",
            "improve build caching",
        ), 2000.0),
    Agent("analyst", "Analyst", "haiku",
        (
            "analyse data",
            "write report",
            "summarize findings",
            "compare experiment results",
            "identify trends",
            "build metric summary",
            "explain dashboard movement",
            "review product signals",
            "produce stakeholder brief",
            "document business insights",
        ), 700.0),
]
```

### `eval/eval/routers.py`
Three routers, all with the same interface:
```python
class RouterBase(Protocol):
    def route(self, task: str) -> str:
        """Return agent_id."""

    def update(self, agent_id: str, task: str, reward: float) -> None:
        """Called after outcome. No-op for static routers."""

class RandomRouter(RouterBase): ...

class SemanticRouter(RouterBase):
    """TF-IDF cosine similarity against agent anchor phrases.
    Uses sklearn TfidfVectorizer. No neural networks."""

class LinUCBRouter(RouterBase):
    """Simplified LinUCB on TF-IDF features (no JL projection needed here).
    Identical algorithm to agent_router/bandit.py but self-contained."""
```

### `eval/eval/report.py`
Generate a single self-contained HTML file with:

1. **Executive summary** – 3-bullet narrative, generated from results
2. **Accuracy comparison** – bar chart: Random vs Semantic vs LinUCB
3. **Cost savings** – dollar comparison across natural task distribution
4. **Bandit learning curve** – cumulative accuracy over 300 online rounds
5. **Latency percentiles** – p50/p95/p99 for routing decision time
6. **Per-agent confusion matrix** – heatmap of true vs predicted agent
7. **Calibration Pareto curve** – quality vs cost at different confidence thresholds
8. **Daily/monthly/annual savings estimate** – table based on `NATURAL_DISTRIBUTION`
9. **Architecture overview** – inline SVG diagram of the routing pipeline
10. **Methodology notes** – offline simulation caveats, next steps

All charts: `<canvas>` elements + a bundled Chart.js payload embedded inline in the generated HTML (no CDN or external network dependency). Wrap each canvas in a fixed-height `div` (e.g. `style="height: 320px"`) – Chart.js ignores `height` attribute when `responsive: true`.
The HTML must be entirely self-contained (no external CSS/JS files).
Practical approach: vendor a pinned `chart.min.js` into the eval package (for example Chart.js 4.4.x from the official distribution), or copy that exact source into a Python string constant, and inline the pinned payload into the generated HTML.
Walmart brand colours: primary `#005321`, accent `#ffc220`, error `#ea1100`, success `#2a8703`.

### `eval/run_eval.py`
```python
import argparse
from eval.benchmark import run_all
from eval.report import generate_report

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=300)
    parser.add_argument("--reps", type=int, default=200)
    parser.add_argument("--out", default="report.html")
    parser.add_argument("--langfuse", action="store_true")
    args = parser.parse_args()
    results = run_all(rounds=args.rounds, reps=args.reps)
    generate_report(results, output_path=args.out)
    print(f"Report written to {args.out}")
```

## Add to main service `pyproject.toml`
```toml
# Add these entries under the existing [dependency-groups] table.
load = ["locust>=2.28"]
bench = ["pytest-benchmark>=4.0"]
```

And to `Makefile`:
```makefile
bench:
	uv run --group bench pytest tests/bench/ -v --benchmark-autosave

load-test:
	uv run --group load locust -f tests/load/locustfile.py \
	    --html=load_report.html --host=http://localhost:3721 \
	    --headless -u 100 -r 10 -t 60s
```

## Verify and commit
```bash
cd eval
uv run python run_eval.py --rounds 300 --reps 200 --out report.html
# Open in browser (cross-platform):
python -m webbrowser report.html
# Back in main service repo root:
cd ..
uv run pytest tests/ -v --timeout=60
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add eval harness and HTML presentation report"
```

## Done when
- `run_eval.py --rounds 300 --reps 200` exits 0 in under 60 seconds.
- `report.html` opens and displays all 10 sections with populated charts.
- `eval` has zero imports from `agent_router/`.
- Full service test suite still passes.
- `PROGRESS.md` shows Active Phase = complete.

## Build complete
All 16 phases done. The Agent Router service is:
- Fully tested (unit + integration + acceptance criteria)
- Learns from feedback via a live LinUCB bandit
- Containerised and CI-ready
- Benchmarked with empirical evidence for stakeholder review

Great work. Ship it.

All three streams can now be merged back to the mainline branch.
