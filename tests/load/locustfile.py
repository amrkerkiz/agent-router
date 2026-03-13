from __future__ import annotations

import random
from collections import deque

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
type RouteFeedbackEntry = tuple[str, str]
AGENT_PAYLOAD = {
    "name": "Coder",
    "description": "Writes and reviews code",
    "tags": ["code", "review"],
    "anchor_phrases": ["write code", "review code", "implement feature"],
}


def seed_agent(user: HttpUser) -> None:
    with user.client.put(
        "/agents/coder",
        json=AGENT_PAYLOAD,
        name="/agents/{agent_id}",
        catch_response=True,
    ) as response:
        if response.status_code == 200:
            response.success()
            return
        response.failure(f"agent seed failed: {response.status_code}")


class CatalogUser(HttpUser):
    wait_time = between(0.05, 0.2)

    def on_start(self) -> None:
        seed_agent(self)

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


class RoutingUser(HttpUser):
    wait_time = between(0.1, 0.4)

    def on_start(self) -> None:
        self.request_feedback: deque[RouteFeedbackEntry] = deque(maxlen=20)
        seed_agent(self)

    @task(4)
    def route(self) -> None:
        with self.client.post(
            "/route",
            json={"task": random.choice(ROUTE_TASKS)},
            name="/route",
            catch_response=True,
        ) as response:
            if response.status_code == 200:
                body = response.json()
                request_id = body.get("request_id")
                primary = body.get("primary") or {}
                agent_id = primary.get("agent_id")
                if not request_id:
                    response.failure("200 response missing request_id")
                    return
                if not agent_id:
                    response.failure("200 response missing primary.agent_id")
                    return
                self.request_feedback.append((request_id, agent_id))
                response.success()
                return
            response.failure(f"unexpected status: {response.status_code}")

    @task(1)
    def feedback(self) -> None:
        if not self.request_feedback:
            return
        request_id, agent_id = self.request_feedback.popleft()
        with self.client.post(
            "/feedback",
            json={
                "request_id": request_id,
                "agent_id": agent_id,
                "outcome": random.choice(OUTCOMES),
                "latency_ms": 125.0,
                "quality_score": 0.8,
            },
            name="/feedback",
            catch_response=True,
        ) as response:
            if response.status_code in (200, 410):
                response.success()
                return
            response.failure(f"unexpected status: {response.status_code}")
