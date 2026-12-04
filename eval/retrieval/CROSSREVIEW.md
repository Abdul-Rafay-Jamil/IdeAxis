# Blind cross-review (historical)

> **Status: not used.** The cross-review that was carried out used a different set of 10
> candidates presented outside this repository. Its results and reconciliation are in
> `crosscheck-results.csv` and `METHODOLOGY.md`. The two sheets described below were generated
> but never graded, and are kept as historical artifacts.

Purpose: an independent check on the preliminary grades. Each of you grades five cards that the
other person's sheet contains, **without seeing the existing grade**. The sheets below have no
grades and no notes.

| Who | Open this file | Contains |
| --- | --- | --- |
| **Momin** | `e:\Semester 5\Software Construction and Development\IdeAxis\IdeAxis\eval\retrieval\crosscheck-for-momin.csv` | 5 of Rafay's candidates (R-queries) |
| **Rafay** | `e:\Semester 5\Software Construction and Development\IdeAxis\IdeAxis\eval\retrieval\crosscheck-for-rafay.csv` | 5 of Momin's candidates (M-queries) |

Rafay: this path is on Momin's laptop. Use the copy from the branch or the file Momin sends you.

## Instructions

1. Open your file in Excel or Google Sheets. Do **not** open `candidates-momin.csv` or
   `candidates-rafay.csv` until you have finished, because they contain the first-pass grades.
2. For each of the 5 rows, read `query` and the card's `title` and `text`. Open the `url` if you
   need to. Judge the card against the query *as written*, including its filter.
3. Type **0**, **1** or **2** in the `grade` column. Use the scale in
   [GRADING.md](GRADING.md): 0 irrelevant or only superficial, 1 meaningfully related or partly
   satisfies the query, 2 directly satisfies it. Developer libraries do not automatically get
   2 when the query asks for an end-user product.
4. Write a short reason in `notes` if you were unsure. Do not leave a grade empty.
5. Save as CSV (UTF-8) under the same filename and send or commit it.

## When both are done

```
python -m scripts.eval_crosscheck compare
```

It prints exact agreement and relevant-or-not agreement, and lists disagreements. It refuses to
report anything if a grade is missing. Discuss each disagreement, decide the final grade
together, and record the outcome in [METHODOLOGY.md](METHODOLOGY.md). With only five rows each,
the agreement figure is a small spot check, not a reliability study. Say so in the report.
