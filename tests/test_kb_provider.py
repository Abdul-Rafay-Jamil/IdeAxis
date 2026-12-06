"""M3 with real retrieval from M6 (in-process, fixture embedder) and mock scorers."""

import asyncio
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from services.kb.embedding import HashingEmbedder
from services.kb.ingest import Ingestor
from services.kb.main import KbSettings
from services.kb.main import create_app as kb_app
from services.kb.store import MemoryKnowledgeStore
from services.orchestrator.kb_provider import M6EvidenceProvider, keywords
from services.orchestrator.ports import EvidenceUnavailable, TransientError
from shared.schemas.ideas import Compute, Goal, StudentProfile
from shared.schemas.scoring import EvidenceQuery
from tests.conftest import INTERNAL_TOKEN, Harness
from tests.test_kb import CORPUS

Make = Callable[..., Harness]
PROFILE = StudentProfile(
    user_id="u1", skills=["python"], hours_per_week=10, weeks_available=12, team_size=2,
    compute=Compute.LAPTOP, goal=Goal.COURSE_PROJECT, interests=["education"],
)  # fmt: skip


def kb_client(store: MemoryKnowledgeStore) -> httpx2.AsyncClient:
    settings = KbSettings(internal_token=INTERNAL_TOKEN, database_url="unused")  # type: ignore[arg-type]
    app = kb_app(settings, store=store, embedder=HashingEmbedder())
    return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://kb")


def filled_store() -> MemoryKnowledgeStore:
    store = MemoryKnowledgeStore()
    Ingestor(store, HashingEmbedder()).ingest(CORPUS)
    return store


def query(text: str) -> EvidenceQuery:
    return EvidenceQuery(run_id="r1", idea_id="i1", version=1, idea_text=text, profile=PROFILE)


def test_provider_maps_hits_to_cited_evidence_from_distinct_cards() -> None:
    provider = M6EvidenceProvider(kb_client(filled_store()), INTERNAL_TOKEN)
    result = asyncio.run(provider.retrieve(query("flashcards for students revising exams")))
    assert result.mode == "live" and result.items
    first = result.items[0]
    assert first.evidence_id.startswith(first.card_id + "#c")
    assert first.independent_source_id == first.card_id  # one project = one independent source
    assert str(first.url).startswith("https://github.com/acme/flashy")
    assert len({i.card_id for i in result.items}) == len(result.items)


def test_empty_knowledge_base_returns_no_evidence_rather_than_fixtures() -> None:
    provider = M6EvidenceProvider(kb_client(MemoryKnowledgeStore()), INTERNAL_TOKEN)
    assert asyncio.run(provider.retrieve(query("anything at all"))).items == []


@pytest.mark.parametrize(
    ("status", "error"), [(503, TransientError), (429, TransientError), (409, EvidenceUnavailable)]
)
def test_service_errors_are_classified(status: int, error: type[Exception]) -> None:
    transport = httpx2.MockTransport(
        lambda r: httpx2.Response(status, json={"error": {"code": "x"}})
    )
    provider = M6EvidenceProvider(
        httpx2.AsyncClient(transport=transport, base_url="http://kb"), INTERNAL_TOKEN
    )
    with pytest.raises(error):
        asyncio.run(provider.retrieve(query("x")))


def test_invalid_search_payload_is_refused() -> None:
    transport = httpx2.MockTransport(lambda r: httpx2.Response(200, json={"items": "nope"}))
    provider = M6EvidenceProvider(
        httpx2.AsyncClient(transport=transport, base_url="http://kb"), INTERNAL_TOKEN
    )
    with pytest.raises(EvidenceUnavailable):
        asyncio.run(provider.retrieve(query("x")))


@pytest.mark.parametrize("valid_report", [True, False])
def test_thin_results_trigger_on_demand_scouting_then_search_again(valid_report: bool) -> None:
    searches: list[int] = []
    scouted: list[dict[str, Any]] = []

    def kb(request: httpx2.Request) -> httpx2.Response:
        searches.append(1)
        return httpx2.Response(
            200,
            json={"schema_version": 1, "query": "q", "mode": "hybrid_rerank", "filters": {},
                  "retrieved_at": "2026-12-01T00:00:00Z", "embedding_model": "m",
                  "items": [], "sources_in_results": 0},
        )  # fmt: skip

    def scouts(request: httpx2.Request) -> httpx2.Response:
        import json

        scouted.append(json.loads(request.content))
        assert request.headers["X-Internal-Token"] == INTERNAL_TOKEN
        report = {
            "source": scouted[-1]["source"],
            "trigger": "on_demand",
            "started_at": "2026-12-01T00:00:00Z",
            "finished_at": "2026-12-01T00:00:01Z",
            "requests": 2,
            "fetched": 0,
            "normalized": 0,
            "rejected": 0,
            "errors": [],
        }
        return httpx2.Response(200, json=report if valid_report else {})

    provider = M6EvidenceProvider(
        httpx2.AsyncClient(transport=httpx2.MockTransport(kb), base_url="http://kb"),
        INTERNAL_TOKEN,
        scouts=httpx2.AsyncClient(transport=httpx2.MockTransport(scouts), base_url="http://s"),
    )
    result = asyncio.run(provider.retrieve(query("A habit tracker that helps students focus")))
    assert result.pages == (4 if valid_report else None)
    assert result.embedding_model == "m"
    assert len(searches) == 2
    assert [s["source"] for s in scouted] == ["hackernews", "github"]
    assert scouted[0]["query"] == "habit tracker focus"


def test_keywords_drop_filler_words() -> None:
    assert keywords("An app that helps students track their budget and expenses") == (
        "track budget expenses"
    )


# --- through the real M1 -> M2 -> M3 -> M11 path ----------------------------------------------


def test_live_run_uses_real_evidence_ids_with_mock_scores_clearly_labelled(
    make_harness: Make,
) -> None:
    store = filled_store()
    provider = M6EvidenceProvider(kb_client(store), INTERNAL_TOKEN)
    harness = make_harness(evidence_mode="live", evidence=provider)
    headers = harness.with_profile()
    run = harness.validate(headers, "Flashcards for students revising exams, a budget tracker")
    assert run["status"] == "succeeded" and run["evidence_mode"] == "live"
    assert "mock scorers" in run["notice"]
    verdict = run["verdict"]
    cited = {eid for score in verdict["scores"] for eid in score["evidence_ids"]}
    assert cited and all(store.chunks([c]) for c in cited)  # every citation is a stored chunk
    assert all(s["model"] == "mock-scorer@v1" for s in verdict["scores"])


def test_live_run_with_no_relevant_evidence_is_insufficient(make_harness: Make) -> None:
    provider = M6EvidenceProvider(kb_client(MemoryKnowledgeStore()), INTERNAL_TOKEN)
    harness = make_harness(evidence_mode="live", evidence=provider)
    run = harness.validate(harness.with_profile(), "Something the knowledge base has never seen")
    assert run["status"] == "succeeded"
    assert run["verdict"]["verdict"] == "INSUFFICIENT_EVIDENCE"


def test_live_run_fails_visibly_when_the_knowledge_base_is_down(make_harness: Make) -> None:
    def down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    provider = M6EvidenceProvider(
        httpx2.AsyncClient(transport=httpx2.MockTransport(down), base_url="http://kb"),
        INTERNAL_TOKEN,
    )
    harness = make_harness(evidence_mode="live", evidence=provider)
    run = harness.validate(harness.with_profile(), "Any idea")
    assert run["status"] == "failed" and run["error"] == "evidence_unavailable"
