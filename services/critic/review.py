"""Deterministic evidence checks. Unproven language stays explicitly unverified."""

import hashlib
import re

from services.tools.sanitize import REMOVED, clean_text
from shared.schemas.critic import ReviewFinding, ReviewItem, ReviewRequest, ReviewResponse
from shared.schemas.ideas import EvidenceItem
from shared.schemas.verdict import Dimension

_WORDS = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "this that with from have were their your about product tool focused people app using into "
    "responds gap describe apps existing already users niche show shows".split()
)
_COUNTER_CUES: dict[Dimension, tuple[str, ...]] = {
    Dimension.DEMAND_PAIN: ("no demand", "no users", "nobody uses", "no longer needed"),
    Dimension.COMPETITION: ("already offers", "existing product", "also supports", "available now"),
    Dimension.DIFFERENTIATION: (
        "already offers",
        "also supports",
        "same feature",
        "already supports",
    ),
    Dimension.FEASIBILITY: ("requires", "minimum", "unsupported", "incompatible"),
    Dimension.RISK: ("vulnerability", "data breach", "privacy risk", "prohibited", "unsafe"),
    Dimension.LEARNING: ("no source code", "closed source", "no customization", "no programming"),
}


def instruction_like(text: str) -> bool:
    cleaned, flagged = clean_text(text)
    return flagged or REMOVED in cleaned


def canonical(text: str) -> str:
    return " ".join(_WORDS.findall(text.casefold()))


def words(text: str) -> set[str]:
    return {word for word in canonical(text).split() if len(word) >= 4} - _STOP


def _same_source(before: EvidenceItem, after: EvidenceItem) -> bool:
    return (
        before.quote,
        before.card_id,
        before.source,
        before.url,
        before.independent_source_id,
    ) == (after.quote, after.card_id, after.source, after.url, after.independent_source_id)


def _finding(
    item: ReviewItem,
    disposition: str,
    reason: str,
    evidence: list[EvidenceItem],
) -> ReviewFinding:
    return ReviewFinding.model_validate(
        {
            "item_id": item.item_id,
            "dimension": item.dimension,
            "disposition": disposition,
            "reason": reason,
            "evidence_ids": [entry.evidence_id for entry in evidence],
        }
    )


def _check(
    item: ReviewItem,
    idea: str,
    live: dict[str, EvidenceItem],
    snapshot: dict[str, EvidenceItem],
) -> ReviewFinding:
    valid = [
        live[key]
        for key in dict.fromkeys(item.evidence_ids)
        if key in live
        and not instruction_like(live[key].quote)
        and (key not in snapshot or _same_source(snapshot[key], live[key]))
    ]
    if instruction_like(item.text) or (item.excerpt and instruction_like(item.excerpt)):
        disposition = {"claim": "unsupported", "recheck": "rerun"}.get(item.kind, "rejected")
        return _finding(
            item, disposition, "Instruction-like material is excluded from review.", valid
        )
    if item.kind in {"claim", "recheck"}:
        if item.evidence_ids and len(valid) != len(set(item.evidence_ids)):
            disposition = "rerun" if item.kind == "recheck" else "unsupported"
            return _finding(
                item, disposition, "A supporting citation is missing, changed or unsafe.", valid
            )
        claim = canonical(item.text)
        if len(words(item.text)) >= 3 and any(
            f" {claim} " in f" {canonical(entry.quote)} " for entry in valid
        ):
            return _finding(item, "supported", "The directly quoted claim is present in M6.", valid)
        reason = (
            "Citations resolve, but this review cannot verify the inferred judgment."
            if valid
            else "No knowledge-base citation establishes this judgment."
        )
        return _finding(item, "unverified" if item.kind == "claim" else "rejected", reason, valid)
    if not valid or len(valid) != len(set(item.evidence_ids)):
        return _finding(
            item, "rejected", "The objection lacks a complete clean citation trail.", valid
        )
    if item.kind == "counterevidence" and item.excerpt:
        excerpt = item.excerpt.strip().casefold()
        basis = words(idea)
        matches = [
            entry
            for entry in valid
            if excerpt in entry.quote.casefold()
            and len(basis & words(excerpt)) >= 2
            and any(cue in canonical(excerpt) for cue in _COUNTER_CUES[item.dimension])
        ]
        if matches:
            return _finding(
                item,
                "accepted",
                "M6 contains quoted counterevidence matched to this topic and dimension.",
                matches,
            )
    if item.kind == "competition":
        basis = words(idea)
        matches = [entry for entry in valid if len(basis & words(entry.quote)) >= 3]
        if len({entry.independent_source_id for entry in matches}) >= 2:
            return _finding(
                item,
                "accepted",
                "Two independent M6 records describe overlapping product capabilities.",
                matches,
            )
    return _finding(
        item,
        "rejected",
        "The citations do not establish this objection under the deterministic review rules.",
        valid,
    )


def review(request: ReviewRequest, resolved: list[EvidenceItem]) -> ReviewResponse:
    live = {item.evidence_id: item for item in resolved}
    snapshot = {item.evidence_id: item for item in request.snapshot}
    findings = [_check(item, request.idea_text, live, snapshot) for item in request.items]
    key = hashlib.sha256(request.model_dump_json().encode()).hexdigest()[:32]
    cited = {key for finding in findings for key in finding.evidence_ids}
    return ReviewResponse(
        run_id=request.run_id,
        idea_id=request.idea_id,
        review_id=f"review-{key}",
        findings=findings,
        evidence=[live[key] for key in sorted(cited)],
    )
