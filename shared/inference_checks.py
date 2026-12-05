"""Deterministic checks on model output, shared by M10 (retry/fallback), M9 and M10t evaluation.

These checks establish that an output is well-formed and that every cited id was actually
supplied in the context. They do **not** establish that the cited evidence supports the claim:
that is a semantic judgement for humans and, later, the M12 critic.
"""

import json
import re
from dataclasses import dataclass

from pydantic import ValidationError

from shared.schemas.inference import Extra, ModelJudgment, ModelScoreRequest
from shared.schemas.verdict import PROFILE_CONFIDENCE_CAP, Dimension

MAX_OUTPUT_CHARS = 4000
_CITATION = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}#c(?:0|[1-9][0-9]*)")


@dataclass(frozen=True)
class Parsed:
    judgment: ModelJudgment | None
    problems: list[str]
    valid_json: bool  # the whole output is exactly one JSON object


def parse_output(text: str) -> Parsed:
    """Parse raw model text. Only a bare JSON object counts: no prose, no code fences."""
    if len(text) > MAX_OUTPUT_CHARS:
        return Parsed(None, [f"output longer than {MAX_OUTPUT_CHARS} characters"], False)
    try:
        data = json.loads(text.strip())
    except ValueError:
        return Parsed(None, ["output is not valid JSON"], False)
    if not isinstance(data, dict):
        return Parsed(None, ["output is not a JSON object"], False)
    try:
        return Parsed(ModelJudgment.model_validate(data), [], True)
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(p) for p in error['loc']) or 'output'}: {error['msg']}"[:200]
            for error in exc.errors()[:10]
        ]
        return Parsed(None, problems, True)


def check_judgment(
    judgment: ModelJudgment, request: ModelScoreRequest, *, allow_profile_basis: bool = False
) -> list[str]:
    """Problems that make a judgment unusable for this request. Empty means it passes.

    ``allow_profile_basis`` is true only under prompt v3. It lets a feasibility judgment rest
    on the student profile alone (``basis == "profile"``) with no evidence id. Every other
    dimension, and every judgment under v2, keeps the strict evidence rules.
    """
    problems: list[str] = []
    supplied = {item.evidence_id for item in request.evidence}
    cited = judgment.evidence_ids
    if len(set(cited)) != len(cited):
        problems.append("duplicate citations")
    fabricated = sorted(set(cited) - supplied)
    if fabricated:
        problems.append(f"cites evidence that was not supplied: {', '.join(fabricated[:3])}")
    in_reason = set(_CITATION.findall(judgment.reason)) - supplied
    if in_reason:
        problems.append("reason mentions evidence ids that were not supplied")
    if judgment.abstain:
        if judgment.score is not None or judgment.confidence is not None:
            problems.append("an abstention must not carry a score or confidence")
    else:
        if judgment.score is None or judgment.confidence is None:
            problems.append("a score needs both score and confidence")
        elif (judgment.score * 2) % 1 != 0:
            problems.append("score must be a multiple of 0.5")
        if judgment.basis == "profile":
            problems.extend(_profile_problems(judgment, request, allow_profile_basis))
        elif not supplied:
            problems.append("scored without any supplied evidence; must abstain")
        elif not cited:
            problems.append("a score must cite at least one evidence id")
    if judgment.basis == "profile" and judgment.abstain:
        problems.append("an abstention has no basis; basis must be evidence")
    extras = set(request.extras)
    if Extra.BUILD_HOURS in extras and judgment.estimated_build_hours is None:
        problems.append("estimated_build_hours is required for this dimension")
    if Extra.BLOCKER in extras and judgment.legal_or_safety_blocker is not None:
        if judgment.score is not None and judgment.score > 1.0:
            problems.append("a named legal or safety blocker requires a risk score of 1 or less")
    if Extra.DUPLICATE in extras and judgment.duplicate_product is not None:
        problems.extend(_duplicate_problems(judgment, request))
    return problems


def _profile_problems(
    judgment: ModelJudgment, request: ModelScoreRequest, allowed: bool
) -> list[str]:
    """A score taken from the student profile: feasibility only, uncertain, no external id."""
    if not allowed:
        return ["a profile-based score is not allowed by this prompt version"]
    problems = []
    if request.dimension is not Dimension.FEASIBILITY:
        problems.append("only feasibility may be scored from the profile")
    if judgment.evidence_ids:
        problems.append("a profile-based score cites no evidence id")
    if judgment.confidence is not None and judgment.confidence > PROFILE_CONFIDENCE_CAP:
        problems.append(f"a profile-based score has confidence at most {PROFILE_CONFIDENCE_CAP}")
    return problems


def _duplicate_problems(judgment: ModelJudgment, request: ModelScoreRequest) -> list[str]:
    """A named duplicate must be an existing product found in the supplied evidence."""
    evidence_id = judgment.duplicate_evidence_id
    if evidence_id is None or evidence_id not in judgment.evidence_ids:
        return ["a duplicate product must cite its evidence id among evidence_ids"]
    quote = next((e.quote for e in request.evidence if e.evidence_id == evidence_id), "")
    name = (judgment.duplicate_product or "").strip().lower()
    if not name or name not in quote.lower():
        return ["the duplicate product name does not appear in its cited evidence"]
    return []


def strip_unrequested(judgment: ModelJudgment, request: ModelScoreRequest) -> ModelJudgment:
    """Drop gate fields this dimension was not asked for, so they cannot leak into M11."""
    extras = set(request.extras)
    update: dict[str, object] = {}
    if Extra.BUILD_HOURS not in extras:
        update["estimated_build_hours"] = None
    if Extra.BLOCKER not in extras:
        update["legal_or_safety_blocker"] = None
    if Extra.DUPLICATE not in extras:
        update["duplicate_product"] = None
        update["duplicate_evidence_id"] = None
    return judgment.model_copy(update=update)
