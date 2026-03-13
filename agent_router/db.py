"""Database helpers for Agent Router."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite
from alembic import command
from alembic.config import Config


async def init_db(conn: aiosqlite.Connection) -> None:
    """Enable WAL mode and foreign keys for a SQLite connection."""
    await conn.execute("PRAGMA journal_mode=WAL")
    await conn.execute("PRAGMA synchronous=NORMAL")
    await conn.execute("PRAGMA busy_timeout=5000")
    await conn.execute("PRAGMA foreign_keys=ON")
    await conn.commit()


async def run_migrations(db_path: Path) -> None:
    """Run Alembic migrations for the configured SQLite database."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db_path.as_posix()}")
    await asyncio.to_thread(command.upgrade, config, "head")


@asynccontextmanager
async def get_db_conn(db_path: Path) -> AsyncGenerator[aiosqlite.Connection, None]:
    """Yield a configured SQLite connection and close it on exit."""
    async with aiosqlite.connect(db_path) as conn:
        await init_db(conn)
        yield conn
