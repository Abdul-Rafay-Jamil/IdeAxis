"""Typed, bounded execution admission and single-use approval contracts."""

from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from shared.schemas.common import Contract, Identifier, PositiveInt, V1Contract, VersionTag

Units = Annotated[int, Field(strict=True, ge=0, le=100_000_000)]
ApprovalStatus = Literal["pending", "approved", "declined", "expired", "consumed", "invalidated"]


class UnitsBudget(Contract):
    steps: Units = 0
    calls: Units = 0
    pages: Units = 0
    input_tokens: Units = 0
    completion_tokens: Units = 0
    model_calls: Units = 0
    cost_microusd: Units = 0

    def plus(self, other: Self) -> Self:
        return type(self).model_validate(
            {key: value + getattr(other, key) for key, value in self.model_dump().items()}
        )

    def fits(self, limit: Self) -> bool:
        return all(value <= getattr(limit, key) for key, value in self.model_dump().items())


class ApprovalPlan(V1Contract):
    operation: Literal["evidence_retrieval", "model_scoring"]
    reason: Literal["policy_required", "page_budget_increase"]
    current: UnitsBudget
    increase: UnitsBudget
    estimate: UnitsBudget
    config_version: VersionTag

    @model_validator(mode="after")
    def bounded(self) -> Self:
        # Only the pre-dispatch scout page limit is eligible for an increase.
        if self.increase != UnitsBudget(pages=self.increase.pages) or self.increase.pages > 20:
            raise ValueError("only a bounded page increase is supported")
        if not self.estimate.fits(self.current.plus(self.increase)) or self.estimate.cost_microusd:
            raise ValueError("approval estimate exceeds the supported envelope")
        return self


class PauseApproval(Contract):
    plan: ApprovalPlan
    root_step: PositiveInt
    ttl_seconds: Annotated[int, Field(strict=True, ge=1, le=86400)]


class ApprovalView(V1Contract):
    id: Identifier
    run_id: Identifier
    status: ApprovalStatus
    plan: ApprovalPlan
    created_at: AwareDatetime
    expires_at: AwareDatetime
    decided_at: AwareDatetime | None = None
    consumed_at: AwareDatetime | None = None


class ApprovalRead(V1Contract):
    approval: ApprovalView | None = None


class BudgetRead(V1Contract):
    limits: UnitsBudget
    reserved: UnitsBudget


class ApprovalDecision(Contract):
    decision: Literal["approve", "decline"]


class StartRun(Contract):
    limits: UnitsBudget
    config_version: VersionTag


class RunClaim(V1Contract):
    started: bool
    root_step: PositiveInt | None = None
    approval: ApprovalView | None = None


class ApprovalRecovery(V1Contract):
    run_ids: list[Identifier]
