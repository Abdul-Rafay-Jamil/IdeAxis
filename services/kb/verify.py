"""Integrity checks for a loaded knowledge base: ids, dedupe, citations, filters, abstention."""

from collections import Counter
from collections.abc import Callable
from datetime import date
from urllib.parse import urlsplit

from services.kb.cards import SOURCE_HOSTS, canonical_url
from services.kb.retrieval import Retriever
from services.kb.store import MemoryKnowledgeStore
from shared.schemas.kb import SearchFilters, SearchRequest

PROBES = ("habit tracker", "self-hosted photo backup", "budget tracker", "browser game")
NONSENSE = "qzxv wlpk jjrr bnmt"


def verify(
    store: MemoryKnowledgeStore, retriever: Retriever, probes: tuple[str, ...] = PROBES
) -> dict[str, tuple[bool, str]]:
    """Return ``{check name: (passed, detail)}``. Works on the in-memory store.

    The filter and citation checks need queries that return results, so ``probes`` must match
    the corpus. A check that finds no hits fails rather than passing vacuously."""
    cards, chunks = store.cards, store.chunk_rows
    checks: dict[str, tuple[bool, str]] = {}

    def check(name: str, passed: bool, detail: str) -> None:
        checks[name] = (passed, detail)

    by_card = Counter(chunk.card_id for chunk in chunks.values())
    check("every card has a chunk", all(c in by_card for c in cards), f"{len(cards)} cards")
    check("every chunk belongs to a card", all(c.card_id in cards for c in chunks.values()), "")
    check(
        "chunk ids are card#cN",
        all(c.id == f"{c.card_id}#c{c.index}" for c in chunks.values()),
        f"{len(chunks)} chunks",
    )
    dims = {len(c.embedding) for c in chunks.values()}
    models = {c.embedding_model for c in chunks.values()}
    meta = store.embedding_meta()
    check(
        "one embedding model and dimension",
        len(dims) == 1 and len(models) == 1 and meta == (next(iter(models)), next(iter(dims))),
        f"{models} {dims}",
    )
    hosts_ok = all(
        (urlsplit(c.primary_url).hostname or "").removeprefix("www.")
        in SOURCE_HOSTS[c.primary_source]
        for c in cards.values()
    )
    check("primary URL is on the card's platform", hosts_ok, "")
    primary = Counter(canonical_url(c.primary_url) for c in cards.values())
    duplicates = sum(1 for n in primary.values() if n > 1)
    check("no duplicate canonical primary URLs", duplicates == 0, f"{duplicates} duplicated")
    source_rows = Counter(row.card_id for row in store.sources.values())
    check(
        "every card has a source row and a source list that matches",
        all(
            source_rows[c.id] >= 1
            and set(c.sources) >= {r.source for r in store.sources.values() if r.card_id == c.id}
            for c in cards.values()
        ),
        f"{len(store.sources)} source rows",
    )
    resolvable = all(store.chunks([cid]) for cid in list(chunks)[:500])
    check("citation lookup resolves stored chunks", resolvable, "first 500 chunk ids")

    def search(query: str, **filters: object) -> list[tuple[str, str, date | None, list[str]]]:
        response = retriever.search(
            SearchRequest(query=query, filters=SearchFilters.model_validate(filters), limit=10)
        )
        return [
            (h.evidence_id, str(h.source), h.published_at, [str(s) for s in h.other_sources])
            for h in response.items
        ]

    resolved: list[bool] = []
    source_ok: list[bool] = []
    date_ok: list[bool] = []
    for probe in probes:
        resolved += [bool(store.chunks([e])) for e, *_ in search(probe)]
        source_ok += [
            "github" in {s, *others} for _, s, _, others in search(probe, sources=["github"])
        ]
        date_ok += [
            d is not None and d >= date(2026, 1, 1)
            for _, _, d, _ in search(probe, published_after="2026-01-01")
        ]
    check("returned evidence ids exist", bool(resolved) and all(resolved), f"{len(resolved)} hits")
    check("source filter holds", bool(source_ok) and all(source_ok), f"{len(source_ok)} hits")
    check("date filter holds", bool(date_ok) and all(date_ok), f"{len(date_ok)} hits")
    response = retriever.search(SearchRequest(query=NONSENSE))
    check(
        "nonsense query abstains with a reason",
        not response.items and bool(response.empty_reason),
        response.empty_reason or "",
    )
    return checks


def run_all(checks: dict[str, tuple[bool, str]], emit: Callable[[str], None] = print) -> bool:
    for name, (passed, detail) in checks.items():
        emit(f"{'PASS' if passed else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    return all(passed for passed, _ in checks.values())
