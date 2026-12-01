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

    # "mock": deterministic fixtures. "m6": real retrieval from the knowledge base (scores stay
    # mock). M2's IDEAXIS_PROFILE_EVIDENCE_MODE must be "live" when this is "m6".
    evidence_provider: Literal["mock", "m6"] = "mock"
    kb_url: str = "http://kb:8000"
    kb_timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    # Empty disables on-demand scouting when the knowledge base returns too little evidence.
    scouts_url: str | None = None
    scouts_timeout_seconds: float = Field(default=90.0, gt=0, le=300)
    evidence_min_items: int = Field(default=3, ge=0, le=50)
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
