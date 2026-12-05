"""Gaps and opportunities from cue words in card text. Lexical, not a model: method is recorded."""

import re
from collections import Counter

from services.analyst.cards import CardView
from shared.schemas.analysis import Gap, GapKind, TrendLabel

METHOD = "lexical-cues@v1"
COMPLAINT = re.compile(
    r"\b(too (?:slow|expensive|complex|complicated|heavy)|lacks?|lacking|missing|"
    r"no way to|hard to|difficult to|frustrat\w*|tired of|annoying|painful|clunky|bloated|"
    r"overpriced|alternative to|without the)\b"
)
DISCONTINUED = re.compile(
    r"\b(discontinu\w*|shut ?down|sunset\w*|no longer (?:maintained|supported|available)|"
    r"deprecated|abandoned|unmaintained)\b"
)
SPARSE_MIN_GLOBAL = 3  # a tag must exist elsewhere in the knowledge base to count as a topic
SPARSE_MAX_IN_NICHE = 2
MAX_EVIDENCE = 10
_ORDER: dict[GapKind, int] = {"complaint": 0, "discontinued_incumbent": 1, "sparse_subtopic": 2}


def _text(card: CardView) -> str:
    return f"{card.name} {card.summary}".lower()


def _gap(niche_id: str, kind: GapKind, n: int, statement: str, cards: list[CardView]) -> Gap:
    return Gap(
        gap_id=f"gap-{niche_id}-{kind.split('_')[0]}-{n}"[:128],
        niche_id=niche_id,
        kind=kind,
        statement=statement[:256],
        evidence_ids=[c.evidence_id for c in cards[:MAX_EVIDENCE]],
        support=len(cards),
        method=METHOD,
    )


def find_gaps(
    niche_id: str,
    name: str,
    cards: list[CardView],
    trend: TrendLabel,
    global_tags: Counter[str],
    limit: int,
) -> list[Gap]:
    ordered = sorted(cards, key=lambda c: c.card_id)
    found: list[Gap] = []
    complaints = [c for c in ordered if COMPLAINT.search(_text(c))]
    if complaints:
        cues = Counter(m.group(0) for c in complaints for m in [COMPLAINT.search(_text(c))] if m)
        top = ", ".join(f"'{cue}'" for cue, _ in cues.most_common(3))
        found.append(
            _gap(niche_id, "complaint", 1,
                 f"{len(complaints)} cards in {name} describe an unmet need ({top}).",
                 complaints)
        )  # fmt: skip
    gone = [c for c in ordered if DISCONTINUED.search(_text(c))]
    if gone:
        found.append(
            _gap(niche_id, "discontinued_incumbent", 1,
                 f"{len(gone)} products in {name} are described as discontinued or unmaintained, "
                 "so their users may lack a maintained option.", gone)
        )  # fmt: skip
    if trend != "saturated":  # a crowded niche is not an underserved-topic opportunity
        in_niche = Counter(t for c in ordered for t in set(c.tags))
        for i, (tag, _) in enumerate(
            sorted(
                ((t, k) for t, k in in_niche.items()
                 if k <= SPARSE_MAX_IN_NICHE and global_tags[t] >= SPARSE_MIN_GLOBAL),
                key=lambda p: (-global_tags[p[0]], p[0]),
            )[:2],
            start=1,
        ):  # fmt: skip
            owners = [c for c in ordered if tag in c.tags]
            found.append(
                _gap(niche_id, "sparse_subtopic", i,
                     f"Only {len(owners)} product(s) in {name} cover '{tag}', a topic that "
                     f"appears in {global_tags[tag]} cards across the knowledge base.", owners)
            )  # fmt: skip
    found.sort(key=lambda g: (_ORDER[g.kind], -g.support, g.gap_id))
    return found[:limit]
