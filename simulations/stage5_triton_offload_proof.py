"""
Stage 2 -> 3 gate: Triton Inference Server offload proof (Simulation F).

Proves the fifth bottleneck in the scaling plan:
  "In-process fastembed ONNX inference saturates the router pod around
   ~1,460 RPS with 4 workers. Offloading embedding inference to Triton
   shifts the ceiling toward ~14,000 RPS through server-side dynamic
   batching and frees router CPU for routing logic."

This is a deterministic proof model, not a live benchmark:
  1. FastEmbedEmulator models asyncio.to_thread() slot exhaustion with a
     fixed worker pool and one in-flight embedding per worker.
  2. TritonEmbedEmulator models N Triton model instances draining a shared
     queue with greedy dynamic batching up to max_batch_size.

Usage:
  python simulations/stage5_triton_offload_proof.py
  python simulations/stage5_triton_offload_proof.py --workers 4 --embed-latency-ms 2.74 \
      --network-rtt-ms 1.0 --server-latency-ms 2.74 --per-item-ms 0.10 \
      --max-batch-size 8 --triton-instances 8

Pass criterion:
  triton_p99_ms < fast_p99_ms for every tier where fast_p99_ms >= 5 ms
  triton_p99_ms < 5 ms at all tiers up to 2,000 RPS

This script is standalone - it does NOT hit the running service.
"""

from __future__ import annotations

import argparse
import heapq
import json
import sys
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from math import inf
from pathlib import Path

_RESULTS_DIR = Path(__file__).resolve().parent / "results"

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DEFAULT_WORKERS = 4
_DEFAULT_EMBED_LATENCY_MS = 2.74
_DEFAULT_NETWORK_RTT_MS = 1.0
_DEFAULT_SERVER_LATENCY_MS = 2.74
_DEFAULT_PER_ITEM_MS = 0.10
_DEFAULT_MAX_BATCH_SIZE = 8
_DEFAULT_TRITON_INSTANCES = 8
_DEFAULT_DURATION_S = 5.0
_P99_THRESHOLD_MS = 5.0
_DEFAULT_RPS_TIERS = (500, 1000, 1200, 1400, 1460, 1600, 1800, 2000)


# ---------------------------------------------------------------------------
# Result models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TierResult:
    """Comparison output for a single simulated RPS tier."""

    rps: int
    total_requests: int
    fast_p50_ms: float
    fast_p95_ms: float
    fast_p99_ms: float
    triton_p50_ms: float
    triton_p95_ms: float
    triton_p99_ms: float
    triton_beats_fast_when_fast_ge_5ms: bool
    triton_under_5ms: bool


@dataclass(frozen=True)
class PassEvaluation:
    """Overall script pass/fail outcome."""

    fast_failure_tiers: tuple[int, ...]
    triton_beats_fast_at_fast_failure_tiers: bool
    triton_under_5ms_upto_2000: bool

    @property
    def passed(self) -> bool:
        return self.triton_beats_fast_at_fast_failure_tiers and self.triton_under_5ms_upto_2000


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def fastembed_theoretical_ceiling_rps(*, workers: int, embed_latency_ms: float) -> float:
    """Return the no-queue throughput ceiling for the in-process embedder."""
    return workers / (embed_latency_ms / 1000.0)


def triton_batch_latency_ms(
    *,
    batch_size: int,
    network_rtt_ms: float,
    server_latency_ms: float,
    per_item_ms: float,
) -> float:
    """Return Triton batch service time in milliseconds."""
    return network_rtt_ms + server_latency_ms + per_item_ms * batch_size


def triton_theoretical_ceiling_rps(
    *,
    triton_instances: int,
    max_batch_size: int,
    network_rtt_ms: float,
    server_latency_ms: float,
    per_item_ms: float,
) -> float:
    """Return the maximum full-batch throughput ceiling for Triton."""
    batch_ms = triton_batch_latency_ms(
        batch_size=max_batch_size,
        network_rtt_ms=network_rtt_ms,
        server_latency_ms=server_latency_ms,
        per_item_ms=per_item_ms,
    )
    return triton_instances * max_batch_size / (batch_ms / 1000.0)


def _percentile(latencies_ms: list[float], quantile: float) -> float:
    if not latencies_ms:
        raise ValueError("latencies_ms must not be empty")
    ordered = sorted(latencies_ms)
    index = min(len(ordered) - 1, int(len(ordered) * quantile))
    return ordered[index]


def _arrival_times_ms(*, rps: int, duration_s: float) -> list[float]:
    if rps <= 0:
        raise ValueError("rps must be > 0")
    if duration_s <= 0:
        raise ValueError("duration_s must be > 0")
    total_requests = max(1, int(round(rps * duration_s)))
    interval_ms = 1000.0 / rps
    return [idx * interval_ms for idx in range(total_requests)]


# ---------------------------------------------------------------------------
# Emulators
# ---------------------------------------------------------------------------


class FastEmbedEmulator:
    """Model asyncio.to_thread() worker-slot exhaustion with virtual time."""

    def __init__(self, *, n_workers: int, embed_latency_ms: float) -> None:
        if n_workers <= 0:
            raise ValueError("n_workers must be > 0")
        if embed_latency_ms <= 0:
            raise ValueError("embed_latency_ms must be > 0")
        self._n_workers = n_workers
        self._embed_latency_ms = embed_latency_ms

    def simulate(self, arrivals_ms: list[float]) -> list[float]:
        worker_free_times = [0.0 for _ in range(self._n_workers)]
        heapq.heapify(worker_free_times)
        latencies_ms: list[float] = []

        for arrival_ms in arrivals_ms:
            next_free_ms = heapq.heappop(worker_free_times)
            start_ms = max(arrival_ms, next_free_ms)
            finish_ms = start_ms + self._embed_latency_ms
            latencies_ms.append(finish_ms - arrival_ms)
            heapq.heappush(worker_free_times, finish_ms)

        return latencies_ms


class TritonEmbedEmulator:
    """Model Triton instance-group concurrency with greedy dynamic batching."""

    def __init__(
        self,
        *,
        n_instances: int,
        max_batch_size: int,
        network_rtt_ms: float,
        server_latency_ms: float,
        per_item_ms: float,
    ) -> None:
        if n_instances <= 0:
            raise ValueError("n_instances must be > 0")
        if max_batch_size <= 0:
            raise ValueError("max_batch_size must be > 0")
        if network_rtt_ms <= 0 or server_latency_ms <= 0 or per_item_ms <= 0:
            raise ValueError("latencies must be > 0")
        self._n_instances = n_instances
        self._max_batch_size = max_batch_size
        self._network_rtt_ms = network_rtt_ms
        self._server_latency_ms = server_latency_ms
        self._per_item_ms = per_item_ms

    def _service_time_ms(self, batch_size: int) -> float:
        return triton_batch_latency_ms(
            batch_size=batch_size,
            network_rtt_ms=self._network_rtt_ms,
            server_latency_ms=self._server_latency_ms,
            per_item_ms=self._per_item_ms,
        )

    def simulate(self, arrivals_ms: list[float]) -> list[float]:
        instance_free_times = [0.0 for _ in range(self._n_instances)]
        heapq.heapify(instance_free_times)

        pending: deque[tuple[int, float]] = deque()
        latencies_ms = [0.0 for _ in arrivals_ms]
        next_arrival_idx = 0

        while next_arrival_idx < len(arrivals_ms) or pending:
            next_arrival_ms = (
                arrivals_ms[next_arrival_idx] if next_arrival_idx < len(arrivals_ms) else inf
            )
            next_instance_ready_ms = instance_free_times[0]

            if pending and next_instance_ready_ms <= next_arrival_ms:
                self._dispatch_batch(
                    start_ms=heapq.heappop(instance_free_times),
                    pending=pending,
                    latencies_ms=latencies_ms,
                    instance_free_times=instance_free_times,
                )
                continue

            if next_arrival_idx < len(arrivals_ms) and next_arrival_ms < next_instance_ready_ms:
                pending.append((next_arrival_idx, next_arrival_ms))
                next_arrival_idx += 1
                continue

            if next_arrival_idx < len(arrivals_ms):
                start_ms = next_arrival_ms
                while (
                    next_arrival_idx < len(arrivals_ms)
                    and arrivals_ms[next_arrival_idx] <= start_ms
                ):
                    pending.append((next_arrival_idx, arrivals_ms[next_arrival_idx]))
                    next_arrival_idx += 1
                heapq.heappop(instance_free_times)
                self._dispatch_batch(
                    start_ms=start_ms,
                    pending=pending,
                    latencies_ms=latencies_ms,
                    instance_free_times=instance_free_times,
                )
                continue

            break

        return latencies_ms

    def _dispatch_batch(
        self,
        *,
        start_ms: float,
        pending: deque[tuple[int, float]],
        latencies_ms: list[float],
        instance_free_times: list[float],
    ) -> None:
        batch: list[tuple[int, float]] = []
        while pending and len(batch) < self._max_batch_size:
            batch.append(pending.popleft())

        finish_ms = start_ms + self._service_time_ms(len(batch))
        for request_idx, arrival_ms in batch:
            latencies_ms[request_idx] = finish_ms - arrival_ms
        heapq.heappush(instance_free_times, finish_ms)


# ---------------------------------------------------------------------------
# Simulation runner
# ---------------------------------------------------------------------------


def run_rps_tier(
    *,
    rps: int,
    workers: int = _DEFAULT_WORKERS,
    embed_latency_ms: float = _DEFAULT_EMBED_LATENCY_MS,
    network_rtt_ms: float = _DEFAULT_NETWORK_RTT_MS,
    server_latency_ms: float = _DEFAULT_SERVER_LATENCY_MS,
    per_item_ms: float = _DEFAULT_PER_ITEM_MS,
    max_batch_size: int = _DEFAULT_MAX_BATCH_SIZE,
    triton_instances: int = _DEFAULT_TRITON_INSTANCES,
    duration_s: float = _DEFAULT_DURATION_S,
) -> TierResult:
    arrivals_ms = _arrival_times_ms(rps=rps, duration_s=duration_s)

    fast = FastEmbedEmulator(n_workers=workers, embed_latency_ms=embed_latency_ms)
    triton = TritonEmbedEmulator(
        n_instances=triton_instances,
        max_batch_size=max_batch_size,
        network_rtt_ms=network_rtt_ms,
        server_latency_ms=server_latency_ms,
        per_item_ms=per_item_ms,
    )

    fast_latencies = fast.simulate(arrivals_ms)
    triton_latencies = triton.simulate(arrivals_ms)

    fast_p99_ms = _percentile(fast_latencies, 0.99)
    triton_p99_ms = _percentile(triton_latencies, 0.99)
    fast_failure = fast_p99_ms >= _P99_THRESHOLD_MS

    return TierResult(
        rps=rps,
        total_requests=len(arrivals_ms),
        fast_p50_ms=_percentile(fast_latencies, 0.50),
        fast_p95_ms=_percentile(fast_latencies, 0.95),
        fast_p99_ms=fast_p99_ms,
        triton_p50_ms=_percentile(triton_latencies, 0.50),
        triton_p95_ms=_percentile(triton_latencies, 0.95),
        triton_p99_ms=triton_p99_ms,
        triton_beats_fast_when_fast_ge_5ms=(not fast_failure) or (triton_p99_ms < fast_p99_ms),
        triton_under_5ms=triton_p99_ms < _P99_THRESHOLD_MS,
    )


def run_all_tiers(
    *,
    rps_tiers: tuple[int, ...] = _DEFAULT_RPS_TIERS,
    workers: int = _DEFAULT_WORKERS,
    embed_latency_ms: float = _DEFAULT_EMBED_LATENCY_MS,
    network_rtt_ms: float = _DEFAULT_NETWORK_RTT_MS,
    server_latency_ms: float = _DEFAULT_SERVER_LATENCY_MS,
    per_item_ms: float = _DEFAULT_PER_ITEM_MS,
    max_batch_size: int = _DEFAULT_MAX_BATCH_SIZE,
    triton_instances: int = _DEFAULT_TRITON_INSTANCES,
    duration_s: float = _DEFAULT_DURATION_S,
) -> list[TierResult]:
    return [
        run_rps_tier(
            rps=rps,
            workers=workers,
            embed_latency_ms=embed_latency_ms,
            network_rtt_ms=network_rtt_ms,
            server_latency_ms=server_latency_ms,
            per_item_ms=per_item_ms,
            max_batch_size=max_batch_size,
            triton_instances=triton_instances,
            duration_s=duration_s,
        )
        for rps in rps_tiers
    ]


def evaluate_pass_criteria(results: list[TierResult]) -> PassEvaluation:
    fast_failure_tiers = tuple(
        result.rps for result in results if result.fast_p99_ms >= _P99_THRESHOLD_MS
    )
    triton_beats_fast = all(
        result.triton_beats_fast_when_fast_ge_5ms
        for result in results
        if result.fast_p99_ms >= _P99_THRESHOLD_MS
    )
    triton_under_threshold = all(
        result.triton_under_5ms for result in results if result.rps <= 2000
    )
    return PassEvaluation(
        fast_failure_tiers=fast_failure_tiers,
        triton_beats_fast_at_fast_failure_tiers=triton_beats_fast,
        triton_under_5ms_upto_2000=triton_under_threshold,
    )


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def _format_bool(value: bool) -> str:
    return "PASS" if value else "FAIL"


def _print_report(
    *,
    results: list[TierResult],
    evaluation: PassEvaluation,
    workers: int,
    embed_latency_ms: float,
    network_rtt_ms: float,
    server_latency_ms: float,
    per_item_ms: float,
    max_batch_size: int,
    triton_instances: int,
    duration_s: float,
) -> None:
    fast_ceiling = fastembed_theoretical_ceiling_rps(
        workers=workers,
        embed_latency_ms=embed_latency_ms,
    )
    triton_ceiling = triton_theoretical_ceiling_rps(
        triton_instances=triton_instances,
        max_batch_size=max_batch_size,
        network_rtt_ms=network_rtt_ms,
        server_latency_ms=server_latency_ms,
        per_item_ms=per_item_ms,
    )
    full_batch_ms = triton_batch_latency_ms(
        batch_size=max_batch_size,
        network_rtt_ms=network_rtt_ms,
        server_latency_ms=server_latency_ms,
        per_item_ms=per_item_ms,
    )

    print()
    print("Stage 2 -> 3 gate: Triton Inference Server offload proof")
    print("=" * 78)
    print("  Models:")
    print("    FastEmbedEmulator   - asyncio.to_thread() worker-slot exhaustion")
    print("    TritonEmbedEmulator - instance-group batching over shared gRPC queue")
    print("  Parameters:")
    print(f"    workers:            {workers}")
    print(f"    embed_latency_ms:   {embed_latency_ms:.2f}")
    print(f"    network_rtt_ms:     {network_rtt_ms:.2f}")
    print(f"    server_latency_ms:  {server_latency_ms:.2f}")
    print(f"    per_item_ms:        {per_item_ms:.2f}")
    print(f"    max_batch_size:     {max_batch_size}")
    print(f"    triton_instances:   {triton_instances}")
    print(f"    duration_s:         {duration_s:.1f}")
    print("-" * 78)
    print("  Theoretical ceilings:")
    print(f"    FastEmbed:          {fast_ceiling:>10,.2f} RPS")
    print(
        "    Triton full batch: "
        f"{triton_ceiling:>10,.2f} RPS "
        f"({triton_instances} x {max_batch_size} / {full_batch_ms:.2f} ms)"
    )
    print("-" * 78)
    print("  Tier comparison (p99 in ms, deterministic virtual time):")
    print(
        "    RPS   Fast p50  Fast p95  Fast p99  Triton p50  Triton p95  Triton p99  "
        "Triton<Fast@5ms  Triton<5ms"
    )
    print("    " + "-" * 112)
    for result in results:
        print(
            f"    {result.rps:>4}  "
            f"{result.fast_p50_ms:>8.2f}  "
            f"{result.fast_p95_ms:>8.2f}  "
            f"{result.fast_p99_ms:>8.2f}  "
            f"{result.triton_p50_ms:>10.2f}  "
            f"{result.triton_p95_ms:>10.2f}  "
            f"{result.triton_p99_ms:>10.2f}  "
            f"{_format_bool(result.triton_beats_fast_when_fast_ge_5ms):>16}  "
            f"{_format_bool(result.triton_under_5ms):>10}"
        )
    print("-" * 78)
    print("  Checks:")
    print(
        "    "
        f"[{_format_bool(evaluation.triton_beats_fast_at_fast_failure_tiers)}] "
        "triton_p99 < fast_p99 at tiers where fast_p99 >= 5 ms"
    )
    print(
        "    "
        f"[{_format_bool(evaluation.triton_under_5ms_upto_2000)}] "
        "triton_p99 < 5 ms for all tiers up to 2,000 RPS"
    )
    print("-" * 78)
    print(f"  RESULT: {'PASS' if evaluation.passed else 'FAIL'}")
    print()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _write_results_json(
    results: list[TierResult],
    evaluation: PassEvaluation,
    *,
    workers: int,
    embed_latency_ms: float,
    network_rtt_ms: float,
    server_latency_ms: float,
    per_item_ms: float,
    max_batch_size: int,
    triton_instances: int,
    duration_s: float,
    output_path: Path | None = None,
) -> None:
    fast_ceiling = fastembed_theoretical_ceiling_rps(
        workers=workers, embed_latency_ms=embed_latency_ms
    )
    triton_ceiling = triton_theoretical_ceiling_rps(
        triton_instances=triton_instances,
        max_batch_size=max_batch_size,
        network_rtt_ms=network_rtt_ms,
        server_latency_ms=server_latency_ms,
        per_item_ms=per_item_ms,
    )
    data: dict = {
        "simulation": "stage5_triton_offload",
        "passed": evaluation.passed,
        "timestamp": datetime.now(UTC).isoformat(),
        "config": {
            "workers": workers,
            "embed_latency_ms": embed_latency_ms,
            "network_rtt_ms": network_rtt_ms,
            "server_latency_ms": server_latency_ms,
            "per_item_ms": per_item_ms,
            "max_batch_size": max_batch_size,
            "triton_instances": triton_instances,
            "duration_s": duration_s,
        },
        "metrics": {
            "fast_theoretical_ceiling_rps": round(fast_ceiling, 2),
            "triton_theoretical_ceiling_rps": round(triton_ceiling, 2),
            "triton_beats_fast_at_fast_failure_tiers": (
                evaluation.triton_beats_fast_at_fast_failure_tiers
            ),
            "triton_under_5ms_upto_2000": evaluation.triton_under_5ms_upto_2000,
        },
        "tiers": [
            {
                "rps": r.rps,
                "fast_p99_ms": round(r.fast_p99_ms, 3),
                "triton_p99_ms": round(r.triton_p99_ms, 3),
                "triton_beats_fast": r.triton_beats_fast_when_fast_ge_5ms,
                "triton_under_5ms": r.triton_under_5ms,
            }
            for r in results
        ],
    }
    out = output_path or _RESULTS_DIR / "stage5_triton_offload.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"Results written to {out}")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--workers", type=int, default=_DEFAULT_WORKERS)
    parser.add_argument("--embed-latency-ms", type=float, default=_DEFAULT_EMBED_LATENCY_MS)
    parser.add_argument("--network-rtt-ms", type=float, default=_DEFAULT_NETWORK_RTT_MS)
    parser.add_argument("--server-latency-ms", type=float, default=_DEFAULT_SERVER_LATENCY_MS)
    parser.add_argument("--per-item-ms", type=float, default=_DEFAULT_PER_ITEM_MS)
    parser.add_argument("--max-batch-size", type=int, default=_DEFAULT_MAX_BATCH_SIZE)
    parser.add_argument("--triton-instances", type=int, default=_DEFAULT_TRITON_INSTANCES)
    parser.add_argument("--duration-s", type=float, default=_DEFAULT_DURATION_S)
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON output path.")
    parser.add_argument(
        "--rps-tiers",
        type=int,
        nargs="+",
        default=list(_DEFAULT_RPS_TIERS),
        help="Ordered RPS tiers to simulate (default: 500 1000 1200 1400 1460 1600 1800 2000)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    results = run_all_tiers(
        rps_tiers=tuple(args.rps_tiers),
        workers=args.workers,
        embed_latency_ms=args.embed_latency_ms,
        network_rtt_ms=args.network_rtt_ms,
        server_latency_ms=args.server_latency_ms,
        per_item_ms=args.per_item_ms,
        max_batch_size=args.max_batch_size,
        triton_instances=args.triton_instances,
        duration_s=args.duration_s,
    )
    evaluation = evaluate_pass_criteria(results)
    _write_results_json(
        results,
        evaluation,
        workers=args.workers,
        embed_latency_ms=args.embed_latency_ms,
        network_rtt_ms=args.network_rtt_ms,
        server_latency_ms=args.server_latency_ms,
        per_item_ms=args.per_item_ms,
        max_batch_size=args.max_batch_size,
        triton_instances=args.triton_instances,
        duration_s=args.duration_s,
        output_path=args.output,
    )
    _print_report(
        results=results,
        evaluation=evaluation,
        workers=args.workers,
        embed_latency_ms=args.embed_latency_ms,
        network_rtt_ms=args.network_rtt_ms,
        server_latency_ms=args.server_latency_ms,
        per_item_ms=args.per_item_ms,
        max_batch_size=args.max_batch_size,
        triton_instances=args.triton_instances,
        duration_s=args.duration_s,
    )
    return 0 if evaluation.passed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
