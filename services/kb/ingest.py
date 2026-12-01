"""M6i ingestion: normalized scout records -> deduplicated cards -> chunks -> vectors -> index.

Repeatable: a record already held is counted as a duplicate and only refreshes its fetch time;
a record about a project the base already knows attaches to that card as another source.
Card text is re-chunked and re-embedded only when its content hash changes.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from urllib.parse import urlsplit

from services.kb.cards import (
    SOURCE_HOSTS,
    card_body,
    card_id_for,
    chunk_text,
    classify_niches,
    content_hash,
    identity_keys,
    normalize_text,
    primary_key,
)
from services.kb.embedding import Embedder, check_compatible
from services.kb.store import CardRow, ChunkRow, KnowledgeStore, SourceRow
from shared.schemas.kb import IngestionReport, ScoutRecord

MAX_SUMMARIES = 5


def valid_record(record: ScoutRecord) -> bool:
    host = (urlsplit(str(record.url)).hostname or "").lower().removeprefix("www.")
    return host in SOURCE_HOSTS[record.source] and bool(normalize_text(record.title, 300))


@dataclass
class _Pending:
    card: CardRow
    keys: set[str]
    sources: list[SourceRow]
    existed: bool
    stored_hash: str | None


class Ingestor:
    def __init__(
        self,
        store: KnowledgeStore,
        embedder: Embedder,
        *,
        embed_batch: int = 64,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._batch = embed_batch
        self._now = now

    def ingest(self, records: Sequence[ScoutRecord], trigger: str = "scheduled") -> IngestionReport:
        started = self._now()
        meta = self._store.embedding_meta()
        check_compatible(meta[0] if meta else None, meta[1] if meta else None, self._embedder)
        if meta is None:
            self._store.set_embedding_meta(self._embedder.version, self._embedder.dimension)
        rejected = duplicates = sources_added = 0
        pending: dict[str, _Pending] = {}
        batch_keys: dict[str, str] = {}
        seen_ids: set[str] = set()
        ordered = sorted(records, key=lambda r: (r.source, r.source_record_id))
        for record in ordered:
            if not valid_record(record):
                rejected += 1
                continue
            if record.source_record_id in seen_ids or self._store.has_source(
                record.source_record_id
            ):
                duplicates += 1
                if record.source_record_id not in seen_ids:
                    self._store.touch_source(record.source_record_id, record.fetched_at)
                continue
            seen_ids.add(record.source_record_id)
            keys = identity_keys(record)
            card_id = next((batch_keys[k] for k in keys if k in batch_keys), None)
            card_id = card_id or self._store.find_card(keys)
            title = normalize_text(record.title, 300)
            summary = normalize_text(record.summary)
            source_row = SourceRow(
                source_record_id=record.source_record_id,
                card_id="",
                source=record.source,
                url=str(record.url),
                published_at=record.published_at,
                fetched_at=record.fetched_at,
                score=record.score,
                license=record.license,
            )
            published = record.published_at.date() if record.published_at else None
            if card_id is not None:
                duplicates += 1
                sources_added += 1
                item = pending.get(card_id)
                if item is None:
                    stored = self._store.get_card(card_id)
                    assert stored is not None
                    item = _Pending(stored, set(), [], True, stored.content_hash)
                    pending[card_id] = item
                card = item.card
                if summary and summary not in card.summaries:
                    card.summaries = (card.summaries + [summary])[:MAX_SUMMARIES]
                card.tags = sorted(set(card.tags) | set(record.tags))
                card.sources = sorted(set(card.sources) | {record.source})
                if published and (card.published_at is None or published < card.published_at):
                    card.published_at = published
                card.last_fetched = max(card.last_fetched, record.fetched_at)
            else:
                card_id = card_id_for(primary_key(record, keys))
                project = record.project_url
                card = CardRow(
                    id=card_id,
                    name=title,
                    summaries=[summary] if summary else [],
                    tags=sorted(set(record.tags)),
                    niche_tags=[],
                    sources=[record.source],
                    primary_source=record.source,
                    primary_url=str(record.url),
                    project_url=str(project) if project else None,
                    published_at=published,
                    first_fetched=record.fetched_at,
                    last_fetched=record.fetched_at,
                    content_hash="",
                )
                item = _Pending(card, set(), [], False, None)
                pending[card_id] = item
            item.keys.update(keys)
            item.sources.append(replace(source_row, card_id=card_id))
            for key in keys:
                batch_keys.setdefault(key, card_id)

        to_embed: list[tuple[_Pending, list[ChunkRow]]] = []
        for item in pending.values():
            card = item.card
            body = card_body(card.name, card.summaries, card.tags)
            card.niche_tags = classify_niches(card.name, " ".join(card.summaries), card.tags)
            card.content_hash = content_hash(body)
            if card.content_hash == item.stored_hash:
                continue
            rows = [
                ChunkRow(f"{card.id}#c{c.index}", card.id, c.index, c.text, [], "")
                for c in chunk_text(body)
            ]
            to_embed.append((item, rows))
        flat = [row for _, rows in to_embed for row in rows]
        for start in range(0, len(flat), self._batch):
            window = flat[start : start + self._batch]
            vectors = self._embedder.embed_documents([row.text for row in window])
            for row, vector in zip(window, vectors, strict=True):
                if len(vector) != self._embedder.dimension:
                    raise ValueError("embedding dimension does not match the embedder")
                row.embedding = vector
                row.embedding_model = self._embedder.version
        changed = {id(item): rows for item, rows in to_embed}
        for item in pending.values():
            self._store.save_card(item.card, item.keys, item.sources, changed.get(id(item)))

        report = IngestionReport(
            run_id=f"ing_{uuid.uuid4().hex[:16]}",
            received=len(records),
            rejected=rejected,
            duplicates=duplicates,
            cards_added=sum(1 for p in pending.values() if not p.existed),
            cards_updated=sum(1 for p in pending.values() if p.existed),
            sources_added=sources_added,
            chunks_written=len(flat),
            embedding_model=self._embedder.version,
        )
        self._store.record_run(report, trigger, started)
        return report
