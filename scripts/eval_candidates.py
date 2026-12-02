"""Pool candidate cards for human relevance judgments (blind to the retrieval mode).

For each human-written query, the top results of all four modes are merged, de-duplicated and
shuffled deterministically, so a reviewer cannot tell which mode found which card.

    python -m scripts.eval_candidates            # writes eval/retrieval/candidates.md
"""

import argparse
import hashlib
from pathlib import Path

from services.kb.evaluation import MODES, check_freeze, load_benchmark
from services.kb.local import open_knowledge_base
from shared.schemas.kb import SearchHit, SearchRequest

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=Path, default=ROOT / "eval/retrieval/queries.human.yaml")
    parser.add_argument("--out", type=Path, default=ROOT / "eval/retrieval/candidates.md")
    parser.add_argument("--depth", type=int, default=8)
    args = parser.parse_args()
    queries = load_benchmark(args.queries)
    check_freeze(queries, args.queries.with_name("FREEZE.md"))
    if not queries:
        raise SystemExit("No filled-in queries yet. Write them in queries.human.yaml first.")
    retriever, _, backend = open_knowledge_base()
    lines = [
        "# Candidate cards for human relevance review",
        "",
        f"Backend: {backend}. Pooled from all retrieval modes, order shuffled, modes hidden.",
        "Open each link, then record a grade per card id under `judgments` in",
        "`queries.human.yaml`: 2 = clearly relevant, 1 = partly relevant, 0 = not relevant.",
        "",
    ]
    for q in queries:
        pool: dict[str, SearchHit] = {}
        for mode in MODES:
            response = retriever.search(
                SearchRequest(query=q.query, filters=q.filters, limit=args.depth, mode=mode)
            )
            for hit in response.items:
                pool.setdefault(hit.card_id, hit)
        order = sorted(pool, key=lambda c: hashlib.sha256(f"{q.id}{c}".encode()).hexdigest())
        lines += [f"## {q.id} ({q.author}, {q.type}): {q.query}", ""]
        if q.filters.model_dump(exclude_defaults=True):
            lines += [f"Filters: `{q.filters.model_dump_json(exclude_defaults=True)}`", ""]
        if not order:
            lines += ["_No candidates returned by any mode._", ""]
        for card_id in order:
            hit = pool[card_id]
            quote = hit.quote.replace("\n", " ")[:220]
            lines.append(
                f"- `{card_id}` **{hit.title}** ({hit.source}, {hit.published_at}) <{hit.url}>  \n"
                f"  {quote}"
            )
        lines.append("")
    args.out.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {args.out} for {len(queries)} queries")


if __name__ == "__main__":
    main()
