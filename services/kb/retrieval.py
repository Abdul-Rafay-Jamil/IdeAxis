"""M6 retrieval: keyword, semantic, hybrid (reciprocal rank fusion) and hybrid with reranking.

Stage 1 retrieves candidates independently from the full-text index and the vector index.
Stage 2 fuses the two rankings with reciprocal rank fusion (RRF), which needs no score scaling.
Stage 3 (``hybrid_rerank``) re-scores the fused shortlist with features neither index uses on
its own: exact cosine to the query, query-term coverage of the chunk and of the card title.
A relevance floor turns "nothing relevant" into an explicit empty result instead of noise.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from services.kb.embedding import Embedder, EmbeddingMismatch, cosine
from services.kb.store import ChunkView, KnowledgeStore, Ranked, stems
from shared.schemas.kb import SearchHit, SearchRequest, SearchResponse

QUOTE_CHARS = 500


@dataclass(frozen=True)
class RetrievalConfig:
    pool: int = 50  # candidates taken from each index
    rrf_k: int = 60  # standard RRF constant
    rerank_depth: int = 30  # fused candidates the reranker re-scores
    # Calibrated on development queries (not the benchmark) with BGE base: off-topic top hits
    # scored 0.45-0.58, on-topic 0.66+, conversational on-topic phrasing about 0.56.
    min_similarity: float = 0.55
    # A keyword match rescues a result below the floor only if it covers this share of the
    # query's content words and its cosine is within ``keyword_margin`` of the floor.
    keyword_coverage: float = 0.5
    keyword_margin: float = 0.1
    w_cosine: float = 0.6
    w_coverage: float = 0.2
    w_title: float = 0.1
    w_fusion: float = 0.1


def rrf(rankings: Sequence[Ranked], k: int) -> Ranked:
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, (chunk_id, _) in enumerate(ranking, start=1):
            fused[chunk_id] = fused.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return sorted(fused.items(), key=lambda item: (-item[1], item[0]))


class Retriever:
    def __init__(
        self,
        store: KnowledgeStore,
        embedder: Embedder,
        config: RetrievalConfig | None = None,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._config = config or RetrievalConfig()
        self._now = now

    def check_model(self) -> None:
        meta = self._store.embedding_meta()
        if meta is not None and meta != (self._embedder.version, self._embedder.dimension):
            raise EmbeddingMismatch(f"index uses {meta[0]}, service uses {self._embedder.version}")

    def search(self, request: SearchRequest) -> SearchResponse:
        self.check_model()
        cfg = self._config
        mode, filters = request.mode, request.filters
        keyword: Ranked = []
        semantic: Ranked = []
        vector = None
        if mode != "semantic":
            keyword = self._store.keyword_search(request.query, filters, cfg.pool)
        if mode != "keyword":
            vector = self._embedder.embed_query(request.query)
            semantic = self._store.semantic_search(vector, filters, cfg.pool)
        if mode == "keyword":
            ranked = keyword
        elif mode == "semantic":
            ranked = semantic
        else:
            ranked = rrf([keyword, semantic], cfg.rrf_k)
        if mode == "hybrid_rerank":
            ranked = ranked[: cfg.rerank_depth]
        views = {v.chunk.id: v for v in self._store.chunks([cid for cid, _ in ranked])}
        query_terms = set(stems(request.query))
        keyword_ids = {cid for cid, _ in keyword}
        signals: dict[str, dict[str, float]] = {}
        for chunk_id, base in ranked:
            view = views.get(chunk_id)
            if view is None:
                continue
            signal = {"stage_score": round(base, 6)}
            if vector is not None:
                signal["cosine"] = round(cosine(vector, view.chunk.embedding), 4)
            signal["coverage"] = _overlap(query_terms, view.chunk.text)
            signal["title"] = _overlap(query_terms, view.card.name)
            signal["keyword_match"] = 1.0 if chunk_id in keyword_ids else 0.0
            signals[chunk_id] = signal
        if mode == "hybrid_rerank":
            top = max((s for _, s in ranked), default=1.0) or 1.0
            # BGE cosines sit in a narrow band, so scale them within the shortlist; otherwise
            # term coverage (0-1) would dominate the weighted sum.
            cosines = [signals[c]["cosine"] for c, _ in ranked if c in signals]
            low, high = (min(cosines), max(cosines)) if cosines else (0.0, 1.0)
            spread = (high - low) or 1.0
            for chunk_id, base in ranked:
                if chunk_id in signals:
                    s = signals[chunk_id]
                    s["rerank"] = round(
                        cfg.w_cosine * (s.get("cosine", low) - low) / spread
                        + cfg.w_coverage * s["coverage"]
                        + cfg.w_title * s["title"]
                        + cfg.w_fusion * base / top,
                        6,
                    )
            ranked = sorted(
                ((cid, signals[cid]["rerank"]) for cid, _ in ranked if cid in signals),
                key=lambda item: (-item[1], item[0]),
            )
        hits: list[SearchHit] = []
        seen_cards: set[str] = set()
        floor_dropped = 0
        for chunk_id, score in ranked:
            view = views.get(chunk_id)
            if view is None or view.card.id in seen_cards:
                continue
            signal = signals[chunk_id]
            if (
                mode != "keyword"
                and signal.get("cosine", 1.0) < cfg.min_similarity
                and not (
                    signal["keyword_match"]
                    and signal["coverage"] >= cfg.keyword_coverage
                    and signal.get("cosine", 1.0) >= cfg.min_similarity - cfg.keyword_margin
                )
            ):
                floor_dropped += 1
                continue
            seen_cards.add(view.card.id)
            hits.append(to_hit(view, score, signal))
            if len(hits) == request.limit:
                break
        empty_reason = None
        if not hits:
            if not ranked:
                empty_reason = "no cards match the query and filters"
            else:
                empty_reason = f"{floor_dropped} candidate(s) fell below the relevance floor"
        return SearchResponse(
            query=request.query,
            mode=mode,
            filters=filters,
            retrieved_at=self._now(),
            embedding_model=self._embedder.version,
            items=hits,
            sources_in_results=len({hit.source for hit in hits}),
            empty_reason=empty_reason,
        )


def _overlap(query_terms: set[str], text: str) -> float:
    if not query_terms:
        return 0.0
    return round(len(query_terms & set(stems(text))) / len(query_terms), 4)


def to_hit(view: ChunkView, score: float, signal: dict[str, float]) -> SearchHit:
    card = view.card
    quote = view.chunk.text
    if len(quote) > QUOTE_CHARS:
        quote = quote[: QUOTE_CHARS - 1].rsplit(" ", 1)[0] + "…"
    return SearchHit(
        evidence_id=view.chunk.id,
        card_id=card.id,
        title=card.name,
        quote=quote,
        source=card.primary_source,
        url=card.primary_url,  # type: ignore[arg-type]
        project_url=card.project_url,  # type: ignore[arg-type]
        other_sources=[s for s in card.sources if s != card.primary_source],
        niche_tags=card.niche_tags,
        published_at=card.published_at,
        fetched_at=card.last_fetched.date(),
        score=round(score, 6),
        signals=signal,
    )
