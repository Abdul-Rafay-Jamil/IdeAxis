"""Search the knowledge base from the command line (demo and manual relevance checks).

python -m scripts.kb_search "flashcards for exam revision"
python -m scripts.kb_search "budget tracker" --mode keyword --source github --after 2025-01-01
python -m scripts.kb_search --coverage
"""

import argparse
import json
from datetime import date

from services.kb.local import open_knowledge_base
from shared.schemas.kb import SOURCES, SearchFilters, SearchRequest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?")
    parser.add_argument(
        "--mode",
        choices=["keyword", "semantic", "hybrid", "hybrid_rerank"],
        default="hybrid_rerank",
    )
    parser.add_argument("--source", action="append", choices=SOURCES, default=[])
    parser.add_argument("--niche", action="append", default=[])
    parser.add_argument("--after", type=date.fromisoformat)
    parser.add_argument("--before", type=date.fromisoformat)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--coverage", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    retriever, store, backend = open_knowledge_base()
    print(f"# backend: {backend}")
    if args.coverage or not args.query:
        print(store.coverage(30).model_dump_json(indent=2))
        return
    filters = SearchFilters(
        sources=args.source,
        niches=args.niche,
        published_after=args.after,
        published_before=args.before,
    )
    response = retriever.search(
        SearchRequest(query=args.query, filters=filters, limit=args.limit, mode=args.mode)
    )
    if args.json:
        print(response.model_dump_json(indent=2))
        return
    print(f"# mode={response.mode} model={response.embedding_model} hits={len(response.items)}")
    if response.empty_reason:
        print(f"# empty: {response.empty_reason}")
    for rank, hit in enumerate(response.items, start=1):
        print(f"{rank}. [{hit.evidence_id}] {hit.title} ({hit.source}, {hit.published_at})")
        print(f"   {hit.url}")
        print(f"   {hit.quote[:160]}")
        print(f"   signals={json.dumps(hit.signals)}")


if __name__ == "__main__":
    main()
