"""Group cards into named niches: TF-IDF vectors, deterministic seeds, a few k-means passes.

No model and no network: the same cards always give the same niches. The provisional M6
taxonomy is used only to *name* a cluster when most of its cards share one tag.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

from services.analyst.cards import CardView

_WORD = re.compile(r"[a-z][a-z0-9+#.-]{2,}")
_STOP = frozenset(
    "the and for with that this from your you are can has have was were will not but all any "
    "its our out use used using into over than then them they their more most new open source "
    "based simple fast easy tool tools app apps built build make makes made help helps one "
    "show hn free via get just like also only when what which who how why showdev buildinpublic "
    "sideprojects opensource https http there time github com www day turns getting create back "
    "text runs reddit daily webdev".split()
)
MAX_NICHES = 40
ITERATIONS = 6
MIN_CLUSTER = 5  # smaller groups are reported as unclustered, not as niches


@dataclass
class Cluster:
    niche_id: str
    name: str
    keywords: list[str]
    cards: list[CardView]


def tokens(card: CardView) -> list[str]:
    text = " ".join([card.name, card.name, *card.tags, *card.tags, *card.tags, card.summary])
    return [w.strip(".-") for w in _WORD.findall(text.lower()) if w.strip(".-") not in _STOP]


def _normalise(vec: dict[str, float]) -> dict[str, float]:
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {k: v / norm for k, v in vec.items()}


def _dot(a: dict[str, float], b: dict[str, float]) -> float:
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    return sum(v * large.get(k, 0.0) for k, v in small.items())


def _sum(vectors: list[dict[str, float]]) -> dict[str, float]:
    total: dict[str, float] = {}
    for vec in vectors:
        for k, v in vec.items():
            total[k] = total.get(k, 0.0) + v
    return total


def _farthest_seeds(vectors: list[dict[str, float]], k: int) -> list[dict[str, float]]:
    """Deterministic start: the first card, then repeatedly the card least like every seed."""
    seeds = [vectors[0]]
    best = [_dot(v, seeds[0]) for v in vectors]  # closeness to the nearest seed so far
    while len(seeds) < k:
        far = min(range(len(vectors)), key=lambda i: (best[i], i))
        seeds.append(vectors[far])
        best = [max(b, _dot(v, vectors[far])) for b, v in zip(best, vectors, strict=True)]
    return [dict(s) for s in seeds]


def _slug(words: list[str]) -> str:
    return re.sub(r"[^a-z0-9]+", "-", "-".join(words)).strip("-")[:60] or "niche"


def cluster_cards(cards: list[CardView], niches: int | None = None) -> tuple[list[Cluster], int]:
    """(niches with at least MIN_CLUSTER cards, number of cards left unclustered)."""
    if not cards:
        return [], 0
    ordered = sorted(cards, key=lambda c: c.card_id)
    docs = [Counter(tokens(c)) for c in ordered]
    frequency: Counter[str] = Counter(w for d in docs for w in d)
    n = max(len(ordered), 1)
    idf = {w: math.log((1 + n) / (1 + f)) + 1 for w, f in frequency.items()}
    vectors = [
        _normalise({w: (1 + math.log(c)) * idf[w] for w, c in d.items() if frequency[w] > 1})
        for d in docs
    ]
    k = niches or max(2, min(MAX_NICHES, round(math.sqrt(n / 2))))
    k = max(1, min(k, len(ordered)))
    centroids = _farthest_seeds(vectors, k)
    members: list[list[int]] = []
    for _ in range(ITERATIONS):
        members = [[] for _ in centroids]
        for i, vec in enumerate(vectors):
            scores = [_dot(vec, centre) for centre in centroids]
            members[scores.index(max(scores))].append(i)  # ties go to the lowest index
        centroids = [
            _normalise(_sum([vectors[i] for i in idxs])) if idxs else centre
            for centre, idxs in zip(centroids, members, strict=True)
        ]
    clusters: list[Cluster] = []
    used: set[str] = set()
    for centre, idxs in sorted(zip(centroids, members, strict=True), key=lambda p: -len(p[1])):
        if len(idxs) < MIN_CLUSTER:
            continue
        group = [ordered[i] for i in idxs]
        keywords = [w for w, _ in sorted(centre.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
        taxonomy = Counter(t for c in group for t in c.taxonomy)
        tag, count = taxonomy.most_common(1)[0] if taxonomy else ("", 0)
        words = [tag, *keywords[:2]] if tag and count * 2 >= len(group) else keywords[:3]
        base = _slug(list(dict.fromkeys(words)))
        niche_id, suffix = base, 2
        while niche_id in used:
            niche_id, suffix = f"{base}-{suffix}", suffix + 1
        used.add(niche_id)
        name = " / ".join(dict.fromkeys(words)).replace("-", " ")
        clusters.append(Cluster(niche_id, name, keywords, group))
    clustered = sum(len(c.cards) for c in clusters)
    return clusters, len(ordered) - clustered
