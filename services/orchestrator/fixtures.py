"""Deterministic MOCK evidence provider and validation agents for offline development.

Everything produced here is synthetic. Source names, URLs and quotes are marked ``mock`` and use
the reserved ``.invalid`` domain. None of it is market research, and M11 is the only component
that turns these scores into a decision. Real retrieval (M5/M6) and scoring (M9/M10) replace
these adapters behind the same ports in later batches.

Scenario selection: the configured default applies. Only when markers are explicitly enabled
(development and tests) may ``[mock:<scenario>]`` in the idea text choose another scenario.

Agent layout follows Project section 4 (M9): four scorers in parallel. Demand and Pain,
Competition and Differentiation, Feasibility for this student, and Risk. The sixth dimension,
Learning and portfolio value, is "skills the student wants and what shows well on a CV". It
depends on the student's profile, so the Feasibility-for-this-student agent also produces it
from the profile and the idea. The Risk agent covers risk only.
"""

import asyncio
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import HttpUrl

from services.orchestrator.ports import EvidenceUnavailable
from shared.schemas.ideas import EvidenceItem, StudentProfile
from shared.schemas.scoring import (
    Abstention,
    EvidenceMode,
    EvidenceQuery,
    EvidenceResult,
    ScoringRequest,
    ScoringResponse,
)
from shared.schemas.verdict import Dimension, DimensionScore

PROVIDER_BASE = "mock-fixtures@v1"
MODEL_NAME = "mock-scorer@v1"
MOCK_RETRIEVED_AT = datetime(2026, 1, 1, tzinfo=UTC)
_MARKER = re.compile(r"\[mock:([a-z_]+)\]")

D = Dimension


@dataclass(frozen=True)
class Scenario:
    scores: Mapping[Dimension, tuple[float, float]]  # dimension -> (score, confidence)
    sources: int = 5
    platforms: int = 3
    hours_share: float = 0.5  # of the student's available person-hours
    duplicate_evidence: bool = False
    invalid_agent: str | None = None
    hanging_agent: str | None = None
    duplicate_product: str | None = None


_GO = {D.DEMAND_PAIN: (4, 0.85), D.COMPETITION: (3.5, 0.85), D.DIFFERENTIATION: (4, 0.85),
       D.FEASIBILITY: (4, 0.85), D.RISK: (4, 0.85), D.LEARNING: (4, 0.85)}  # fmt: skip
_PIVOT = {D.DEMAND_PAIN: (3, 0.8), D.COMPETITION: (2, 0.8), D.DIFFERENTIATION: (3, 0.8),
          D.FEASIBILITY: (3.5, 0.8), D.RISK: (3, 0.8), D.LEARNING: (3.5, 0.8)}  # fmt: skip
_NO_GO = {D.DEMAND_PAIN: (1.5, 0.8), D.COMPETITION: (1, 0.8), D.DIFFERENTIATION: (1.5, 0.8),
          D.FEASIBILITY: (2, 0.8), D.RISK: (1.5, 0.8), D.LEARNING: (2, 0.8)}  # fmt: skip

SCENARIOS: dict[str, Scenario] = {
    "go": Scenario(_GO),
    "pivot": Scenario(_PIVOT, hours_share=0.7),
    "no_go": Scenario(_NO_GO, hours_share=0.9),
    "infeasible": Scenario(_GO, hours_share=2.0),
    "insufficient": Scenario(_GO, sources=2, platforms=1),
    "empty_evidence": Scenario({}, sources=0, platforms=0),
    "duplicate_evidence": Scenario(_GO, duplicate_evidence=True),
    "duplicate_product": Scenario(_GO, duplicate_product="Mock Existing Product"),
    "invalid_scorer": Scenario(_GO, invalid_agent="demand_pain"),
    "scorer_timeout": Scenario(_GO, hanging_agent="competition_differentiation"),
}

AGENT_DIMENSIONS: dict[str, tuple[Dimension, ...]] = {
    "demand_pain": (D.DEMAND_PAIN,),
    "competition_differentiation": (D.COMPETITION, D.DIFFERENTIATION),
    "feasibility": (D.FEASIBILITY, D.LEARNING),
    "risk": (D.RISK,),
}


def select_scenario(
    idea_text: str, default: str, markers_enabled: bool = False
) -> tuple[str, Scenario]:
    match = _MARKER.search(idea_text) if markers_enabled else None
    name = match.group(1) if match else default
    scenario = SCENARIOS.get(name)
    if scenario is None:
        raise EvidenceUnavailable(f"unknown mock scenario {name!r}")
    return name, scenario


def _items(name: str, scenario: Scenario) -> list[EvidenceItem]:
    items = []
    for index in range(scenario.sources):
        card = f"mock_{name}_{index}"
        items.append(
            EvidenceItem(
                evidence_id=f"{card}#c0",
                card_id=card,
                quote=f"Synthetic fixture excerpt {index} for the {name} scenario.",
                source=f"mock_platform_{index % max(scenario.platforms, 1)}",
                url=HttpUrl(f"https://mock.ideaxis.invalid/{name}/{index}"),
                retrieved_at=MOCK_RETRIEVED_AT,
                independent_source_id=f"mock_origin_{name}_{index}",
            )
        )
    if scenario.duplicate_evidence and items:
        first = items[0]
        items.append(first.model_copy())  # exact duplicate evidence id
        items.append(  # same document republished under a new id and origin
            first.model_copy(
                update={
                    "evidence_id": f"{first.card_id}#c1",
                    "independent_source_id": "mock_origin_copy",
                }
            )
        )
    return items


class FixtureEvidenceProvider:
    mode: EvidenceMode = "mock"

    def __init__(self, default_scenario: str = "go", markers_enabled: bool = False) -> None:
        if default_scenario not in SCENARIOS:
            raise ValueError(f"unknown mock scenario {default_scenario!r}")
        self._default = default_scenario
        self._markers = markers_enabled
        # The cache key includes the name, so behaviour changes never reuse stale entries.
        self.name = (
            f"{PROVIDER_BASE}:{default_scenario}:markers-{'on' if markers_enabled else 'off'}"
        )

    async def retrieve(self, query: EvidenceQuery) -> EvidenceResult:
        name, scenario = select_scenario(query.idea_text, self._default, self._markers)
        return EvidenceResult(
            provider=self.name,
            mode="mock",
            retrieved_at=MOCK_RETRIEVED_AT,
            items=_items(name, scenario),
        )


class FixtureValidationAgent:
    def __init__(
        self, name: str, default_scenario: str = "go", markers_enabled: bool = False
    ) -> None:
        self.name = name
        self.dimensions = AGENT_DIMENSIONS[name]
        self._default = default_scenario
        self._markers = markers_enabled

    async def score(self, request: ScoringRequest) -> Mapping[str, object]:
        _, scenario = select_scenario(request.idea_text, self._default, self._markers)
        if scenario.hanging_agent == self.name:
            await asyncio.sleep(3600)
        if scenario.invalid_agent == self.name:
            return {"agent": self.name, "scores": [{"dimension": "demand_pain", "score": 9}]}
        cited = [item.evidence_id for item in request.evidence[:2]]
        scores: list[DimensionScore] = []
        abstentions: list[Abstention] = []
        for dimension in self.dimensions:
            planned = scenario.scores.get(dimension)
            if planned is None or not cited:
                abstentions.append(
                    Abstention(dimension=dimension, reason="No evidence available (mock fixture).")
                )
                continue
            score, confidence = planned
            scores.append(
                DimensionScore(
                    dimension=dimension,
                    score=score,
                    confidence=confidence,
                    evidence_ids=cited,
                    features={"n_sources": float(len(request.evidence))},
                    reason="Mock fixture score. Not derived from real evidence.",
                    rubric_version=f"{dimension.value}@v1",
                    model=MODEL_NAME,
                )
            )
        hours = _estimate_hours(request.profile, scenario) if self.name == "feasibility" else None
        return ScoringResponse(
            agent=self.name,
            scores=scores,
            abstentions=abstentions,
            estimated_build_hours=hours,
            duplicate_product=scenario.duplicate_product
            if self.name == "competition_differentiation"
            else None,
        ).model_dump(mode="json")


def _estimate_hours(profile: StudentProfile, scenario: Scenario) -> float:
    available = profile.hours_per_week * profile.weeks_available * profile.team_size
    return round(available * scenario.hours_share + (1 if scenario.hours_share > 1 else 0), 2)


def fixture_agents(
    default_scenario: str = "go", markers_enabled: bool = False
) -> list[FixtureValidationAgent]:
    return [
        FixtureValidationAgent(name, default_scenario, markers_enabled) for name in AGENT_DIMENSIONS
    ]
