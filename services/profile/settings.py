"""M2 configuration. Variables use the ``IDEAXIS_PROFILE_`` prefix."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings
from shared.schemas.common import Identifier


class ProfileSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_PROFILE_", env_ignore_empty=True)

    database_url: SecretStr
    auth_secret: SecretStr
    internal_token: SecretStr
    redis_url: SecretStr | None = None
    evaluation_operator_ids: frozenset[Identifier] = frozenset()
    evaluation_reports_dir: Path | None = None
    token_ttl_seconds: int = Field(default=3600, ge=60, le=7 * 24 * 3600)
    password_time_cost: int = Field(default=3, ge=1, le=10)
    password_memory_kib: int = Field(default=65536, ge=1024)
    # Stored on each run so every reader can tell mock output from live evidence.
    evidence_mode: Literal["mock", "live"] = "mock"
    # What the deployment's M3 uses to score: mock fixtures or the M9/M10 model path. Only
    # labels runs that have no scores yet; scored runs are labelled from their model tags.
    scoring_mode: Literal["mock", "model"] = "mock"

    @field_validator("auth_secret", "internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("secrets must contain at least 32 characters")
        return value
