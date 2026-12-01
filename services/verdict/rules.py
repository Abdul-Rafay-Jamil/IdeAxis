"""Starting rules from Project §5. Configuration is owned by the deployment."""

from decimal import Decimal
from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings
from shared.schemas.common import VersionTag
from shared.schemas.ideas import Goal
from shared.schemas.verdict import Dimension, Thresholds

DEFAULT_WEIGHTS = {
    Goal.STARTUP: dict(zip(Dimension, [25, 20, 20, 15, 15, 5], strict=True)),
    Goal.PORTFOLIO: dict(zip(Dimension, [15, 15, 15, 25, 10, 20], strict=True)),
    Goal.COURSE_PROJECT: dict(zip(Dimension, [10, 10, 15, 35, 10, 20], strict=True)),
}


class VerdictSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_VERDICT_", env_ignore_empty=True)

    internal_token: SecretStr | None = None
    go_threshold: float = 70
    no_threshold: float = 50
    floor: float = 1.5
    confidence_threshold: float = 0.5
    weights: dict[Goal, dict[Dimension, int]] = Field(default_factory=lambda: DEFAULT_WEIGHTS)
    weights_version: VersionTag = "w1"

    @property
    def thresholds(self) -> Thresholds:
        return Thresholds(
            T_go=self.go_threshold,
            T_no=self.no_threshold,
            floor=self.floor,
            confidence=self.confidence_threshold,
        )

    @model_validator(mode="after")
    def check_rules(self) -> Self:
        _ = self.thresholds
        if set(self.weights) != set(Goal):
            raise ValueError("provide a weight preset for every goal")
        for weights in self.weights.values():
            if set(weights) != set(Dimension) or min(weights.values()) < 0:
                raise ValueError("weights must cover all dimensions and be nonnegative")
            if sum(weights.values()) != 100:
                raise ValueError("each goal weight preset must sum to 100")
        return self


def decimal(value: float) -> Decimal:
    return Decimal(str(value))
