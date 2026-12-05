"""M3 Validate workflow: explicit states, bounded calls and a verdict decided only by M11.

queued -> running -> succeeded | failed (| waiting_* when a policy asks to pause)

Legal transitions live in ``shared.run_states`` and are enforced by compare-and-set updates in
the repository, so a duplicate or late execution cannot create a second result or revive a
terminal run.
"""

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Final

from pydantic import ValidationError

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
)
from services.orchestrator.recorder import RunRecorder, StepTiming
from services.orchestrator.retry import RetryPolicy, call_bounded
from shared.cache_keys import scoring_cache_key
from shared.schemas.ideas import EvidenceItem
from shared.schemas.internal import RunRecord
from shared.schemas.runs import (
    ProgressKind,
    RunState,
    TraceCache,
    TraceKind,
    TraceModule,
    TraceOutcome,
)
from shared.schemas.scoring import (
    EvidenceQuery,
    EvidenceResult,
    ScoredInputs,
    ScoringRequest,
    ScoringResponse,
)
from shared.schemas.verdict import DimensionScore, Verdict, VerdictRequest

logger = logging.getLogger("ideaxis.gateway")

ORCHESTRATOR: Final = "orchestrator"
VERDICT_ENGINE: Final = "verdict_engine"
EVIDENCE: Final = "evidence"


class InvalidScorerOutput(Exception):
    pass


class WorkflowFailure(Exception):
    """A failure with a stable, non-sensitive code that is stored on the run."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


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
    agent: ValidationAgent, raw: object, evidence: Sequence[EvidenceItem]
) -> ScoringResponse:
    try:
        response = ScoringResponse.model_validate(raw)
    except ValidationError as exc:
        raise InvalidScorerOutput("response does not match the scoring contract") from exc
    declared = {item.dimension for item in response.scores}
    declared |= {item.dimension for item in response.abstentions}
    if response.agent != agent.name or declared != set(agent.dimensions):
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
    ) -> None:
        self._runs = runs
        self._evidence = evidence
        self._agents = list(agents)
        self._verdicts = verdicts
        self._cache = cache
        self._config = config
        settings = json.dumps(asdict(config), sort_keys=True)
        self._config_version = "validate@v1-" + hashlib.sha256(settings.encode()).hexdigest()[:16]
        self._clarification = clarification or NoClarification()
        self._approvals = approvals or NoApprovalRequired()
        self._budget = budget or StepBudget()
        self._scorer_identity = scorer_identity or FixtureScorerIdentity()

    async def execute(self, run_id: str) -> None:
        """Run a queued run to a terminal state. Repeated or concurrent calls are no-ops."""
        run = await asyncio.to_thread(self._runs.get, run_id)
        if run is None:
            return
        started = await asyncio.to_thread(
            self._runs.transition, run_id, RunState.RUNNING, "Validation started."
        )
        if not started:
            return
        recorder = RunRecorder(self._runs, run_id)
        try:
            recorder.root_step = await recorder.trace(
                ORCHESTRATOR,
                TraceKind.DECISION,
                "validate_started",
                config_version=self._config_version,
                rubrics_version=self._config.rubrics_version,
            )
            if run.evidence_mode != self._evidence.mode:
                raise WorkflowFailure(
                    "evidence_mode_mismatch", "The run and evidence provider modes differ."
                )
            await self._validate(run, recorder)
        except WorkflowFailure as failure:
            await self._fail(recorder, run_id, failure.code, failure.message)
        except asyncio.CancelledError:
            await asyncio.shield(
                self._fail(
                    recorder,
                    run_id,
                    "interrupted",
                    "Run interrupted by shutdown.",
                    outcome=TraceOutcome.CANCELLED,
                )
            )
            raise
        except Exception as exc:
            logger.error(
                "workflow_error",
                extra={"fields": {"run_id": run_id, "exception_type": type(exc).__name__}},
            )
            await self._fail(recorder, run_id, "internal_error", "Run failed unexpectedly.")
        finally:
            self._budget.release(run_id)

    async def _fail(
        self,
        recorder: RunRecorder,
        run_id: str,
        code: str,
        message: str,
        *,
        outcome: TraceOutcome = TraceOutcome.FAILED,
    ) -> None:
        try:
            await recorder.trace(
                ORCHESTRATOR,
                TraceKind.DECISION,
                "validate_finished",
                outcome=outcome,
                error=code,
            )
        except Exception:
            logger.warning("failed_run_trace_unavailable", extra={"fields": {"run_id": run_id}})
        finally:
            await asyncio.to_thread(self._runs.finish_failed, run_id, code, message)

    async def _validate(self, run: RunRecord, recorder: RunRecorder) -> None:
        timing = recorder.start()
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
            "load_run_inputs",
            timing=timing,
        )
        if await self._must_pause(run, recorder, text):
            return

        timing = recorder.start()
        try:
            scorer = await self._scorer_identity.identity()
        except TransientError as exc:
            await recorder.trace(
                ORCHESTRATOR,
                TraceKind.TOOL_CALL,
                "scorer_identity",
                timing=timing,
                outcome=TraceOutcome.FAILED,
                error="scorer_unavailable",
                calls=1,
            )
            raise WorkflowFailure(
                "scorer_unavailable", "The scoring agents could not be identified."
            ) from exc
        await recorder.trace(
            ORCHESTRATOR,
            TraceKind.TOOL_CALL,
            "scorer_identity",
            timing=timing,
            rubrics_version=self._config.rubrics_version,
        )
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

        verdict = await self._decide(run, inputs, recorder)
        await recorder.trace(ORCHESTRATOR, TraceKind.DECISION, "validate_finished")
        message = f"Verdict {verdict.verdict.value} computed by the deterministic engine."
        if not await asyncio.to_thread(self._runs.finish_succeeded, run.id, verdict, message):
            logger.info("run_already_final", extra={"fields": {"run_id": run.id}})

    async def _must_pause(self, run: RunRecord, recorder: RunRecorder, text: str) -> bool:
        questions = self._clarification.questions(text, run.profile)
        if questions:
            await recorder.trace(ORCHESTRATOR, TraceKind.DECISION, "clarification_required")
            await asyncio.to_thread(
                self._runs.transition,
                run.id,
                RunState.WAITING_FOR_ANSWER,
                f"{len(questions)} clarifying question(s) need an answer.",
            )
            return True
        if self._approvals.requires_approval("evidence_retrieval", 0.0):
            await recorder.trace(ORCHESTRATOR, TraceKind.DECISION, "approval_required")
            await asyncio.to_thread(
                self._runs.transition,
                run.id,
                RunState.WAITING_FOR_APPROVAL,
                "Evidence retrieval needs approval.",
            )
            return True
        return False

    async def _cached_inputs(self, key: str, recorder: RunRecorder) -> ScoredInputs | None:
        timing = recorder.start()
        raw = await asyncio.to_thread(self._cache.get, key)
        inputs = None
        status = TraceCache.MISS
        if raw is not None:
            try:
                inputs = ScoredInputs.model_validate_json(raw)
            except ValidationError:
                status = TraceCache.INVALID
            else:
                status = TraceCache.HIT
                await recorder.event(
                    ProgressKind.TOOL, "Cache hit: reused evidence and scores.", tool="cache"
                )
        await recorder.trace(
            ORCHESTRATOR,
            TraceKind.TOOL_CALL,
            "scoring_cache_lookup",
            tool="cache",
            timing=timing,
            cache=status,
            evidence_ids=None
            if inputs is None
            else sorted({e.evidence_id for e in inputs.evidence}),
        )
        return inputs

    async def _collect(self, run: RunRecord, text: str, recorder: RunRecorder) -> ScoredInputs:
        evidence_result = await self._retrieve(run, text, recorder)
        evidence, dropped = sanitize_evidence(evidence_result.items)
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
        timing = recorder.start()
        module = (
            TraceModule.KNOWLEDGE if self._evidence.mode == "live" else TraceModule.ORCHESTRATOR
        )
        try:
            result, _ = await call_bounded(
                lambda: self._evidence.retrieve(query),
                self._config.retry,
                retry_on=(TransientError,),
                on_retry=self._retry_reporter(recorder, EVIDENCE, timing),
            )
        except (TimeoutError, TransientError, EvidenceUnavailable) as exc:
            await recorder.trace(
                EVIDENCE,
                TraceKind.TOOL_CALL,
                "retrieve_evidence",
                module=module,
                tool=EVIDENCE,
                timing=timing,
                config_version=self._evidence.name,
                calls=timing.retries + 1,
                steps=1,
                outcome=_outcome(exc),
                error="evidence_unavailable",
            )
            raise WorkflowFailure(
                "evidence_unavailable", "Evidence could not be retrieved."
            ) from exc
        await recorder.trace(
            EVIDENCE,
            TraceKind.TOOL_CALL,
            "retrieve_evidence",
            module=module,
            tool=EVIDENCE,
            timing=timing,
            config_version=result.provider,
            model=result.embedding_model,
            summary=f"{len(result.items)} items ({result.mode})",
            evidence_ids=sorted({item.evidence_id for item in result.items[:100]}),
            calls=timing.retries + 1,
            steps=1,
            pages=result.pages,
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
    ) -> ScoringResponse:
        self._charge(run.id, agent.name)
        request = ScoringRequest(
            run_id=run.id,
            idea_id=run.idea_id,
            version=run.idea_version,
            idea_text=text,
            profile=run.profile,
            evidence=evidence,
            agent=agent.name,
            dimensions=list(agent.dimensions),
            rubrics_version=self._config.rubrics_version,
        )
        await recorder.event(ProgressKind.AGENT, "Scoring started.", agent=agent.name)
        timing = recorder.start()
        module = (
            TraceModule.ORCHESTRATOR
            if isinstance(self._scorer_identity, FixtureScorerIdentity)
            else TraceModule.SCORERS
        )

        async def attempt() -> ScoringResponse:
            return validate_agent_response(agent, await agent.score(request), evidence)

        try:
            response, _ = await call_bounded(
                attempt,
                self._config.retry,
                retry_on=(InvalidScorerOutput, TransientError),
                on_retry=self._retry_reporter(recorder, agent.name, timing),
            )
        except (TimeoutError, InvalidScorerOutput, TransientError) as exc:
            code = {
                TimeoutError: "scorer_timeout",
                InvalidScorerOutput: "scorer_invalid_output",
            }.get(type(exc), "scorer_unavailable")
            await recorder.trace(
                agent.name,
                TraceKind.LLM_CALL,
                "score_dimensions",
                module=module,
                timing=timing,
                calls=timing.retries + 1,
                steps=1,
                outcome=_outcome(exc),
                error=code,
                rubrics_version=request.rubrics_version,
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
            "score_dimensions",
            module=module,
            timing=timing,
            summary=summary,
            model=model,
            models=models or sorted({s.model for s in response.scores}),
            prompt_version=usage.prompt_version if usage is not None else None,
            rubrics_version=request.rubrics_version,
            rubric_versions=sorted({score.rubric_version for score in response.scores}),
            evidence_ids=sorted({e for score in response.scores for e in score.evidence_ids}),
            calls=timing.retries + 1,
            steps=1,
            model_calls=usage.model_calls if usage is not None else None,
            fallback_count=usage.fallbacks if usage is not None else None,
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

    async def _decide(self, run: RunRecord, inputs: ScoredInputs, recorder: RunRecorder) -> Verdict:
        self._charge(run.id, VERDICT_ENGINE)
        timing = recorder.start()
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
            await recorder.trace(
                VERDICT_ENGINE,
                TraceKind.DECISION,
                "prepare_verdict",
                timing=timing,
                steps=1,
                outcome=TraceOutcome.FAILED,
                error="invalid_verdict_request",
            )
            raise WorkflowFailure(
                "invalid_verdict_request", "Scores failed M11 pre-checks."
            ) from exc
        await recorder.event(
            ProgressKind.TOOL, "Requesting the verdict from M11.", tool=VERDICT_ENGINE
        )
        timing = recorder.start()
        try:
            verdict, _ = await call_bounded(
                lambda: self._verdicts.evaluate(request),
                self._config.retry,
                retry_on=(TransientError,),
                on_retry=self._retry_reporter(recorder, VERDICT_ENGINE, timing),
            )
        except (TimeoutError, TransientError) as exc:
            await recorder.trace(
                VERDICT_ENGINE,
                TraceKind.DECISION,
                "compute_verdict",
                module=TraceModule.VERDICT,
                timing=timing,
                calls=timing.retries + 1,
                steps=1,
                outcome=_outcome(exc),
                error="unavailable",
            )
            raise WorkflowFailure(
                "verdict_unavailable", "The verdict engine is unavailable."
            ) from exc
        except VerdictRejected as exc:
            await recorder.trace(
                VERDICT_ENGINE,
                TraceKind.DECISION,
                "compute_verdict",
                module=TraceModule.VERDICT,
                timing=timing,
                calls=timing.retries + 1,
                steps=1,
                outcome=TraceOutcome.FAILED,
                error="rejected",
            )
            raise WorkflowFailure(
                "verdict_rejected", "The verdict engine rejected the request."
            ) from exc
        if (verdict.run_id, verdict.idea_id, verdict.version) != (
            run.id,
            run.idea_id,
            run.idea_version,
        ):
            await recorder.trace(
                VERDICT_ENGINE,
                TraceKind.DECISION,
                "compute_verdict",
                module=TraceModule.VERDICT,
                timing=timing,
                calls=timing.retries + 1,
                steps=1,
                outcome=TraceOutcome.FAILED,
                error="verdict_mismatch",
            )
            raise WorkflowFailure("verdict_mismatch", "The verdict does not match this run.")
        await recorder.trace(
            VERDICT_ENGINE,
            TraceKind.DECISION,
            "compute_verdict",
            module=TraceModule.VERDICT,
            timing=timing,
            summary=f"{verdict.verdict.value} score={verdict.score}",
            config_version=verdict.versions.profile_weights,
            engine_version=verdict.versions.engine,
            rubrics_version=verdict.versions.rubrics,
            evidence_ids=sorted({item.evidence_id for item in inputs.evidence}),
            calls=timing.retries + 1,
            steps=1,
        )
        return verdict

    def _charge(self, run_id: str, step: str, cost_usd: float = 0.0) -> None:
        try:
            self._budget.charge(run_id, step, cost_usd)
        except BudgetExceeded as exc:
            raise WorkflowFailure("budget_exceeded", "The run exceeded its step budget.") from exc

    @staticmethod
    def _retry_reporter(
        recorder: RunRecorder, agent: str, timing: StepTiming
    ) -> Callable[[int, Exception], Awaitable[None]]:
        async def report(attempt: int, exc: Exception) -> None:
            timing.retries = attempt
            timing.timed_out_attempts += int(isinstance(exc, TimeoutError))
            await recorder.event(
                ProgressKind.STATUS,
                f"Retrying after {type(exc).__name__} (attempt {attempt} failed).",
                agent=agent,
            )

        return report


def _outcome(error: Exception) -> TraceOutcome:
    return TraceOutcome.TIMED_OUT if isinstance(error, TimeoutError) else TraceOutcome.FAILED
