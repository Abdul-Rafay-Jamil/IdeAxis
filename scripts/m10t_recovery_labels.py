"""Codex's first-pass Allam relabels for original snippets and v3 scoring rubrics."""

from pydantic import BaseModel

from shared.schemas.inference import ModelJudgment
from shared.schemas.training import TrainingExample


class LabelRules(BaseModel):
    """Private hand-authored inputs for the deterministic relabeling pass."""

    labels: list[tuple[str, str, str, float, float, str]]
    effort: dict[str, tuple[int, str, str]]
    learning: dict[str, tuple[str, str]]
    no_fit: set[tuple[str, str]]


ABSTAIN = {
    "demand_pain": (
        "The snippets do not establish the strength or recurrence of the specific user problem."
    ),
    "competition": (
        "The snippets do not identify sufficiently comparable products for this workflow."
    ),
    "differentiation": (
        "The snippets do not establish a concrete feature comparison for these users."
    ),
    "risk": (
        "The snippets do not establish dimension-relevant safety, privacy or legal facts. "
        "Risk cannot be scored from that absence."
    ),
    "learning": (
        "The excerpts do not provide a relevant comparison for this learner's proposed work."
    ),
}


def citation(example: TrainingExample, marker: str) -> str | None:
    if not marker:
        return None
    return next(
        (
            e.evidence_id
            for e in example.request.evidence
            if marker.casefold() in e.quote.casefold()
        ),
        None,
    )


def allam_replacement(example: TrainingExample, rules: LabelRules) -> ModelJudgment | None:
    request = example.request
    dim = request.dimension.value
    idea = example.idea_id
    key = (idea, dim)
    for label_idea, label_dim, marker, score, conf, why in rules.labels:
        if key != (label_idea, label_dim):
            continue
        if evidence := citation(example, marker):
            return ModelJudgment(
                abstain=False,
                score=score,
                confidence=conf,
                evidence_ids=[evidence],
                reason=f"{evidence} {why}",
            )
    if dim == "feasibility" and idea in rules.effort:
        estimate, marker, scope = rules.effort[idea]
        evidence = citation(example, marker)
        profile = request.profile
        hours = profile.hours_per_week * profile.weeks_available * profile.team_size
        ratio = estimate / max(hours, 1)
        score = 4 if ratio < 0.7 else 3 if ratio <= 1 else 2 if ratio <= 2 else 1
        base = (
            f"{evidence} describes related implementation scope."
            if evidence
            else "Profile-only estimate; no comparable scope is established by the excerpts."
        )
        return ModelJudgment(
            abstain=False,
            score=score,
            confidence=0.4,
            basis="evidence" if evidence else "profile",
            evidence_ids=[evidence] if evidence else [],
            estimated_build_hours=estimate,
            reason=(
                f"{base} {scope} would take an estimated {estimate} person-hours "
                f"against {hours:g} available in the student profile."
            ),
        )
    if dim == "learning" and idea in rules.learning:
        marker, skill = rules.learning[idea]
        if evidence := citation(example, marker):
            known = ", ".join(request.profile.skills[:4]) or "no stated skills"
            return ModelJudgment(
                abstain=False,
                score=3,
                confidence=0.4,
                evidence_ids=[evidence],
                reason=(
                    f"{evidence} shows a comparable project. The proposed build practices {skill}. "
                    f"The profile lists {known}; a finished demo would be "
                    "a useful ordinary portfolio piece."
                ),
            )
    if dim in ABSTAIN and (key in rules.no_fit or idea in {"t034", "t043", "t055", "t121"}):
        return ModelJudgment(abstain=True, reason=ABSTAIN[dim])
    return None
