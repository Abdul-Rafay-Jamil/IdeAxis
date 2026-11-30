"""Gateway configuration. Secrets and connection strings come only from the environment."""

from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings


class GatewaySettings(ServiceSettings):
    """Variables use the ``IDEAXIS_GATEWAY_`` prefix.

    Without ``database_url`` the gateway serves only health and readiness probes, as in the
    foundation release. With it, the account, profile, idea and Validate APIs are mounted.
    """

    model_config = SettingsConfigDict(env_prefix="IDEAXIS_GATEWAY_", env_ignore_empty=True)

    database_url: SecretStr | None = None
    redis_url: SecretStr | None = None
    auth_secret: SecretStr | None = None
    token_ttl_seconds: int = Field(default=3600, ge=60, le=7 * 24 * 3600)

    verdict_url: str = "http://verdict:8000"
    verdict_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    scorer_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    retry_attempts: int = Field(default=2, ge=1, le=5)
    retry_backoff_seconds: float = Field(default=0.2, ge=0, le=5)
    cache_ttl_seconds: int = Field(default=3600, ge=1)
    rubrics_version: str = "rubrics@v1"
    max_concurrent_runs: int = Field(default=2, ge=1, le=16)

    mock_default_scenario: str = "go"

    auth_rate_limit_per_minute: int = Field(default=10, ge=1)
    validate_rate_limit_per_minute: int = Field(default=10, ge=1)
    sse_poll_seconds: float = Field(default=0.25, gt=0, le=5)
    sse_max_seconds: float = Field(default=900.0, gt=0)

    password_time_cost: int = Field(default=3, ge=1, le=10)
    password_memory_kib: int = Field(default=65536, ge=1024)

    @model_validator(mode="after")
    def check_secrets(self) -> Self:
        if self.database_url is not None:
            if self.auth_secret is None or len(self.auth_secret.get_secret_value()) < 32:
                raise ValueError("IDEAXIS_GATEWAY_AUTH_SECRET must contain at least 32 characters")
        return self
