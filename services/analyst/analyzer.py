"""M7: cluster cards into niches, build monthly series, classify trends, find gaps."""

from collections import Counter
from datetime import UTC, date, datetime

from services.analyst.cards import CardSource, CardView
from services.analyst.cluster import cluster_cards
from services.analyst.gaps import METHOD as GAP_METHOD
from services.analyst.gaps import find_gaps
from services.analyst.trends import TrendRules, classify, monthly_series, newest_month
from shared.schemas.analysis import (
    AnalysisRequest,
    AnalysisResponse,
    Gap,
    MonthPoint,
    Niche,
)

METHOD = "m7-tfidf-kmeans@v1"
_TREND_ORDER = {"rising": 0, "flat": 1, "insufficient_data": 2, "saturated": 3}


def analyze_cards(
    cards: list[CardView],
    snapshot_id: str,
    rules: TrendRules | None = None,
    *,
    max_gaps_per_niche: int = 10,
    now: datetime | None = None,
    niche_count: int | None = None,
) -> AnalysisResponse:
    rules = rules or TrendRules()
    clusters, unclustered = cluster_cards(cards, niche_count)
    anchor = newest_month(cards)
    global_tags: Counter[str] = Counter(t for c in cards for t in set(c.tags))
    overall = monthly_series(cards, anchor, rules.months) if anchor else []
    built: list[tuple[Niche, list[Gap]]] = []
    for cluster in clusters:
        series = monthly_series(cluster.cards, anchor, rules.months) if anchor else []
        trend, growth = classify(series, overall, len(cluster.cards), rules) if series else (
            "insufficient_data", None)  # fmt: skip
        gaps = find_gaps(
            cluster.niche_id, cluster.name, cluster.cards, trend, global_tags, max_gaps_per_niche
        )
        platforms = Counter(p for c in cluster.cards for p in c.platforms)
        niche = Niche(
            niche_id=cluster.niche_id, name=cluster.name, keywords=cluster.keywords,
            card_count=len(cluster.cards), platforms=dict(sorted(platforms.items())),  # type: ignore[arg-type]
            series=series, trend=trend, growth=growth, rank=1,
            representative_evidence=[c.evidence_id for c in cluster.cards[:5]],
            gap_ids=[g.gap_id for g in gaps],
        )  # fmt: skip
        built.append((niche, gaps))
    # Opportunity order: trend first, then how many gaps, then how well supported, then size.
    built.sort(
        key=lambda p: (
            _TREND_ORDER[p[0].trend],
            -len(p[1]),
            -sum(g.support for g in p[1]),
            -p[0].card_count,
            p[0].niche_id,
        )  # fmt: skip
    )
    niches = [n.model_copy(update={"rank": i}) for i, (n, _) in enumerate(built, start=1)]
    return AnalysisResponse(
        generated_at=now or datetime.now(UTC),
        snapshot_id=snapshot_id,
        method=f"{METHOD}:{GAP_METHOD}",
        as_of=date(int(anchor[:4]), int(anchor[5:]), 1) if anchor else None,
        cards_considered=len(cards),
        cards_unclustered=unclustered,
        notes=_notes(cards, overall, [n for n, _ in built], rules),
        niches=niches,
        gaps=[g for _, gaps in built for g in gaps],
    )


def _notes(
    cards: list[CardView], overall: list[MonthPoint], niches: list[Niche], rules: TrendRules
) -> list[str]:
    dated = sum(len(c.mentions) for c in cards)
    notes: list[str] = []
    window = sum(p.mentions for p in overall)
    if dated and window / dated < 0.5:
        notes.append(
            f"Only {window} of {dated} dated records fall in the last {rules.months} complete "
            "months; the knowledge base has little history before its collection period."
        )
    if niches and all(n.trend == "insufficient_data" for n in niches):
        notes.append(
            "No niche has enough dated history for a trend. Trends appear once ingestion has run "
            f"over several months (at least {rules.min_window_mentions} records in each window)."
        )
    return notes


def analyze(
    source: CardSource, request: AnalysisRequest, rules: TrendRules | None = None
) -> AnalysisResponse:
    full = analyze_cards(
        list(source.cards()),
        source.snapshot_id,
        rules,
        max_gaps_per_niche=request.max_gaps_per_niche,
    )
    return select(full, request)


def select(full: AnalysisResponse, request: AnalysisRequest) -> AnalysisResponse:
    """Filter a complete analysis to one niche or the top ``max_niches``, with a gap limit."""
    chosen = [n for n in full.niches if request.niche in (None, n.niche_id)][: request.max_niches]
    niches = [
        n.model_copy(update={"gap_ids": n.gap_ids[: request.max_gaps_per_niche]}) for n in chosen
    ]
    keep = {g for n in niches for g in n.gap_ids}
    return full.model_copy(
        update={"niches": niches, "gaps": [g for g in full.gaps if g.gap_id in keep]}
    )
