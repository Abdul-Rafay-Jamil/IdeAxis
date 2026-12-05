"""M3 Discover state machine and its bounded service calls."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Protocol
from uuid import NAMESPACE_URL, uuid5

import httpx2
from pydantic import BaseModel, ValidationError

from services.orchestrator.ports import RunStore, TransientError, WorkflowFailure
from services.orchestrator.recorder import RunRecorder
from services.orchestrator.retry import RetryPolicy, call_bounded
from services.orchestrator.workflow import ValidateWorkflow, sanitize_evidence
from shared.internal import HEADER
from shared.schemas.analysis import AnalysisRequest, AnalysisResponse
from shared.schemas.critic import EvaluationContext
from shared.schemas.discovery import (
    EvidenceBatch,
    EvidenceBatchRequest,
)
from shared.schemas.ideas import EvidenceItem
from shared.schemas.ideation import (
    GapNote,
    IdeaDraft,
    IdeationRequest,
    IdeationResponse,
    Objection,
    Rebuttal,
)
from shared.schemas.internal import FinishDiscovery, RunRecord
from shared.schemas.runs import ProgressKind, RankedIdea, RunState, TraceKind, Workflow
from shared.schemas.verdict import Decision

logger = logging.getLogger(__name__)
DECISION_ORDER = {
    decision: i
    for i, decision in enumerate(
        (
            Decision.GO,
            Decision.PIVOT,
            Decision.NO_GO,
            Decision.INSUFFICIENT_EVIDENCE,
        )
    )
}


class DiscoveryStore(RunStore, Protocol):
    def finish_discovery(self, run_id: str, result: FinishDiscovery) -> bool: ...


class DiscoveryServices:
    def __init__(
        self, client: httpx2.AsyncClient, token: str, analyst: str, kb: str, ideation: str
    ):
        self.client = client
        self.headers = {HEADER: token, "Content-Type": "application/json"}
        self.analyst = analyst.rstrip("/")
        self.kb = kb.rstrip("/")
        self.ideation = ideation.rstrip("/")

    async def call[T: BaseModel](self, url: str, request: BaseModel, response_type: type[T]) -> T:
        try:
            response = await self.client.post(
                url,
                content=request.model_dump_json(),
                headers=self.headers,
            )
        except httpx2.HTTPError as exc:
            raise TransientError("service unreachable") from exc
        if response.status_code >= 500 or response.status_code == 429:
            raise TransientError("service unavailable")
        if response.status_code != 200:
            if response.status_code == 422 and response_type is AnalysisResponse:
                raise WorkflowFailure("unknown_niche", "The requested niche is unavailable.")
            raise WorkflowFailure(
                "discovery_service_rejected", "A Discover service rejected its input."
            )
        try:
            return response_type.model_validate_json(response.content)
        except ValidationError as exc:
            raise WorkflowFailure(
                "discovery_invalid_output", "Invalid Discover service output."
            ) from exc


class DiscoverWorkflow:
    def __init__(
        self,
        store: DiscoveryStore,
        services: DiscoveryServices,
        validation: ValidateWorkflow,
        retry: RetryPolicy,
        deadline: float,
    ) -> None:
        self.store = store
        self.services = services
        self.validation = validation
        self.retry = retry
        self.deadline = deadline

    async def execute(self, run: RunRecord) -> None:
        if run.status != RunState.QUEUED:
            return
        if not await asyncio.to_thread(
            self.store.transition, run.id, RunState.RUNNING, "Discovery started."
        ):
            return
        try:
            async with asyncio.timeout(self.deadline):
                result = await self.discover(run)
            await asyncio.to_thread(self.store.finish_discovery, run.id, result)
        except WorkflowFailure as exc:
            await asyncio.to_thread(self.store.finish_failed, run.id, exc.code, exc.message)
        except TimeoutError:
            await asyncio.to_thread(
                self.store.finish_failed,
                run.id,
                "discovery_timeout",
                "Discovery reached its deadline.",
            )
        except asyncio.CancelledError:
            await asyncio.shield(
                asyncio.to_thread(
                    self.store.finish_failed,
                    run.id,
                    "interrupted",
                    "Discovery interrupted by shutdown.",
                )
            )
            raise
        except Exception as exc:
            logger.error(
                "discover_failed", extra={"fields": {"exception_type": type(exc).__name__}}
            )
            await asyncio.to_thread(
                self.store.finish_failed,
                run.id,
                "internal_error",
                "Discovery failed unexpectedly.",
            )
        finally:
            self.validation.release_budget(run.id)

    async def stage[T](
        self, recorder: RunRecorder, name: str, action: Callable[[], Awaitable[T]]
    ) -> T:
        await recorder.event(ProgressKind.TOOL, f"{name} started.", tool=name)
        started = time.perf_counter()
        retries = 0

        async def retry(attempt: int, _: Exception) -> None:
            nonlocal retries
            retries = attempt
            await recorder.event(
                ProgressKind.STATUS, f"{name} retry after attempt {attempt}.", tool=name
            )

        try:
            result, retries = await call_bounded(
                action,
                self.retry,
                retry_on=(TransientError,),
                on_retry=retry,
            )
        except (TransientError, TimeoutError, WorkflowFailure) as exc:
            code = exc.code if isinstance(exc, WorkflowFailure) else f"{name}_unavailable"
            await recorder.trace(
                name,
                TraceKind.TOOL_CALL,
                tool=name,
                latency_ms=round((time.perf_counter() - started) * 1000),
                error=code,
                retries=retries,
            )
            if isinstance(exc, WorkflowFailure):
                raise
            raise WorkflowFailure(code, f"{name} did not complete.") from exc
        await recorder.trace(
            name,
            TraceKind.TOOL_CALL,
            tool=name,
            retries=retries,
            latency_ms=round((time.perf_counter() - started) * 1000),
        )
        return result

    async def discover(self, run: RunRecord) -> FinishDiscovery:
        options = run.discover_request
        assert options is not None
        recorder = RunRecorder(self.store, run.id)
        services = self.services
        analysis = await self.stage(
            recorder,
            "m7_analysis",
            lambda: services.call(
                services.analyst + "/internal/analyze",
                AnalysisRequest(niche=options.niche, max_niches=20, max_gaps_per_niche=5),
                AnalysisResponse,
            ),
        )
        niches = {niche.niche_id: niche for niche in analysis.niches}
        if len(niches) != len(analysis.niches) or any(
            gap.niche_id not in niches for gap in analysis.gaps
        ):
            raise WorkflowFailure("discovery_invalid_output", "M7 returned inconsistent niches.")
        interests = {word.casefold() for value in run.profile.interests for word in value.split()}
        gaps = sorted(
            analysis.gaps,
            key=lambda gap: (
                -len(interests & {word.casefold() for word in niches[gap.niche_id].keywords}),
                niches[gap.niche_id].rank,
                -gap.support,
                gap.gap_id,
            ),
        )[:12]
        requested = list(
            dict.fromkeys(citation for gap in gaps for citation in gap.evidence_ids[:5])
        )
        if not requested:
            return FinishDiscovery(outcome="insufficient_evidence", analysis=analysis)
        batch = await self.stage(
            recorder,
            "m6_citations",
            lambda: services.call(
                services.kb + "/internal/evidence-batch",
                EvidenceBatchRequest(ids=requested),
                EvidenceBatch,
            ),
        )
        known = set(requested)
        if any(item.evidence_id not in known for item in batch.items):
            raise WorkflowFailure(
                "discovery_invalid_output", "M6 returned an unrequested citation."
            )
        evidence, _ = sanitize_evidence(batch.items)
        by_id = {item.evidence_id: item for item in evidence}
        gaps = [gap for gap in gaps if by_id.keys() & set(gap.evidence_ids)][: options.max_ideas]
        if not gaps:
            return FinishDiscovery(outcome="insufficient_evidence", analysis=analysis)
        request = IdeationRequest(
            run_id=run.id,
            profile=run.profile,
            niche_id=options.niche,
            gaps=gaps,
            evidence=evidence,
            trends={key: niche.trend for key, niche in niches.items()},
            max_ideas=options.max_ideas,
            deterministic_only=True,
        )
        debate = await self.stage(
            recorder,
            "m8_debate",
            lambda: services.call(
                services.ideation + "/internal/ideate",
                request,
                IdeationResponse,
            ),
        )
        check_debate(request, debate)
        await recorder.event(
            ProgressKind.AGENT,
            f"Debate kept {len(debate.survivors)} idea(s) and defeated {len(debate.dropped)}.",
            agent="m8_debate",
        )
        if not debate.survivors:
            return FinishDiscovery(
                outcome="all_defeated" if debate.dropped else "no_ideas",
                analysis=analysis,
                debate=debate,
                evidence=evidence,
            )
        ranked: list[RankedIdea] = []
        validation_evidence: dict[str, list[EvidenceItem]] = {}
        evaluations: dict[str, EvaluationContext] = {}
        for index, outcome in enumerate(debate.survivors, start=1):
            draft = outcome.idea
            idea_id = f"idea-{uuid5(NAMESPACE_URL, f'ideaxis:{run.id}:{draft.idea_id}').hex}"
            await recorder.event(ProgressKind.STATUS, f"Validating candidate {index}.")
            candidate = run.model_copy(update={"idea_id": idea_id, "idea_version": 1})
            verdict, evaluation = await self.validation.score_candidate(
                candidate,
                draft.pitch,
                [by_id[key] for key in draft.evidence_ids],
                [
                    item
                    for item in outcome.objections
                    if item.objection_id in outcome.open_objection_ids
                ],
            )
            ranked.append(
                RankedIdea(
                    idea_id=idea_id,
                    debate_idea_id=draft.idea_id,
                    title=draft.title,
                    reason=draft.fit,
                    verdict=verdict,
                )
            )
            validation_evidence[idea_id] = evaluation.baseline.evidence
            evaluations[idea_id] = evaluation
        ranked.sort(key=rank_key)
        return FinishDiscovery(
            outcome="ranked",
            analysis=analysis,
            debate=debate,
            evidence=evidence,
            ranked_ideas=ranked,
            validation_evidence=validation_evidence,
            evaluations=evaluations,
        )


def rank_key(idea: RankedIdea) -> tuple[int, float, float, str]:
    verdict = idea.verdict
    return (
        DECISION_ORDER[verdict.verdict],
        -(verdict.score or 0),
        -(verdict.confidence or 0),
        idea.idea_id,
    )


def check_debate(request: IdeationRequest, debate: IdeationResponse) -> None:
    outcomes = debate.survivors + debate.dropped
    ids = {outcome.idea.idea_id for outcome in outcomes}
    if (
        debate.run_id != request.run_id
        or debate.mode != "deterministic"
        or debate.model_calls
        or len(outcomes) > request.max_ideas
        or len(ids) != len(outcomes)
        or any(o.status != "survived" for o in debate.survivors)
        or any(o.status != "dropped" for o in debate.dropped)
    ):
        raise WorkflowFailure("discovery_invalid_output", "M8 returned an invalid debate.")
    evidence = {item.evidence_id for item in request.evidence}
    gaps = {gap.gap_id: gap for gap in request.gaps}
    for outcome in outcomes:
        draft = outcome.idea
        citations = set(draft.evidence_ids)
        cited: list[IdeaDraft | GapNote | Objection | Rebuttal] = [
            draft,
            *outcome.gap_notes,
            *outcome.objections,
            *outcome.rebuttals,
        ]
        if any(
            key not in gaps
            or gaps[key].niche_id != draft.niche_id
            or not citations.intersection(gaps[key].evidence_ids)
            for key in draft.gap_ids
        ) or any(set(item.evidence_ids) - evidence for item in cited):
            raise WorkflowFailure("discovery_invalid_output", "M8 returned an invalid citation.")


class ChallengeExecutor(Protocol):
    async def execute(self, run: RunRecord) -> None: ...


class WorkflowRouter:
    def __init__(
        self,
        store: RunStore,
        validate: ValidateWorkflow,
        discover: DiscoverWorkflow | None,
        challenge: ChallengeExecutor | None = None,
    ) -> None:
        self.store = store
        self.validate = validate
        self.discover = discover
        self.challenge = challenge

    async def execute(self, run_id: str) -> None:
        run = await asyncio.to_thread(self.store.get, run_id)
        if run is None:
            return
        if run.workflow == Workflow.VALIDATE:
            await self.validate.execute(run_id)
        elif run.workflow == Workflow.CHALLENGE:
            if self.challenge is not None:
                await self.challenge.execute(run)
            elif run.status == RunState.QUEUED:
                await asyncio.to_thread(
                    self.store.finish_failed,
                    run_id,
                    "critic_unavailable",
                    "Claim review is not configured.",
                )
        elif self.discover is not None:
            await self.discover.execute(run)
        elif run.status == RunState.QUEUED:
            await asyncio.to_thread(
                self.store.finish_failed,
                run_id,
                "discover_unavailable",
                "Discover requires the M9 scoring service.",
            )
