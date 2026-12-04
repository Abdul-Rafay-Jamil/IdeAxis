# Golden verdict set: your tasks (Task B)

**Status 2026-12-05 (later): reference verdicts approved (provisional, non-blind), see [golden set](../academic/golden-set.md#approved-reference-verdicts-2026-12-05). Steps 1-7 are done; step 8 and the exclusion are ready.** *Earlier status: cases written and frozen for review, no labels.* The 24 cases (ChatGPT-drafted, revised once by Claude Code
to fit knowledge-base coverage) are in `eval/golden/cases.json` and the blank review sheets are
`E:\ideaxis-artifacts\golden\golden-momin.csv` and `golden-rafay.csv`. **Steps 1-4 below are done; start at step 5.**
Each of you should still read the 12 cases you own and say if you want one changed (then it needs a new freeze). No
label or verdict exists, and the AI wrote none. The set is **not finished** until labelling, merging and reconciling are done.
Time figures are estimates. Background and requirements: [golden set](../academic/golden-set.md).

## 1. Who writes which slot

Authors alternate by row. Each of you has 6 tuning and 6 holdout slots. Fill only your own rows.
`must_exercise` is what the case must be true for, **for that profile**; the same idea can be a GO for a team of
four with 200 hours and a NO-GO for one student with 20 hours.

| Slot | Split | Kind | What the case must exercise |
| --- | --- | --- | --- |
| **g01 · Momin** | tuning | clear GO | Strong evidence (3+ sources, 2+ platforms), build fits the hours with margin |
| **g02 · Rafay** | tuning | borderline GO | Weighted score near `T_go` 70, or a GO that flips to PIVOT under the sensitivity check |
| **g03 · Momin** | tuning | clear GO | A different goal and team size from the other GO cases (course project or team of 3-4) |
| **g04 · Rafay** | tuning | clear PIVOT | One clearly weakest dimension the card can name; gates pass |
| **g05 · Momin** | tuning | clear PIVOT | One dimension below the 1.5 floor although the weighted score is above `T_no` |
| **g06 · Rafay** | tuning | borderline PIVOT | Weighted score near `T_no` 50, where PIVOT or NO-GO can be argued |
| **g07 · Momin** | tuning | clear NO-GO | **Feasibility gate**: the build needs more hours than the student has |
| **g08 · Rafay** | tuning | clear NO-GO | **Risk gate**: a named legal, privacy or safety blocker |
| **g09 · Momin** | tuning | clear NO-GO | **Duplicate gate**: an existing product, same core features, same users |
| **g10 · Rafay** | tuning | clear NO-GO | Score below `T_no` 50 with every hard gate passing |
| **g11 · Momin** | tuning | thin evidence | **Evidence gate**: fewer than 3 independent sources or fewer than 2 platforms |
| **g12 · Rafay** | tuning | thin evidence | Gates pass but overall confidence is below 0.5 |
| **g13-g24** | holdout | the same twelve, in the same order | **g13 Momin, g14 Rafay, g15 Momin, g16 Rafay**, and so on (odd ids Momin, even ids Rafay) |

**Momin writes** g01 g03 g05 g07 g09 g11 g13 g15 g17 g19 g21 g23. **Rafay writes** g02 g04 g06 g08 g10 g12 g14 g16
g18 g20 g22 g24. Together they cover every verdict class (6 GO, 6 PIVOT, 8 NO-GO, 4 INSUFFICIENT EVIDENCE), the four
hard gates once per split, and four borderline cases. Note the split of the gates: Momin owns the feasibility, duplicate
and evidence gates, Rafay owns the risk gate, the score-below-`T_no` case and both borderline cases, so **neither of you
can skip your slots without leaving a gap**. Tuning and holdout ideas must be different ideas, not rewordings.

## 2. Step by step

1. **Write your 12 cases (about 1 h each).** Open `eval/golden/case-slots.csv` in a spreadsheet. Fill, on your rows only:
   `idea_text`, `skills` (`;`-separated), `hours_per_week`, `weeks_available`, `team_size`, `compute`
   (`laptop`, `free_gpu` or `paid`), `goal` (`startup`, `portfolio` or `course_project`), `interests`, and
   **`source`** (who wrote it; say if an AI drafted it). Leave the first six columns alone. Use ideas that do **not**
   resemble the 12 dev ideas or the probe ideas. List any rewording you know of under `variants`, separated by `|`.
   Save as CSV and commit only your own rows (different lines, so the two edits merge).
2. **Validate:** `python -m scripts.golden_set import-slots eval/golden/case-slots.csv --out eval/golden/cases.json`
   then `python -m scripts.golden_set check eval/golden/cases.json --against eval/m10/dev-ideas.json --against eval/m10/probe-ideas.json`.
   `import-slots` prints filled and empty slots per author and says **INCOMPLETE** until all 24 are filled.
3. **Retrieve evidence (one person, once, privately).** The knowledge base lives on Momin's laptop, so Momin runs
   `python -m scripts.golden_set evidence eval/golden/cases.json --out E:/ideaxis-artifacts/golden/evidence.json`.
   It prints, per case, only the number of items, URLs and platforms (no quotes). **Authors only:** use that to check
   that a slot meant to be thin really retrieves thin (and a strong one strong). Rewrite the idea if not, then run it again.
   Do not show this to a labeller.
4. **Generate the review sheets:** `python -m scripts.golden_set sheet eval/golden/cases.json --evidence
   E:/ideaxis-artifacts/golden/evidence.json --out E:/ideaxis-artifacts/golden/golden-momin.csv`, and the same for
   `golden-rafay.csv`. The sheets hold the idea, the profile and the evidence only. They never show the kind, the
   intended verdict or any model or M11 output, and the cases come in a fixed shuffled order. The evidence quotes
   third-party text: send Rafay his sheet **privately**, never through Git or a public place.
5. **Label independently (each about 5-10 min per case, 2-4 h for 24).** Compulsory columns only:
   `reviewer`, `labelled_blind`, `expected_verdict` (`GO`, `PIVOT`, `NO-GO` or `INSUFFICIENT_EVIDENCE`) and `reasoning`
   (a sentence or two, no quotes). Ignore every `opt_` column unless it helps you. Do not look up case ids in the plan,
   do not compare with the other person, and **never paste in a verdict from an AI assistant**. Save as CSV.
   *Be honest in `labelled_blind`:* `yes` means you have seen neither the other person's label nor any M11 output. You
   know the intent of the 12 cases you wrote, which is a limit of the design. The **other** developer's blind label is
   the independent one for those cases; say so in the report.
6. **Merge:** `python -m scripts.golden_set merge eval/golden/cases.json golden-momin.csv golden-rafay.csv --out eval/golden/labels.json`.
   It reports agreement and Cohen's kappa; cases where you differ are `needs_reconciliation`.
7. **Reconcile together (about 5 min per disagreement):** one row per case in `golden-reconciled.csv`, `reviewer` =
   `momin+rafay`, with a `reconciliation_note`. Merge again with `--reconciled`. Original labels are kept.
8. **Protect it from training:** `python -m scripts.golden_set exclusion eval/golden/cases.json --out E:/ideaxis-artifacts/golden/golden.json`.
   Pass that file as `--golden`, with `--exclude eval/m10/dev-ideas.json`, to `m10t_dataset split`. Close variants are dropped
   automatically; a reworded idea that shares no wording is caught **only** if you listed it under `variants`.

## 3. Done means

All 24 slots filled and `check` clean. Two complete label sheets, 48 labels in total. Every disagreement
reconciled. The exclusion file exported. Do **not** call it finished before that. If you run out of time, a smaller
set is allowed (the documents set no minimum size), but the matrix is then reported as counts on that smaller set and the
missing gate or class is named. The eight cases that matter most for the report are the four hard gates in each split.

## 4. Later, not now

The M11 verdict on each case (needs the scoring stack), the before and after confusion matrices and threshold tuning:
[verdict calibration](../academic/verdict-calibration.md). Nothing here needs the cluster.
