"""Dashboard read models for the frontend-oriented API surface."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from prometheus_client import REGISTRY

from agent_router import metrics
from agent_router.config import Settings
from agent_router.db import get_db_conn
from agent_router.schemas import (
    DashboardActivityAlternative,
    DashboardActivityResponse,
    DashboardSummary,
    ModelProvider,
    RecentRoutingEvent,
    ScalingEvidenceItem,
    ScalingEvidenceResponse,
)

_ACTIVITY_PREVIEW_LIMIT = 120


@dataclass(frozen=True)
class ScalingArtifact:
    """One curated scaling artifact to surface to the frontend."""

    artifact_id: str
    title: str
    filename: str
    interpretation_key: str


_SCALING_ARTIFACTS = (
    ScalingArtifact(
        artifact_id="throughput-mock",
        title="Throughput Ramp (Mock)",
        filename="load_ramp_summary.json",
        interpretation_key="highest_healthy_rps",
    ),
    ScalingArtifact(
        artifact_id="cache-isolation",
        title="Cache Isolation Proof",
        filename="simulations/results/stage2_cache_isolation.json",
        interpretation_key="cache_isolation",
    ),
    ScalingArtifact(
        artifact_id="learning-mock",
        title="Learning Verification (Mock)",
        filename="load_learning_summary.json",
        interpretation_key="route_successes",
    ),
    ScalingArtifact(
        artifact_id="learning-onnx",
        title="Learning Verification (ONNX)",
        filename="load_learning_onnx_summary.json",
        interpretation_key="route_successes",
    ),
    ScalingArtifact(
        artifact_id="redis-postgres",
        title="Ramp With Redis + PostgreSQL",
        filename="load_ramp_redis_postgres_summary.json",
        interpretation_key="route_successes",
    ),
)


async def build_dashboard_summary(
    settings: Settings,
    *,
    liveness_status: str,
    readiness_status: str,
    components: dict[str, Any],
    embed_provider: str,
) -> DashboardSummary:
    """Build a frontend-friendly dashboard summary from DB and metrics state."""
    now = datetime.now(UTC)
    cutoff_1m = (now - timedelta(minutes=1)).isoformat()
    cutoff_5m = (now - timedelta(minutes=5)).isoformat()
    async with get_db_conn(settings) as conn:
        last_minute = list(
            await conn.execute_fetchall(
                "SELECT COUNT(*) FROM routing_log WHERE created_at >= ?",
                (cutoff_1m,),
            )
        )[0][0]
        last_five_minutes = list(
            await conn.execute_fetchall(
                "SELECT COUNT(*) FROM routing_log WHERE created_at >= ?",
                (cutoff_5m,),
            )
        )[0][0]
        latency_rows = await conn.execute_fetchall(
            "SELECT latency_ms FROM routing_log WHERE latency_ms IS NOT NULL "
            "ORDER BY created_at DESC LIMIT 200"
        )
        strategy_rows = await conn.execute_fetchall(
            "SELECT strategy, COUNT(*) AS c FROM routing_log "
            "GROUP BY strategy ORDER BY c DESC LIMIT 1"
        )
        model_rows = await conn.execute_fetchall(
            "SELECT assigned_model, COUNT(*) AS c FROM routing_log "
            "WHERE assigned_model IS NOT NULL "
            "GROUP BY assigned_model ORDER BY c DESC LIMIT 1"
        )

    latencies = [float(row[0]) for row in latency_rows if row[0] is not None]
    avg_latency = float(np.mean(latencies)) if latencies else None
    p95_latency = float(np.percentile(latencies, 95)) if latencies else None

    route_cache_hits = int(metrics.route_cache_hits_total._value.get())
    route_cache_hit_lookups = int(
        metrics.route_cache_lookups_total.labels(result="hit")._value.get()
    )
    route_cache_miss_lookups = int(
        metrics.route_cache_lookups_total.labels(result="miss")._value.get()
    )
    route_cache_lookups = route_cache_hit_lookups + route_cache_miss_lookups
    cache_hit_rate = (
        route_cache_hit_lookups / route_cache_lookups if route_cache_lookups > 0 else None
    )

    if readiness_status == "ok":
        service_status = "alive"
    elif readiness_status == "starting":
        service_status = "starting"
    else:
        service_status = "degraded"

    return DashboardSummary(
        service_status=service_status,
        liveness_status=liveness_status,
        readiness_status=readiness_status,
        components=components,
        embed_provider=embed_provider,
        throughput={
            "routes_last_minute": int(last_minute),
            "routes_last_five_minutes": int(last_five_minutes),
        },
        latency_ms={"avg": avg_latency, "p95": p95_latency},
        cache={
            "route_cache_hit_rate": cache_hit_rate,
            "route_cache_hits_total": route_cache_hits,
            "route_cache_lookups_total": route_cache_lookups,
        },
        feedback_queue_depth=int(metrics.feedback_queue_depth._value.get()),
        most_common_routing_strategy=strategy_rows[0][0] if strategy_rows else None,
        top_advisory_model=model_rows[0][0] if model_rows else None,
        last_updated=now.isoformat(),
    )


async def build_dashboard_activity(
    settings: Settings,
    limit: int,
) -> DashboardActivityResponse:
    """Return the most recent routing activity with alternative recommendations."""
    async with get_db_conn(settings) as conn:
        event_rows = await conn.execute_fetchall(
            "SELECT request_id, task, chosen_agent_id, strategy, confidence, created_at, "
            "task_family, complexity_tier, complexity_score, assigned_model, assigned_provider, "
            "assigned_reasoning_level "
            "FROM routing_log ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        agent_rows = await conn.execute_fetchall("SELECT id, name FROM agents")
    agent_names = {str(row[0]): str(row[1]) for row in agent_rows}

    items: list[RecentRoutingEvent] = []
    for row in event_rows:
        request_id = str(row[0])
        alternatives = await _load_alternatives(settings, request_id, agent_names)
        items.append(
            RecentRoutingEvent(
                request_id=request_id,
                task_preview=_task_preview(str(row[1])),
                chosen_agent_id=str(row[2]),
                chosen_agent_name=agent_names.get(str(row[2]), str(row[2])),
                confidence=float(row[4]),
                routing_strategy=str(row[3]),
                created_at=str(row[5]),
                task_family=row[6],
                complexity_tier=row[7],
                complexity_score=float(row[8]) if row[8] is not None else None,
                assigned_model=str(row[9]) if row[9] is not None else None,
                assigned_provider=_provider_or_none(row[10]),
                assigned_reasoning_level=row[11],
                alternatives=alternatives,
            )
        )
    return DashboardActivityResponse(total=len(items), items=items)


async def build_scaling_evidence(settings: Settings) -> ScalingEvidenceResponse:
    """Return curated scaling evidence with stale and missing-file metadata."""
    root = settings.scaling_data_root
    now = datetime.now(UTC)
    items, newest_timestamp = _collect_scaling_items(
        root,
        now,
        settings.scaling_stale_after_hours,
    )
    status = _scaling_status(items)

    return ScalingEvidenceResponse(
        status=status,
        last_updated=(newest_timestamp or now).isoformat(),
        items=items,
    )


def _load_scaling_item(
    root: Path,
    artifact: ScalingArtifact,
    now: datetime,
    stale_after_hours: int,
) -> tuple[ScalingEvidenceItem, datetime | None]:
    path = root / artifact.filename
    if not path.exists():
        return (
            ScalingEvidenceItem(
                id=artifact.artifact_id,
                title=artifact.title,
                status="missing",
                source_file=artifact.filename,
                interpretation="Artifact missing from scaling evidence set.",
                stale=True,
            ),
            None,
        )

    payload = json.loads(path.read_text(encoding="utf-8"))
    modified_at = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
    stale = now - modified_at > timedelta(hours=stale_after_hours)
    if stale:
        return (
            ScalingEvidenceItem(
                id=artifact.artifact_id,
                title=artifact.title,
                status="stale",
                source_file=artifact.filename,
                stale=True,
                interpretation=(
                    "Current evidence is not available. Rerun this artifact before "
                    "publishing benchmark claims."
                ),
            ),
            None,
        )

    return (
        ScalingEvidenceItem(
            id=artifact.artifact_id,
            title=artifact.title,
            status="ok",
            source_file=artifact.filename,
            timestamp=modified_at.isoformat(),
            stale=False,
            interpretation=_interpret_scaling_payload(payload, artifact.interpretation_key),
            summary=payload,
        ),
        modified_at,
    )


def _newest_timestamp(
    current: datetime | None,
    candidate: datetime | None,
) -> datetime | None:
    if candidate is None:
        return current
    if current is None or candidate > current:
        return candidate
    return current


def _collect_scaling_items(
    root: Path,
    now: datetime,
    stale_after_hours: int,
) -> tuple[list[ScalingEvidenceItem], datetime | None]:
    items: list[ScalingEvidenceItem] = []
    newest_timestamp: datetime | None = None
    for artifact in _SCALING_ARTIFACTS:
        item, modified_at = _load_scaling_item(
            root,
            artifact,
            now,
            stale_after_hours,
        )
        items.append(item)
        newest_timestamp = _newest_timestamp(newest_timestamp, modified_at)
    return items, newest_timestamp


def _scaling_status(items: list[ScalingEvidenceItem]) -> str:
    if not items:
        return "missing"
    if any(item.status == "ok" for item in items):
        return "partial" if any(item.status != "ok" for item in items) else "ok"
    if any(item.status == "stale" for item in items):
        return "stale"
    return "missing"


async def _load_alternatives(
    settings: Settings,
    request_id: str,
    agent_names: dict[str, str],
) -> list[DashboardActivityAlternative]:
    async with get_db_conn(settings) as conn:
        rows = await conn.execute_fetchall(
            "SELECT rla.agent_id, rla.score, rla.rank "
            "FROM routing_log_alternatives rla "
            "JOIN routing_log rl ON rl.id = rla.routing_log_id "
            "WHERE rl.request_id = ? ORDER BY rla.rank ASC",
            (request_id,),
        )
    return [
        DashboardActivityAlternative(
            agent_id=str(row[0]),
            agent_name=agent_names.get(str(row[0]), str(row[0])),
            confidence=float(row[1]),
            rank=int(row[2]),
        )
        for row in rows
    ]


def _provider_or_none(value: object) -> ModelProvider | None:
    if value is None:
        return None
    return ModelProvider(str(value))


def _task_preview(task: str) -> str:
    if len(task) <= _ACTIVITY_PREVIEW_LIMIT:
        return task
    return task[: _ACTIVITY_PREVIEW_LIMIT - 3] + "..."


def _interpret_scaling_payload(payload: dict[str, Any], interpretation_key: str) -> str:
    if interpretation_key == "highest_healthy_rps":
        highest_rps = payload.get("highest_healthy_rps")
        stage_name = payload.get("highest_healthy_stage")
        if isinstance(highest_rps, (int, float)) and not isinstance(highest_rps, bool):
            rps_text = f"{highest_rps:,.1f}"
        else:
            rps_text = str(highest_rps)
        return f"Highest healthy stage {stage_name} at {rps_text} RPS."
    if interpretation_key == "route_successes":
        route_successes = payload.get("route_successes")
        route_failures = payload.get("route_failures")
        return f"Recorded {route_successes} successful routes and {route_failures} route failures."
    if interpretation_key == "cache_isolation":
        metrics = payload.get("metrics", {})
        if isinstance(metrics, dict):
            miss_ratio = metrics.get("miss_rate_ratio")
            if isinstance(miss_ratio, (int, float)) and not isinstance(miss_ratio, bool):
                return (
                    f"Multi-worker cache miss rate was {miss_ratio:,.2f}x "
                    "the single-cache miss rate."
                )
        return "Cache isolation artifact did not include a miss-rate ratio."
    return "Curated scaling evidence loaded."


def metric_value(name: str, labels: dict[str, str] | None = None) -> float:
    """Read a Prometheus metric sample from the current process registry."""
    expected_labels = labels or {}
    for metric in REGISTRY.collect():
        if metric.name != name:
            continue
        for sample in metric.samples:
            if sample.name != name:
                continue
            if all(sample.labels.get(key) == value for key, value in expected_labels.items()):
                return float(sample.value)
    return 0.0
