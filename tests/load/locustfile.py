from __future__ import annotations

import random
from collections import deque

from locust import HttpUser, between, task

ROUTE_TASKS = [
    "implement a new feature in Python for the billing service",
    "write unit tests for the auth module and cover edge cases",
    "review the checkout refactor before the release branch is cut",
    "fix the null pointer exception in checkout under concurrent load",
    "design the event-driven architecture for the notification platform",
    "audit the API for vulnerabilities and auth flow regressions",
    "set up CI for the repository and improve deployment visibility",
    "analyze the conversion rate drop and summarize the trend",
]
OUTCOMES = ["success", "failure", "escalated", "skipped"]
type RouteFeedbackEntry = tuple[str, str]
AGENT_PAYLOADS = {
    "coder": {
        "name": "Coder",
        "description": "Implements product and backend changes",
        "tags": ["code", "backend"],
        "anchor_phrases": ["write code", "implement feature", "build api endpoint"],
    },
    "tester": {
        "name": "Tester",
        "description": "Owns automated test coverage",
        "tags": ["test", "qa"],
        "anchor_phrases": ["write unit tests", "add test coverage", "create regression test"],
    },
    "reviewer": {
        "name": "Reviewer",
        "description": "Reviews diffs and flags regressions",
        "tags": ["review", "quality"],
        "anchor_phrases": ["review pull request", "code review", "spot regression risks"],
    },
    "debugger": {
        "name": "Debugger",
        "description": "Diagnoses incidents and production bugs",
        "tags": ["bug", "incident"],
        "anchor_phrases": ["fix bug", "debug issue", "analyze logs"],
    },
}


def seed_agent(user: HttpUser) -> None:
    for agent_id, payload in AGENT_PAYLOADS.items():
        with user.client.put(
            f"/agents/{agent_id}",
            json=payload,
            name="/agents/{agent_id}",
            catch_response=True,
        ) as response:
            if response.status_code == 200:
                response.success()
                continue
            response.failure(f"agent seed failed for {agent_id}: {response.status_code}")
            return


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
