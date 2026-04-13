from pathlib import Path
from typing import Any

import aiosqlite
import pytest
from alembic.config import Config

from agent_router.db import get_db_conn, run_migrations


async def test_given_fresh_db_when_init_called_then_wal_mode_enabled(
    tmp_db_path: Path,
) -> None:
    async with get_db_conn(tmp_db_path):
        pass
    async with (
        aiosqlite.connect(tmp_db_path) as conn,
        conn.execute("PRAGMA journal_mode") as cur,
    ):
        row = await cur.fetchone()
        assert row is not None and row[0] == "wal"


async def test_given_fresh_db_when_migrations_run_then_all_six_tables_exist(
    tmp_db_path: Path,
) -> None:
    await run_migrations(tmp_db_path)
    async with (
        aiosqlite.connect(tmp_db_path) as conn,
        conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name") as cur,
    ):
        tables = {row[0] async for row in cur}
    expected = {
        "agents",
        "rule_set",
        "routing_log",
        "routing_log_alternatives",
        "bandit_state",
        "feedback",
    }
    assert expected.issubset(tables)


async def test_given_already_migrated_db_when_migrations_run_again_then_no_error(
    tmp_db_path: Path,
) -> None:
    await run_migrations(tmp_db_path)
    await run_migrations(tmp_db_path)


async def test_given_percent_encoded_database_url_when_migrations_run_then_alembic_accepts_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def fake_upgrade(config: Config, revision: str) -> None:
        seen["url"] = config.get_main_option("sqlalchemy.url")
        seen["revision"] = revision

    monkeypatch.setattr("agent_router.db.command.upgrade", fake_upgrade)

    await run_migrations(
        "postgresql+asyncpg://user:p%21ss@example.postgres.database.azure.com:5432/app?ssl=require"
    )

    assert seen == {
        "url": "postgresql+asyncpg://user:p%21ss@example.postgres.database.azure.com:5432/app?ssl=require",
        "revision": "head",
    }


async def test_given_feedback_table_when_duplicate_request_id_inserted_then_ignored(
    tmp_db_path: Path,
) -> None:
    await run_migrations(tmp_db_path)
    async with aiosqlite.connect(tmp_db_path) as conn:
        await conn.execute(
            "INSERT INTO feedback "
            "(id, request_id, agent_id, outcome, reward, created_at) "
            "VALUES ('f1', 'req1', 'coder', 'success', 1.0, '2026-01-01')"
        )
        await conn.execute(
            "INSERT OR IGNORE INTO feedback "
            "(id, request_id, agent_id, outcome, reward, created_at) "
            "VALUES ('f2', 'req1', 'coder', 'success', 1.0, '2026-01-01')"
        )
        await conn.commit()
        async with conn.execute("SELECT COUNT(*) FROM feedback WHERE request_id='req1'") as cur:
            row = await cur.fetchone()
            assert row is not None and row[0] == 1


async def test_given_feedback_table_when_schema_inspected_then_processed_at_exists(
    tmp_db_path: Path,
) -> None:
    await run_migrations(tmp_db_path)
    async with (
        aiosqlite.connect(tmp_db_path) as conn,
        conn.execute("PRAGMA table_info(feedback)") as cur,
    ):
        cols = {row[1] async for row in cur}
    assert "processed_at" in cols


async def test_given_db_path_when_get_db_conn_called_then_returns_connection(
    tmp_db_path: Path,
) -> None:
    async with get_db_conn(tmp_db_path) as conn:
        assert conn is not None
        row = await conn.execute_fetchone("SELECT 1")
        assert row == (1,)


async def test_given_routing_log_table_when_schema_inspected_then_hybrid_columns_exist(
    tmp_db_path: Path,
) -> None:
    await run_migrations(tmp_db_path)
    async with (
        aiosqlite.connect(tmp_db_path) as conn,
        conn.execute("PRAGMA table_info(routing_log)") as cur,
    ):
        cols = {row[1] async for row in cur}
    for expected in {
        "complexity_score",
        "complexity_tier",
        "task_family",
        "assigned_model",
        "assigned_provider",
        "assigned_reasoning_level",
    }:
        assert expected in cols
