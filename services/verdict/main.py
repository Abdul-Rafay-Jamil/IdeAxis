"""Internal M11 HTTP interface for cited verdicts and counterfactual analysis."""

from fastapi import Depends, FastAPI

from services.verdict.challenges import apply_challenge
from services.verdict.engine import evaluate
from services.verdict.rules import VerdictSettings
from services.verdict.sensitivity import analyzed_verdict, summarize
from services.verdict.whatif import propose
from shared.http import ApiError, ErrorEnvelope, create_service
from shared.internal import require_internal_token
from shared.schemas.verdict import Decision, Verdict, VerdictRequest, WhatIf
from shared.schemas.verdict_analysis import (
    AnalyzedVerdict,
    ChallengeRequest,
    ChallengeResult,
    WhatIfResult,
)


def _deny_unconfigured() -> None:
    raise ApiError(401, "unauthenticated")


def create_app(settings: VerdictSettings | None = None) -> FastAPI:
    rules = settings or VerdictSettings()
    app = create_service("verdict", rules)

    token = rules.internal_token
    check_token = require_internal_token(token.get_secret_value()) if token else None
    protected = [Depends(check_token or _deny_unconfigured)]
    errors: dict[int | str, dict[str, type[ErrorEnvelope]]] = {
        401: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    }

    @app.post(
        "/verdict",
        response_model=AnalyzedVerdict | Verdict,
        dependencies=[Depends(check_token)] if check_token else [],
        responses=errors,
    )
    def compute_verdict(request: VerdictRequest, analysis: bool = False) -> Verdict:
        if analysis and check_token is None:
            _deny_unconfigured()
        base, scenarios = summarize(request, rules, evaluate(request, rules))
        if base.verdict in (Decision.PIVOT, Decision.NO_GO):
            proposal = propose(request, rules, current=base)
            if proposal.projected is not None and proposal.projected.score is not None:
                changes = ", ".join(
                    f"{item.dimension.value} to {item.proposed_score}" for item in proposal.changes
                )
                base.what_would_make_go = [
                    WhatIf(
                        change=f"Hypothetical rubric targets: {changes}.",
                        new_score=proposal.projected.score,
                        new_verdict=proposal.projected.verdict,
                    )
                ]
        return analyzed_verdict(base, scenarios) if analysis else base

    @app.post("/whatif", dependencies=protected, responses=errors)
    def compute_whatif(request: VerdictRequest) -> WhatIfResult:
        return propose(request, rules)

    @app.post("/challenge", dependencies=protected, responses=errors)
    def compute_challenge(request: ChallengeRequest) -> ChallengeResult:
        return apply_challenge(request, rules)

    return app
