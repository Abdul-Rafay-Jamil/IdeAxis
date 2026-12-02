"""Pool candidate cards for human relevance grading (blind to the retrieval mode).

For each frozen human query, the top results of all four retrieval modes are merged, so a card
found by several modes appears once. The order is shuffled deterministically and the mode that
found each card is not shown. Grades are left empty.

    python -m scripts.eval_candidates

Writes (in eval/retrieval/):
    candidates-rafay.csv, candidates-momin.csv   editable grading sheets, one per author
    candidates.md                                the same candidates as a readable list
"""

import argparse
import csv
import hashlib
from pathlib import Path

from services.kb.evaluation import MODES, check_freeze, load_benchmark
from services.kb.local import open_knowledge_base
from shared.schemas.kb import SearchHit, SearchRequest

ROOT = Path(__file__).resolve().parents[1]
COLUMNS = [
    "query_id", "query", "filters", "card_id", "title", "source", "published", "url",
    "text", "grade", "notes",
]  # fmt: skip
TEXT_CHARS = 500


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=Path, default=ROOT / "eval/retrieval/queries.human.yaml")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "eval/retrieval")
    parser.add_argument("--depth", type=int, default=8)
    args = parser.parse_args()
    queries = load_benchmark(args.queries)
    check_freeze(queries, args.queries.with_name("FREEZE.md"))
    if not queries:
        raise SystemExit("No queries found in queries.human.yaml.")
    retriever, _, backend = open_knowledge_base()
    lines = [
        "# Candidate cards for human relevance grading",
        "",
        f"Backend: {backend}. Pooled from all four retrieval modes, de-duplicated per query,",
        "shuffled, modes hidden, grades empty. Grade in the CSV sheets, not in this file.",
        "Scale: 0 = irrelevant, 1 = partially relevant, 2 = highly relevant.",
        "",
    ]
    rows_by_author: dict[str, list[dict[str, str]]] = {}
    for q in queries:
        pool: dict[str, SearchHit] = {}
        for mode in MODES:
            response = retriever.search(
                SearchRequest(query=q.query, filters=q.filters, limit=args.depth, mode=mode)
            )
            for hit in response.items:
                pool.setdefault(hit.card_id, hit)
        order = sorted(pool, key=lambda c: hashlib.sha256(f"{q.id}{c}".encode()).hexdigest())
        filters = q.filters.model_dump_json(exclude_defaults=True)
        note = " (expected empty: grade 0 unless something is genuinely relevant)"
        lines += [
            f"## {q.id} · {q.author}: {q.query}",
            "",
            f"Filters: `{filters}`" if filters != "{}" else "Filters: none",
            f"{len(order)} candidate(s){note if q.expect_empty else ''}",
            "",
        ]
        for card_id in order:
            hit = pool[card_id]
            text = " ".join(hit.quote.split())[:TEXT_CHARS]
            rows_by_author.setdefault(q.author, []).append(
                {
                    "query_id": q.id,
                    "query": q.query,
                    "filters": "" if filters == "{}" else filters,
                    "card_id": card_id,
                    "title": hit.title,
                    "source": hit.source,
                    "published": str(hit.published_at or ""),
                    "url": str(hit.url),
                    "text": text,
                    "grade": "",
                    "notes": "",
                }
            )
            lines.append(
                f"- `{card_id}` **{hit.title}** ({hit.source}, {hit.published_at}) <{hit.url}>"
            )
            lines.append(f"  {text}")
        lines.append("")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for author, rows in rows_by_author.items():
        path = args.out_dir / f"candidates-{author}.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as handle:  # BOM: Excel reads UTF-8
            writer = csv.DictWriter(handle, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        print(f"wrote {path.name}: {len(rows)} candidates")
    (args.out_dir / "candidates.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote candidates.md for {len(queries)} queries")


if __name__ == "__main__":
    main()
