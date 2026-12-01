"""Reproducible dataset snapshot: build once from raw scout records, load anywhere.

    # Build: raw JSONL -> M6i pipeline with the real embedder -> snapshot + manifest
    python -m services.kb.snapshot build --raw E:/ideaxis-artifacts/data/raw \
        --out E:/ideaxis-artifacts/data/snapshot --models E:/ideaxis-artifacts/models

    # Load into PostgreSQL (no re-embedding; refuses a different embedding model)
    IDEAXIS_KB_DATABASE_URL=postgresql+psycopg://... \
        python -m services.kb.snapshot load --snapshot E:/ideaxis-artifacts/data/snapshot

The snapshot holds short public metadata only (title, description, tags, public URL, dates,
popularity count, licence), keeps the source and URL of every record, and lives outside Git.
``manifest.json`` (counts, distribution, checksums) is small and is committed as evidence.
"""

import argparse
import base64
import gzip
import hashlib
import json
import os
import struct
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from services.kb.embedding import Embedder
from services.kb.ingest import Ingestor
from services.kb.store import CardRow, ChunkRow, KnowledgeStore, MemoryKnowledgeStore, SourceRow
from shared.schemas.kb import ScoutRecord

CARDS_FILE = "cards.jsonl.gz"


def encode_vector(vector: list[float]) -> str:
    return base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode()


def decode_vector(value: str) -> list[float]:
    raw = base64.b64decode(value)
    return list(struct.unpack(f"<{len(raw) // 4}f", raw))


def read_raw(directory: Path) -> tuple[list[ScoutRecord], dict[str, Any]]:
    records: list[ScoutRecord] = []
    files = {}
    invalid = 0
    for path in sorted(directory.glob("*.jsonl")):
        files[path.name] = sha256_file(path)
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                records.append(ScoutRecord.model_validate_json(line))
            except ValueError:
                invalid += 1
    return records, {"files": files, "unparseable_lines": invalid}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json_default(value: object) -> str:
    if isinstance(value, datetime | date):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def export(store: MemoryKnowledgeStore, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    keys_by_card: dict[str, list[str]] = {}
    for key, card_id in store.keys.items():
        keys_by_card.setdefault(card_id, []).append(key)
    sources_by_card: dict[str, list[SourceRow]] = {}
    for row in store.sources.values():
        sources_by_card.setdefault(row.card_id, []).append(row)
    chunks_by_card: dict[str, list[ChunkRow]] = {}
    for chunk in store.chunk_rows.values():
        chunks_by_card.setdefault(chunk.card_id, []).append(chunk)
    with gzip.open(out / CARDS_FILE, "wt", encoding="utf-8", compresslevel=9) as handle:
        for card_id in sorted(store.cards):
            entry = {
                "card": asdict(store.cards[card_id]),
                "keys": sorted(keys_by_card.get(card_id, [])),
                "sources": [
                    asdict(s)
                    for s in sorted(sources_by_card[card_id], key=lambda r: r.source_record_id)
                ],
                "chunks": [
                    {
                        "id": c.id,
                        "index": c.index,
                        "text": c.text,
                        "embedding": encode_vector(c.embedding),
                        "model": c.embedding_model,
                    }
                    for c in sorted(chunks_by_card.get(card_id, []), key=lambda r: r.index)
                ],
            }
            handle.write(json.dumps(entry, default=_json_default, sort_keys=True) + "\n")


def entries(snapshot: Path) -> Iterator[dict[str, Any]]:
    with gzip.open(snapshot / CARDS_FILE, "rt", encoding="utf-8") as handle:
        for line in handle:
            yield json.loads(line)


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def load_into(store: KnowledgeStore, snapshot: Path, expected_model: str | None = None) -> int:
    """Load a snapshot into any store. Verifies the checksum and the embedding model."""
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    if sha256_file(snapshot / CARDS_FILE) != manifest["snapshot_sha256"]:
        raise ValueError("snapshot checksum does not match its manifest")
    model, dimension = manifest["embedding_model"], manifest["embedding_dimension"]
    if expected_model and model != expected_model:
        raise ValueError(f"snapshot embedded with {model}, expected {expected_model}")
    current = store.embedding_meta()
    if current is not None and current != (model, dimension):
        raise ValueError(f"store holds {current[0]}; refusing to mix with {model}")
    if current is None:
        store.set_embedding_meta(model, dimension)
    count = 0
    for entry in entries(snapshot):
        c = entry["card"]
        card = CardRow(
            **{
                **c,
                "published_at": date.fromisoformat(c["published_at"])
                if c["published_at"]
                else None,
                "first_fetched": datetime.fromisoformat(c["first_fetched"]),
                "last_fetched": datetime.fromisoformat(c["last_fetched"]),
            }
        )
        sources = [
            SourceRow(
                **{
                    **s,
                    "published_at": _dt(s["published_at"]),
                    "fetched_at": datetime.fromisoformat(s["fetched_at"]),
                }
            )
            for s in entry["sources"]
        ]
        chunks = [
            ChunkRow(
                ch["id"],
                card.id,
                ch["index"],
                ch["text"],
                decode_vector(ch["embedding"]),
                ch["model"],
            )
            for ch in entry["chunks"]
        ]
        store.save_card(card, entry["keys"], sources, chunks)
        count += 1
    return count


class ReusingEmbedder:
    """Reuses vectors for identical chunk text from an earlier snapshot of the same model.

    Only exact text matches are reused, and only when the earlier snapshot was built with the
    same model version, so the result is identical to embedding everything again.
    """

    def __init__(
        self, embedder: Embedder, previous: Path | None, cache_file: Path | None = None
    ) -> None:
        self._embedder = embedder
        self.version = embedder.version
        self.dimension = embedder.dimension
        self.reused = 0
        self._cache: dict[str, list[float]] = {}
        # Vectors are appended to this file as they are computed, so a failure late in a long
        # build never discards finished embeddings. Keyed by model version and text hash.
        self._cache_file = cache_file
        self._by_hash: dict[str, list[float]] = {}
        if cache_file is not None and cache_file.exists():
            for line in cache_file.read_text(encoding="utf-8").splitlines():
                model, digest, vector = line.split("\t")
                if model == self.version:
                    self._by_hash[digest] = decode_vector(vector)
        if previous is not None and (previous / CARDS_FILE).exists():
            manifest = json.loads((previous / "manifest.json").read_text(encoding="utf-8"))
            if manifest["embedding_model"] == embedder.version:
                for entry in entries(previous):
                    for chunk in entry["chunks"]:
                        self._cache[chunk["text"]] = decode_vector(chunk["embedding"])

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        for text in texts:
            digest = hashlib.sha256(text.encode()).hexdigest()
            if text not in self._cache and digest in self._by_hash:
                self._cache[text] = self._by_hash[digest]
        missing = [t for t in dict.fromkeys(texts) if t not in self._cache]
        if missing:
            vectors = self._embedder.embed_documents(missing)
            for text, vector in zip(missing, vectors, strict=True):
                self._cache[text] = vector
            if self._cache_file is not None:
                with self._cache_file.open("a", encoding="utf-8") as handle:
                    for text, vector in zip(missing, vectors, strict=True):
                        digest = hashlib.sha256(text.encode()).hexdigest()
                        handle.write(f"{self.version}\t{digest}\t{encode_vector(vector)}\n")
        self.reused += len(texts) - len(missing)
        return [self._cache[t] for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embedder.embed_query(text)


def build(raw: Path, out: Path, embedder: Embedder) -> dict[str, Any]:
    records, raw_info = read_raw(raw)
    store = MemoryKnowledgeStore()
    report = Ingestor(store, embedder, embed_batch=32).ingest(records, "snapshot")
    export(store, out)
    raw_by_source = Counter(r.source for r in records)
    unique_records = len({r.source_record_id for r in records})
    by_source: Counter[str] = Counter()
    primary: Counter[str] = Counter()
    niches: Counter[str] = Counter()
    years: Counter[str] = Counter()
    multi = 0
    for card in store.cards.values():
        by_source.update(card.sources)
        primary[card.primary_source] += 1
        niches.update(card.niche_tags)
        years[str(card.published_at.year) if card.published_at else "unknown"] += 1
        multi += len(card.sources) > 1
    manifest = {
        "built_at": datetime.now(UTC).isoformat(),
        "raw": raw_info,
        "raw_records": len(records),
        "raw_by_source": dict(sorted(raw_by_source.items())),
        "unique_source_records": unique_records,
        "ingestion": report.model_dump(),
        "cards": len(store.cards),
        "cards_by_primary_source": dict(sorted(primary.items())),
        "cards_mentioning_source": dict(sorted(by_source.items())),
        "cards_on_multiple_platforms": multi,
        "chunks": len(store.chunk_rows),
        "niches": dict(niches.most_common()),
        "published_years": dict(sorted(years.items())),
        "coverage": store.coverage(30).model_dump(mode="json"),
        "embedding_model": embedder.version,
        "embedding_dimension": embedder.dimension,
        "snapshot_file": CARDS_FILE,
        "snapshot_sha256": sha256_file(out / CARDS_FILE),
        "snapshot_bytes": (out / CARDS_FILE).stat().st_size,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    b.add_argument("--raw", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--models", type=Path, required=True)
    b.add_argument("--threads", type=int, default=4)
    b.add_argument("--reuse", type=Path, help="earlier snapshot whose vectors may be reused")
    b.add_argument("--cache", type=Path, help="append-only vector cache file (outside Git)")
    load = sub.add_parser("load")
    load.add_argument("--snapshot", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "build":
        from services.kb.embedding import FastEmbedEmbedder

        embedder = ReusingEmbedder(
            FastEmbedEmbedder(args.models, threads=args.threads, batch_size=16),
            args.reuse,
            args.cache,
        )
        manifest = build(args.raw, args.out, embedder)
        summary = {k: manifest[k] for k in ("raw_records", "cards", "chunks")}
        print(json.dumps({**summary, "vectors_reused": embedder.reused}))
        return 0
    from services.kb.pg_store import PgKnowledgeStore

    url = os.environ.get("IDEAXIS_KB_DATABASE_URL")
    if not url:
        print("Set IDEAXIS_KB_DATABASE_URL", file=sys.stderr)
        return 2
    store = PgKnowledgeStore.from_url(url)
    try:
        print(f"loaded {load_into(store, args.snapshot)} cards")
    finally:
        store.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
