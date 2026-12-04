# How to grade (Momin and Rafay)

The 20 queries are frozen ([FREEZE.md](FREEZE.md)). The project requires the retrieval
relevance judgments to be made by people. Please read [METHODOLOGY.md](METHODOLOGY.md) for what
has and has not been done.

**Current status, stated plainly.** The grades in the candidate sheets began as AI-assisted
*preliminary* grades. The developers reviewed and corrected them (19 corrections) and carried
out a 10-row cross-review (8/10 exact and 9/10 relevant-or-not agreement). That does **not
necessarily satisfy an independent human grading requirement**. What the process actually was,
and what it was not, is recorded in [METHODOLOGY.md](METHODOLOGY.md). Still outstanding for
stronger human evidence:

1. a person reviewing the 100 extra candidates in `extra-review.csv` (none has been judged), and
2. more independent re-grading than ten rows, if either of you wants stronger evidence.

Do not describe the grades as fully human-authored unless that becomes true.

## What you have

| File | Purpose |
| --- | --- |
| `candidates-rafay.csv` | R01-R10, 146 candidate cards, with the preliminary and corrected grades. |
| `candidates-momin.csv` | M01-M10, 145 candidate cards, with the preliminary and corrected grades. |
| `crosscheck-results.csv` | The 10 cross-review judgments that were actually carried out, with reconciliation. |
| `crosscheck-for-*.csv` | Historical: generated blind samples that were **not** used. |
| `extra-review.csv` | 100 concise extra candidates (of 328 in `extra-candidates.csv`). Ungraded. |
| `extra-searches.csv` | Log of the searches that were actually run. |
| `candidates.md` | The candidates as a readable list, for reference only. |

The committed sheets keep the `text` column **empty** because the repository is public and the
platforms' redistribution terms are unconfirmed ([sources](../../docs/data/sources.md)). To read
the excerpts, run `python -m scripts.eval_fill_text --out <folder outside the repo>` against the
local snapshot and grade in those copies, or open each card's URL. Copy only the grades back
(`query_id`, `card_id`, `grade`) into the committed sheets. A test fails if excerpts are committed.

Each candidate row is one card for one query. Search modes and ranks are hidden in the
candidate sheets, so grades cannot favour a mode.

## Scale

| Grade | Meaning |
| --- | --- |
| 0 | Irrelevant, or only superficially related. |
| 1 | Meaningfully related, or partly satisfies the requested functionality. |
| 2 | Directly satisfies the query. |

Developer libraries do not automatically get 2 when the query asks for an end-user product.
Expected-empty queries (R10, M10) are graded on the evidence, not assumed 0.

## If you review the extra candidates
Open `extra-review.csv`. For each card you judge relevant, add it to **your own** candidate sheet
as a new row (copy `card_id`, `title`, `source`, `published`, `url`; leave `text` blank) with your grade, and
note it in `extra-searches.csv` (`new_relevant_cards`). Cards you do not add count as not
relevant. Keep `published` as `YYYY-MM-DD`: Excel rewrites dates in CSV files (it did so once;
the sheet was restored), so import the column as text. Then re-run:

```
python -m scripts.eval_crosscheck compare       # agreement from crosscheck-results.csv
python -m scripts.eval_import_grades --check    # validates every grade, changes nothing
python -m scripts.eval_import_grades            # copies grades into queries.human.yaml
python -m scripts.eval_retrieval --report eval/retrieval/RESULTS.md
```

Do not edit `query`, `filters` or `expect_empty` in the YAML. The scripts stop if they change.
Re-writing the baseline after new judgments is a deliberate act; say so in the commit message.
