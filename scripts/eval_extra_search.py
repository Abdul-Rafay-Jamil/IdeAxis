"""Run the prepared extra searches and list cards that are not yet in the candidate sheets.

    python -m scripts.eval_extra_search

For every frozen query this runs the keyword, semantic and hybrid searches from EXTRA_SEARCH.md
(20 results each, filters applied) through the same retriever as ``scripts.kb_search``. Cards
that no candidate sheet already contains for that query are written, ungraded, to
``extra-candidates.csv`` and ``extra-candidates.md`` for human review, strongest first. Each
executed search is logged in ``extra-searches.csv``. The human rewording searches are not
automated and are never logged here. Nothing is graded and thresholds are untouched.
"""

import argparse
import csv
from datetime import UTC, datetime
from pathlib import Path

from services.kb.evaluation import check_freeze, load_benchmark
from services.kb.local import open_knowledge_base
from shared.schemas.kb import RetrievalMode, SearchHit, SearchRequest

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "eval/retrieval"
MODES: tuple[RetrievalMode, ...] = ("keyword", "semantic", "hybrid")
LIMIT = 20
TEXT_CHARS = 500
LOG_COLUMNS = ["query_id", "searcher", "date", "commands_run", "new_relevant_cards", "notes"]
CANDIDATE_COLUMNS = [
    "query_id", "query", "filters", "card_id", "title", "source", "published", "url", "text",
    "searches_found_in", "best_rank", "grade", "notes",
]  # fmt: skip
SEARCHER = "automated (scripts.eval_extra_search)"


def sheet_cards() -> set[tuple[str, str]]:
    known: set[tuple[str, str]] = set()
    for sheet in sorted(DIR.glob("candidates-*.csv")):
        with sheet.open(encoding="utf-8-sig", newline="") as handle:
            known |= {(r["query_id"], r["card_id"]) for r in csv.DictReader(handle)}
    return known


def command_for(query: str, mode: str, flags: str) -> str:
    text = query.replace('"', "'")
    return f'python -m scripts.kb_search "{text}" --mode {mode} --limit {LIMIT}{flags}'


REVIEW_MIN_SEARCHES = 2
REVIEW_MIN_PER_QUERY = 3


def review_sheet() -> int:
    """Concise sheet from the existing extra candidates. Runs no searches, grades nothing.

    Keeps, per query, every card found by at least two of the three searches plus the three
    best-ranked cards. This reflects retrieval agreement only, not relevance.
    """
    source = DIR / "extra-candidates.csv"
    with source.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    kept: list[dict[str, str]] = []
    for query_id in dict.fromkeys(r["query_id"] for r in rows):
        group = [r for r in rows if r["query_id"] == query_id]
        ranked = sorted(group, key=lambda r: (int(r["best_rank"]), -int(r["searches_found_in"])))
        keep = {r["card_id"] for r in group if int(r["searches_found_in"]) >= REVIEW_MIN_SEARCHES}
        keep |= {r["card_id"] for r in ranked[:REVIEW_MIN_PER_QUERY]}
        kept += [r for r in group if r["card_id"] in keep]
    with (DIR / "extra-review.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CANDIDATE_COLUMNS, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(kept)
    print(f"wrote extra-review.csv: {len(kept)} of {len(rows)} extra candidates, ungraded")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="overwrite an existing automated log")
    parser.add_argument(
        "--review-sheet", action="store_true", help="build extra-review.csv from existing results"
    )
    args = parser.parse_args()
    if args.review_sheet:
        return review_sheet()
    log_path = DIR / "extra-searches.csv"
    if (
        log_path.exists()
        and SEARCHER in log_path.read_text(encoding="utf-8-sig")
        and not args.force
    ):
        print("extra-searches.csv already records an automated run; use --force to redo it")
        return 1
    queries = load_benchmark(DIR / "queries.human.yaml")
    check_freeze(queries, DIR / "FREEZE.md")
    retriever, _, backend = open_knowledge_base()
    known = sheet_cards()
    started = datetime.now(UTC)
    log_rows: list[dict[str, str]] = []
    candidate_rows: list[dict[str, str]] = []
    md = [
        "# Possibly missing candidate cards (ungraded)",
        "",
        f"Backend: {backend}. Generated {started:%Y-%m-%d %H:%M} UTC by",
        "`python -m scripts.eval_extra_search`. For each query, cards returned by the deeper",
        "keyword, semantic or hybrid searches (20 results each) that are **not** in anyone's",
        "candidate sheet. Nothing here has a relevance grade. Review each card and, only if you",
        "judge it relevant, copy it into your own sheet with your own grade. The order is",
        "strongest",
        "evidence first (found by more searches, higher rank), which says nothing about relevance.",
        "",
    ]
    for q in queries:
        flags = ""
        for source in q.filters.sources:
            flags += f" --source {source}"
        if q.filters.published_after:
            flags += f" --after {q.filters.published_after}"
        if q.filters.published_before:
            flags += f" --before {q.filters.published_before}"
        found: dict[str, tuple[SearchHit, list[int]]] = {}
        for mode in MODES:
            response = retriever.search(
                SearchRequest(query=q.query, filters=q.filters, limit=LIMIT, mode=mode)
            )
            new = 0
            for rank, hit in enumerate(response.items, start=1):
                if (q.id, hit.card_id) not in known:
                    new += 1
                    found.setdefault(hit.card_id, (hit, []))[1].append(rank)
            log_rows.append(
                {
                    "query_id": q.id,
                    "searcher": SEARCHER,
                    "date": started.strftime("%Y-%m-%d"),
                    "commands_run": command_for(q.query, mode, flags),
                    "new_relevant_cards": "",
                    "notes": f"{len(response.items)} results, {new} not in the candidate sheets",
                }
            )
        ordered = sorted(found.values(), key=lambda item: (-len(item[1]), min(item[1])))
        md += [f"## {q.id} · {q.query}", ""]
        md.append(f"{len(ordered)} card(s) not in the sheets." if ordered else "None.")
        md.append("")
        for hit, ranks in ordered:
            text = " ".join(hit.quote.split())[:TEXT_CHARS]
            candidate_rows.append(
                {
                    "query_id": q.id,
                    "query": q.query,
                    "filters": q.filters.model_dump_json(exclude_defaults=True) if flags else "",
                    "card_id": hit.card_id,
                    "title": hit.title,
                    "source": hit.source,
                    "published": str(hit.published_at or ""),
                    "url": str(hit.url),
                    "text": text,
                    "searches_found_in": str(len(ranks)),
                    "best_rank": str(min(ranks)),
                    "grade": "",
                    "notes": "",
                }
            )
            md.append(
                f"- `{hit.card_id}` **{hit.title}** ({hit.source}, {hit.published_at}) <{hit.url}>"
            )
            md.append(f"  {text}")
        md.append("")
    with (DIR / "extra-candidates.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CANDIDATE_COLUMNS, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(candidate_rows)
    with log_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LOG_COLUMNS, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(log_rows)
    (DIR / "extra-candidates.md").write_text("\n".join(md), encoding="utf-8")
    print(f"ran {len(log_rows)} searches for {len(queries)} queries; "
          f"{len(candidate_rows)} cards not in the sheets")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
