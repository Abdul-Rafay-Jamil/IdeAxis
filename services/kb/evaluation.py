"""Retrieval evaluation over the human-authored benchmark (eval/retrieval/queries.human.yaml).

Judgments are graded per card: 2 clearly relevant, 1 partly relevant, 0 not relevant; cards a
reviewer did not grade count as 0. Metrics per mode:

* Recall@k: share of a query's relevant cards (grade >= 1) found in the top k.
* MRR: 1 / rank of the first relevant card (0 when none is found), averaged.
* nDCG@k: graded gain discounted by rank, normalised by the ideal ordering.
* Abstention accuracy: for queries expected to be empty, share answered with no results.
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shared.schemas.kb import RetrievalMode, SearchFilters, SearchRequest, SearchResponse

MODES: tuple[RetrievalMode, ...] = ("keyword", "semantic", "hybrid", "hybrid_rerank")


@dataclass
class BenchmarkQuery:
    id: str
    author: str
    type: str
    query: str
    filters: SearchFilters
    expect_empty: bool
    judgments: dict[str, int] = field(default_factory=dict)  # card id -> grade


def load_benchmark(path: Path) -> list[BenchmarkQuery]:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    queries = []
    for item in data.get("queries") or []:
        text = str(item.get("query") or "").strip()
        if not text:
            continue  # unfilled template rows
        judgments = {str(k).split("#")[0]: int(v) for k, v in (item.get("judgments") or {}).items()}
        queries.append(
            BenchmarkQuery(
                id=str(item["id"]),
                author=str(item.get("author") or ""),
                type=str(item.get("type") or ""),
                query=text,
                filters=SearchFilters.model_validate(item.get("filters") or {}),
                expect_empty=bool(item.get("expect_empty")),
                judgments=judgments,
            )
        )
    return queries


def queries_fingerprint(queries: Sequence[BenchmarkQuery]) -> str:
    """SHA-256 over the frozen parts of every query (never the judgments)."""
    import hashlib
    import json

    frozen = [
        [
            q.id,
            q.author,
            q.query,
            q.filters.model_dump(mode="json", exclude_defaults=True),
            q.expect_empty,
        ]
        for q in sorted(queries, key=lambda q: q.id)
    ]
    return hashlib.sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest()


def frozen_fingerprint(freeze_file: Path) -> str | None:
    """The fingerprint recorded in FREEZE.md, or None when the file is absent."""
    if not freeze_file.exists():
        return None
    for line in freeze_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("fingerprint:"):
            return line.split(":", 1)[1].strip().strip("`")
    return None


def recall_at(ranked: Sequence[str], grades: dict[str, int], k: int) -> float | None:
    relevant = {card for card, grade in grades.items() if grade >= 1}
    if not relevant:
        return None
    return len(relevant & set(ranked[:k])) / len(relevant)


def reciprocal_rank(ranked: Sequence[str], grades: dict[str, int]) -> float:
    for rank, card in enumerate(ranked, start=1):
        if grades.get(card, 0) >= 1:
            return 1.0 / rank
    return 0.0


def ndcg_at(ranked: Sequence[str], grades: dict[str, int], k: int) -> float | None:
    ideal = sorted((g for g in grades.values() if g > 0), reverse=True)[:k]
    if not ideal:
        return None
    dcg = sum(
        (2 ** grades.get(card, 0) - 1) / math.log2(i + 2) for i, card in enumerate(ranked[:k])
    )
    idcg = sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(ideal))
    return float(dcg / idcg)


def _mean(values: Sequence[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return round(sum(present) / len(present), 4) if present else None


def evaluate(
    queries: Sequence[BenchmarkQuery],
    search: Callable[[SearchRequest], SearchResponse],
    k: int = 5,
    modes: Sequence[RetrievalMode] = MODES,
) -> dict[str, Any]:
    judged = [q for q in queries if q.judgments and not q.expect_empty]
    empty = [q for q in queries if q.expect_empty]
    results: dict[str, Any] = {"k": k, "judged_queries": len(judged), "empty_queries": len(empty)}
    for mode in modes:
        recalls, rrs, ndcgs, per_query = [], [], [], {}
        for q in judged:
            response = search(SearchRequest(query=q.query, filters=q.filters, limit=10, mode=mode))
            ranked = [hit.card_id for hit in response.items]
            recalls.append(recall_at(ranked, q.judgments, k))
            rrs.append(reciprocal_rank(ranked, q.judgments))
            ndcgs.append(ndcg_at(ranked, q.judgments, k))
            per_query[q.id] = ranked[:k]
        abstained = [
            not search(SearchRequest(query=q.query, filters=q.filters, limit=10, mode=mode)).items
            for q in empty
        ]
        results[mode] = {
            f"recall@{k}": _mean(recalls),
            "mrr": _mean(rrs),
            f"ndcg@{k}": _mean(ndcgs),
            "abstention_accuracy": _mean([1.0 if a else 0.0 for a in abstained]),
            "top_k": per_query,
        }
    return results


def check_freeze(queries: Sequence[BenchmarkQuery], freeze_file: Path) -> None:
    """Exit with a clear message if the queries changed after they were frozen."""
    expected = frozen_fingerprint(freeze_file)
    if expected is not None and expected != queries_fingerprint(queries):
        raise SystemExit(
            "queries.human.yaml no longer matches the frozen fingerprint in FREEZE.md. "
            "Revert the edit, or re-freeze deliberately and record why."
        )
