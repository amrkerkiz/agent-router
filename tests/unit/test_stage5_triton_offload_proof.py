"""Tests for the Stage 5 Triton offload proof simulation."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from simulations.stage5_triton_offload_proof import (
    _DEFAULT_RPS_TIERS,
    _P99_THRESHOLD_MS,
    evaluate_pass_criteria,
    fastembed_theoretical_ceiling_rps,
    run_all_tiers,
    triton_theoretical_ceiling_rps,
)


def test_default_run_returns_expected_tiers_in_ascending_order() -> None:
    results = run_all_tiers()
    assert [result.rps for result in results] == list(_DEFAULT_RPS_TIERS)


def test_fastembed_theoretical_ceiling_matches_expected_default() -> None:
    ceiling = fastembed_theoretical_ceiling_rps(workers=4, embed_latency_ms=2.74)
    assert ceiling == pytest.approx(1459.85, abs=0.01)


def test_triton_full_batch_ceiling_matches_expected_default() -> None:
    ceiling = triton_theoretical_ceiling_rps(
        triton_instances=8,
        max_batch_size=8,
        network_rtt_ms=1.0,
        server_latency_ms=2.74,
        per_item_ms=0.10,
    )
    assert ceiling == pytest.approx(14096.92, abs=0.01)


def test_fastembed_p99_reaches_threshold_at_high_tiers() -> None:
    results = run_all_tiers()
    assert any(result.fast_p99_ms >= _P99_THRESHOLD_MS for result in results)


def test_triton_beats_fast_where_fast_is_over_threshold() -> None:
    results = run_all_tiers()
    failing_fast = [result for result in results if result.fast_p99_ms >= _P99_THRESHOLD_MS]

    assert failing_fast
    assert all(result.triton_p99_ms < result.fast_p99_ms for result in failing_fast)


def test_triton_stays_under_5ms_through_2000_rps() -> None:
    results = run_all_tiers()
    assert all(result.triton_p99_ms < _P99_THRESHOLD_MS for result in results if result.rps <= 2000)


def test_default_evaluation_passes() -> None:
    evaluation = evaluate_pass_criteria(run_all_tiers())
    assert evaluation.passed is True


def test_cli_entrypoint_prints_report_and_exits_successfully(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "simulations" / "stage5_triton_offload_proof.py"
    output_path = tmp_path / "stage5_triton_offload.json"

    completed = subprocess.run(
        [sys.executable, str(script_path), "--output", str(output_path)],
        cwd=repo_root,
        capture_output=True,
        check=False,
        text=True,
    )

    assert completed.returncode == 0
    assert "Stage 2 -> 3 gate" in completed.stdout
    assert "FastEmbedEmulator" in completed.stdout
    assert "TritonEmbedEmulator" in completed.stdout
    assert "RESULT: PASS" in completed.stdout
    assert output_path.exists()
