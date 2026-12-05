"""M3 claim challenge workflow over immutable evaluations and selective M9 calls."""

import asyncio
from typing import Protocol

from services.orchestrator.critique import CriticFlow, accepted_objection, merge_evidence
from services.orchestrator.ports import RunStore, WorkflowFailure
from services.orchestrator.recorder import RunRecorder
from services.orchestrator.workflow import ValidateWorkflow
from shared.errors import ChallengeConflict, NotFound
from shared.schemas.challenge import ChallengeResult, ClaimChallenge, FinishChallenge
from shared.schemas.critic import EvaluationContext, ReviewFinding, ReviewItem, ReviewRequest
from shared.schemas.internal import RunRecord
from shared.schemas.runs import ProgressKind, RunState, TraceKind
from shared.schemas.verdict import Dimension, VerdictRequest


class ChallengeStore(RunStore, Protocol):
    def evaluation(self, run_id: str, idea_id: str) -> EvaluationContext: ...
    def finish_challenge(self, run_id: str, result: FinishChallenge) -> bool: ...


class ChallengeWorkflow:
    def __init__(
        self,
        store: ChallengeStore,
        critic: CriticFlow,
        scorer: ValidateWorkflow,
        deadline: float,
    ) -> None:
        self.store = store
        self.critic = critic
        self.scorer = scorer
        self.deadline = deadline

    async def execute(self, run: RunRecord) -> None:
        if run.status != RunState.QUEUED or not await asyncio.to_thread(
            self.store.transition,
            run.id,
            RunState.RUNNING,
            "Claim challenge started.",
        ):
            return
        try:
            async with asyncio.timeout(self.deadline):
                result = await self.review(run)
            await asyncio.to_thread(self.store.finish_challenge, run.id, result)
        except WorkflowFailure as exc:
            await asyncio.to_thread(self.store.finish_failed, run.id, exc.code, exc.message)
        except (ChallengeConflict, NotFound):
            await asyncio.to_thread(
                self.store.finish_failed,
                run.id,
                "challenge_conflict",
                "The challenged verdict is no longer eligible.",
            )
        except TimeoutError:
            await asyncio.to_thread(
                self.store.finish_failed,
                run.id,
                "challenge_timeout",
                "The challenge timed out.",
            )
        except asyncio.CancelledError:
            await asyncio.shield(
                asyncio.to_thread(
                    self.store.finish_failed,
                    run.id,
                    "interrupted",
                    "Challenge interrupted by shutdown.",
                )
            )
            raise
        except Exception:
            await asyncio.to_thread(
                self.store.finish_failed,
                run.id,
                "challenge_failed",
                "The challenge could not be completed.",
            )
        finally:
            self.scorer.release_budget(run.id)

    async def review(self, run: RunRecord) -> FinishChallenge:
        action = run.challenge_request
        assert action is not None and run.idea_id is not None
        recorder = RunRecorder(self.store, run.id)
        original = await asyncio.to_thread(self.store.evaluation, action.base_run_id, run.idea_id)
        text = await asyncio.to_thread(self.store.idea_text, run.id)
        score = next(
            (item for item in original.baseline.scores if item.dimension == action.dimension), None
        )
        if text is None or score is None:
            raise WorkflowFailure(
                "challenge_conflict", "The challenged claim is no longer available."
            )
        citations = score.evidence_ids if action.kind == "recheck" else action.evidence_ids
        item = ReviewItem(
            item_id="user-challenge",
            kind=action.kind,
            dimension=action.dimension,
            text=score.reason,
            evidence_ids=citations,
            excerpt=action.excerpt,
        )
        report = await self.critic.check(
            ReviewRequest(
                run_id=run.id,
                idea_id=run.idea_id,
                idea_text=text,
                items=[item],
                snapshot=original.baseline.evidence,
            ),
            recorder,
        )
        finding = report.findings[0]

        def rejected(reason: str | None = None) -> FinishChallenge:
            if reason:
                report.findings[0] = finding.model_copy(
                    update={
                        "disposition": "rejected",
                        "reason": reason,
                    }
                )
            return FinishChallenge(
                result=ChallengeResult(
                    request=action,
                    disposition="rejected",
                    review=report,
                )
            )

        if finding.disposition not in {"accepted", "rerun"}:
            return rejected()

        baseline = original.baseline.model_copy(
            update={"run_id": run.id, "version": action.version + 1}
        )
        prior = list(original.accepted)
        dimensions: list[Dimension] = []
        extra_reviews = []
        if finding.disposition == "rerun":
            baseline, dimensions, correction = await self.correct(
                run,
                action,
                text,
                baseline,
                finding,
                recorder,
            )
            extra_reviews = correction.reviews
            valid_citations = {entry.evidence_id for entry in baseline.evidence}
            scores = {entry.dimension for entry in baseline.scores}
            prior = [
                penalty
                for penalty in prior
                if set(penalty.evidence_ids) <= valid_citations and penalty.dimension in scores
            ]
        else:
            evidence = merge_evidence(baseline.evidence, report.evidence)
            if len(evidence) > 60:
                return rejected("This verdict has reached its retained evidence limit.")
            baseline = VerdictRequest.model_validate(baseline.model_dump() | {"evidence": evidence})
            penalty = accepted_objection(finding, report.review_id, baseline, prior)
            if penalty is None:
                return rejected(
                    "The objection reuses penalized evidence or exceeds the adjustment budget."
                )
            prior.append(penalty)

        context = EvaluationContext(
            baseline=baseline, accepted=prior, reviews=[report, *extra_reviews]
        )
        if prior:
            verdict, adjustments = await self.critic.adjusted(context, recorder)
        else:
            verdict = await self.scorer.evaluate_request(baseline, recorder)
            adjustments = []
        return FinishChallenge(
            evaluation=context,
            result=ChallengeResult(
                request=action,
                disposition="accepted",
                review=report,
                verdict=verdict,
                rerun_dimensions=dimensions,
                adjustments=adjustments,
            ),
        )

    async def correct(
        self,
        run: RunRecord,
        action: ClaimChallenge,
        text: str,
        baseline: VerdictRequest,
        finding: ReviewFinding,
        recorder: RunRecorder,
    ) -> tuple[VerdictRequest, list[Dimension], EvaluationContext]:
        challenged = next(item for item in baseline.scores if item.dimension == action.dimension)
        withdrawn = set(challenged.evidence_ids) - set(finding.evidence_ids)
        affected = {action.dimension} | {
            item.dimension for item in baseline.scores if set(item.evidence_ids) & withdrawn
        }
        dimensions = sorted(affected)
        await recorder.event(
            ProgressKind.AGENT,
            f"Rerunning evidence-dependent dimensions: {', '.join(dimensions)}.",
            agent="critic",
        )
        candidate = run.model_copy(update={"idea_version": baseline.version})
        evidence = [item for item in baseline.evidence if item.evidence_id not in withdrawn]
        corrected = await self.scorer.rerun_dimensions(
            candidate,
            text,
            evidence[:12],
            affected,
            baseline.rubrics_version,
        )
        reviewed = await self.critic.audit(
            VerdictRequest.model_validate(
                baseline.model_dump() | {"scores": corrected, "evidence": evidence}
            ),
            text,
            [],
            recorder,
        )
        kept_evidence = {item.evidence_id for item in reviewed.baseline.evidence}
        scores = [
            item
            for item in baseline.scores
            if item.dimension not in affected and set(item.evidence_ids) <= kept_evidence
        ] + reviewed.baseline.scores
        await recorder.trace(
            "critic",
            TraceKind.DECISION,
            latency_ms=0,
            output_summary=f"Reran {len(affected)} dimension(s) after withdrawing citations.",
        )
        revised = VerdictRequest.model_validate(
            baseline.model_dump()
            | {
                "scores": scores,
                "evidence": reviewed.baseline.evidence,
            }
        )
        return revised, dimensions, reviewed
