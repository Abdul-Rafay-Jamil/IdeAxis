"""M3's view of M2: the run store and scoring cache over M2's internal HTTP API."""

from pydantic import BaseModel

from shared.errors import NotFound
from shared.internal_client import InternalClient
from shared.schemas.approvals import (
    ApprovalRecovery,
    PauseApproval,
    RunClaim,
    StartRun,
    UnitsBudget,
)
from shared.schemas.challenge import FinishChallenge
from shared.schemas.clarification import ClarificationQuestion
from shared.schemas.critic import EvaluationContext
from shared.schemas.internal import (
    Ack,
    CacheHit,
    CacheValue,
    EventAppend,
    FinishDiscovery,
    FinishFailed,
    FinishSucceeded,
    IdeaText,
    RunRecord,
    StaleRuns,
    TraceAppend,
    Transition,
)
from shared.schemas.replay import ReplayInputs
from shared.schemas.runs import ProgressKind, RunState, TraceRecord
from shared.schemas.verdict import Verdict


class HttpRunStore:
    def __init__(self, client: InternalClient) -> None:
        self._client = client

    def claim_run(self, run_id: str, body: StartRun) -> RunClaim:
        return RunClaim.model_validate(
            self._client.call(
                "POST",
                f"/internal/runs/{run_id}/claim",
                body=body,
            )
        )

    def reserve_budget(self, run_id: str, units: UnitsBudget) -> bool:
        return self._ack("POST", f"/internal/runs/{run_id}/reserve", units)

    def request_approval(self, run_id: str, body: PauseApproval) -> bool:
        return self._ack("POST", f"/internal/runs/{run_id}/approval", body)

    def recover_approvals(self) -> list[str]:
        return ApprovalRecovery.model_validate(
            self._client.call("POST", "/internal/approvals/recover")
        ).run_ids

    def get(self, run_id: str) -> RunRecord | None:
        try:
            return RunRecord.model_validate(self._client.call("GET", f"/internal/runs/{run_id}"))
        except NotFound:
            return None

    def idea_text(self, run_id: str) -> str | None:
        try:
            return IdeaText.model_validate(
                self._client.call("GET", f"/internal/runs/{run_id}/idea-text")
            ).text
        except NotFound:
            return None

    def request_clarification(self, run_id: str, question: str) -> bool:
        return self._ack(
            "POST",
            f"/internal/runs/{run_id}/clarification",
            ClarificationQuestion(question=question),
        )

    def transition(self, run_id: str, target: RunState, message: str) -> bool:
        body = Transition(target=target, message=message)
        return self._ack("POST", f"/internal/runs/{run_id}/transition", body)

    def finish_succeeded(
        self,
        run_id: str,
        verdict: Verdict,
        message: str,
        replay: ReplayInputs | None = None,
        *,
        evaluation: EvaluationContext | None = None,
    ) -> bool:
        body = FinishSucceeded(
            verdict=verdict, message=message, replay=replay, evaluation=evaluation
        )
        return self._ack("POST", f"/internal/runs/{run_id}/succeed", body)

    def finish_discovery(self, run_id: str, result: FinishDiscovery) -> bool:
        return self._ack("POST", f"/internal/runs/{run_id}/discover-result", result)

    def evaluation(self, run_id: str, idea_id: str) -> EvaluationContext:
        return EvaluationContext.model_validate(
            self._client.call(
                "GET",
                f"/internal/runs/{run_id}/evaluations/{idea_id}",
            )
        )

    def finish_challenge(self, run_id: str, result: FinishChallenge) -> bool:
        return self._ack("POST", f"/internal/runs/{run_id}/challenge-result", result)

    def finish_failed(self, run_id: str, error: str, message: str) -> bool:
        return self._ack(
            "POST", f"/internal/runs/{run_id}/fail", FinishFailed(error=error, message=message)
        )

    def append_event(
        self,
        run_id: str,
        kind: ProgressKind,
        message: str,
        *,
        agent: str | None = None,
        tool: str | None = None,
    ) -> bool:
        body = EventAppend(kind=kind, message=message[:500], agent=agent, tool=tool)
        return self._ack("POST", f"/internal/runs/{run_id}/events", body)

    def append_trace(self, record: TraceRecord) -> int | None:
        data = self._client.call(
            "POST",
            f"/internal/runs/{record.run_id}/traces",
            body=record,
            params={"return_step": True},
        )
        return TraceAppend.model_validate(data).step_id

    def stale(self, states: list[RunState], older_than_seconds: int) -> list[RunRecord]:
        data = self._client.call(
            "GET",
            "/internal/runs/stale",
            params={"states": [s.value for s in states], "older_than_seconds": older_than_seconds},
        )
        return StaleRuns.model_validate(data).runs

    def ready(self) -> bool:
        return self._client.ready()

    def _ack(self, method: str, path: str, body: BaseModel) -> bool:
        return Ack.model_validate(self._client.call(method, path, body=body)).ok


class HttpScoringCache:
    """Cache access through M2. Failures degrade to a miss, never to a failed run."""

    def __init__(self, client: InternalClient) -> None:
        self._client = client

    def get(self, key: str) -> str | None:
        try:
            return CacheHit.model_validate(self._client.call("GET", f"/internal/cache/{key}")).value
        except Exception:
            return None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        try:
            self._client.call(
                "PUT",
                f"/internal/cache/{key}",
                body=CacheValue(value=value, ttl_seconds=ttl_seconds),
            )
        except Exception:
            return None
