"""M8 configuration. Variables use the ``IDEAXIS_IDEATION_`` prefix."""

from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings


class IdeationSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_IDEATION_", env_ignore_empty=True)

    internal_token: SecretStr
    # "deterministic": rule-based roles, no model, no network. "hosted": a chat model via M5.
    roles: Literal["deterministic", "hosted"] = "deterministic"
    tools_url: str = "http://tools:8000"  # M5, the only route to a hosted model
    # Hard cap on model calls per run (each role turn is one call). M5 also has a daily quota.
    max_model_calls: int = Field(default=12, ge=1, le=40)
    max_tokens_per_call: int = Field(default=900, ge=64, le=4096)
    model_timeout_seconds: float = Field(default=120.0, gt=0, le=600)

    @field_validator("internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("the internal token must contain at least 32 characters")
        return value
