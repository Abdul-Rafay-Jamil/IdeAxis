"""Where M7 reads cards from: a port, an in-memory source and the M6 snapshot reader."""

import gzip
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class CardView:
    card_id: str
    evidence_id: str  # "<card>#c0": the first chunk, a real M6 citation id
    name: str
    summary: str
    tags: tuple[str, ...]
    taxonomy: tuple[str, ...]  # the provisional M6 niche tags, used only as naming hints
    platforms: tuple[str, ...]
    mentions: tuple[date, ...]  # one date per dated source record


class CardSource(Protocol):
    snapshot_id: str

    def cards(self) -> Iterable[CardView]: ...


class MemoryCardSource:
    def __init__(self, cards: Iterable[CardView], snapshot_id: str = "memory") -> None:
        self._cards = list(cards)
        self.snapshot_id = snapshot_id

    def cards(self) -> Iterable[CardView]:
        return self._cards


class SnapshotCardSource:
    """Reads the M6 snapshot file (``cards.jsonl.gz``) without loading any embeddings."""

    def __init__(self, directory: Path) -> None:
        self._file = directory / "cards.jsonl.gz"
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        self.snapshot_id = f"snapshot:{str(manifest['snapshot_sha256'])[:12]}"

    def cards(self) -> Iterable[CardView]:
        with gzip.open(self._file, "rt", encoding="utf-8") as handle:
            for line in handle:
                entry = json.loads(line)
                card, chunks = entry["card"], entry["chunks"]
                if not chunks:
                    continue  # nothing citable
                dates = [s.get("published_at") for s in entry["sources"]]
                if not any(dates) and card.get("published_at"):
                    dates = [card["published_at"]]
                yield CardView(
                    card_id=card["id"],
                    evidence_id=chunks[0]["id"],
                    name=card["name"],
                    summary=" ".join(card["summaries"]),
                    tags=tuple(card["tags"]),
                    taxonomy=tuple(card["niche_tags"]),
                    platforms=tuple(sorted({str(s) for s in card["sources"]})),
                    mentions=tuple(date.fromisoformat(str(d)[:10]) for d in dates if d),
                )
