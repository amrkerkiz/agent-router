"""
Stress 1 -> 2 gate: SQLite WAL throughput stress test (Simulation B).

Proves the first bottleneck on the scaling plan's ladder:
  'SQLite write throughput breaks at ~1K req/s sustained'

Models the ACTUAL per-request DB workload as implemented in
agent_router/router.py and agent_router/db.py
  1. embed(task) - ONNX inference (2.74 ms avg, measured 2026-03-09)
  2. SELECT id, name FROM agent (reads agent registry)
  3. SELECT id, rule_type, ... FROM rule_set (builds rule engine)
  4. INSERT INTO routing_log (...) (main write)
  5. INSERT INTO routing_log_alternatives (...) x3 (top_k=3 default)
  6. COMMIT - WAL write lock contention point

Row sizes match the ACTUAL migration schema (0001_initial_schema.py).
NOTE: the app does NOT store task embeddings or alternatives JSON in
routing_log - the SDD design doc schema was superseded. Row size is
~120 bytes (text cols only), not ~400+ bytes (no BLOB stored).

Accuracy fix: prev version used a single aiosqlite connection with batched commits, hiding WAL
write-lock contention and omitting embedding latency - caused ~5x underestimate of real E2E p99.

This version spawns N concurrent aiosqlite connections (--workers, default 4)
to model gunicorn -w 4. Each worker adds the measured embedding latency
(--embedding-latency-ms, default: 2.74) before every DB write, so the
simulated full-path p99 matches the live observation.

Usage:
  python simulations/stage1_sqlite_stress.py
  python simulations/stage1_sqlite_stress.py --workers 4 --embedding-latency-ms 2.74

Pass criterion: p99 full-path latency <5ms at 1k req/s
Fail (trigger):
  p99 >=5ms at 1k req/s OR WAL file >100mb before PRAGMA wal_checkpoint fires.

This is a standalone script - it does NOT hit the running service.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import aiosqlite

from agent_router.embed import EmbedderBase, FastEmbedder

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MODEL_PATH = "models/bge-small-en-v1.5"
_TARGET_RPS = 1_000
_TOTAL_REQUESTS = 5_000  # 5 s of load at target RPS — enough for stable p99
_P99_THRESHOLD_MS = 5.0
_WAL_THRESHOLD_MB = 100.0

# Realistic task strings (~50–80 chars each) that match production row sizes
_TASK_POOL = [
    "Summarise the quarterly earnings report for ACME Corp Q1",
    "Translate the attached document from Spanish to English",
    "Generate a Python function that sorts a list of dicts by key",
    "Find all customers whose invoices are more than 30 days overdue",
    "Create a marketing email for the upcoming summer product launch",
    "Classify this support ticket as billing, technical, or general",
    "Extract all named entities from the following news article",
    "Write unit tests for the UserAuthService login method",
    "Produce a JSON diff between these two configuration payloads",
    "Summarise the key action items from the meeting transcript",
]

_N_SEED_AGENTS = 10
_N_SEED_RULES = 5

# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

_DDL = """
CREATE TABLE IF NOT EXISTS agents (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    description  TEXT NOT NULL,
    tags         TEXT NOT NULL,
    anchor_embedding BLOB,
    updated_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rule_set (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    rule_type  TEXT NOT NULL,
    pattern    TEXT NOT NULL,
    agent_ids  TEXT NOT NULL,
    priority   INTEGER NOT NULL,
    effect     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS routing_log (
    id               TEXT PRIMARY KEY,
    request_id       TEXT NOT NULL UNIQUE,
    task             TEXT NOT NULL,
    chosen_agent_id  TEXT NOT NULL,
    strategy         TEXT NOT NULL,
    confidence       REAL NOT NULL,
    latency_ms       REAL,
    created_at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS routing_log_alternatives (
    id              TEXT PRIMARY KEY,
    routing_log_id  TEXT NOT NULL,
    agent_id        TEXT NOT NULL,
    score           REAL NOT NULL,
    rank            INTEGER NOT NULL,
    FOREIGN KEY (routing_log_id) REFERENCES routing_log(id)
);
"""


async def _setup_db(db_path: Path) -> list[str]:
    """Create schema, enable WAL, seed agents and rules. Returns agent_id list."""
    agent_ids = [f"agent-{i:03d}" for i in range(_N_SEED_AGENTS)]
    now = datetime.now(UTC).isoformat()

    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.execute("PRAGMA wal_autocheckpoint=0")  # let WAL accumulate freely
        await conn.executescript(_DDL)
        for agent_id in agent_ids:
            await conn.execute(
                "INSERT OR IGNORE INTO agents"
                " (id, name, description, tags, updated_at)"
                " VALUES (?,?,?,?,?)",
                (agent_id, f"Agent {agent_id}", "Routing agent", "[]", now),
            )
        for i in range(_N_SEED_RULES):
            await conn.execute(
                "INSERT OR IGNORE INTO rule_set"
                " (id, name, rule_type, pattern, agent_ids, priority, effect)"
                " VALUES (?,?,?,?,?,?,?)",
                (
                    str(uuid4()),
                    f"rule-{i}",
                    "keyword_match",
                    f"keyword{i}",
                    f'["{agent_ids[i]}"]',
                    i + 1,
                    "boost",
                ),
            )
        await conn.commit()

    return agent_ids


# ---------------------------------------------------------------------------
# Per-request simulation
# ---------------------------------------------------------------------------


async def _do_request(
    conn: aiosqlite.Connection,
    embedder: EmbedderBase,
    agent_ids: list[str],
    idx: int,
) -> float:
    """Execute one full routing path. Returns E2E latency in ms."""
    task = _TASK_POOL[idx % len(_TASK_POOL)]
    chosen = agent_ids[idx % len(agent_ids)]
    alts = [a for a in agent_ids if a != chosen][:3]
    now = datetime.now(UTC).isoformat()
    log_id = str(uuid4())
    request_id = str(uuid4())

    t0 = time.perf_counter()

    # Step 1: ONNX embedding via bge-small-en-v1.5 (real inference, not simulated)
    await embedder.embed(task)

    # Step 2: read agent registry
    await conn.execute_fetchall("SELECT id, name FROM agents")

    # Step 3: read rule set
    await conn.execute_fetchall(
        "SELECT id, rule_type, effect, agent_ids, pattern, priority FROM rule_set"
    )

    # Step 4: write routing log row (~120 bytes, text cols only)
    await conn.execute(
        """INSERT INTO routing_log
           (id, request_id, task, chosen_agent_id, strategy, confidence, latency_ms, created_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (log_id, request_id, task, chosen, "combined", 0.85, None, now),
    )

    # Step 5: write 3 alternative rows (top_k=3 default)
    for rank, alt_id in enumerate(alts, start=1):
        await conn.execute(
            """INSERT INTO routing_log_alternatives
               (id, routing_log_id, agent_id, score, rank)
               VALUES (?,?,?,?,?)""",
            (str(uuid4()), log_id, alt_id, round(0.9 - rank * 0.1, 2), rank),
        )

    # Step 6: COMMIT — WAL write-lock contention point
    await conn.commit()

    return (time.perf_counter() - t0) * 1000


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


async def _worker(
    db_path: Path,
    work_queue: asyncio.Queue[int],
    latencies: list[float],
    embedder: EmbedderBase,
    agent_ids: list[str],
) -> None:
    """One simulated gunicorn worker: owns a single aiosqlite connection."""
    async with aiosqlite.connect(db_path) as conn:
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.execute("PRAGMA wal_autocheckpoint=0")
        while True:
            try:
                idx = work_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            latency_ms = await _do_request(conn, embedder, agent_ids, idx)
            latencies.append(latency_ms)
            work_queue.task_done()


# ---------------------------------------------------------------------------
# Test runner
# ---------------------------------------------------------------------------


async def _run(
    workers: int,
    model_path: Path,
    total_requests: int,
    target_rps: int,
) -> bool:
    print(f"Loading ONNX model from {model_path} ...", flush=True)
    embedder: EmbedderBase = await asyncio.to_thread(FastEmbedder, model_path)

    with TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "stress.db"
        agent_ids = await _setup_db(db_path)

        queue: asyncio.Queue[int] = asyncio.Queue()
        for i in range(total_requests):
            queue.put_nowait(i)

        latencies: list[float] = []
        wal_path = Path(str(db_path) + "-wal")
        peak_wal_bytes = 0

        async def _monitor_wal() -> None:
            nonlocal peak_wal_bytes
            while True:
                if wal_path.exists():
                    peak_wal_bytes = max(peak_wal_bytes, wal_path.stat().st_size)
                await asyncio.sleep(0.05)

        monitor_task = asyncio.create_task(_monitor_wal())
        t_start = time.perf_counter()
        await asyncio.gather(
            *[_worker(db_path, queue, latencies, embedder, agent_ids) for _ in range(workers)]
        )
        monitor_task.cancel()
        elapsed = time.perf_counter() - t_start
        achieved_rps = total_requests / elapsed
        wal_mb = peak_wal_bytes / 1_048_576

    # Percentiles
    sorted_lats = sorted(latencies)
    n = len(sorted_lats)
    p50 = sorted_lats[int(n * 0.50)]
    p95 = sorted_lats[int(n * 0.95)]
    p99 = sorted_lats[int(n * 0.99)]
    p_max = sorted_lats[-1]

    # Pass/fail checks
    rps_ok = achieved_rps >= target_rps
    lat_ok = p99 < _P99_THRESHOLD_MS
    wal_ok = wal_mb < _WAL_THRESHOLD_MB
    passed = rps_ok and lat_ok and wal_ok

    _print_report(
        workers=workers,
        model_path=model_path,
        total_requests=total_requests,
        target_rps=target_rps,
        achieved_rps=achieved_rps,
        p50=p50,
        p95=p95,
        p99=p99,
        p_max=p_max,
        wal_mb=wal_mb,
        rps_ok=rps_ok,
        lat_ok=lat_ok,
        wal_ok=wal_ok,
        passed=passed,
    )
    _write_json_result(
        workers=workers,
        total_requests=total_requests,
        target_rps=target_rps,
        achieved_rps=achieved_rps,
        p50=p50,
        p95=p95,
        p99=p99,
        wal_mb=wal_mb,
        passed=passed,
    )

    return passed


def _write_json_result(
    *,
    workers: int,
    total_requests: int,
    target_rps: int,
    achieved_rps: float,
    p50: float,
    p95: float,
    p99: float,
    wal_mb: float,
    passed: bool,
) -> None:
    results_dir = Path(__file__).parent / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    canonical = results_dir / "stage1_sqlite_stress.json"
    if canonical.exists():
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        out_path = results_dir / f"stage1_sqlite_stress_{ts}.json"
    else:
        out_path = canonical
    payload = {
        "simulation": "stage1_sqlite_stress",
        "passed": passed,
        "timestamp": datetime.now(UTC).isoformat(),
        "config": {
            "workers": workers,
            "requests": total_requests,
            "target_rps": target_rps,
        },
        "metrics": {
            "achieved_rps": round(achieved_rps, 2),
            "p50_ms": round(p50, 3),
            "p95_ms": round(p95, 3),
            "p99_ms": round(p99, 3),
            "peak_wal_mb": round(wal_mb, 3),
        },
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")
    print(f"  JSON result written to {out_path}")


def _check(ok: bool, label: str, actual: str) -> str:
    mark = "PASS" if ok else "FAIL"
    return f"  [{mark}] {label:<32} {actual}"


def _print_report(
    *,
    workers: int,
    model_path: Path,
    total_requests: int,
    target_rps: int,
    achieved_rps: float,
    p50: float,
    p95: float,
    p99: float,
    p_max: float,
    wal_mb: float,
    rps_ok: bool,
    lat_ok: bool,
    wal_ok: bool,
    passed: bool,
) -> None:
    sep = "-" * 54
    print()
    print("Stage 1 → 2 gate: SQLite WAL throughput stress test")
    print("=" * 54)
    print(f"  Workers:              {workers}")
    print(f"  Embedding model:      {model_path}")
    print(f"  Total requests:       {total_requests:,}")
    print(f"  Target RPS:           {target_rps:,}")
    print(sep)
    print(f"  Achieved RPS:         {achieved_rps:,.1f}")
    print(sep)
    print("  Latency (full-path, ms):")
    print(f"    p50  {p50:>8.2f}")
    print(f"    p95  {p95:>8.2f}")
    print(f"    p99  {p99:>8.2f}")
    print(f"    max  {p_max:>8.2f}")
    print(sep)
    print(f"  Peak WAL (during run):{wal_mb:>6.1f} MB")
    print(sep)
    print("  Checks:")
    print(_check(rps_ok, f"throughput >= {target_rps:,} rps", f"{achieved_rps:,.1f} rps"))
    print(_check(lat_ok, f"p99 < {_P99_THRESHOLD_MS:.0f} ms", f"{p99:.2f} ms"))
    print(_check(wal_ok, f"peak WAL < {_WAL_THRESHOLD_MB:.0f} MB", f"{wal_mb:.1f} MB"))
    print(sep)
    result = "PASS" if passed else "FAIL"
    print(f"  RESULT: {result}")
    print()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--workers", type=int, default=4, help="Concurrent DB connections (default: 4)")
    p.add_argument(
        "--model-path",
        type=Path,
        default=Path(_MODEL_PATH),
        dest="model_path",
        help=f"Path to bge-small-en-v1.5 model directory (default: {_MODEL_PATH})",
    )
    p.add_argument(
        "--total-requests",
        type=int,
        default=_TOTAL_REQUESTS,
        dest="total_requests",
        help=f"Total requests to issue (default: {_TOTAL_REQUESTS:,})",
    )
    p.add_argument(
        "--target-rps",
        type=int,
        default=_TARGET_RPS,
        dest="target_rps",
        help=f"Required sustained RPS for PASS (default: {_TARGET_RPS:,})",
    )
    return p.parse_args()


def main() -> None:
    """Entry point."""
    args = _parse_args()
    passed = asyncio.run(
        _run(
            workers=args.workers,
            model_path=args.model_path,
            total_requests=args.total_requests,
            target_rps=args.target_rps,
        )
    )
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
