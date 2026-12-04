"""Computed features: numbers calculated in code from the evidence and profile (Project 5.1).

The model receives them as context and every ``DimensionScore`` carries them. They are plain
counts, not judgements; ``risk_terms_found`` is a keyword hint only.
"""

import re
from collections.abc import Sequence

from shared.schemas.ideas import EvidenceItem, StudentProfile

_WORD = re.compile(r"[a-z0-9][a-z0-9+#.-]*")
COMPUTE_LEVEL = {"laptop": 1.0, "free_gpu": 2.0, "paid": 3.0}
RISK_TERMS = frozenset(
    "medical health diagnosis patient prescription drug drugs children child minors kids "
    "payment payments wallet crypto loan loans gambling betting weapon weapons biometric "
    "surveillance tracking location scrape scraping scraper password passwords hack hacking "
    "dating legal lawyer insurance tax".split()
)


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _mentions(phrase: str, text: str) -> bool:
    """Whole-word (or whole-phrase) match, so "go" does not match "google"."""
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


def compute_features(
    idea_text: str, profile: StudentProfile, evidence: Sequence[EvidenceItem]
) -> dict[str, float]:
    lowered = idea_text.lower()
    idea_words = _words(idea_text)
    skills = {s.lower().strip() for s in profile.skills if s.strip()}
    interests = {i.lower().strip() for i in profile.interests if i.strip()}
    return {
        "n_evidence": float(len(evidence)),
        "n_sources": float(len({item.independent_source_id for item in evidence})),
        "n_platforms": float(len({item.source for item in evidence})),
        "available_person_hours": float(
            profile.hours_per_week * profile.weeks_available * profile.team_size
        ),
        "team_size": float(profile.team_size),
        "compute_level": COMPUTE_LEVEL[profile.compute.value],
        "known_skills_mentioned": float(sum(1 for s in skills if _mentions(s, lowered))),
        "interests_mentioned": float(sum(1 for i in interests if _mentions(i, lowered))),
        "risk_terms_found": float(len(idea_words & RISK_TERMS)),
    }


def select(features: dict[str, float], names: Sequence[str]) -> dict[str, float]:
    return {name: features[name] for name in names if name in features}
