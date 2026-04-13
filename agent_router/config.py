"""Configuration settings for Agent Router."""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    port: int = 3721
    database_url: str | None = None
    db_path: Path = Path("./data/agent-router.db")
    redis_url: str | None = None
    embed_provider: Literal["mock", "onnx_local"] = "mock"
    embed_model_name: str = "BAAI/bge-small-en-v1.5"
    embed_model_path: Path = Path("./models/bge-small-en-v1.5")
    embed_cache_ttl_s: int = 3600
    embed_cache_size: int = 4096
    route_alpha_semantic: float = 0.5
    route_alpha_bandit: float = 0.5
    bandit_alpha: float = 0.2
    bandit_projection_dim: int = 32
    feedback_staleness_secs: int = 86400
    rate_limit_route_rps: int = 100
    request_timeout_secs: float = 5.0
    route_cache_ttl_s: int = 3600
    log_level: str = "info"
    reward_base_success: float = 1.0
    reward_base_failure: float = -1.0
    reward_clip_min: float = -2.0
    reward_clip_max: float = 2.0
    bandit_update_interval_s: float = 5.0
    bandit_update_batch_size: int = 50
    graceful_shutdown_timeout_s: float = 5.0
    scaling_data_root: Path = Path(".")
    scaling_stale_after_hours: int = 168
    cors_allow_origins: str = ""
    seed_default_catalog: bool = False

    @model_validator(mode="after")
    def validate_route_alpha_weights(self) -> Settings:
        """Ensure route scoring weights remain bounded."""
        if self.route_alpha_semantic < 0 or self.route_alpha_bandit < 0:
            msg = "route_alpha_semantic and route_alpha_bandit must be non-negative"
            raise ValueError(msg)
        if self.route_alpha_semantic + self.route_alpha_bandit > 1.5:
            msg = "route_alpha_semantic + route_alpha_bandit must not exceed 1.5"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def validate_bandit_projection_dim(self) -> Settings:
        """Ensure the projection dimension is large enough for JL projection."""
        if self.bandit_projection_dim < 8:
            raise ValueError("bandit_projection_dim must be >= 8")
        return self

    @model_validator(mode="after")
    def validate_scaling_staleness(self) -> Settings:
        """Ensure scaling evidence staleness uses a positive threshold."""
        if self.scaling_stale_after_hours <= 0:
            raise ValueError("scaling_stale_after_hours must be > 0")
        return self

    @model_validator(mode="after")
    def validate_embed_model_path(self) -> Settings:
        """Validate the ONNX model path when local inference is enabled."""
        if self.embed_provider == "onnx_local" and not self.embed_model_path.exists():
            raise ValueError("embed_model_path does not exist")
        return self

    @model_validator(mode="after")
    def validate_database_url(self) -> Settings:
        """Ensure the configured database backend is one of the supported async drivers."""
        if self.database_url is None:
            return self
        scheme = urlparse(self.database_url).scheme
        if scheme not in {"sqlite+aiosqlite", "postgresql+asyncpg"}:
            raise ValueError("database_url must use sqlite+aiosqlite or postgresql+asyncpg")
        return self

    @property
    def resolved_embed_provider(self) -> str:
        """Return the effective embed provider for the current settings."""
        if "embed_provider" in self.model_fields_set:
            return self.embed_provider
        if self.embed_model_path.exists():
            return "onnx_local"
        return self.embed_provider

    @property
    def resolved_database_url(self) -> str:
        """Return the configured database URL, defaulting to the local SQLite database."""
        if self.database_url is not None:
            return self.database_url
        return f"sqlite+aiosqlite:///{self.db_path.as_posix()}"

    @property
    def resolved_cache_url(self) -> str:
        """Return the configured cache backend URL, defaulting to in-memory caching."""
        if self.redis_url is not None:
            return self.redis_url
        return "mem://"

    @property
    def database_backend(self) -> str:
        """Return the configured database backend name."""
        return urlparse(self.resolved_database_url).scheme

    @property
    def cache_backend(self) -> str:
        """Return the configured cache backend name."""
        return urlparse(self.resolved_cache_url).scheme

    @property
    def resolved_cors_allow_origins(self) -> list[str]:
        """Return the normalized CORS allow-list from the comma-separated setting."""
        return [origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()]


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached settings instance for process-wide reuse."""
    return Settings()
