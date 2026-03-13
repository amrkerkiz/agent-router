from __future__ import annotations

from collections.abc import Iterator
from itertools import cycle
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("pytest_benchmark")

from agent_router.config import Settings, get_settings
from agent_router.main import app

_AGENTS = (
    ("coder", "Coder", ["implement feature", "write function", "build api endpoint"]),
    ("tester", "Tester", ["write unit tests", "add test coverage", "create integration test"]),
    ("reviewer", "Reviewer", ["review pull request", "code review", "spot regression risks"]),
    ("debugger", "Debugger", ["fix bug", "debug issue", "analyze logs"]),
    ("devops", "DevOps", ["deploy service", "fix ci pipeline", "set up monitoring"]),
)

_TASKS = (
    "Implement a feature flag for checkout with API compatibility guarantees.",
    "Write unit tests for the payment retry flow and add better assertions.",
    "Review a pull request that refactors the billing orchestration layer.",
    "Debug a flaky request path that only fails under concurrent load.",
    "Set up monitoring for a worker rollout and check deployment safety.",
)


@pytest.fixture
def benchmark_client(tmp_db_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        embed_provider="mock",
        db_path=tmp_db_path,
        route_cache_ttl_s=0,
        rate_limit_route_rps=10_000,
    )
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        with TestClient(app) as client:
            for agent_id, name, anchors in _AGENTS:
                response = client.put(
                    f"/agents/{agent_id}",
                    json={
                        "name": name,
                        "description": f"{name} benchmark agent",
                        "tags": [agent_id],
                        "anchor_phrases": anchors,
                    },
                )
                assert response.status_code == 200
            yield client
    finally:
        app.dependency_overrides.clear()


def test_route_hot_path_benchmark(benchmark_client: TestClient, benchmark: object) -> None:
    task_cycle = cycle(_TASKS)

    def route_once() -> None:
        response = benchmark_client.post(
            "/route",
            json={
                "task": next(task_cycle),
                "options": {"dry_run": True, "top_k": 3},
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["primary"]["agent_id"]
        assert body["routing_strategy"]

    benchmark.pedantic(route_once, iterations=4, rounds=25)
