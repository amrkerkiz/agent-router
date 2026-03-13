"""Shared test fixtures for Agent Router."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture
def tmp_db_path(tmp_path: Path) -> Iterator[Path]:
    """Return a path to a temporary SQLite database file."""
    yield tmp_path / "agent-router-test.db"


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Treat an empty test collection as success during scaffold phases."""
    if session.testscollected == 0 and exitstatus == 5:
        session.exitstatus = 0
