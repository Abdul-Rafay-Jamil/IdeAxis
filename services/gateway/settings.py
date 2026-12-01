"""Gateway configuration. Secrets come only from the environment."""

from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings


class GatewaySettings(ServiceSettings):
    """Variables use the ``IDEAXIS_GATEWAY_`` prefix.

    Without ``profile_url`` the gateway serves only health and readiness probes, as in the
    foundation release. With it, the public account, profile, idea and Validate APIs are
    mounted and M1 forwards to M2 and M3 over their internal APIs. M1 has no database access.
    """

    model_config = SettingsConfigDict(env_prefix="IDEAXIS_GATEWAY_", env_ignore_empty=True)

    profile_url: str | None = None
    orchestrator_url: str | None = None
    internal_token: SecretStr | None = None
    upstream_timeout_seconds: float = Field(default=10.0, gt=0, le=60)

    auth_rate_limit_per_minute: int = Field(default=10, ge=1)
    login_rate_limit_per_minute: int = Field(default=5, ge=1)
    validate_rate_limit_per_minute: int = Field(default=10, ge=1)
    events_rate_limit_per_minute: int = Field(default=30, ge=1)
    sse_poll_seconds: float = Field(default=0.25, gt=0, le=5)
    sse_max_seconds: float = Field(default=900.0, gt=0)

    @model_validator(mode="after")
    def check_application_mode(self) -> Self:
        if self.profile_url is not None:
            token = self.internal_token
            if self.orchestrator_url is None:
                raise ValueError("IDEAXIS_GATEWAY_ORCHESTRATOR_URL is required with a profile URL")
            if token is None or len(token.get_secret_value()) < 32:
                raise ValueError(
                    "IDEAXIS_GATEWAY_INTERNAL_TOKEN must contain at least 32 characters"
                )
        return self
