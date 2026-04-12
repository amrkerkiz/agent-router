"""Tests for the Stage 2 bandit divergence proof simulation."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from simulations.stage2_bandit_divergence_proof import PROOF_THRESHOLD, run_all_scenarios


def test_default_simulation_returns_both_scenarios_and_post_fix_exceeds_threshold() -> None:
    results = run_all_scenarios()
    by_name = {result.scenario_name: result for result in results}

    assert set(by_name) == {
        "state_fixed_agent_identity_vectors",
        "post_fix_task_conditional_vectors",
    }
    assert by_name["post_fix_task_conditional_vectors"].max_l2_worker_a_to_central > PROOF_THRESHOLD


def test_fixed_context_diverges_less_than_post_fix_context() -> None:
    results = run_all_scenarios()
    by_name = {result.scenario_name: result for result in results}

    assert (
        by_name["state_fixed_agent_identity_vectors"].max_l2_worker_a_to_central
        < by_name["post_fix_task_conditional_vectors"].max_l2_worker_a_to_central
    )


def test_naive_averaging_is_not_better_than_centralized_state() -> None:
    results = run_all_scenarios()
    post_fix = next(
        result for result in results if result.scenario_name == "post_fix_task_conditional_vectors"
    )

    assert post_fix.max_l2_naive_avg_to_central > 0.0


def test_cli_entrypoint_prints_scenarios_and_exits_successfully(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "simulations" / "stage2_bandit_divergence_proof.py"
    output_path = tmp_path / "stage2_bandit_divergence.json"

    completed = subprocess.run(
        [sys.executable, str(script_path), "--output", str(output_path)],
        cwd=repo_root,
        capture_output=True,
        check=False,
        text=True,
    )

    assert completed.returncode == 0
    assert "state_fixed_agent_identity_vectors" in completed.stdout
    assert "post_fix_task_conditional_vectors" in completed.stdout
    assert output_path.exists()
