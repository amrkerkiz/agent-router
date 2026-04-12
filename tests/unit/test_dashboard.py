"""Tests for dashboard-oriented read models."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from agent_router.config import Settings
from agent_router.dashboard import build_scaling_evidence


async def test_given_stale_scaling_artifact_when_loaded_then_item_is_marked_stale(
    tmp_path: Path,
) -> None:
    summary_path = tmp_path / "load_ramp_summary.json"
    summary_path.write_text(
        json.dumps({"highest_healthy_rps": 12.5, "highest_healthy_stage": "test"})
    )
    stale_at = datetime.now(UTC) - timedelta(hours=48)
    summary_path.touch()
    timestamp = stale_at.timestamp()
    summary_path.chmod(0o666)
    import os

    os.utime(summary_path, (timestamp, timestamp))

    settings = Settings(
        embed_provider="mock",
        scaling_data_root=tmp_path,
        scaling_stale_after_hours=24,
    )
    response = await build_scaling_evidence(settings)
    matching = next(item for item in response.items if item.id == "throughput-mock")
    assert matching.stale is True
    assert matching.status == "stale"
    assert matching.timestamp is None
    assert matching.summary == {}
    assert "12.5" not in matching.interpretation
    assert "Rerun" not in matching.interpretation
    assert "publishing" not in matching.interpretation
    assert "Recent benchmark metrics" in matching.interpretation


async def test_given_current_throughput_artifact_when_loaded_then_rps_is_formatted(
    tmp_path: Path,
) -> None:
    summary_path = tmp_path / "load_ramp_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "highest_healthy_rps": 462.8558049302606,
                "highest_healthy_stage": "30u_30s",
                "host": "http://127.0.0.1:3722",
                "stages": [
                    {
                        "stage_name": "30u_30s",
                        "report_path": "load_ramp_stage_01.html",
                        "summary_path": "load_ramp_stage_01.json",
                    }
                ],
            }
        )
    )

    settings = Settings(
        embed_provider="mock",
        scaling_data_root=tmp_path,
        scaling_stale_after_hours=24,
    )
    response = await build_scaling_evidence(settings)
    matching = next(item for item in response.items if item.id == "throughput-mock")

    assert matching.status == "ok"
    assert matching.title == "Throughput Ramp"
    assert matching.timestamp is None
    assert "host" not in matching.summary
    assert "report_path" not in matching.summary["stages"][0]
    assert "summary_path" not in matching.summary["stages"][0]
    assert "462.9 RPS" in matching.interpretation
    assert "462.8558049302606" not in matching.interpretation


async def test_given_cache_isolation_artifact_when_loaded_then_item_is_returned(
    tmp_path: Path,
) -> None:
    summary_path = tmp_path / "simulations" / "results" / "stage2_cache_isolation.json"
    summary_path.parent.mkdir(parents=True)
    summary_path.write_text(
        json.dumps(
            {
                "simulation": "stage2_cache_isolation",
                "passed": True,
                "timestamp": "2026-03-13T23:27:39.867055+00:00",
                "metrics": {
                    "single_cache_hit_rate": 0.9398,
                    "multi_cache_hit_rate": 0.8609,
                    "miss_rate_ratio": 2.3106,
                },
            }
        )
    )

    settings = Settings(
        embed_provider="mock",
        scaling_data_root=tmp_path,
        scaling_stale_after_hours=24,
    )
    response = await build_scaling_evidence(settings)

    matching = next(item for item in response.items if item.id == "cache-isolation")
    assert matching.title == "Cache Isolation Proof"
    assert "timestamp" not in matching.summary
    assert "2.31x" in matching.interpretation
