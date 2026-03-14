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
