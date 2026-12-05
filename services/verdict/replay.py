"""Pure M11 replay of recorded inputs. This module has no network or storage client."""

from datetime import UTC, datetime

from services.verdict.engine import evaluate
from services.verdict.rules import VerdictSettings
from services.verdict.sensitivity import summarize
from shared.schemas.ideas import Compute, EvidenceItem, Goal, StudentProfile
from shared.schemas.replay import (
    MAX_REPLAY_BYTES,
    ReplayBundle,
    ReplayDecision,
    ReplayRecord,
    ReplayResult,
    ReplayRules,
    record_digest,
)
from shared.schemas.verdict import DimensionScore, VerdictRequest


class ReplayError(ValueError):
    pass


def load_bundle(data: bytes) -> ReplayBundle:
    if len(data) > MAX_REPLAY_BYTES:
        raise ReplayError("replay_size_limit")
    return ReplayBundle.model_validate_json(data)


def _reproduce(record: ReplayRecord, rules: ReplayRules) -> ReplayDecision:
    original = record.inputs
    # The v1 engine uses profile capacity, citation identity, score/confidence and gate flags.
    # Placeholders satisfy shared validation without rebuilding the original private material.
    request = VerdictRequest(
        idea_id="replay",
        run_id=record.run_id,
        version=1,
        profile=StudentProfile(
            user_id="replay",
            skills=[],
            interests=[],
            compute=Compute.LAPTOP,
            goal=original.goal,
            hours_per_week=original.hours_per_week,
            weeks_available=original.weeks_available,
            team_size=original.team_size,
        ),
        scores=[
            DimensionScore(
                dimension=score.dimension,
                score=score.score,
                confidence=score.confidence,
                evidence_ids=score.evidence_ids,
                features={},
                reason="Recorded validated score",
                rubric_version=score.rubric_version,
                model=score.model,
            )
            for score in original.scores
        ],
        evidence=[
            EvidenceItem.model_validate(
                {
                    "evidence_id": item.evidence_id,
                    "card_id": item.evidence_id.split("#")[0],
                    "quote": "Protected replay reference",
                    "source": item.source,
                    "url": f"https://replay.invalid/{item.document_sha256}",
                    "retrieved_at": item.retrieved_at,
                    "independent_source_id": item.origin,
                }
            )
            for item in original.evidence
        ],
        estimated_build_hours=original.estimated_build_hours,
        legal_or_safety_blocker="Recorded blocker" if original.blocker else None,
        duplicate_product="Recorded duplicate" if original.duplicate else None,
        rubrics_version=original.rubrics_version,
    )
    settings = VerdictSettings(
        internal_token=None,
        weights={goal: rules.weights for goal in Goal},
        weights_version=rules.weights_version,
        go_threshold=rules.thresholds.T_go,
        no_threshold=rules.thresholds.T_no,
        floor=rules.thresholds.floor,
        confidence_threshold=rules.thresholds.confidence,
    )
    base, _ = summarize(request, settings, evaluate(request, settings))
    return ReplayDecision.from_verdict(base)


def replay(bundle: ReplayBundle, candidate: ReplayRules | None = None) -> ReplayResult:
    record = bundle.record
    if bundle.integrity_sha256 != record_digest(record):
        raise ReplayError("replay_integrity_mismatch")
    if record.expires_at is not None and record.expires_at <= datetime.now(UTC):
        raise ReplayError("replay_expired")
    reproduced = _reproduce(record, record.rules)
    if reproduced != record.original:
        raise ReplayError("original_verdict_mismatch")
    return ReplayResult(
        source=record.source,
        original_evidence_mode=record.original_evidence_mode,
        run_id=record.run_id,
        integrity_sha256=bundle.integrity_sha256,
        engine=record.rules.engine,
        original_rules=record.rules,
        original=record.original,
        reproduced=reproduced,
        candidate_rules=candidate,
        candidate=_reproduce(record, candidate) if candidate is not None else None,
    )
