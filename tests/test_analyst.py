"""M7 niche and trend analyst: clustering, monthly series, trend rules, gaps and the service.

Cards here are synthetic fixtures built in the test. Real-knowledge-base behaviour is checked by
``test_real_snapshot_analysis`` only when the private snapshot exists on this machine.
"""

import gzip
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from services.analyst.analyzer import analyze_cards
from services.analyst.cards import CardView, MemoryCardSource, SnapshotCardSource
from services.analyst.main import create_app
from services.analyst.settings import AnalystSettings
from services.analyst.trends import TrendRules, month_key, newest_month
from shared.internal import HEADER
from shared.schemas.analysis import AnalysisRequest, AnalysisResponse
from tests.conftest import INTERNAL_TOKEN

NOW = datetime(2026, 12, 5, tzinfo=UTC)
TOPICS = {
    "meals": ("recipe", "kitchen", "meal", "planner"),
    "tasks": ("todo", "reminder", "checklist", "tasklist"),
    "weather": ("forecast", "weather", "station", "rainfall"),
}
# cards per month (2026-01 .. 2026-12) for each topic
VOLUME = {
    "meals": [5] * 9 + [20, 20, 20],  # share of all records climbs: rising
    "tasks": [25] * 12,  # crowded and losing share: saturated
    "weather": [4] * 12,  # small and steady: flat
}


def cards() -> list[CardView]:
    out: list[CardView] = []
    for topic, words in TOPICS.items():
        for month, count in enumerate(VOLUME[topic], start=1):
            for i in range(count):
                n = len(out)
                extra = ""
                if topic == "meals" and n % 9 == 0:
                    extra = " Tired of apps that are too slow."
                if topic == "meals" and n % 41 == 0:
                    extra += " The old app was discontinued."
                out.append(
                    CardView(
                        card_id=f"card_{n:04d}",
                        evidence_id=f"card_{n:04d}#c0",
                        name=f"{words[i % 4].title()} {words[(i + 1) % 4]} {n}",
                        summary=f"{' '.join(words)} {words[i % 4]} app{extra}",
                        tags=(topic, words[i % 4]),
                        taxonomy=(),
                        platforms=("github",),
                        mentions=(date(2026, month, 28),),
                    )  # fmt: skip
                )
    return out


def analysis(**kw: object) -> AnalysisResponse:
    return analyze_cards(cards(), "memory", now=NOW, niche_count=3, **kw)  # type: ignore[arg-type]


def test_cards_cluster_into_named_niches_with_series() -> None:
    result = analysis()
    assert len(result.niches) == 3 and result.cards_unclustered == 0
    names = " ".join(n.name for n in result.niches)
    assert any(w in names for w in ("recipe", "kitchen", "meal", "planner", "meals"))
    for niche in result.niches:
        assert len(niche.series) == 12 and niche.series[-1].month == "2026-12"
        assert sum(p.mentions for p in niche.series) == niche.card_count
        assert sum(p.launches for p in niche.series) == niche.card_count
        assert niche.platforms == {"github": niche.card_count}


def test_trends_are_rising_saturated_or_flat_and_ranked_by_opportunity() -> None:
    result = analysis()
    by_topic = {
        t: next(n for n in result.niches if any(w in n.keywords + [n.name] for w in TOPICS[t]))
        for t in TOPICS
    }
    assert by_topic["meals"].trend == "rising" and (by_topic["meals"].growth or 0) >= 0.25
    assert by_topic["tasks"].trend == "saturated"
    assert by_topic["weather"].trend == "flat"
    assert [n.rank for n in result.niches] == [1, 2, 3]
    assert result.niches[0] is not None and result.niches[0].trend == "rising"
    assert result.niches[-1].trend == "saturated"  # crowded and shrinking ranks last


def test_sparse_history_is_insufficient_data_never_a_guess() -> None:
    few = [c for c in cards() if c.mentions[0].month >= 11]  # two months only
    result = analyze_cards(few, "memory", now=NOW, niche_count=3)
    assert {n.trend for n in result.niches} == {"insufficient_data"}
    assert all(n.growth is None for n in result.niches)
    assert any("enough dated history" in note for note in result.notes)


def test_a_one_month_burst_of_collection_is_not_called_rising() -> None:
    burst = [
        CardView(
            card_id=f"card_{i:04d}",
            evidence_id=f"card_{i:04d}#c0",
            name=f"Recipe app {i}",
            summary="recipe kitchen meal planner",
            tags=("meals",),
            taxonomy=(),
            platforms=("devto",),
            mentions=(date(2026, 11, 28),),
        )  # fmt: skip
        for i in range(300)
    ]
    result = analyze_cards(burst, "memory", now=NOW, niche_count=1)
    assert result.niches[0].trend == "insufficient_data"


def test_a_just_started_month_is_not_counted() -> None:
    assert newest_month(cards()) == "2026-12"
    started = [
        *cards()[:1],
        cards()[0].__class__(**{**cards()[0].__dict__, "mentions": (date(2027, 1, 2),)}),
    ]
    assert newest_month(started) == "2026-12"  # January 2027 only just began
    assert month_key(date(2026, 3, 1)) == "2026-03"


def test_every_gap_cites_real_card_evidence_and_is_stable() -> None:
    result = analysis()
    valid = {c.evidence_id for c in cards()}
    assert result.gaps
    for gap in result.gaps:
        assert gap.evidence_ids and set(gap.evidence_ids) <= valid
        assert gap.support >= len(gap.evidence_ids) or len(gap.evidence_ids) == 10
        assert gap.method.startswith("lexical-cues")
    kinds = {g.kind for g in result.gaps}
    assert {"complaint", "discontinued_incumbent"} <= kinds
    niche_gaps = {g for n in result.niches for g in n.gap_ids}
    assert niche_gaps == {g.gap_id for g in result.gaps}
    again = analysis()
    assert again.model_dump() == result.model_dump()  # deterministic


def test_saturated_niches_get_no_sparse_topic_gaps() -> None:
    result = analysis()
    saturated = next(n for n in result.niches if n.trend == "saturated")
    kinds = {g.kind for g in result.gaps if g.niche_id == saturated.niche_id}
    assert "sparse_subtopic" not in kinds


def test_snapshot_reader_uses_the_first_chunk_as_evidence(tmp_path: Path) -> None:
    entry: dict[str, Any] = {
        "card": {
            "id": "card_aa", "name": "A", "summaries": ["s"], "tags": ["t"], "niche_tags": ["n"],
            "sources": ["github", "devto"], "published_at": "2026-05-04",
        },
        "sources": [{"published_at": "2026-05-04T10:00:00+00:00"}, {"published_at": None}],
        "chunks": [{"id": "card_aa#c0"}, {"id": "card_aa#c1"}],
    }  # fmt: skip
    empty = {**entry, "chunks": []}  # same card shape, nothing citable
    with gzip.open(tmp_path / "cards.jsonl.gz", "wt", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n" + json.dumps(empty) + "\n")
    (tmp_path / "manifest.json").write_text('{"snapshot_sha256": "abcdef0123456789"}')
    source = SnapshotCardSource(tmp_path)
    (card,) = list(source.cards())  # a card with no chunk is not citable and is skipped
    assert card.evidence_id == "card_aa#c0" and card.mentions == (date(2026, 5, 4),)
    assert card.platforms == ("devto", "github") and source.snapshot_id == "snapshot:abcdef012345"


def client(source: MemoryCardSource | None = None) -> TestClient:
    settings = AnalystSettings(internal_token=INTERNAL_TOKEN)  # type: ignore[arg-type]
    return TestClient(create_app(settings, source=source))


def test_service_requires_the_token_and_filters_one_niche() -> None:
    http = client(MemoryCardSource(cards()))
    body = AnalysisRequest().model_dump()
    assert http.post("/internal/analyze", json=body).status_code == 401
    headers = {HEADER: INTERNAL_TOKEN}
    ok = http.post("/internal/analyze", json=body, headers=headers)
    assert ok.status_code == 200
    first = ok.json()["niches"][0]["niche_id"]
    one = http.post(
        "/internal/analyze", json={"niche": first, "max_gaps_per_niche": 1}, headers=headers
    )
    assert [n["niche_id"] for n in one.json()["niches"]] == [first]
    assert len(one.json()["gaps"]) <= 1
    missing = http.post("/internal/analyze", json={"niche": "nope"}, headers=headers)
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "unknown_niche"


def test_service_without_a_snapshot_is_not_ready() -> None:
    http = client(None)
    assert http.get("/ready").status_code == 503
    r = http.post("/internal/analyze", json={}, headers={HEADER: INTERNAL_TOKEN})
    assert r.status_code == 503 and r.json()["error"]["code"] == "no_knowledge_base_snapshot"


SNAPSHOT = Path("E:/ideaxis-artifacts/data/snapshot")


@pytest.mark.skipif(not (SNAPSHOT / "cards.jsonl.gz").exists(), reason="private snapshot absent")
def test_real_snapshot_analysis() -> None:
    source = SnapshotCardSource(SNAPSHOT)
    result = analyze_cards(list(source.cards()), source.snapshot_id)
    assert result.niches and result.gaps
    assert all(g.evidence_ids for g in result.gaps)
    assert TrendRules().min_window_mentions >= 100
