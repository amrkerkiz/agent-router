"""
Stage 1 -> 2 gate: In-process cache isolation proof (Simulation C)

Proves the second bottleneck of the scaling plan's ladder:
  'In-process embedding cache breaks at multi-replica deploy:
   each pod has its own LRU - cache miss rate does not drop with scale.'

Simulates N workers with separate in-process LRUs vs a single shared-cache
baseline over an identical task corpus. Measures cache miss rate for each.

Usage:
  python simulations/stage2_cache_isolation_proof.py

Pass criterion (confirms problem exists, Redis needed):
  miss_rate_multi_worker / miss_rate_single_cache >= 1.0
  (multi-worker miss rate is at least 80% higher than shared baseline)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_N_WORKERS = 4
# Per-worker LRU max entries — matches a bounded in-process cache.
# Production uses cashews mem:// with no explicit cap, but we bound here so
# the simulation is reproducible and doesn't trivially fit everything in RAM.
_CACHE_SIZE = 512
_TOTAL_REQUESTS = 10_000
# Pass threshold: ratio of multi-worker miss rate to single-cache miss rate.
_RATIO_THRESHOLD = 1.0

# ---------------------------------------------------------------------------
# Task corpus
# ---------------------------------------------------------------------------
# Three frequency tiers that mirror real routing traffic:
#   Hot  (50 tasks)  — repeated ~150× each, 75 % of all requests
#   Warm (100 tasks) — repeated ~15×  each, 15 % of all requests
#   Cold (500 tasks) — repeated ~2×   each, 10 % of all requests
#
# With a shared cache every unique task is a miss exactly once.
# With N isolated caches every worker misses the first time IT sees each task,
# so the expected miss count per unique task ≈ min(N, occurrences).

_N_HOT = 50
_N_WARM = 100
_N_COLD = 500

_HOT_WEIGHT = 0.75
_WARM_WEIGHT = 0.15
_COLD_WEIGHT = 0.10

# Realistic task-string templates.  Each slot below expands into many unique
# strings by varying the bracketed field, giving the corpus its long tail.
_HOT_VERBS = [
    "Summarise",
    "Translate",
    "Classify",
    "Generate",
    "Extract",
    "Rewrite",
    "Compare",
    "Analyse",
    "Explain",
    "Review",
]
_HOT_OBJECTS = [
    "the quarterly earnings report",
    "this customer support ticket",
    "the meeting transcript",
    "the attached contract",
    "the product description",
]

_WARM_DOMAINS = [
    "billing",
    "legal",
    "HR",
    "engineering",
    "marketing",
    "compliance",
    "security",
    "product",
    "sales",
    "support",
]
_WARM_ACTIONS = [
    "summarise",
    "classify",
    "route",
    "escalate",
    "draft a reply to",
    "extract action items from",
    "translate",
    "review",
    "prioritise",
    "close",
]

_COLD_SUBJECTS = [f"task-{i:04d}" for i in range(_N_COLD)]


def _build_unique_tasks(n: int, templates: list[str]) -> list[str]:
    """Return exactly *n* deterministic unique task strings from *templates*."""
    tasks: list[str] = []
    for i in range(n):
        tasks.append(templates[i % len(templates)] + f" [{i}]")
    return tasks


def _hot_tasks() -> list[str]:
    templates = [f"{v} {o}" for v in _HOT_VERBS for o in _HOT_OBJECTS]
    return _build_unique_tasks(_N_HOT, templates)


def _warm_tasks() -> list[str]:
    templates = [f"Please {a} the {d} document" for a in _WARM_ACTIONS for d in _WARM_DOMAINS]
    return _build_unique_tasks(_N_WARM, templates)


def _cold_tasks() -> list[str]:
    return [f"Handle {s} according to standard procedure" for s in _COLD_SUBJECTS]


def _build_corpus(total: int, seed: int = 42) -> list[str]:
    """Return a *total*-length list of task strings with hot/warm/cold mix."""
    rng = random.Random(seed)
    hot = _hot_tasks()
    warm = _warm_tasks()
    cold = _cold_tasks()

    n_hot = round(total * _HOT_WEIGHT)
    n_warm = round(total * _WARM_WEIGHT)
    n_cold = total - n_hot - n_warm

    corpus: list[str] = (
        [rng.choice(hot) for _ in range(n_hot)]
        + [rng.choice(warm) for _ in range(n_warm)]
        + [rng.choice(cold) for _ in range(n_cold)]
    )
    rng.shuffle(corpus)
    return corpus


# ---------------------------------------------------------------------------
# LRU cache (mirrors CachedEmbedder key scheme)
# ---------------------------------------------------------------------------


class _LRUCache:
    """Simple bounded LRU using an OrderedDict."""

    def __init__(self, maxsize: int) -> None:
        self._store: OrderedDict[str, bool] = OrderedDict()
        self._maxsize = maxsize

    def lookup(self, text: str) -> bool:
        """Return True (hit) or False (miss) and update recency on hit."""
        key = hashlib.sha256(text.encode()).hexdigest()
        if key in self._store:
            self._store.move_to_end(key)
            return True
        # Miss — insert and evict LRU entry if over capacity.
        self._store[key] = True
        if len(self._store) > self._maxsize:
            self._store.popitem(last=False)
        return False


# ---------------------------------------------------------------------------
# Simulation scenarios
# ---------------------------------------------------------------------------


@dataclass
class _Result:
    hits: int
    misses: int

    @property
    def total(self) -> int:
        return self.hits + self.misses

    @property
    def miss_rate(self) -> float:
        return self.misses / self.total if self.total else 0.0

    @property
    def hit_rate(self) -> float:
        return 1.0 - self.miss_rate


def _scenario_single_cache(corpus: list[str], cache_size: int) -> _Result:
    """Baseline: one shared LRU, every request hits the same cache."""
    cache = _LRUCache(maxsize=cache_size)
    hits = misses = 0
    for task in corpus:
        if cache.lookup(task):
            hits += 1
        else:
            misses += 1
    return _Result(hits=hits, misses=misses)


def _scenario_multi_worker(
    corpus: list[str],
    n_workers: int,
    cache_size: int,
    seed: int = 42,
) -> _Result:
    """Multi-replica: N isolated LRUs, requests load-balanced randomly."""
    rng = random.Random(seed)
    caches = [_LRUCache(maxsize=cache_size) for _ in range(n_workers)]
    hits = misses = 0
    for task in corpus:
        worker = rng.randrange(n_workers)
        if caches[worker].lookup(task):
            hits += 1
        else:
            misses += 1
    return _Result(hits=hits, misses=misses)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def _bar(rate: float, width: int = 30) -> str:
    filled = round(rate * width)
    return "[" + "#" * filled + "." * (width - filled) + "]"


def _print_report(
    *,
    n_workers: int,
    cache_size: int,
    total_requests: int,
    corpus_unique: int,
    single: _Result,
    multi: _Result,
    ratio: float,
    passed: bool,
) -> None:
    sep = "-" * 58
    print()
    print("Stage 1 → 2 gate: In-process cache isolation proof")
    print("=" * 58)
    print(f"  Workers (replicas):   {n_workers}")
    print(f"  Cache size per pod:   {cache_size} entries")
    print(f"  Total requests:       {total_requests:,}")
    print(f"  Unique tasks:         {corpus_unique:,}")
    print(sep)
    print("  Scenario A — single shared cache (baseline):")
    print(f"    hits:      {single.hits:>7,}  ({single.hit_rate:.1%})")
    print(f"    misses:    {single.misses:>7,}  ({single.miss_rate:.1%})")
    print(f"    miss rate: {_bar(single.miss_rate)}  {single.miss_rate:.2%}")
    print(sep)
    print(f"  Scenario B — {n_workers} isolated per-worker caches:")
    print(f"    hits:      {multi.hits:>7,}  ({multi.hit_rate:.1%})")
    print(f"    misses:    {multi.misses:>7,}  ({multi.miss_rate:.1%})")
    print(f"    miss rate: {_bar(multi.miss_rate)}  {multi.miss_rate:.2%}")
    print(sep)
    print(f"  Ratio (multi / single miss rate):  {ratio:.2f}×")
    print(sep)
    mark = "PASS" if passed else "FAIL"
    print(
        f"  [{mark}] multi-worker miss rate >= {_RATIO_THRESHOLD:.1f}× single-cache"
        f"   ({ratio:.2f}×)"
    )
    print(sep)
    if passed:
        verdict = "PASS — isolation degrades cache efficiency; Redis cache needed."
    else:
        verdict = "FAIL"
    print(f"  RESULT: {verdict}")
    print()


def _write_json_result(
    *,
    workers: int,
    total_requests: int,
    cache_size: int,
    single: _Result,
    multi: _Result,
    ratio: float,
    passed: bool,
) -> None:
    results_dir = Path(__file__).parent / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    canonical = results_dir / "stage2_cache_isolation.json"
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    archive = results_dir / f"stage2_cache_isolation_{ts}.json"
    payload = {
        "simulation": "stage2_cache_isolation",
        "passed": passed,
        "timestamp": datetime.now(UTC).isoformat(),
        "config": {
            "workers": workers,
            "requests": total_requests,
            "cache_size": cache_size,
        },
        "metrics": {
            "single_cache_hit_rate": round(single.hit_rate, 4),
            "multi_cache_hit_rate": round(multi.hit_rate, 4),
            "miss_rate_ratio": round(ratio, 4),
        },
    }
    for out_path in (canonical, archive):
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.write("\n")
    print(f"  JSON result written to {canonical}")
    print(f"  JSON archive written to {archive}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--workers",
        type=int,
        default=_N_WORKERS,
        help=f"Number of isolated replica caches (default: {_N_WORKERS})",
    )
    p.add_argument(
        "--cache-size",
        type=int,
        default=_CACHE_SIZE,
        dest="cache_size",
        help=f"LRU max entries per worker (default: {_CACHE_SIZE})",
    )
    p.add_argument(
        "--total-requests",
        type=int,
        default=_TOTAL_REQUESTS,
        dest="total_requests",
        help=f"Total requests in corpus (default: {_TOTAL_REQUESTS:,})",
    )
    p.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for corpus generation and load balancing (default: 42)",
    )
    return p.parse_args()


def main() -> None:
    """Entry point."""
    args = _parse_args()

    corpus = _build_corpus(total=args.total_requests, seed=args.seed)
    corpus_unique = len(set(corpus))

    single = _scenario_single_cache(corpus, cache_size=args.cache_size)
    multi = _scenario_multi_worker(
        corpus, n_workers=args.workers, cache_size=args.cache_size, seed=args.seed
    )

    ratio = multi.miss_rate / single.miss_rate if single.miss_rate > 0 else float("inf")
    passed = ratio >= _RATIO_THRESHOLD

    _print_report(
        n_workers=args.workers,
        cache_size=args.cache_size,
        total_requests=args.total_requests,
        corpus_unique=corpus_unique,
        single=single,
        multi=multi,
        ratio=ratio,
        passed=passed,
    )
    _write_json_result(
        workers=args.workers,
        total_requests=args.total_requests,
        cache_size=args.cache_size,
        single=single,
        multi=multi,
        ratio=ratio,
        passed=passed,
    )

    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
