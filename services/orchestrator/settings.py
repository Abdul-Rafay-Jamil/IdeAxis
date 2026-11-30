"""M3 configuration. Variables use the ``IDEAXIS_ORCHESTRATOR_`` prefix."""

from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings


class OrchestratorSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_ORCHESTRATOR_", env_ignore_empty=True)

    internal_token: SecretStr
    profile_url: str = "http://profile:8000"
    verdict_url: str = "http://verdict:8000"
    profile_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    verdict_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    scorer_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    retry_attempts: int = Field(default=2, ge=1, le=5)
    retry_backoff_seconds: float = Field(default=0.2, ge=0, le=5)
    cache_ttl_seconds: int = Field(default=3600, ge=1, le=86400)
    rubrics_version: str = "rubrics@v1"
    max_concurrent_runs: int = Field(default=2, ge=1, le=16)

    # Only the deterministic mock provider exists in this release.
    evidence_provider: Literal["mock"] = "mock"
    mock_default_scenario: str = "go"
    # Off by default. Enables [mock:<scenario>] markers in idea text for development and tests.
    mock_markers_enabled: bool = False

    recovery_interval_seconds: float = Field(default=60.0, gt=0)
    stale_queued_seconds: int = Field(default=30, ge=1)
    stale_running_seconds: int = Field(default=300, ge=30)

    @field_validator("internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("the internal token must contain at least 32 characters")
        return value
