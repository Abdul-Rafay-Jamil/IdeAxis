"""M3's M12 and M11 review boundary. Recalculation always starts from raw inputs."""

import hashlib
from collections.abc import Awaitable, Callable

import httpx2
from pydantic import ValidationError

from services.orchestrator.ports import TransientError, VerdictRejected, WorkflowFailure
from services.orchestrator.recorder import RunRecorder
from services.orchestrator.retry import RetryPolicy, call_bounded
from services.orchestrator.verdict_client import HttpVerdictClient
from shared.internal import HEADER
from shared.schemas.critic import (
    EvaluationContext,
    ReviewFinding,
    ReviewItem,
    ReviewRequest,
    ReviewResponse,
)
from shared.schemas.ideas import EvidenceItem
from shared.schemas.ideation import Objection
from shared.schemas.runs import ProgressKind, TraceKind, TraceModule, TraceOutcome
from shared.schemas.verdict import Dimension, DimensionScore, Verdict, VerdictRequest
from shared.schemas.verdict_analysis import AcceptedObjection, AppliedAdjustment, ChallengeRequest


def claim_item(score: DimensionScore) -> ReviewItem:
    return ReviewItem(
        item_id=f"claim-{score.dimension}",
        kind="claim",
        dimension=score.dimension,
        text=score.reason,
        evidence_ids=score.evidence_ids,
    )


def merge_evidence(
    original: list[EvidenceItem],
    additions: list[EvidenceItem],
) -> list[EvidenceItem]:
    """Prefer immutable baseline evidence; admit only consistent new provenance."""
    merged = list(original)
    ids = {item.evidence_id for item in merged}
    documents = {str(item.url).partition("#")[0]: item.independent_source_id for item in merged}
    origins = {item.independent_source_id: item.source for item in merged}
    for item in additions:
        document = str(item.url).partition("#")[0]
        if (
            item.evidence_id not in ids
            and documents.get(document, item.independent_source_id) == item.independent_source_id
            and origins.get(item.independent_source_id, item.source) == item.source
        ):
            ids.add(item.evidence_id)
            documents[document] = item.independent_source_id
            origins[item.independent_source_id] = item.source
            merged.append(item)
    return merged


def accepted_objection(
    finding: ReviewFinding,
    review_id: str,
    baseline: VerdictRequest,
    prior: list[AcceptedObjection],
) -> AcceptedObjection | None:
    if finding.disposition != "accepted" or len(prior) >= 50:
        return None
    if finding.dimension not in {score.dimension for score in baseline.scores}:
        return None
    sources = {item.evidence_id: item.independent_source_id for item in baseline.evidence}
    ids = sorted(set(finding.evidence_ids))
    if not ids or set(ids) - sources.keys():
        return None
    used = {sources[key] for key in ids}
    if any(
        item.dimension == finding.dimension
        and any(sources.get(key) in used for key in item.evidence_ids)
        for item in prior
    ):
        return None
    digest = hashlib.sha256(f"{finding.dimension}:{','.join(sorted(used))}".encode()).hexdigest()
    return AcceptedObjection(
        objection_id=f"objection-{digest[:32]}",
        critic_review_id=review_id,
        disposition="accepted",
        dimension=finding.dimension,
        evidence_ids=ids,
        reason=finding.reason,
    )


class CriticFlow:
    def __init__(
        self,
        client: httpx2.AsyncClient,
        token: str,
        verdict: HttpVerdictClient,
        retry: RetryPolicy,
    ) -> None:
        self.client = client
        self.headers = {HEADER: token, "Content-Type": "application/json"}
        self.verdict = verdict
        self.retry = retry

    async def check(self, request: ReviewRequest, recorder: RunRecorder) -> ReviewResponse:
        async def call() -> ReviewResponse:
            try:
                response = await self.client.post(
                    "/check",
                    content=request.model_dump_json(),
                    headers=self.headers,
                )
            except httpx2.HTTPError as exc:
                raise TransientError("critic transport failed") from exc
            if response.status_code >= 500 or response.status_code == 429:
                raise TransientError("critic unavailable")
            if response.status_code != 200:
                raise WorkflowFailure(
                    "critic_rejected_request", "The critic rejected the review request."
                )
            try:
                return ReviewResponse.model_validate_json(response.content)
            except ValidationError as exc:
                raise WorkflowFailure(
                    "critic_invalid_output", "The critic returned an invalid response."
                ) from exc

        await recorder.event(
            ProgressKind.TOOL, "Checking claims against M6 evidence.", tool="critic"
        )
        timing = recorder.start()
        try:
            result, _ = await call_bounded(
                call, self.retry, retry_on=(TransientError,), on_attempt=timing.attempts.append
            )
        except (TransientError, TimeoutError) as exc:
            await recorder.trace(
                "critic",
                TraceKind.TOOL_CALL,
                "review_claims",
                tool="critic",
                error="unavailable",
                timing=timing,
                outcome=TraceOutcome.TIMED_OUT
                if isinstance(exc, TimeoutError)
                else TraceOutcome.FAILED,
            )
            raise WorkflowFailure(
                "critic_unavailable", "The critic or its evidence service is unavailable."
            ) from exc

        by_id = {item.item_id: item for item in request.items}
        evidence = {item.evidence_id for item in result.evidence}
        if (
            (result.run_id, result.idea_id) != (request.run_id, request.idea_id)
            or len(result.findings) != len(by_id)
            or {item.item_id for item in result.findings} != by_id.keys()
            or any(
                item.dimension != by_id[item.item_id].dimension
                or set(item.evidence_ids) - set(by_id[item.item_id].evidence_ids)
                or set(item.evidence_ids) - evidence
                or not valid_disposition(by_id[item.item_id], item)
                for item in result.findings
            )
            or len(evidence) != len(result.evidence)
            or evidence != {key for item in result.findings for key in item.evidence_ids}
        ):
            raise WorkflowFailure(
                "critic_invalid_output", "Critic findings do not match the supplied claims."
            )
        await recorder.trace(
            "critic",
            TraceKind.TOOL_CALL,
            "review_claims",
            tool="critic",
            timing=timing,
            summary=f"{len(result.findings)} reviewed",
        )
        return result

    async def audit(
        self,
        baseline: VerdictRequest,
        text: str,
        objections: list[Objection],
        recorder: RunRecorder,
    ) -> EvaluationContext:
        items = [claim_item(score) for score in baseline.scores]
        for objection in objections[:24]:
            kind = "debate" if objection.kind == "other" else objection.kind
            items.append(
                ReviewItem(
                    item_id=f"debate-{objection.objection_id}",
                    kind=kind,
                    dimension=Dimension.COMPETITION,
                    text=objection.text,
                    evidence_ids=objection.evidence_ids,
                )
            )
        if not items:
            return EvaluationContext(baseline=baseline)
        # Only keep complete objections within the bounded M6 batch.
        chosen: list[ReviewItem] = []
        ids: set[str] = set()
        for item in items:
            combined = ids | set(item.evidence_ids)
            if len(combined) <= 60:
                ids = combined
                chosen.append(item)
        review = await self.check(
            ReviewRequest(
                run_id=baseline.run_id,
                idea_id=baseline.idea_id,
                idea_text=text,
                items=chosen,
                snapshot=baseline.evidence,
            ),
            recorder,
        )
        unsupported = {
            item.item_id: item for item in review.findings if item.disposition == "unsupported"
        }
        withdrawn = {
            key
            for item_id, item in unsupported.items()
            for key in set(next(claim.evidence_ids for claim in chosen if claim.item_id == item_id))
            - set(item.evidence_ids)
        }
        evidence = [item for item in baseline.evidence if item.evidence_id not in withdrawn]
        baseline = VerdictRequest.model_validate(
            baseline.model_dump()
            | {
                "evidence": evidence,
                "scores": [
                    score
                    for score in baseline.scores
                    if claim_item(score).item_id not in unsupported
                    and not (set(score.evidence_ids) & withdrawn)
                ],
            }
        )
        accepted: list[AcceptedObjection] = []
        for finding in review.findings:
            if finding.disposition != "accepted":
                continue
            evidence = merge_evidence(
                baseline.evidence,
                [
                    item
                    for item in review.evidence
                    if item.evidence_id in finding.evidence_ids
                    and item.evidence_id not in withdrawn
                ],
            )
            if len(evidence) > 60:
                continue
            candidate = VerdictRequest.model_validate(
                baseline.model_dump() | {"evidence": evidence}
            )
            penalty = accepted_objection(finding, review.review_id, candidate, accepted)
            if penalty is not None:
                accepted.append(penalty)
                baseline = candidate
        return EvaluationContext(baseline=baseline, accepted=accepted, reviews=[review])

    async def adjusted(
        self,
        context: EvaluationContext,
        recorder: RunRecorder,
        *,
        before_attempt: Callable[[], Awaitable[None]] | None = None,
    ) -> tuple[Verdict, list[AppliedAdjustment]]:
        await recorder.event(
            ProgressKind.TOOL, "Applying reviewed objections in M11.", tool="verdict_engine"
        )
        timing = recorder.start()
        request = ChallengeRequest(baseline=context.baseline, accepted_objections=context.accepted)
        try:
            result, _ = await call_bounded(
                lambda: self.verdict.challenge(request),
                self.retry,
                retry_on=(TransientError,),
                before_attempt=before_attempt,
                on_attempt=timing.attempts.append,
            )
        except (TransientError, TimeoutError, VerdictRejected) as exc:
            await recorder.trace(
                "verdict_engine",
                TraceKind.DECISION,
                "apply_objections",
                module=TraceModule.VERDICT,
                error="challenge_failed",
                timing=timing,
                outcome=TraceOutcome.TIMED_OUT
                if isinstance(exc, TimeoutError)
                else TraceOutcome.FAILED,
            )
            raise WorkflowFailure(
                "challenge_verdict_unavailable", "M11 could not recalculate the verdict."
            ) from exc
        expected = (context.baseline.run_id, context.baseline.idea_id, context.baseline.version)
        applied = [
            item for adjustment in result.adjustments for item in adjustment.accepted_objections
        ]
        if (
            any(
                (item.run_id, item.idea_id, item.version) != expected
                for item in (result.original, result.adjusted)
            )
            or len(applied) != len(context.accepted)
            or {item.objection_id: item for item in applied}
            != {item.objection_id: item for item in context.accepted}
        ):
            raise WorkflowFailure(
                "verdict_mismatch", "M11 returned an unrelated challenge verdict."
            )
        await recorder.trace(
            "verdict_engine",
            TraceKind.DECISION,
            "apply_objections",
            module=TraceModule.VERDICT,
            timing=timing,
            calls=len(timing.attempts),
            steps=1,
            summary=f"Applied {len(applied)} accepted objection(s).",
        )
        verdict = Verdict.model_validate(
            result.adjusted.model_dump(exclude={"sensitivity_scenarios"})
        )
        return verdict, result.adjustments


def valid_disposition(item: ReviewItem, finding: ReviewFinding) -> bool:
    if item.kind == "claim":
        return finding.disposition in {"supported", "unsupported", "unverified"}
    if item.kind == "recheck":
        return finding.disposition in {"supported", "rerun", "rejected"}
    return finding.disposition == "rejected" or (
        finding.disposition == "accepted" and bool(finding.evidence_ids)
    )
