"""M3 configuration. Variables use the ``IDEAXIS_ORCHESTRATOR_`` prefix."""

from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings


class OrchestratorSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_ORCHESTRATOR_", env_ignore_empty=True)

    internal_token: SecretStr
    profile_url: str = "http://profile:8000"
    verdict_url: str = "http://verdict:8000"
    profile_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    verdict_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    # Per agent attempt. With real models (scorer_provider "m9") several dimension calls queue
    # in M10, so raise this (for example to 600) together with stale_running_seconds.
    scorer_timeout_seconds: float = Field(default=15.0, gt=0, le=1800)
    retry_attempts: int = Field(default=2, ge=1, le=5)
    retry_backoff_seconds: float = Field(default=0.2, ge=0, le=5)
    max_run_steps: int = Field(default=40, ge=1, le=100)
    max_run_calls: int = Field(default=40, ge=1, le=100)
    max_run_pages: int = Field(default=4, ge=0, le=20)
    max_run_input_tokens: int = Field(default=96000, ge=0, le=1000000)
    max_run_model_calls: int = Field(default=24, ge=0, le=1000)
    input_tokens_per_attempt: int = Field(default=3072, ge=1, le=65536)
    approval_max_extra_pages: int = Field(default=4, ge=0, le=20)
    approval_actions: frozenset[Literal["evidence_retrieval", "model_scoring"]] = frozenset()
    approval_ttl_seconds: int = Field(default=1800, ge=1, le=86400)
    max_run_completion_tokens: int = Field(default=9600, ge=0, le=500000)
    max_run_cost_usd: float = Field(default=1.0, ge=0, le=100)
    completion_tokens_per_attempt: int = Field(default=400, ge=1, le=2048)
    cache_ttl_seconds: int = Field(default=3600, ge=1, le=86400)
    rubrics_version: str = "rubrics@v1"
    max_concurrent_runs: int = Field(default=2, ge=1, le=16)

    # "mock": deterministic fixtures. "m6": real retrieval from the knowledge base (scores stay
    # mock). M2's IDEAXIS_PROFILE_EVIDENCE_MODE must be "live" when this is "m6".
    evidence_provider: Literal["mock", "m6"] = "mock"
    kb_url: str = "http://kb:8000"
    analyst_url: str = "http://analyst:8000"
    ideation_url: str = "http://ideation:8000"
    critic_url: str | None = None
    critic_timeout_seconds: float = Field(default=12, gt=0, le=60)
    challenge_timeout_seconds: float = Field(default=90, gt=0, le=3600)
    discover_timeout_seconds: float = Field(default=120, gt=0, le=3600)
    discover_stage_timeout_seconds: float = Field(default=25, gt=0, le=120)
    kb_timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    # Empty disables on-demand scouting when the knowledge base returns too little evidence.
    scouts_url: str | None = None
    scouts_timeout_seconds: float = Field(default=90.0, gt=0, le=300)
    evidence_min_items: int = Field(default=3, ge=0, le=50)
    # "mock": deterministic fixture scorers. "m9": the real M9 agents backed by the M10 model.
    # Real scoring needs real evidence ("m6"); scoring fixture evidence with a model is refused.
    scorer_provider: Literal["mock", "m9"] = "mock"
    scorers_url: str = "http://scorers:8000"
    mock_default_scenario: str = "go"
    # Off by default. Enables [mock:<scenario>] markers in idea text for development and tests.
    mock_markers_enabled: bool = False

    recovery_interval_seconds: float = Field(default=60.0, gt=0)
    stale_queued_seconds: int = Field(default=30, ge=1)
    stale_running_seconds: int = Field(default=300, ge=30, le=86400)

    @field_validator("internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("the internal token must contain at least 32 characters")
        return value

    @model_validator(mode="after")
    def check_scoring(self) -> Self:
        if self.scorer_provider == "m9" and self.evidence_provider != "m6":
            raise ValueError("real scoring (m9) requires real evidence (evidence_provider m6)")
        worst = self.scorer_timeout_seconds * self.retry_attempts
        if self.stale_running_seconds <= worst:
            raise ValueError(
                "stale_running_seconds must exceed scorer_timeout_seconds x retry_attempts, "
                "or recovery would fail runs that are still scoring"
            )
        return self
