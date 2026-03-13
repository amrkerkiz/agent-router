from __future__ import annotations

import random
from uuid import uuid4

from locust import HttpUser, between, task

ROUTE_TASKS = [
    "implement a new feature in Python",
    "write unit tests for the auth module",
    "review the checkout refactor",
    "fix the null pointer exception in checkout",
    "design the event-driven architecture",
    "audit the API for vulnerabilities",
    "set up CI for the repository",
    "analyze the conversion rate drop",
]

OUTCOMES = ["success", "failure", "escalated", "skipped"]


class ReadEndpointsUser(HttpUser):
    wait_time = between(0.05, 0.2)

    @task(5)
    def health(self) -> None:
        self.client.get("/healthz", name="/healthz")

    @task(3)
    def ready(self) -> None:
        self.client.get("/readyz", name="/readyz")

    @task(2)
    def metrics(self) -> None:
        self.client.get("/metrics", name="/metrics")

    @task(2)
    def list_agents(self) -> None:
        self.client.get("/agents", name="/agents")

    @task(2)
    def list_rules(self) -> None:
        self.client.get("/agents/rules", name="/agents/rules")


class RouteAndFeedbackUser(HttpUser):
    wait_time = between(0.1, 0.4)

    @task(4)
    def route(self) -> None:
        with self.client.post(
            "/route",
            json={"task": random.choice(ROUTE_TASKS)},
            name="/route",
            catch_response=True,
        ) as response:
            if response.status_code in (200, 501):
                response.success()
            else:
                response.failure(f"unexpected status: {response.status_code}")

    @task(1)
    def feedback(self) -> None:
        with self.client.post(
            "/feedback",
            json={
                "request_id": str(uuid4()),
                "agent_id": "coder",
                "outcome": random.choice(OUTCOMES),
                "latency_ms": 125.0,
                "quality_score": 0.8,
            },
            name="/feedback",
            catch_response=True,
        ) as response:
            if response.status_code in (200, 202, 501):
                response.success()
            else:
                response.failure(f"unexpected status: {response.status_code}")
