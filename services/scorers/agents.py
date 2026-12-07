"""The four M9 scoring agents (Project section 4): one rubric-scored M10 call per dimension.

- demand_pain: Demand and Pain.
- competition_differentiation: Competition and Differentiation; may name a duplicate product
  that appears in the evidence (duplicate gate).
- feasibility: Feasibility for this student and Learning and portfolio value; always estimates
  build hours (feasibility gate).
- risk: Risk; may name a legal or safety blocker (risk gate).

The agents share one M10 service. Each score cites evidence ids that were supplied, or the
agent abstains. Nothing here invents a default score, and only M11 decides the verdict.
"""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from services.scorers.features import compute_features, select
from services.scorers.rubrics import RubricSet
from services.tools.sanitize import REMOVED, clean_text
from shared.inference_checks import check_judgment
from shared.schemas.ideas import EvidenceItem
from shared.schemas.inference import (
    Extra,
    ModelEvidence,
    ModelScoreRequest,
    ModelScoreResponse,
    ScoringUsage,
)
from shared.schemas.runs import DownstreamAttempt
from shared.schemas.scoring import Abstention, ScoringRequest, ScoringResponse
from shared.schemas.verdict import Dimension, DimensionScore

D = Dimension


def instruction_like(quote: str) -> bool:
    """Evidence that is, or was, an injected instruction is withheld from the model.

    Sanitising replaces the instruction with a marker, but the item still carries a citable id;
    a small model then cites it as if it supported the score. Withholding it keeps every cited
    id pointing at real content.
    """
    cleaned, flagged = clean_text(quote)
    return flagged or REMOVED in cleaned


NO_EVIDENCE = "No evidence was retrieved for this idea, so the agent abstains instead of guessing."


@dataclass(frozen=True)
class AgentSpec:
    dimensions: tuple[Dimension, ...]
    extras: Mapping[Dimension, tuple[Extra, ...]] = field(default_factory=dict)


AGENTS: dict[str, AgentSpec] = {
    "demand_pain": AgentSpec((D.DEMAND_PAIN,)),
    "competition_differentiation": AgentSpec(
        (D.COMPETITION, D.DIFFERENTIATION), {D.COMPETITION: (Extra.DUPLICATE,)}
    ),
    "feasibility": AgentSpec((D.FEASIBILITY, D.LEARNING), {D.FEASIBILITY: (Extra.BUILD_HOURS,)}),
    "risk": AgentSpec((D.RISK,), {D.RISK: (Extra.BLOCKER,)}),
}


class RequestMismatch(Exception):
    """The request names an unknown agent, wrong dimensions or another rubric set."""


class ModelFailure(Exception):
    def __init__(self, message: str, attempts: list[DownstreamAttempt] | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts or []


class ModelUnavailable(ModelFailure):
    """M10 is busy or down. M3 may retry within its bounds."""


class ModelOutputInvalid(ModelFailure):
    """M10 returned no usable judgment, or one that fails M9's own checks."""


class ModelClient(Protocol):
    async def score(self, request: ModelScoreRequest) -> ModelScoreResponse: ...


@dataclass
class _Outcome:
    score: DimensionScore | None = None
    abstention: Abstention | None = None
    response: ModelScoreResponse | None = None
    hours: float | None = None
    blocker: str | None = None
    duplicate: str | None = None


class ScoringAgents:
    def __init__(
        self,
        rubrics: RubricSet,
        model: ModelClient,
        *,
        max_evidence: int = 10,
        quote_chars: int = 600,
        allow_fallback: bool = True,
        local_model: ModelClient | None = None,
        prompt_version: str = "m10-prompt@v2",
    ) -> None:
        self._v3 = prompt_version == "m10-prompt@v3"
        self._prompt_version = prompt_version
        self._rubrics = rubrics
        self._model = model
        self._max_evidence = max_evidence
        self._quote_chars = quote_chars
        self._allow_fallback = allow_fallback
        self._local_model = local_model or model

    @property
    def rubrics_version(self) -> str:
        return self._rubrics.set_version

    async def score(self, request: ScoringRequest) -> ScoringResponse:
        spec = AGENTS.get(request.agent)
        if spec is None:
            raise RequestMismatch("unknown agent")
        dimensions = tuple(request.dimensions)
        selected = tuple(dimension for dimension in spec.dimensions if dimension in dimensions)
        if dimensions != (
            selected if request.selective and request.local_only else spec.dimensions
        ):
            raise RequestMismatch("invalid dimensions for this agent")
        if request.rubrics_version != self._rubrics.set_version:
            raise RequestMismatch("rubric set version mismatch")
        blocked = {item.evidence_id for item in request.evidence if instruction_like(item.quote)}
        evidence = [item for item in request.evidence if item.evidence_id not in blocked]
        evidence = evidence[: self._max_evidence]
        features = compute_features(request.idea_text, request.profile, evidence)
        settled = await asyncio.gather(
            *(
                self._dimension(request, spec, dimension, evidence, features)
                for dimension in dimensions
            ),
            return_exceptions=True,
        )
        outcomes = [o for o in settled if isinstance(o, _Outcome)]
        responses = [o.response for o in outcomes if o.response is not None]
        reports = [
            a.telemetry
            for response in responses
            for a in response.attempts
            if a.telemetry is not None
        ]
        failures = [o for o in settled if isinstance(o, BaseException)]
        if failures:
            for err in failures:
                if not isinstance(err, ModelFailure):
                    raise err
                reports.extend(err.attempts)
            first = failures[0]
            assert isinstance(first, ModelFailure)
            raise type(first)(str(first), reports)
        prompts = {r.prompt_version for r in responses}
        return ScoringResponse(
            agent=request.agent,
            blocked_evidence_ids=sorted(blocked),
            scores=[o.score for o in outcomes if o.score is not None],
            abstentions=[o.abstention for o in outcomes if o.abstention is not None],
            estimated_build_hours=next((o.hours for o in outcomes if o.hours is not None), None),
            legal_or_safety_blocker=next((o.blocker for o in outcomes if o.blocker), None),
            duplicate_product=next((o.duplicate for o in outcomes if o.duplicate), None),
            usage=ScoringUsage(
                model_calls=sum(len(r.attempts) for r in responses),
                fallbacks=sum(1 for r in responses if r.fallback_used),
                tokens_in=sum(r.usage.tokens_in for r in responses),
                tokens_out=sum(r.usage.tokens_out for r in responses),
                cost_usd=round(sum(r.usage.cost_usd for r in responses), 6),
                models=sorted({r.model.tag for r in responses}),
                attempt_reports=reports,
                incomplete=any(a.tokens_in is None or a.cost_usd is None for a in reports),
                prompt_version=next(iter(prompts)) if len(prompts) == 1 else None,
            ),
        )

    async def _dimension(
        self,
        request: ScoringRequest,
        spec: AgentSpec,
        dimension: Dimension,
        evidence: Sequence[EvidenceItem],
        features: dict[str, float],
    ) -> _Outcome:
        extras = spec.extras.get(dimension, ())
        # Evidence-dependent dimensions need evidence. Feasibility asks for build hours, and
        # under v3 the risk agent may still name a plain legal or safety blocker, so those two
        # reach the model without evidence (v2 sends only feasibility).
        gate_fields = {Extra.BUILD_HOURS, Extra.BLOCKER} if self._v3 else {Extra.BUILD_HOURS}
        if not evidence and not gate_fields & set(extras):
            return _Outcome(abstention=Abstention(dimension=dimension, reason=NO_EVIDENCE))
        rubric = self._rubrics.rubrics[dimension]
        selected = select(features, self._rubrics.features[dimension])
        model_request = ModelScoreRequest(
            run_id=request.run_id,
            agent=request.agent,
            dimension=dimension,
            rubric=rubric,
            idea_text=request.idea_text,
            profile=request.profile,
            features=selected,
            evidence=[
                ModelEvidence(
                    evidence_id=item.evidence_id,
                    source=item.source,
                    quote=item.quote[: self._quote_chars],
                )
                for item in evidence
            ],
            extras=list(extras),
            allow_fallback=(
                self._allow_fallback
                and not request.local_only
                and request.completion_tokens_per_attempt is None
                and request.input_tokens_per_attempt is None
            ),
            completion_tokens_per_attempt=request.completion_tokens_per_attempt,
            input_tokens_per_attempt=request.input_tokens_per_attempt,
        )
        model = self._local_model if request.local_only else self._model
        response = await model.score(model_request)
        judgment = response.judgment
        # Defence in depth: M9 re-runs the deterministic checks on what M10 returned.
        if self._v3 and response.prompt_version != self._prompt_version:
            raise ModelOutputInvalid("M10 answered under a different prompt version than M9")
        if check_judgment(judgment, model_request, allow_profile_basis=self._v3):
            raise ModelOutputInvalid(
                "model output failed M9's checks",
                [a.telemetry for a in response.attempts if a.telemetry is not None],
            )
        outcome = _Outcome(
            response=response,
            hours=judgment.estimated_build_hours if Extra.BUILD_HOURS in extras else None,
            blocker=judgment.legal_or_safety_blocker if Extra.BLOCKER in extras else None,
            duplicate=judgment.duplicate_product if Extra.DUPLICATE in extras else None,
        )
        if judgment.abstain or judgment.score is None or judgment.confidence is None:
            reason = NO_EVIDENCE if not evidence else f"Model abstained: {judgment.reason}"
            outcome.abstention = Abstention(dimension=dimension, reason=reason)
            return outcome
        outcome.score = DimensionScore(
            dimension=dimension,
            score=float(judgment.score),
            confidence=float(judgment.confidence),
            evidence_ids=list(judgment.evidence_ids),
            basis=judgment.basis,
            features=selected,
            reason=judgment.reason,
            rubric_version=rubric.version,
            model=response.model.tag,
        )
        return outcome
