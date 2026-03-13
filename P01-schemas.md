# P01 - Pydantic Schemas + Configuration

**Commit message:** `feat: add Pydantic schemas and validated Settings`

## Recovery check

Read `PROGRESS.md`. If Active Phase is P01, check your todo tool and continue from the first unchecked item.

## Todos - create these before writing any code

- [ ] Write `tests/unit/test_schemas.py` and run it to confirm tests fail.
- [ ] Write `tests/unit/test_config.py` and run it to confirm tests fail.
- [ ] Implement `agent_router/schemas.py` until schema tests pass.
- [ ] Implement `agent_router/config.py` until config tests pass.
- [ ] Refactor for clarity (DRY, consistent naming).
- [ ] Update `PROGRESS.md` to mark P01 complete and set Active Phase to P02.
- [ ] Confirm `uv run mypy agent_router/ --strict` and `uv run ruff check . && uv run ruff format --check .` pass.
- [ ] Commit.

## What you are building

The two foundational modules every other module imports:

- `schemas.py` - all request/response types (single source of truth for the API contract)
- `config.py` - `Settings` class with fail-fast validation, loaded once at startup

## Write tests first

### `tests/unit/test_schemas.py`

```python
import pytest
from pydantic import ValidationError

from agent_router.schemas import (
    AgentRecommendation,
    FeedbackAck,
    FeedbackRequest,
    OutcomeEnum,
    RouteContext,
    RouteDecision,
    RouteOptions,
    RouteRequest,
    RoutingStrategy,
)


def test_given_valid_task_when_building_route_request_then_succeeds() -> None:
    req = RouteRequest(task="implement OAuth2 PKCE")
    assert req.task == "implement OAuth2 PKCE"
    assert req.context is None
    assert req.options is None


def test_given_empty_task_when_building_route_request_then_raises() -> None:
    with pytest.raises(ValidationError):
        RouteRequest(task="")


def test_given_task_over_8192_chars_when_building_route_request_then_raises() -> None:
    with pytest.raises(ValidationError):
        RouteRequest(task="x" * 8193)


def test_given_task_of_exactly_8192_chars_when_building_route_request_then_succeeds() -> None:
    RouteRequest(task="x" * 8192)


def test_given_route_options_when_top_k_zero_then_raises() -> None:
    with pytest.raises(ValidationError):
        RouteOptions(top_k=0)


def test_given_route_options_when_top_k_over_ten_then_raises() -> None:
    with pytest.raises(ValidationError):
        RouteOptions(top_k=11)


def test_given_confidence_out_of_range_when_building_recommendation_then_raises() -> None:
    with pytest.raises(ValidationError):
        AgentRecommendation(
            agent_id="a",
            agent_name="A",
            confidence=1.1,
            reasoning="ok",
        )


def test_given_valid_feedback_when_building_request_then_succeeds() -> None:
    req = FeedbackRequest(
        request_id="abc-123",
        agent_id="coder",
        outcome=OutcomeEnum.success,
    )
    assert req.outcome == OutcomeEnum.success


def test_given_invalid_outcome_when_building_feedback_then_raises() -> None:
    with pytest.raises(ValidationError):
        FeedbackRequest(request_id="x", agent_id="y", outcome="unknown")


def test_given_optional_feedback_fields_when_building_request_then_succeeds() -> None:
    req = FeedbackRequest(
        request_id="abc-123",
        agent_id="coder",
        outcome=OutcomeEnum.success,
        latency_ms=123.4,
        quality_score=0.8,
    )
    assert req.latency_ms == 123.4
    assert req.quality_score == 0.8


def test_routing_strategy_enum_contains_all_six_values() -> None:
    values = {s.value for s in RoutingStrategy}
    assert values == {
        "rule_exclusive",
        "rule_prepend",
        "semantic_only",
        "bandit_only",
        "combined",
        "cache_hit",
    }
```

### `tests/unit/test_config.py`

```python
import os

import pytest
from pydantic import ValidationError

from agent_router.config import Settings


def test_given_mock_provider_when_building_settings_then_succeeds() -> None:
    s = Settings(embed_provider="mock")
    assert s.port == 3721
    assert s.embed_provider == "mock"


def test_given_onnx_provider_and_missing_model_path_when_building_settings_then_raises(
    tmp_path,
) -> None:
    with pytest.raises(ValidationError, match="embed_model_path"):
        Settings(embed_provider="onnx_local", embed_model_path=tmp_path / "nonexistent")


def test_given_unreasonable_alpha_weights_when_building_settings_then_raises() -> None:
    with pytest.raises(ValidationError):
        Settings(
            embed_provider="mock",
            route_alpha_semantic=1.0,
            route_alpha_bandit=1.0,
        )


def test_given_projection_dim_below_minimum_when_building_settings_then_raises() -> None:
    with pytest.raises(ValidationError):
        Settings(embed_provider="mock", bandit_projection_dim=4)


def test_given_env_var_override_when_building_settings_then_reads_env(monkeypatch) -> None:
    monkeypatch.setenv("PORT", "9000")
    s = Settings(embed_provider="mock")
    assert s.port == 9000


def test_get_settings_returns_cached_instance() -> None:
    from agent_router.config import get_settings

    os.environ.pop("EMBED_PROVIDER", None)
    a = get_settings()
    b = get_settings()
    assert a is b
```

## Implement

### `agent_router/schemas.py`

Key constraints to enforce with Pydantic `Field`:

- `RouteRequest.task`: `min_length=1`, `max_length=8192`
- `RouteOptions.top_k`: default `3`, `ge=1`, `le=10`
- `AgentRecommendation.confidence`: `ge=0.0`, `le=1.0`
- `OutcomeEnum(str, Enum)`: exactly 4 values - `success`, `failure`, `escalated`, `skipped`
- `RoutingStrategy(str, Enum)`: `rule_exclusive`, `rule_prepend`, `semantic_only`, `bandit_only`, `combined`, `cache_hit`

All other types (`RouteContext`, `RouteOptions`, `AgentScores`, `RouteDecision`, `FeedbackAck`) are straightforward models. Design them to complete the API contract implied by the tests and the endpoint signatures in P03.

`FeedbackRequest` should include:
- `request_id: str`
- `agent_id: str`
- `outcome: OutcomeEnum`
- `latency_ms: float | None = None`
- `quality_score: float | None = None`

### `agent_router/config.py`

Implement `Settings(BaseSettings)` with these fields and defaults:

| Field | Type | Default |
| --- | --- | --- |
| `port` | `int` | `3721` |
| `db_path` | `Path` | `./data/agent-router.db` |
| `embed_provider` | `str` | `"mock"` |
| `embed_model_name` | `str` | `"BAAI/bge-small-en-v1.5"` |
| `embed_model_path` | `Path` | `./models/bge-small-en-v1.5` |
| `embed_cache_ttl_s` | `int` | `3600` |
| `embed_cache_size` | `int` | `4096` |
| `route_alpha_semantic` | `float` | `0.5` |
| `route_alpha_bandit` | `float` | `0.5` |
| `bandit_alpha` | `float` | `0.2` |
| `bandit_projection_dim` | `int` | `32` |
| `feedback_staleness_secs` | `int` | `86400` |
| `rate_limit_route_rps` | `int` | `100` |
| `request_timeout_secs` | `float` | `5.0` |
| `route_cache_ttl_s` | `int` | `3600` |
| `log_level` | `str` | `"info"` |

Add three `@model_validator(mode="after")` methods:

```python
# 1. alpha weights
if self.route_alpha_semantic + self.route_alpha_bandit > 1.5:
    raise ValueError(
        "route_alpha_semantic + route_alpha_bandit must not exceed 1.5"
    )

# 2. projection dim
if self.bandit_projection_dim < 8:
    raise ValueError("bandit_projection_dim must be >= 8")

# 3. model path
if self.embed_provider == "onnx_local" and not self.embed_model_path.exists():
    raise ValueError("embed_model_path does not exist")
```

Add cached getter:

```python
import functools


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
```

## Verify and commit

```bash
uv run pytest tests/unit/test_schemas.py tests/unit/test_config.py -v
uv run mypy agent_router/ --strict
uv run ruff check . && uv run ruff format --check .
```

Update `PROGRESS.md`, then:

```bash
git add -A
git commit -m "feat: add Pydantic schemas and validated Settings"
```

## Done when

- All 11 schema tests and 6 config tests pass.
- `uv run mypy agent_router/ --strict` exits 0.
- `uv run ruff check .` and `uv run ruff format --check .` exit 0.
- `PROGRESS.md` shows P01 as `[x]` and Active Phase as P02.

## Next

Continue the shared base stream with `P02-database.md`.
