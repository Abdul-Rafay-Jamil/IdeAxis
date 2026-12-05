"""M7 configuration. Variables use the ``IDEAXIS_ANALYST_`` prefix."""

from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings


class AnalystSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_ANALYST_", env_ignore_empty=True)

    internal_token: SecretStr
    # The M6 snapshot directory (``cards.jsonl.gz`` + ``manifest.json``). Read only, no network.
    snapshot_dir: Path | None = None

    @field_validator("internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("the internal token must contain at least 32 characters")
        return value
