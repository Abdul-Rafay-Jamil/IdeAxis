"""Retrieval evaluation over the human-authored benchmark (eval/retrieval/queries.human.yaml).

Judgments are graded per card: 2 clearly relevant, 1 partly relevant, 0 not relevant; cards a
reviewer did not grade count as 0. Metrics per mode:

* Recall@k: share of a query's relevant cards (grade >= 1) found in the top k.
* MRR: 1 / rank of the first relevant card (0 when none is found), averaged.
* nDCG@k: graded gain discounted by rank, normalised by the ideal ordering.
* Abstention accuracy: for queries expected to be empty, share answered with no results.
"""

import hashlib
import json
import math
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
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


def judgment_fingerprint(queries: Sequence[BenchmarkQuery]) -> str:
    """Preserve the separate identities of frozen query wording and pool judgments."""
    rows = [(q.id, q.judgments) for q in sorted(queries, key=lambda query: query.id)]
    return hashlib.sha256(
        json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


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


def _filter_violations(query: BenchmarkQuery, response: SearchResponse) -> int:
    """Hits that break the query's source or date filter. Must be 0 in a correct system."""
    wanted = set(query.filters.sources)
    bad = 0
    for hit in response.items:
        if wanted and not wanted & ({hit.source} | set(hit.other_sources)):
            bad += 1
        elif query.filters.published_after and (
            hit.published_at is None or hit.published_at < query.filters.published_after
        ):
            bad += 1
        elif query.filters.published_before and (
            hit.published_at is None or hit.published_at > query.filters.published_before
        ):
            bad += 1
    return bad


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(fraction * len(ordered)))], 1)


def evaluate(
    queries: Sequence[BenchmarkQuery],
    search: Callable[[SearchRequest], SearchResponse],
    k: int = 5,
    modes: Sequence[RetrievalMode] = MODES,
) -> dict[str, Any]:
    """Run every mode over the benchmark. Metrics average over judged queries that have at
    least one relevant card; expected-empty queries are reported separately as abstention."""
    judged = [q for q in queries if q.judgments and not q.expect_empty]
    empty = [q for q in queries if q.expect_empty]
    results: dict[str, Any] = {"k": k, "judged_queries": len(judged), "empty_queries": len(empty)}
    for mode in modes:
        recalls, rrs, ndcgs, per_query, top = [], [], [], {}, {}
        latencies: list[float] = []
        violations = 0

        def timed(
            q: BenchmarkQuery, mode: RetrievalMode = mode, sink: list[float] = latencies
        ) -> SearchResponse:
            started = perf_counter()
            response = search(SearchRequest(query=q.query, filters=q.filters, limit=10, mode=mode))
            sink.append((perf_counter() - started) * 1000)
            return response

        for q in judged:
            response = timed(q)
            violations += _filter_violations(q, response)
            ranked = [hit.card_id for hit in response.items]
            recall, rr, ndcg = (
                recall_at(ranked, q.judgments, k),
                reciprocal_rank(ranked, q.judgments),
                ndcg_at(ranked, q.judgments, k),
            )
            recalls.append(recall)
            rrs.append(rr)
            ndcgs.append(ndcg)
            relevant = sum(1 for g in q.judgments.values() if g > 0)
            per_query[q.id] = {
                f"recall@{k}": None if recall is None else round(recall, 4),
                "mrr": round(rr, 4),
                f"ndcg@{k}": None if ndcg is None else round(ndcg, 4),
                "relevant_cards": relevant,
                "returned": len(ranked),
            }
            top[q.id] = ranked[:k]
        empties = {}
        for q in empty:
            response = timed(q)
            violations += _filter_violations(q, response)
            relevant_returned = sum(1 for h in response.items if q.judgments.get(h.card_id, 0) > 0)
            empties[q.id] = {
                "returned": len(response.items),
                "relevant_returned": relevant_returned,
            }
        results[mode] = {
            "covered_queries": sum(bool(entry["returned"]) for entry in per_query.values()),
            "ranking_samples": sum(bool(entry["relevant_cards"]) for entry in per_query.values()),
            f"recall@{k}": _mean(recalls),
            "mrr": _mean(rrs),
            f"ndcg@{k}": _mean(ndcgs),
            "abstention_accuracy": _mean(
                [1.0 if not e["returned"] else 0.0 for e in empties.values()]
            ),
            "per_query": per_query,
            "expected_empty": empties,
            "filter_violations": violations,
            "latency_ms": {
                "median": round(statistics.median(latencies), 1),
                "p95": _percentile(latencies, 0.95),
                "searches": len(latencies),
            },
            "top_k": top,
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
