"""Verify the stored dataset: ids, dedupe, citations, filters and abstention.

python -m scripts.kb_verify           # uses the snapshot in memory, no database needed
"""

import sys
from collections import Counter

from services.kb.local import open_knowledge_base
from services.kb.store import MemoryKnowledgeStore
from services.kb.verify import run_all, verify


def main() -> int:
    retriever, store, backend = open_knowledge_base()
    if not isinstance(store, MemoryKnowledgeStore):
        print(
            "kb_verify checks the in-memory snapshot; unset IDEAXIS_KB_DATABASE_URL",
            file=sys.stderr,
        )
        return 2
    print(f"# backend: {backend}")
    coverage = store.coverage(30)
    print(f"# cards={coverage.cards} chunks={coverage.chunks} by source={coverage.cards_by_source}")
    print(f"# niches={dict(Counter(n for c in store.cards.values() for n in c.niche_tags))}")
    return 0 if run_all(verify(store, retriever)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
