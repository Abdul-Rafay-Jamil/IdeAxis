"""Exercise Batch 3B against a native M11 server using only synthetic inputs."""

import argparse
import os
from pathlib import Path

import httpx2

from shared.http import ErrorEnvelope
from shared.internal import HEADER
from shared.schemas.verdict import Decision, Dimension, Stability, Verdict, VerdictRequest
from shared.schemas.verdict_analysis import (
    AcceptedObjection,
    AnalyzedVerdict,
    ChallengeRequest,
    ChallengeResult,
    WhatIfResult,
)

FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/portfolio-verdict.json"


def check(base_url: str, token: str) -> None:
    base = VerdictRequest.model_validate_json(FIXTURE.read_bytes())
    with httpx2.Client(base_url=base_url, timeout=5) as client:
        assert client.get("/ready").status_code == 200
        denied = client.post("/whatif", json=base.model_dump(mode="json"))
        assert denied.status_code == 401
        assert ErrorEnvelope.model_validate_json(denied.content).error.code == "unauthenticated"
        client.headers[HEADER] = token

        original = client.post("/verdict", json=base.model_dump(mode="json"))
        original.raise_for_status()
        verdict = Verdict.model_validate_json(original.content)
        assert (verdict.verdict, verdict.score, verdict.confidence, verdict.stability) == (
            Decision.GO,
            70.5,
            0.74,
            Stability.BORDERLINE,
        )
        detailed = client.post("/verdict?analysis=true", json=base.model_dump(mode="json"))
        detailed.raise_for_status()
        analysis = AnalyzedVerdict.model_validate_json(detailed.content)
        lower_weight = next(
            s
            for s in analysis.sensitivity_scenarios
            if s.kind == "weight"
            and s.dimension == Dimension.FEASIBILITY
            and s.direction == "decrease"
        )
        lower_score = analysis.sensitivity_scenarios[-1]
        assert lower_weight.verdict == lower_score.verdict == Decision.PIVOT
        assert lower_weight.adjusted_value == 20 and lower_weight.score is not None
        print(f"Portfolio: {verdict.score} {verdict.verdict} / {verdict.stability}")
        print(f"Feasibility weight 25 -> 20: {lower_weight.score:.4f} {lower_weight.verdict}")
        print(
            f"{lower_score.dimension}: {lower_score.original_value} -> "
            f"{lower_score.adjusted_value}, {lower_score.verdict}"
        )

        improved = base.model_copy(deep=True)
        next(s for s in improved.scores if s.dimension == Dimension.COMPETITION).score = 3
        response = client.post("/verdict", json=improved.model_dump(mode="json"))
        response.raise_for_status()
        stable = Verdict.model_validate_json(response.content)
        assert (stable.score, stable.verdict, stable.stability) == (
            73.5,
            Decision.GO,
            Stability.STABLE,
        )
        print(f"Competition 2 -> 3: {stable.score} {stable.verdict} / {stable.stability}")

        objections = [
            AcceptedObjection(
                objection_id=f"demo_{n}",
                critic_review_id="demo_review",
                disposition="accepted",
                dimension=Dimension.FEASIBILITY,
                evidence_ids=["card_0#c0"],
                reason="Synthetic evidence-backed objection fixture.",
            )
            for n in range(1, 4)
        ]
        for count in (1, 3):
            request = ChallengeRequest(baseline=base, accepted_objections=objections[:count])
            response = client.post("/challenge", json=request.model_dump(mode="json"))
            response.raise_for_status()
            challenge = ChallengeResult.model_validate_json(response.content)
            adjustment = challenge.adjustments[0]
            assert challenge.adjusted.verdict == Decision.PIVOT
            assert adjustment.adjusted_score == (3.5 if count == 1 else 3)
            print(
                f"{count} accepted: feasibility {adjustment.original_score} -> "
                f"{adjustment.adjusted_score}, confidence {adjustment.original_confidence} -> "
                f"{adjustment.adjusted_confidence}, {challenge.adjusted.verdict}"
            )

        pivot = base.model_copy(deep=True)
        for item in pivot.scores:
            item.score = 3.4
        response = client.post("/whatif", json=pivot.model_dump(mode="json"))
        response.raise_for_status()
        proposal = WhatIfResult.model_validate_json(response.content)
        assert proposal.current.verdict == Decision.PIVOT and proposal.projected is not None
        assert proposal.projected.verdict == Decision.GO and proposal.projected.score == 70
        change = proposal.changes[0]
        assert change.dimension == Dimension.FEASIBILITY and change.proposed_score == 3.8
        print(
            f"What-if: {proposal.current.score} PIVOT -> {proposal.projected.score} "
            f"hypothetical GO by moving {change.dimension} to {change.proposed_score}"
        )

        pivot.legal_or_safety_blocker = "Synthetic prohibited-data example."
        response = client.post("/whatif", json=pivot.model_dump(mode="json"))
        response.raise_for_status()
        blocked = WhatIfResult.model_validate_json(response.content)
        assert [blocker.code for blocker in blocked.blockers] == ["risk"]
        assert blocked.projected is None
        print(f"Blocked: {blocked.current.verdict}, {blocked.blockers[0].code}, no projection")
        print("Pass: native M11 HTTP, readiness, authentication and validated response contracts.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8011")
    args = parser.parse_args()
    token = os.environ.get("IDEAXIS_VERDICT_INTERNAL_TOKEN")
    if not token:
        parser.error("set IDEAXIS_VERDICT_INTERNAL_TOKEN to the local service's token")
    check(args.url, token)


if __name__ == "__main__":
    main()
