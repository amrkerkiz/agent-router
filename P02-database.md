# P02 - Database Layer + Alembic Migrations

**Commit message:** `feat: add SQLite database layer and initial Alembic migration`

## Recovery check
Read `PROGRESS.md`. If Active Phase is P02, check your todo tool and continue from the first unchecked item.

---

## Todos - create these before writing any code
- [ ] Write `tests/unit/test_db.py` - run, confirm tests FAIL
- [ ] Implement `agent_router/db.py` (WAL mode, pragmas, context manager)
- [ ] Run `uv run alembic init -t async migrations`
- [ ] Configure `alembic.ini` + `migrations/env.py`
- [ ] Write `migrations/versions/0001_initial_schema.py` (6 tables)
- [ ] Verify `run_migrations` is idempotent (run twice, no errors)
- [ ] `mypy --strict` + `ruff` pass
- [ ] Update `PROGRESS.md` → `P02 [x]`, Active Phase → P03
- [ ] Commit

---

## What you are building
The database connection helper and the 6-table schema migration.
The migration must be idempotent - safe to call on every startup.

## Write tests first

### `tests/unit/test_db.py`

```python
from pathlib import Path

import pytest
import aiosqlite

from agent_router.db import get_db_conn, init_db, run_migrations


async def test_given_fresh_db_when_init_called_then_wal_mode_enabled(
    tmp_db_path: Path,
) -> None:
    async with aiosqlite.connect(tmp_db_path) as conn:
        await init_db(conn)
        async with conn.execute("PRAGMA journal_mode") as cur:
            row = await cur.fetchone()
            assert row is not None and row[0] == "wal"


async def test_given_fresh_db_when_migrations_run_then_all_six_tables_exist(
    tmp_db_path: Path,
) -> None:
    await run_migrations(tmp_db_path)
    async with aiosqlite.connect(tmp_db_path) as conn:
        async with conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ) as cur:
            tables = {row[0] async for row in cur}
    expected = {
        "agents", "rule_set", "routing_log",
        "routing_log_alternatives", "bandit_state", "feedback",
    }
    assert expected.issubset(tables)


async def test_given_already_migrated_db_when_migrations_run_again_then_no_error(
    tmp_db_path: Path,
) -> None:
    await run_migrations(tmp_db_path)
    await run_migrations(tmp_db_path)
    # must not raise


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
        async with conn.execute(
            "SELECT COUNT(*) FROM feedback WHERE request_id='req1'"
        ) as cur:
            row = await cur.fetchone()
            assert row is not None and row[0] == 1


async def test_given_feedback_table_when_schema_inspected_then_processed_at_exists(
    tmp_db_path: Path,
) -> None:
    await run_migrations(tmp_db_path)
    async with aiosqlite.connect(tmp_db_path) as conn:
        async with conn.execute("PRAGMA table_info(feedback)") as cur:
            cols = {row[1] async for row in cur}
    assert "processed_at" in cols


async def test_given_db_path_when_get_db_conn_called_then_returns_connection(
    tmp_db_path: Path,
) -> None:
    async with get_db_conn(tmp_db_path) as conn:
        assert conn is not None
        async with conn.execute("SELECT 1") as cur:
            row = await cur.fetchone()
            assert row == (1,)
```

## Implement

### `agent_router/db.py`

```python
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

import aiosqlite
import alembic.command
import alembic.config


async def init_db(conn: aiosqlite.Connection) -> None:
    """Enable WAL mode and foreign keys."""
    await conn.execute("PRAGMA journal_mode=WAL")
    await conn.execute("PRAGMA foreign_keys=ON")
    await conn.commit()


async def run_migrations(db_path: Path) -> None:
    """Run Alembic migrations. Idempotent - safe to call on every startup."""
    cfg = alembic.config.Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db_path}")
    alembic.command.upgrade(cfg, "head")


@asynccontextmanager
async def get_db_conn(
    db_path: Path,
) -> AsyncGenerator[aiosqlite.Connection, None]:
    """Open a connection with pragmas, yield, close."""
    async with aiosqlite.connect(db_path) as conn:
        await init_db(conn)
        yield conn
```

### Alembic setup
Use the async template so `aiosqlite` works:

```bash
uv run alembic init -t async migrations
```

- `alembic.ini`: set `script_location = migrations`
- `migrations/env.py`: use `sqlite+aiosqlite:///` URL, add `render_as_batch=True` to `context.configure()` (SQLite cannot ALTER TABLE natively; batch mode rewrites via a temp copy)

### `migrations/versions/0001_initial_schema.py`
Create these 6 tables:

| Table | Key columns |
|---|---|
| `agents` | `id TEXT PK`, `name TEXT`, `description TEXT`, `tags TEXT`, `anchor_embedding BLOB`, `updated_at TEXT` |
| `rule_set` | `id TEXT PK`, `name TEXT`, `rule_type TEXT`, `pattern TEXT`, `agent_ids TEXT`, `priority INT`, `effect TEXT` |
| `routing_log` | `id TEXT PK`, `request_id TEXT UNIQUE`, `task TEXT`, `chosen_agent_id TEXT`, `strategy TEXT`, `confidence REAL`, `latency_ms REAL`, `created_at TEXT` |
| `routing_log_alternatives` | `id TEXT PK`, `routing_log_id TEXT FK→routing_log(id)`, `agent_id TEXT`, `score REAL`, `rank INT` |
| `bandit_state` | `agent_id TEXT PK`, `a_matrix BLOB NOT NULL`, `b_vector BLOB NOT NULL`, `dims TEXT NOT NULL` |
| `feedback` | `id TEXT PK`, `request_id TEXT UNIQUE`, `agent_id TEXT`, `outcome TEXT`, `reward REAL`, `latency_ms REAL`, `created_at TEXT`, `processed_at TEXT NULL` |

## Verify and commit

```bash
uv run pytest tests/unit/test_db.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
# Update PROGRESS.md then:
git add -A
git commit -m "feat: add SQLite database layer and initial Alembic migration"
```

---

## Done when
- All 6 db tests pass.
- `run_migrations` called twice on the same database does not raise.
- `feedback.request_id` UNIQUE constraint is enforced (tested).

## Next
Continue the shared base stream with **P03-http-skeleton.md**.
