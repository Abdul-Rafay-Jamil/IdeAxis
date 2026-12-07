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
from decimal import ROUND_CEILING, Decimal
from typing import Final

from pydantic import ValidationError

from services.orchestrator.critique import CriticFlow
from services.orchestrator.ports import (
    ApprovalGate,
    BudgetGuard,
    ClarificationPolicy,
    DependencyFailure,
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
from services.orchestrator.recorder import RunRecorder, StepTiming
from services.orchestrator.retry import RetryPolicy, call_bounded
from shared.cache_keys import scoring_cache_key
from shared.schemas.approvals import ApprovalPlan, PauseApproval, RunClaim, StartRun, UnitsBudget
from shared.schemas.critic import EvaluationContext
from shared.schemas.ideas import EvidenceItem
from shared.schemas.ideation import Objection
from shared.schemas.inference import ScoringUsage
from shared.schemas.internal import RunRecord
from shared.schemas.replay import ReplayInputs
from shared.schemas.runs import (
    ProgressKind,
    RunState,
    TraceCache,
    TraceKind,
    TraceModule,
    TraceOutcome,
    Workflow,
)
from shared.schemas.scoring import (
    EvidenceQuery,
    EvidenceResult,
    ScoredInputs,
    ScoringRequest,
    ScoringResponse,
)
from shared.schemas.verdict import Dimension, DimensionScore, Verdict, VerdictRequest
from shared.schemas.verdict_analysis import AppliedAdjustment

logger = logging.getLogger("ideaxis.gateway")

ORCHESTRATOR: Final = "orchestrator"
VERDICT_ENGINE: Final = "verdict_engine"
EVIDENCE: Final = "evidence"


class InvalidScorerOutput(DependencyFailure):
    pass


@dataclass(frozen=True)
class WorkflowConfig:
    rubrics_version: str = "rubrics@v1"
    retry: RetryPolicy = RetryPolicy()
    cache_ttl_seconds: int = 3600
    max_evidence_items: int = 12
    completion_tokens_per_attempt: int = 400
    input_tokens_per_attempt: int = 3072
    approval_max_extra_pages: int = 4
    approval_ttl_seconds: int = 1800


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
    blocked = set(response.blocked_evidence_ids or ())
    if blocked - known or any(
        blocked.intersection(score.evidence_ids) for score in response.scores
    ):
        raise InvalidScorerOutput("scorer reported inconsistent evidence exclusions")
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
        settings = json.dumps(
            {
                "workflow": asdict(config),
                "approval_actions": sorted(getattr(approvals, "actions", ())),
                "evidence": evidence.name,
                "page_allowance": getattr(evidence, "page_allowance", 0),
                "agents": [
                    (
                        agent.name,
                        list(agent.dimensions),
                        getattr(agent, "budgeted_generation", False),
                    )
                    for agent in agents
                ],
            },
            sort_keys=True,
        )
        self._config_version = "validate@v1-" + hashlib.sha256(settings.encode()).hexdigest()[:16]
        self._clarification = clarification or NoClarification()
        self._approvals = approvals or NoApprovalRequired()
        self._budget = budget or StepBudget()
        self._scorer_identity = scorer_identity or FixtureScorerIdentity()
        self._critic = critic

    async def claim(self, run_id: str) -> RunClaim:
        return await asyncio.to_thread(
            self._runs.claim_run,
            run_id,
            StartRun(limits=self._budget.limits, config_version=self._config_version),
        )

    async def execute(self, run_id: str) -> None:
        """Run a queued run to a terminal state. Repeated or concurrent calls are no-ops."""
        run = await asyncio.to_thread(self._runs.get, run_id)
        if run is None or run.workflow != Workflow.VALIDATE:
            return
        claim = await self.claim(run_id)
        if not claim.started:
            return
        recorder = RunRecorder(self._runs, run_id)
        try:
            recorder.root_step = claim.root_step
            if claim.approval is None:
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
            if run.status is RunState.WAITING_FOR_ANSWER:
                # An answer may have arrived between the first read and the atomic claim.
                refreshed = await asyncio.to_thread(self._runs.get, run_id)
                if refreshed is None:
                    raise WorkflowFailure("internal_error", "The run is missing.")
                run = refreshed
            await self._validate(run, recorder, resumed=claim.approval is not None)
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

    async def _validate(
        self,
        run: RunRecord,
        recorder: RunRecorder,
        *,
        resumed: bool = False,
    ) -> None:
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
        if not resumed and await self._must_pause(run, recorder, text):
            return

        if run.clarification_answer:
            text = f"{text}\n\nStudent clarification: {run.clarification_answer}"
        timing = recorder.start()
        try:
            if not isinstance(self._scorer_identity, FixtureScorerIdentity):
                await self._charge(run.id, "scorer_identity", steps=0, calls=1)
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

        assert run.idea_id is not None and run.idea_version is not None
        key = scoring_cache_key(
            user_id=run.user_id,
            idea_id=run.idea_id,
            idea_version=run.idea_version,
            profile_version=run.profile_version,
            rubrics_version=self._config.rubrics_version,
            evidence_provider=self._evidence.name,
            scorer=scorer,
            clarification=run.clarification_answer,
        )
        inputs = await self._cached_inputs(key, recorder)
        if inputs is None:
            inputs = await self._collect(run, text, recorder)
            await asyncio.to_thread(
                self._cache.set, key, inputs.model_dump_json(), self._config.cache_ttl_seconds
            )

        verdict, context = await self._decide(run, inputs, recorder, text, [])
        try:
            replay_inputs = ReplayInputs.from_request(context.baseline)
        except ValueError:
            replay_inputs = None
        await recorder.trace(ORCHESTRATOR, TraceKind.DECISION, "validate_finished")
        message = f"Verdict {verdict.verdict.value} computed by the deterministic engine."
        if not await asyncio.to_thread(
            self._runs.finish_succeeded,
            run.id,
            verdict,
            message,
            replay_inputs,
            evaluation=context,
        ):
            logger.info("run_already_final", extra={"fields": {"run_id": run.id}})

    async def _must_pause(self, run: RunRecord, recorder: RunRecorder, text: str) -> bool:
        if not run.clarification_answer and len(text) <= 3500:
            questions = self._clarification.questions(text, run.profile)
            if questions:
                await recorder.trace(ORCHESTRATOR, TraceKind.DECISION, "clarification_required")
                if not await asyncio.to_thread(
                    self._runs.request_clarification, run.id, questions[0]
                ):
                    raise WorkflowFailure(
                        "clarification_unavailable", "The clarification could not be saved."
                    )
                return True
        managed = any(getattr(agent, "budgeted_generation", False) for agent in self._agents)
        limits = self._budget.limits
        pages = getattr(self._evidence, "page_allowance", 0) * self._config.retry.attempts
        increase = max(0, pages - limits.pages)
        if increase > self._config.approval_max_extra_pages:
            raise WorkflowFailure(
                "budget_exceeded", "Scout pages exceed the bounded approval limit."
            )
        evidence_required = self._approvals.requires_approval("evidence_retrieval", 0.0)
        model_required = managed and self._approvals.requires_approval("model_scoring", 0.0)
        if not (increase or evidence_required or model_required):
            return False
        if recorder.root_step is None:
            raise WorkflowFailure("approval_unavailable", "The approval checkpoint is unavailable.")
        # Approve the entire pre-dispatch execution envelope, under the original safety caps.
        # A page extension can only cover configured scout retries. No paid grant is representable.
        plan = ApprovalPlan(
            operation="evidence_retrieval" if increase or evidence_required else "model_scoring",
            reason="page_budget_increase" if increase else "policy_required",
            current=limits,
            increase=UnitsBudget(pages=increase),
            estimate=limits.plus(UnitsBudget(pages=increase)).model_copy(
                update={"cost_microusd": 0}
            ),
            config_version=self._config_version,
        )
        created = await asyncio.to_thread(
            self._runs.request_approval,
            run.id,
            PauseApproval(
                plan=plan,
                root_step=recorder.root_step,
                ttl_seconds=self._config.approval_ttl_seconds,
            ),
        )
        if not created:
            raise WorkflowFailure(
                "approval_unavailable", "The approval checkpoint could not be saved."
            )
        return True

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
        guard_checks = [response.blocked_evidence_ids for response in responses]
        if guard_checks and all(check is not None for check in guard_checks):
            blocked = {key for check in guard_checks for key in check or ()}
            await recorder.trace(
                ORCHESTRATOR,
                TraceKind.DECISION,
                "scorer_injection_filter",
                blocked_injections=len(blocked),
            )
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
        assert run.idea_id is not None and run.idea_version is not None
        await self._charge(run.id, "evidence")
        pages = getattr(self._evidence, "page_allowance", 0)
        query = EvidenceQuery(
            run_id=run.id,
            idea_id=run.idea_id,
            version=run.idea_version,
            idea_text=text,
            profile=run.profile,
            max_items=self._config.max_evidence_items,
            page_limit=pages,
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
                on_retry=self._retry_reporter(recorder, EVIDENCE),
                before_attempt=lambda: self._charge(
                    run.id, "retrieve_attempt", steps=0, calls=1 + 4 * pages, pages=pages
                ),
                on_attempt=timing.attempts.append,
            )
        except (TimeoutError, TransientError, EvidenceUnavailable, WorkflowFailure) as exc:
            if isinstance(exc, DependencyFailure):
                timing.downstream.extend(exc.attempts)
            await recorder.trace(
                EVIDENCE,
                TraceKind.TOOL_CALL,
                "retrieve_evidence",
                module=module,
                tool=EVIDENCE,
                timing=timing,
                config_version=self._evidence.name,
                calls=len(timing.attempts),
                steps=1,
                outcome=_outcome(exc),
                error=exc.code if isinstance(exc, WorkflowFailure) else "evidence_unavailable",
            )
            if isinstance(exc, WorkflowFailure):
                raise
            raise WorkflowFailure(
                "evidence_unavailable", "Evidence could not be retrieved."
            ) from exc
        timing.downstream.extend(result.downstream)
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
            calls=len(timing.attempts),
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
        *,
        dimensions: list[Dimension] | None = None,
        rubrics_version: str | None = None,
    ) -> ScoringResponse:
        assert run.idea_id is not None and run.idea_version is not None
        await self._charge(run.id, agent.name)
        per_attempt = (
            self._config.completion_tokens_per_attempt
            if getattr(agent, "budgeted_generation", False)
            else None
        )
        generations = 2 * len(dimensions or agent.dimensions) if per_attempt is not None else 0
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
            completion_tokens_per_attempt=per_attempt,
            input_tokens_per_attempt=self._config.input_tokens_per_attempt
            if per_attempt is not None
            else None,
        )
        await recorder.event(ProgressKind.AGENT, "Scoring started.", agent=agent.name)
        timing = recorder.start()
        module = (
            TraceModule.ORCHESTRATOR
            if isinstance(self._scorer_identity, FixtureScorerIdentity)
            else TraceModule.SCORERS
        )

        async def attempt() -> ScoringResponse:
            try:
                return validate_agent_response(
                    agent, await agent.score(request), evidence, dimensions
                )
            except DependencyFailure as exc:
                timing.downstream.extend(exc.attempts)
                raise

        try:
            response, _ = await call_bounded(
                attempt,
                self._config.retry,
                retry_on=(InvalidScorerOutput, TransientError),
                on_retry=self._retry_reporter(recorder, agent.name),
                before_attempt=lambda: self._charge(
                    run.id,
                    agent.name,
                    steps=0,
                    calls=1 + generations,
                    tokens=generations * (per_attempt or 0),
                    input_tokens=generations * self._config.input_tokens_per_attempt,
                    model_calls=generations,
                ),
                on_attempt=timing.attempts.append,
            )
        except (TimeoutError, InvalidScorerOutput, TransientError, WorkflowFailure) as exc:
            code = {
                TimeoutError: "scorer_timeout",
                InvalidScorerOutput: "scorer_invalid_output",
            }.get(type(exc), "scorer_unavailable")
            if isinstance(exc, WorkflowFailure):
                code = exc.code
            measured = observed_model_usage(timing)
            await recorder.trace(
                agent.name,
                TraceKind.LLM_CALL,
                "score_dimensions",
                module=module,
                timing=timing,
                calls=len(timing.attempts),
                steps=1,
                outcome=_outcome(exc),
                error=code,
                rubrics_version=request.rubrics_version,
                model_calls=measured.model_calls if measured else None,
                fallback_count=measured.fallbacks if measured else None,
                tokens_in=measured.tokens_in if measured else 0,
                tokens_out=measured.tokens_out if measured else 0,
                cost_usd=measured.cost_usd if measured else 0.0,
                tokens_measured=measured is not None
                and any(a.tokens_in is not None for a in timing.downstream),
                cost_measured=measured is not None
                and any(a.cost_usd is not None for a in timing.downstream),
                usage_incomplete=bool(timing.attempts),
            )
            await recorder.event(ProgressKind.AGENT, f"Scoring failed: {code}.", agent=agent.name)
            if isinstance(exc, WorkflowFailure):
                raise
            raise WorkflowFailure(code, f"Scorer {agent.name} failed: {code}.") from exc
        usage = observed_model_usage(timing, response.usage)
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
            calls=len(timing.attempts),
            steps=1,
            model_calls=usage.model_calls if usage is not None else None,
            fallback_count=usage.fallbacks if usage is not None else None,
            tokens_in=usage.tokens_in if usage is not None else 0,
            tokens_out=usage.tokens_out if usage is not None else 0,
            cost_usd=cost,
            usage_incomplete=usage.incomplete if usage else False,
            tokens_measured=(
                any(a.tokens_in is not None for a in timing.downstream)
                if usage and usage.attempt_reports
                else None
            ),
            cost_measured=(
                any(a.cost_usd is not None for a in timing.downstream)
                if usage and usage.attempt_reports
                else None
            ),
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
        await self._charge(run.id, f"{agent.name}:spend", cost, steps=0)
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
        context = EvaluationContext(baseline=request)
        if self._critic is not None and inputs.evidence_mode == "live":
            context = await self._critic.audit(request, text, objections, recorder)
            if context.accepted:
                verdict, _ = await self.adjusted_request(context, recorder)
                return verdict, context
        return await self.evaluate_request(context.baseline, recorder), context

    async def adjusted_request(
        self,
        context: EvaluationContext,
        recorder: RunRecorder,
    ) -> tuple[Verdict, list[AppliedAdjustment]]:
        assert self._critic is not None
        await self._charge(context.baseline.run_id, VERDICT_ENGINE)
        return await self._critic.adjusted(
            context,
            recorder,
            before_attempt=lambda: self._charge(
                context.baseline.run_id,
                "verdict_attempt",
                steps=0,
                calls=1,
            ),
        )

    async def evaluate_request(self, request: VerdictRequest, recorder: RunRecorder) -> Verdict:
        await self._charge(request.run_id, VERDICT_ENGINE)
        await recorder.event(
            ProgressKind.TOOL,
            "Requesting the verdict from M11.",
            tool=VERDICT_ENGINE,
        )
        timing = recorder.start()
        try:
            verdict, _ = await call_bounded(
                lambda: self._verdicts.evaluate(request),
                self._config.retry,
                retry_on=(TransientError,),
                on_retry=self._retry_reporter(recorder, VERDICT_ENGINE),
                before_attempt=lambda: self._charge(
                    request.run_id, "verdict_attempt", steps=0, calls=1
                ),
                on_attempt=timing.attempts.append,
            )
        except (TimeoutError, TransientError, WorkflowFailure) as exc:
            await recorder.trace(
                VERDICT_ENGINE,
                TraceKind.DECISION,
                "compute_verdict",
                module=TraceModule.VERDICT,
                timing=timing,
                calls=len(timing.attempts),
                steps=1,
                outcome=_outcome(exc),
                error=exc.code if isinstance(exc, WorkflowFailure) else "unavailable",
            )
            if isinstance(exc, WorkflowFailure):
                raise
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
                calls=len(timing.attempts),
                steps=1,
                outcome=TraceOutcome.FAILED,
                error="rejected",
            )
            raise WorkflowFailure(
                "verdict_rejected", "The verdict engine rejected the request."
            ) from exc
        if (verdict.run_id, verdict.idea_id, verdict.version) != (
            request.run_id,
            request.idea_id,
            request.version,
        ):
            await recorder.trace(
                VERDICT_ENGINE,
                TraceKind.DECISION,
                "compute_verdict",
                module=TraceModule.VERDICT,
                timing=timing,
                calls=len(timing.attempts),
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
            evidence_ids=sorted({item.evidence_id for item in request.evidence}),
            calls=len(timing.attempts),
            steps=1,
        )
        return verdict

    async def _charge(
        self,
        run_id: str,
        step: str,
        cost_usd: float = 0.0,
        *,
        steps: int = 1,
        calls: int = 0,
        pages: int = 0,
        tokens: int = 0,
        input_tokens: int = 0,
        model_calls: int = 0,
    ) -> None:
        units = UnitsBudget(
            steps=steps,
            calls=calls,
            pages=pages,
            completion_tokens=tokens,
            input_tokens=input_tokens,
            model_calls=model_calls,
            cost_microusd=int(
                (Decimal(str(cost_usd)) * 1_000_000).to_integral_value(rounding=ROUND_CEILING)
            ),
        )
        if not await asyncio.to_thread(self._runs.reserve_budget, run_id, units):
            raise WorkflowFailure("budget_exceeded", "The run exceeded an operational budget.")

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


def observed_model_usage(
    timing: StepTiming, usage: ScoringUsage | None = None
) -> ScoringUsage | None:
    if usage:
        timing.downstream.extend(usage.attempt_reports)
    if not timing.downstream:
        if usage and len(timing.attempts) > 1:
            return usage.model_copy(update={"incomplete": True})
        return usage
    legacy = usage if usage and not usage.attempt_reports else None
    reports = timing.downstream
    return ScoringUsage(
        model_calls=len(reports) + (legacy.model_calls if legacy else 0),
        fallbacks=sum(a.fallback_used is True for a in reports)
        + (legacy.fallbacks if legacy else 0),
        tokens_in=sum(a.tokens_in or 0 for a in reports) + (legacy.tokens_in if legacy else 0),
        tokens_out=sum(a.tokens_out or 0 for a in reports) + (legacy.tokens_out if legacy else 0),
        cost_usd=round(
            sum(a.cost_usd or 0 for a in reports) + (legacy.cost_usd if legacy else 0), 6
        ),
        models=usage.models if usage else [],
        prompt_version=usage.prompt_version if usage else None,
        attempt_reports=reports[:16],  # StepTiming retains every report for the trace.
        incomplete=any(a.tokens_in is None or a.cost_usd is None for a in reports)
        or (usage is not None and usage.incomplete)
        or len(timing.attempts) > 1,
    )


def _outcome(error: Exception) -> TraceOutcome:
    return TraceOutcome.TIMED_OUT if isinstance(error, TimeoutError) else TraceOutcome.FAILED
