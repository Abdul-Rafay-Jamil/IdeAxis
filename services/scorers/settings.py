"""M9 configuration. Variables use the ``IDEAXIS_SCORERS_`` prefix."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings

RUBRICS = Path(__file__).resolve().parents[2] / "rubrics"


class ScorerSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_SCORERS_", env_ignore_empty=True)

    internal_token: SecretStr
    model_url: str = "http://model:8000"
    # One call waits in M10's bounded queue behind the other dimensions of the same run.
    model_timeout_seconds: float = Field(default=420.0, gt=0, le=1800)
    rubrics_dir: Path = RUBRICS
    max_evidence: int = Field(default=10, ge=1, le=12)
    quote_chars: int = Field(default=600, ge=100, le=700)
    allow_fallback: bool = True
    # Must equal M10's prompt version. v3 lets feasibility rest on the profile (decision D1).
    prompt_version: Literal["m10-prompt@v2", "m10-prompt@v3"] = "m10-prompt@v2"

    @field_validator("internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("the internal token must contain at least 32 characters")
        return value
