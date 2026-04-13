"""Database helpers for Agent Router."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from agent_router.config import Settings

_ENGINES: dict[str, AsyncEngine] = {}


def _resolve_database_url(target: Settings | Path | str) -> str:
    if isinstance(target, Settings):
        return target.resolved_database_url
    if isinstance(target, Path):
        return f"sqlite+aiosqlite:///{target.as_posix()}"
    return target


def _is_sqlite_url(database_url: str) -> bool:
    return database_url.startswith("sqlite+aiosqlite:///")


def _get_engine(database_url: str) -> AsyncEngine:
    engine = _ENGINES.get(database_url)
    if engine is None:
        engine = create_async_engine(database_url, future=True)
        _ENGINES[database_url] = engine
    return engine


async def close_all_engines() -> None:
    """Dispose all cached SQLAlchemy engines."""
    for database_url, engine in list(_ENGINES.items()):
        await engine.dispose()
        _ENGINES.pop(database_url, None)


def _normalise_query(
    sql: str, params: Mapping[str, Any] | Sequence[Any] | None
) -> tuple[str, dict[str, Any]]:
    if params is None:
        return sql, {}
    if isinstance(params, Mapping):
        return sql, dict(params)
    converted_sql = sql
    converted_params: dict[str, Any] = {}
    for index, value in enumerate(params):
        placeholder = f":p{index}"
        converted_sql = converted_sql.replace("?", placeholder, 1)
        converted_params[f"p{index}"] = value
    return converted_sql, converted_params


class DatabaseConnection:
    """Thin async wrapper over SQLAlchemy connections with tuple-based fetch helpers."""

    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn

    async def execute(
        self, sql: str, params: Mapping[str, Any] | Sequence[Any] | None = None
    ) -> CursorResult[Any]:
        query, bound_params = _normalise_query(sql, params)
        return await self._conn.execute(text(query), bound_params)

    async def execute_fetchall(
        self, sql: str, params: Mapping[str, Any] | Sequence[Any] | None = None
    ) -> list[tuple[Any, ...]]:
        result = await self.execute(sql, params)
        return list(result.tuples().all())

    async def execute_fetchone(
        self, sql: str, params: Mapping[str, Any] | Sequence[Any] | None = None
    ) -> tuple[Any, ...] | None:
        result = await self.execute(sql, params)
        return result.tuples().first()

    async def commit(self) -> None:
        await self._conn.commit()

    async def exec_driver_sql(self, sql: str) -> CursorResult[Any]:
        return await self._conn.exec_driver_sql(sql)


async def init_db(conn: DatabaseConnection, database_url: str) -> None:
    """Apply backend-specific connection setup."""
    if not _is_sqlite_url(database_url):
        return
    await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    await conn.exec_driver_sql("PRAGMA synchronous=NORMAL")
    await conn.exec_driver_sql("PRAGMA busy_timeout=5000")
    await conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    await conn.commit()


async def run_migrations(target: Settings | Path | str) -> None:
    """Run Alembic migrations for the configured database."""
    database_url = _resolve_database_url(target)
    if _is_sqlite_url(database_url):
        db_path = Path(database_url.removeprefix("sqlite+aiosqlite:///"))
        db_path.parent.mkdir(parents=True, exist_ok=True)
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    await asyncio.to_thread(command.upgrade, config, "head")


@asynccontextmanager
async def get_db_conn(target: Settings | Path | str) -> AsyncGenerator[DatabaseConnection, None]:
    """Yield a configured async database connection and close it on exit."""
    database_url = _resolve_database_url(target)
    engine = _get_engine(database_url)
    async with engine.connect() as raw_conn:
        conn = DatabaseConnection(raw_conn)
        await init_db(conn, database_url)
        yield conn
