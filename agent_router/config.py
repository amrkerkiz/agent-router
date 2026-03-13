"""Configuration settings for Agent Router."""

from __future__ import annotations

import functools
from pathlib import Path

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
    db_path: Path = Path("./data/agent-router.db")
    embed_provider: str = "mock"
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

    @model_validator(mode="after")
    def validate_route_alpha_weights(self) -> Settings:
        """Ensure route scoring weights remain bounded."""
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
    def validate_embed_model_path(self) -> Settings:
        """Validate the ONNX model path when local inference is enabled."""
        if self.embed_provider == "onnx_local" and not self.embed_model_path.exists():
            raise ValueError("embed_model_path does not exist")
        return self


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached settings instance for process-wide reuse."""
    return Settings()
