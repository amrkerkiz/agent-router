import os
from pathlib import Path

import pytest
from pydantic import ValidationError
from pytest import MonkeyPatch

from agent_router.config import Settings


def test_given_mock_provider_when_building_settings_then_succeeds() -> None:
    settings = Settings(embed_provider="mock")
    assert settings.port == 3721
    assert settings.embed_provider == "mock"


def test_given_onnx_provider_and_missing_model_path_when_building_settings_then_raises(
    tmp_path: Path,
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


def test_given_negative_route_weight_when_building_settings_then_raises() -> None:
    with pytest.raises(ValidationError):
        Settings(embed_provider="mock", route_alpha_semantic=-0.1)


def test_given_invalid_embed_provider_when_building_settings_then_raises() -> None:
    with pytest.raises(ValidationError):
        Settings(embed_provider="onnx")


def test_given_projection_dim_below_minimum_when_building_settings_then_raises() -> None:
    with pytest.raises(ValidationError):
        Settings(embed_provider="mock", bandit_projection_dim=4)


def test_given_env_var_override_when_building_settings_then_reads_env(
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("PORT", "9000")
    settings = Settings(embed_provider="mock")
    assert settings.port == 9000


def test_given_default_settings_when_model_present_then_provider_resolves_to_onnx(
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.delenv("EMBED_PROVIDER", raising=False)
    settings = Settings()
    expected = "onnx_local" if settings.embed_model_path.exists() else "mock"
    assert settings.resolved_embed_provider == expected


def test_given_explicit_mock_provider_when_model_present_then_provider_stays_mock() -> None:
    settings = Settings(embed_provider="mock", embed_model_path=Path("models/bge-small-en-v1.5"))
    assert settings.resolved_embed_provider == "mock"


def test_given_database_url_when_building_settings_then_property_uses_it() -> None:
    settings = Settings(
        embed_provider="mock",
        database_url="postgresql+asyncpg://user:pass@localhost:5432/agent_router",
    )
    assert settings.resolved_database_url == settings.database_url


def test_given_redis_url_when_building_settings_then_property_uses_it() -> None:
    settings = Settings(embed_provider="mock", redis_url="redis://localhost:6379/0")
    assert settings.resolved_cache_url == "redis://localhost:6379/0"


def test_get_settings_returns_cached_instance() -> None:
    from agent_router.config import get_settings

    os.environ.pop("EMBED_PROVIDER", None)
    get_settings.cache_clear()
    first = get_settings()
    second = get_settings()
    assert first is second


def test_given_non_positive_scaling_staleness_when_building_settings_then_raises() -> None:
    with pytest.raises(ValidationError):
        Settings(embed_provider="mock", scaling_stale_after_hours=0)
