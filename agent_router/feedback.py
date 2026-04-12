"""Feedback processing for Agent Router."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from typing import cast

from agent_router import metrics
from agent_router.bandit import LinUCBBandit
from agent_router.config import Settings
from agent_router.db import DatabaseConnection
from agent_router.embed import EmbedderBase
from agent_router.schemas import OutcomeEnum

_logger = logging.getLogger(__name__)

_LATENCY_THRESHOLD_MS = 1000.0  # below this: bonus; above: small penalty


def _base_reward(outcome: OutcomeEnum, settings: Settings) -> float:
    """Return the base reward for a given outcome."""
    if outcome == OutcomeEnum.success:
        return settings.reward_base_success
    if outcome == OutcomeEnum.failure:
        return settings.reward_base_failure
    if outcome == OutcomeEnum.escalated:
        return settings.reward_base_failure * 0.5
    return 0.0


def _latency_bonus(latency_ms: float | None) -> float:
    """Return a latency-based reward adjustment."""
    if latency_ms is None:
        return 0.0
    if latency_ms < _LATENCY_THRESHOLD_MS:
        return 0.1 * (1.0 - latency_ms / _LATENCY_THRESHOLD_MS)
    return -0.05


def _quality_bonus(quality_score: float | None) -> float:
    """Return a quality-based reward adjustment."""
    if quality_score is not None and 0.0 <= quality_score <= 1.0:
        return 0.1 * quality_score
    return 0.0


def compute_reward(
    outcome: OutcomeEnum,
    latency_ms: float | None,
    quality_score: float | None,
    settings: Settings,
) -> float:
    """Compute reward = base + latency_bonus + quality_bonus, clipped to [clip_min, clip_max].

    - quality_score outside [0.0, 1.0] is treated as absent.
    - latency_bonus = 0.0 when latency_ms is None.
    """
    raw = (
        _base_reward(outcome, settings) + _latency_bonus(latency_ms) + _quality_bonus(quality_score)
    )
    return float(max(settings.reward_clip_min, min(settings.reward_clip_max, raw)))


async def _process_feedback_batch(
    conn: DatabaseConnection,
    rows: Iterable[tuple[object, ...]],
    bandit: LinUCBBandit,
    embedder: EmbedderBase,
    settings: Settings,
) -> None:
    """Update bandit weights for a batch of feedback rows and mark them processed."""
    processed_ids: list[str] = []
    for row in rows:
        feedback_id = cast(str, row[0])
        agent_id = cast(str, row[1])
        outcome = OutcomeEnum(cast(str, row[2]))
        latency_ms = cast(float | None, row[3])
        quality_score = cast(float | None, row[4])
        task = cast(str, row[5])
        reward = compute_reward(outcome, latency_ms, quality_score, settings)
        task_vec = await embedder.embed(task)
        bandit.update(agent_id, task_vec, reward)
        await bandit.persist_to_db(conn, agent_id)
        metrics.bandit_updates_total.inc()
        processed_ids.append(feedback_id)

    now = datetime.now(UTC).isoformat()
    for feedback_id in processed_ids:
        await conn.execute(
            "UPDATE feedback SET processed_at = ? WHERE id = ?",
            (now, feedback_id),
        )
    await conn.commit()

    pending_rows = list(
        await conn.execute_fetchall("SELECT COUNT(*) FROM feedback WHERE processed_at IS NULL")
    )
    if pending_rows:
        metrics.feedback_queue_depth.set(float(pending_rows[0][0]))
    else:
        metrics.feedback_queue_depth.set(0)


async def feedback_processor_loop(
    db_factory: Callable[[], AbstractAsyncContextManager[DatabaseConnection]],
    bandit: LinUCBBandit,
    embedder: EmbedderBase,
    settings: Settings,
    on_bandit_update: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Drain unprocessed feedback rows and update bandit weights.

    Wake every bandit_update_interval_s seconds.
    Query up to bandit_update_batch_size unprocessed rows joined to routing_log.
    All updates and state persistence happen in one transaction per batch.
    """
    while True:
        try:
            await asyncio.sleep(settings.bandit_update_interval_s)
            async with db_factory() as conn:
                rows = await conn.execute_fetchall(
                    """SELECT f.id, f.agent_id, f.outcome, f.latency_ms, f.quality_score, rl.task
                       FROM feedback f
                       JOIN routing_log rl ON rl.request_id = f.request_id
                       WHERE f.processed_at IS NULL
                       LIMIT ?""",
                    (settings.bandit_update_batch_size,),
                )
                if not rows:
                    pending_rows = list(
                        await conn.execute_fetchall(
                            "SELECT COUNT(*) FROM feedback WHERE processed_at IS NULL"
                        )
                    )
                    if pending_rows:
                        metrics.feedback_queue_depth.set(float(pending_rows[0][0]))
                    else:
                        metrics.feedback_queue_depth.set(0)
                    continue
                await _process_feedback_batch(conn, rows, bandit, embedder, settings)
                if on_bandit_update is not None:
                    await on_bandit_update()
        except asyncio.CancelledError:
            break
        except Exception:
            _logger.exception("Error in feedback processor loop")
