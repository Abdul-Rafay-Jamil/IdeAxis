# How to grade (Momin and Rafay)

The 20 queries are frozen ([FREEZE.md](FREEZE.md)). The candidates are ready. **You must grade
them yourselves. The grades are the human part of the evaluation, so do not delegate this
step to an AI tool.**

## What you have

| File | Purpose |
| --- | --- |
| `candidates-rafay.csv` | R01-R10, 146 candidate cards. Rafay's sheet. |
| `candidates-momin.csv` | M01-M10, 145 candidate cards. Momin's sheet. |
| `candidates.md` | The same candidates as a readable list, for reference only. |

Each row is one card for one query, and the same card is listed once per query even if several
search modes found it. Columns: `query_id`, `query`, `filters`, `card_id`, `title`, `source`,
`published`, `url`, `text` (the retrieved passage), **`grade`** (empty), `notes` (optional).
Search modes and ranks are deliberately hidden, so your grades cannot favour a mode.

## Scale

| Grade | Meaning |
| --- | --- |
| 0 | Irrelevant. It does not help someone who asked this query. |
| 1 | Partially relevant. Related topic or a partial answer, but not what the query asked for. |
| 2 | Highly relevant. A project, tool or article that directly answers the query. |

## Steps

1. Open your sheet in Excel or Google Sheets (UTF-8, so use *File > Import* if accents look wrong).
   Rafay grades `candidates-rafay.csv`. Momin grades `candidates-momin.csv`. Each author grades
   their own queries because they know what they meant.
2. For every row, read the `text`. If the title and text are not enough, open the `url`. Then type
   **0, 1 or 2** in the `grade` column. Do not leave rows empty. If unsure, open the link.
3. Judge each card against the query *as written*, including its filter (the filter is already
   applied to the candidates). Do not grade by how a result looks or by search rank.
4. **R10 and M10 are expected to be empty.** Grade honestly: if something there really is
   relevant, grade it 1 or 2 and tell the other developer, because that changes whether the
   query counts as empty. Otherwise grade 0.
5. **Missing relevant cards:** the candidates cover only what search surfaced. For each query,
   spend a few minutes running `python -m scripts.kb_search "<your query>"` with other
   wordings. If you find a relevant card that is not in the sheet, add a row to the CSV
   (copy its `card_id`, `title`, `source`, `url` from the search output, leave `text` blank) and
   grade it. This keeps Recall honest.
6. Save as CSV (UTF-8) under the same filename. Keep your `notes` for anything uncertain.
7. **Cross-check:** each of you re-grades 5 random rows from the other person's sheet without
   looking at their grade, and you compare. Write the agreement in the PR description
   (for example "4 of 5 agree"). Resolve disagreements by discussion and note the final grade.

## After both sheets are done

```
python -m scripts.eval_import_grades --check   # validates every grade, changes nothing
python -m scripts.eval_import_grades           # copies grades into queries.human.yaml
python -m scripts.eval_retrieval               # prints Recall@5, MRR, nDCG@5 for the four modes
```

Then tell the assistant that the grades are in. Metrics, the baseline
(`--write-baseline`) and the documentation come next. Do not edit `query`, `filters` or
`expect_empty` in the YAML. The scripts stop if they change.
