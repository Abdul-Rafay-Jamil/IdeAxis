# How to grade (Momin and Rafay)

The 20 queries are frozen ([FREEZE.md](FREEZE.md)). The project requires the retrieval
relevance judgments to be made by people. Please read [METHODOLOGY.md](METHODOLOGY.md) for what
has and has not been done.

**Current status, stated plainly.** The grades now in the candidate sheets were AI-assisted
*preliminary* grades. You then reviewed them and agreed corrections (commits `b32d61a` and
`aba47a8`). That review does **not necessarily satisfy an independent human grading
requirement**. What is still needed to support the claim of human relevance judgments:

1. the blind cross-review (each of you grades five of the other's rows without seeing the grade),
2. your own review of the additional candidate cards, and
3. an honest statement in the report that the first-pass grades were AI-assisted.

If either of you wants stronger evidence, re-grade more rows yourselves. Do not describe the
grades as fully human-authored unless that becomes true.

## What you have

| File | Purpose |
| --- | --- |
| `candidates-rafay.csv` | R01-R10, 146 candidate cards, with the preliminary and corrected grades. |
| `candidates-momin.csv` | M01-M10, 145 candidate cards, with the preliminary and corrected grades. |
| `crosscheck-for-momin.csv` | 5 of Rafay's candidates for **Momin** to grade blind. |
| `crosscheck-for-rafay.csv` | 5 of Momin's candidates for **Rafay** to grade blind. |
| `extra-candidates.csv` / `.md` | Cards from deeper searches that are in no sheet. Ungraded. |
| `extra-searches.csv` | Log of the searches that were actually run. |
| `candidates.md` | The candidates as a readable list, for reference only. |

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

## Step 1 · Blind cross-review (each of you, 5 rows)

See [CROSSREVIEW.md](CROSSREVIEW.md). Do not open `candidates-*.csv` while you do this.

## Step 2 · Review the additional candidates

Open `extra-candidates.md` (or the CSV). For each query, skim the cards listed. If a card is
relevant, add it to **your own** sheet as a new row (copy `card_id`, `title`, `source`,
`published`, `url`, `text`) and give it your grade. Leave the rest alone. Cards you do not
copy are treated as not relevant, which is what recall assumes for ungraded cards. Write in
`extra-searches.csv` (`new_relevant_cards`) which cards you added. You may also run searches with
your own wordings from [EXTRA_SEARCH.md](EXTRA_SEARCH.md). If you do, add rows to the log
yourselves, saying exactly what you ran.

## After both steps

```
python -m scripts.eval_crosscheck compare       # agreement, only if both sheets are filled
python -m scripts.eval_import_grades --check    # validates every grade, changes nothing
python -m scripts.eval_import_grades            # copies grades into queries.human.yaml
python -m scripts.eval_retrieval                # Recall@5, MRR, nDCG@5 for the four modes
```

Then tell the assistant that the checks are done. Do not edit `query`, `filters` or
`expect_empty` in the YAML. The scripts stop if they change.
