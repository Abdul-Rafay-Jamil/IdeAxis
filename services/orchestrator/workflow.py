"""M3 Validate workflow: explicit states, bounded calls and a verdict decided only by M11.

queued -> running -> succeeded | failed (| waiting_* when a policy asks to pause)

Legal transitions live in ``shared.run_states`` and are enforced by compare-and-set updates in
the repository, so a duplicate or late execution cannot create a second result or revive a
terminal run.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Final

from pydantic import ValidationError

from services.orchestrator.critique import CriticFlow
from services.orchestrator.ports import (
    ApprovalGate,
    BudgetExceeded,
    BudgetGuard,
    ClarificationPolicy,
    EvidenceProvider,
    EvidenceUnavailable,
    FixtureScorerIdentity,
    NoApprovalRequired,
    NoClarification,
    RunStore,
    ScorerIdentity,
    ScoringCache,
    StepBudget,
    TransientError,
    ValidationAgent,
    VerdictClient,
    VerdictRejected,
    WorkflowFailure,
)
from services.orchestrator.recorder import RunRecorder, digest
from services.orchestrator.retry import RetryPolicy, call_bounded
from shared.cache_keys import scoring_cache_key
from shared.schemas.critic import EvaluationContext
from shared.schemas.ideas import EvidenceItem
from shared.schemas.ideation import Objection
from shared.schemas.internal import RunRecord
from shared.schemas.runs import ProgressKind, RunState, TraceKind, Workflow
from shared.schemas.scoring import (
    EvidenceQuery,
    EvidenceResult,
    ScoredInputs,
    ScoringRequest,
    ScoringResponse,
)
from shared.schemas.verdict import Dimension, DimensionScore, Verdict, VerdictRequest

logger = logging.getLogger("ideaxis.gateway")

ORCHESTRATOR: Final = "orchestrator"
VERDICT_ENGINE: Final = "verdict_engine"
EVIDENCE: Final = "evidence"


class InvalidScorerOutput(Exception):
    pass


@dataclass(frozen=True)
class WorkflowConfig:
    rubrics_version: str = "rubrics@v1"
    retry: RetryPolicy = RetryPolicy()
    cache_ttl_seconds: int = 3600
    max_evidence_items: int = 12


def sanitize_evidence(items: Sequence[EvidenceItem]) -> tuple[list[EvidenceItem], int]:
    """Drop duplicates and items that break M11's source-independence invariants."""
    kept: list[EvidenceItem] = []
    ids: set[str] = set()
    document_origin: dict[str, str] = {}
    origin_platform: dict[str, str] = {}
    for item in items:
        document = str(item.url).partition("#")[0]
        if (
            item.evidence_id in ids
            or document_origin.setdefault(document, item.independent_source_id)
            != item.independent_source_id
            or origin_platform.setdefault(item.independent_source_id, item.source) != item.source
        ):
            continue
        ids.add(item.evidence_id)
        kept.append(item)
    return kept, len(items) - len(kept)


def validate_agent_response(
    agent: ValidationAgent,
    raw: object,
    evidence: Sequence[EvidenceItem],
    dimensions: Sequence[Dimension] | None = None,
) -> ScoringResponse:
    try:
        response = ScoringResponse.model_validate(raw)
    except ValidationError as exc:
        raise InvalidScorerOutput("response does not match the scoring contract") from exc
    declared = {item.dimension for item in response.scores}
    declared |= {item.dimension for item in response.abstentions}
    if response.agent != agent.name or declared != set(dimensions or agent.dimensions):
        raise InvalidScorerOutput("response covers the wrong agent or dimensions")
    known = {item.evidence_id for item in evidence}
    if any(set(score.evidence_ids) - known for score in response.scores):
        raise InvalidScorerOutput("score cites evidence that was not provided")
    return response


class ValidateWorkflow:
    def __init__(
        self,
        runs: RunStore,
        evidence: EvidenceProvider,
        agents: Sequence[ValidationAgent],
        verdicts: VerdictClient,
        cache: ScoringCache,
        config: WorkflowConfig = WorkflowConfig(),
        *,
        clarification: ClarificationPolicy | None = None,
        approvals: ApprovalGate | None = None,
        budget: BudgetGuard | None = None,
        scorer_identity: ScorerIdentity | None = None,
        critic: CriticFlow | None = None,
    ) -> None:
        self._runs = runs
        self._evidence = evidence
        self._agents = list(agents)
        self._verdicts = verdicts
        self._cache = cache
        self._config = config
        self._clarification = clarification or NoClarification()
        self._approvals = approvals or NoApprovalRequired()
        self._budget = budget or StepBudget()
        self._scorer_identity = scorer_identity or FixtureScorerIdentity()
        self._critic = critic

    async def execute(self, run_id: str) -> None:
        """Run a queued run to a terminal state. Repeated or concurrent calls are no-ops."""
        run = await asyncio.to_thread(self._runs.get, run_id)
        if run is None or run.workflow != Workflow.VALIDATE:
            return
        started = await asyncio.to_thread(
            self._runs.transition, run_id, RunState.RUNNING, "Validation started."
        )
        if not started:
            return
        try:
            if run.evidence_mode != self._evidence.mode:
                raise WorkflowFailure(
                    "evidence_mode_mismatch", "The run and evidence provider modes differ."
                )
            await self._validate(run)
        except WorkflowFailure as failure:
            await self._fail(run_id, failure.code, failure.message)
        except asyncio.CancelledError:
            await asyncio.shield(self._fail(run_id, "interrupted", "Run interrupted by shutdown."))
            raise
        except Exception as exc:
            logger.error(
                "workflow_error",
                extra={"fields": {"run_id": run_id, "exception_type": type(exc).__name__}},
            )
            await self._fail(run_id, "internal_error", "Run failed unexpectedly.")
        finally:
            self._budget.release(run_id)

    async def _fail(self, run_id: str, code: str, message: str) -> None:
        await asyncio.to_thread(self._runs.finish_failed, run_id, code, message)

    async def _validate(self, run: RunRecord) -> None:
        recorder = RunRecorder(self._runs, run.id)
        text = await asyncio.to_thread(self._runs.idea_text, run.id)
        if text is None:
            raise WorkflowFailure("internal_error", "The idea version is missing.")
        await recorder.event(
            ProgressKind.STATUS,
            f"Loaded profile v{run.profile_version} and idea v{run.idea_version}.",
        )
        await recorder.trace(
            ORCHESTRATOR,
            TraceKind.DECISION,
            input_summary=digest(text),
            output_summary="run_started",
            latency_ms=0,
        )
        if await self._must_pause(run, recorder, text):
            return

        try:
            scorer = await self._scorer_identity.identity()
        except TransientError as exc:
            raise WorkflowFailure(
                "scorer_unavailable", "The scoring agents could not be identified."
            ) from exc
        assert run.idea_id is not None and run.idea_version is not None
        key = scoring_cache_key(
            user_id=run.user_id,
            idea_id=run.idea_id,
            idea_version=run.idea_version,
            profile_version=run.profile_version,
            rubrics_version=self._config.rubrics_version,
            evidence_provider=self._evidence.name,
            scorer=scorer,
        )
        inputs = await self._cached_inputs(key, recorder)
        if inputs is None:
            inputs = await self._collect(run, text, recorder)
            await asyncio.to_thread(
                self._cache.set, key, inputs.model_dump_json(), self._config.cache_ttl_seconds
            )

        verdict, context = await self._decide(run, inputs, recorder, text, [])
        message = f"Verdict {verdict.verdict.value} computed by the deterministic engine."
        if not await asyncio.to_thread(
            self._runs.finish_succeeded,
            run.id,
            verdict,
            message,
            context,
        ):
            logger.info("run_already_final", extra={"fields": {"run_id": run.id}})

    async def _must_pause(self, run: RunRecord, recorder: RunRecorder, text: str) -> bool:
        questions = self._clarification.questions(text, run.profile)
        if questions:
            await asyncio.to_thread(
                self._runs.transition,
                run.id,
                RunState.WAITING_FOR_ANSWER,
                f"{len(questions)} clarifying question(s) need an answer.",
            )
            return True
        if self._approvals.requires_approval("evidence_retrieval", 0.0):
            await asyncio.to_thread(
                self._runs.transition,
                run.id,
                RunState.WAITING_FOR_APPROVAL,
                "Evidence retrieval needs approval.",
            )
            return True
        return False

    async def _cached_inputs(self, key: str, recorder: RunRecorder) -> ScoredInputs | None:
        started = time.perf_counter()
        raw = await asyncio.to_thread(self._cache.get, key)
        if raw is None:
            return None
        try:
            inputs = ScoredInputs.model_validate_json(raw)
        except ValidationError:
            return None
        await recorder.event(
            ProgressKind.TOOL, "Cache hit: reused evidence and scores.", tool="cache"
        )
        await recorder.trace(
            ORCHESTRATOR,
            TraceKind.TOOL_CALL,
            tool="cache",
            output_summary="hit",
            latency_ms=_ms(started),
            cache_hit=True,
        )
        return inputs

    async def score_candidate(
        self,
        run: RunRecord,
        text: str,
        seeded: list[EvidenceItem],
        objections: list[Objection],
    ) -> tuple[Verdict, EvaluationContext]:
        recorder = RunRecorder(self._runs, run.id)
        inputs = await self._collect(run, text, recorder, seeded)
        return await self._decide(run, inputs, recorder, text, objections)

    async def rerun_dimensions(
        self,
        run: RunRecord,
        text: str,
        evidence: list[EvidenceItem],
        affected: set[Dimension],
        rubrics_version: str,
    ) -> list[DimensionScore]:
        recorder = RunRecorder(self._runs, run.id)
        scores: list[DimensionScore] = []
        for agent in self._agents:
            dimensions = [dimension for dimension in agent.dimensions if dimension in affected]
            if dimensions:
                response = await self._run_agent(
                    run,
                    text,
                    evidence,
                    agent,
                    recorder,
                    dimensions=dimensions,
                    rubrics_version=rubrics_version,
                )
                scores.extend(response.scores)
        return scores

    def release_budget(self, run_id: str) -> None:
        self._budget.release(run_id)

    async def _collect(
        self,
        run: RunRecord,
        text: str,
        recorder: RunRecorder,
        seeded: list[EvidenceItem] | None = None,
    ) -> ScoredInputs:
        evidence_result = await self._retrieve(run, text, recorder)
        evidence, dropped = sanitize_evidence([*(seeded or []), *evidence_result.items])
        evidence = evidence[: self._config.max_evidence_items]
        await recorder.event(
            ProgressKind.TOOL,
            f"Received {len(evidence)} evidence item(s) from the {evidence_result.mode} "
            f"provider; discarded {dropped} duplicate or inconsistent item(s).",
            tool=EVIDENCE,
        )
        responses = await self._score(run, text, evidence, recorder)
        scores: list[DimensionScore] = [s for r in responses for s in r.scores]
        hours = [r.estimated_build_hours for r in responses if r.estimated_build_hours is not None]
        if not hours:
            raise WorkflowFailure("scorer_invalid_output", "No agent estimated the build effort.")
        blocker = next(
            (r.legal_or_safety_blocker for r in responses if r.legal_or_safety_blocker), None
        )
        duplicate = next((r.duplicate_product for r in responses if r.duplicate_product), None)
        return ScoredInputs(
            evidence_provider=evidence_result.provider,
            evidence_mode=evidence_result.mode,
            evidence=evidence,
            scores=scores,
            estimated_build_hours=max(hours),
            legal_or_safety_blocker=blocker,
            duplicate_product=duplicate,
        )

    async def _retrieve(self, run: RunRecord, text: str, recorder: RunRecorder) -> EvidenceResult:
        self._charge(run.id, "evidence")
        assert run.idea_id is not None and run.idea_version is not None
        query = EvidenceQuery(
            run_id=run.id,
            idea_id=run.idea_id,
            version=run.idea_version,
            idea_text=text,
            profile=run.profile,
            max_items=self._config.max_evidence_items,
        )
        await recorder.event(
            ProgressKind.TOOL,
            f"Retrieving evidence ({self._evidence.mode} provider).",
            tool=EVIDENCE,
        )
        started = time.perf_counter()
        retries = 0
        try:
            result, retries = await call_bounded(
                lambda: self._evidence.retrieve(query),
                self._config.retry,
                retry_on=(TransientError,),
                on_retry=self._retry_reporter(recorder, EVIDENCE),
            )
        except (TimeoutError, TransientError, EvidenceUnavailable) as exc:
            await recorder.trace(
                EVIDENCE,
                TraceKind.TOOL_CALL,
                tool=EVIDENCE,
                model=self._evidence.name,
                latency_ms=_ms(started),
                error=type(exc).__name__,
            )
            raise WorkflowFailure(
                "evidence_unavailable", "Evidence could not be retrieved."
            ) from exc
        await recorder.trace(
            EVIDENCE,
            TraceKind.TOOL_CALL,
            tool=EVIDENCE,
            model=self._evidence.name,
            output_summary=f"{len(result.items)} items ({result.mode})",
            latency_ms=_ms(started),
            retries=retries,
        )
        return result

    async def _score(
        self, run: RunRecord, text: str, evidence: list[EvidenceItem], recorder: RunRecorder
    ) -> list[ScoringResponse]:
        outcomes = await asyncio.gather(
            *(self._run_agent(run, text, evidence, agent, recorder) for agent in self._agents),
            return_exceptions=True,
        )
        failures = [o for o in outcomes if isinstance(o, BaseException)]
        for failure in failures:
            if not isinstance(failure, WorkflowFailure):
                raise failure
        if failures:
            first = failures[0]
            assert isinstance(first, WorkflowFailure)
            raise first
        return [o for o in outcomes if isinstance(o, ScoringResponse)]

    async def _run_agent(
        self,
        run: RunRecord,
        text: str,
        evidence: list[EvidenceItem],
        agent: ValidationAgent,
        recorder: RunRecorder,
        *,
        dimensions: list[Dimension] | None = None,
        rubrics_version: str | None = None,
    ) -> ScoringResponse:
        self._charge(run.id, agent.name)
        assert run.idea_id is not None and run.idea_version is not None
        request = ScoringRequest(
            run_id=run.id,
            idea_id=run.idea_id,
            version=run.idea_version,
            idea_text=text,
            profile=run.profile,
            evidence=evidence,
            agent=agent.name,
            dimensions=dimensions or list(agent.dimensions),
            rubrics_version=rubrics_version or self._config.rubrics_version,
            local_only=run.workflow in {Workflow.DISCOVER, Workflow.CHALLENGE},
            selective=dimensions is not None,
        )
        await recorder.event(ProgressKind.AGENT, "Scoring started.", agent=agent.name)
        started = time.perf_counter()

        async def attempt() -> ScoringResponse:
            return validate_agent_response(agent, await agent.score(request), evidence, dimensions)

        try:
            response, retries = await call_bounded(
                attempt,
                self._config.retry,
                retry_on=(InvalidScorerOutput, TransientError),
                on_retry=self._retry_reporter(recorder, agent.name),
            )
        except (TimeoutError, InvalidScorerOutput, TransientError) as exc:
            code = {
                TimeoutError: "scorer_timeout",
                InvalidScorerOutput: "scorer_invalid_output",
            }.get(type(exc), "scorer_unavailable")
            await recorder.trace(
                agent.name,
                TraceKind.LLM_CALL,
                latency_ms=_ms(started),
                retries=self._config.retry.attempts - 1,
                error=code,
            )
            await recorder.event(ProgressKind.AGENT, f"Scoring failed: {code}.", agent=agent.name)
            raise WorkflowFailure(code, f"Scorer {agent.name} failed: {code}.") from exc
        usage = response.usage
        models = usage.models if usage is not None else []
        model = response.scores[0].model if response.scores else (models[0] if models else None)
        cost = usage.cost_usd if usage is not None else 0.0
        summary = f"{len(response.scores)} scored, {len(response.abstentions)} abstained"
        if usage is not None:
            summary += f"; {usage.model_calls} model call(s), {usage.fallbacks} fallback(s)"
        await recorder.trace(
            agent.name,
            TraceKind.LLM_CALL,
            output_summary=summary,
            latency_ms=_ms(started),
            retries=retries,
            model=model,
            tokens_in=usage.tokens_in if usage is not None else 0,
            tokens_out=usage.tokens_out if usage is not None else 0,
            cost_usd=cost,
        )
        if cost > 0:
            await recorder.event(
                ProgressKind.SPEND, f"Scoring spent ${cost:.4f}.", agent=agent.name
            )
        if usage is not None and usage.fallbacks:
            await recorder.event(
                ProgressKind.AGENT,
                f"{usage.fallbacks} dimension(s) used the hosted fallback model.",
                agent=agent.name,
            )
        self._charge(run.id, f"{agent.name}:spend", cost)
        await recorder.event(
            ProgressKind.AGENT,
            f"Scored {len(response.scores)} dimension(s); "
            f"abstained on {len(response.abstentions)}.",
            agent=agent.name,
        )
        return response

    async def _decide(
        self,
        run: RunRecord,
        inputs: ScoredInputs,
        recorder: RunRecorder,
        text: str,
        objections: list[Objection],
    ) -> tuple[Verdict, EvaluationContext]:
        assert run.idea_id is not None and run.idea_version is not None
        try:
            request = VerdictRequest(
                idea_id=run.idea_id,
                version=run.idea_version,
                run_id=run.id,
                profile=run.profile,
                scores=inputs.scores,
                evidence=inputs.evidence,
                estimated_build_hours=inputs.estimated_build_hours,
                legal_or_safety_blocker=inputs.legal_or_safety_blocker,
                duplicate_product=inputs.duplicate_product,
                rubrics_version=self._config.rubrics_version,
            )
        except ValidationError as exc:
            raise WorkflowFailure(
                "invalid_verdict_request", "Scores failed M11 pre-checks."
            ) from exc
        context = EvaluationContext(baseline=request)
        if self._critic is not None and inputs.evidence_mode == "live":
            context = await self._critic.audit(request, text, objections, recorder)
            if context.accepted:
                self._charge(run.id, VERDICT_ENGINE)
                verdict, _ = await self._critic.adjusted(context, recorder)
                return verdict, context
        return await self.evaluate_request(context.baseline, recorder), context

    async def evaluate_request(self, request: VerdictRequest, recorder: RunRecorder) -> Verdict:
        self._charge(request.run_id, VERDICT_ENGINE)
        await recorder.event(
            ProgressKind.TOOL,
            "Requesting the verdict from M11.",
            tool=VERDICT_ENGINE,
        )
        started = time.perf_counter()
        try:
            verdict, retries = await call_bounded(
                lambda: self._verdicts.evaluate(request),
                self._config.retry,
                retry_on=(TransientError,),
                on_retry=self._retry_reporter(recorder, VERDICT_ENGINE),
            )
        except (TimeoutError, TransientError) as exc:
            await recorder.trace(
                VERDICT_ENGINE, TraceKind.DECISION, latency_ms=_ms(started), error="unavailable"
            )
            raise WorkflowFailure(
                "verdict_unavailable", "The verdict engine is unavailable."
            ) from exc
        except VerdictRejected as exc:
            await recorder.trace(
                VERDICT_ENGINE, TraceKind.DECISION, latency_ms=_ms(started), error="rejected"
            )
            raise WorkflowFailure(
                "verdict_rejected", "The verdict engine rejected the request."
            ) from exc
        if (verdict.run_id, verdict.idea_id, verdict.version) != (
            request.run_id,
            request.idea_id,
            request.version,
        ):
            raise WorkflowFailure("verdict_mismatch", "The verdict does not match this run.")
        await recorder.trace(
            VERDICT_ENGINE,
            TraceKind.DECISION,
            output_summary=f"{verdict.verdict.value} score={verdict.score}",
            latency_ms=_ms(started),
            retries=retries,
            model=verdict.versions.engine,
        )
        return verdict

    def _charge(self, run_id: str, step: str, cost_usd: float = 0.0) -> None:
        try:
            self._budget.charge(run_id, step, cost_usd)
        except BudgetExceeded as exc:
            raise WorkflowFailure("budget_exceeded", "The run exceeded its step budget.") from exc

    @staticmethod
    def _retry_reporter(
        recorder: RunRecorder, agent: str
    ) -> Callable[[int, Exception], Awaitable[None]]:
        async def report(attempt: int, exc: Exception) -> None:
            await recorder.event(
                ProgressKind.STATUS,
                f"Retrying after {type(exc).__name__} (attempt {attempt} failed).",
                agent=agent,
            )

        return report


def _ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000))
