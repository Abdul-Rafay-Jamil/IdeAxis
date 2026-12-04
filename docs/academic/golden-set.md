# Golden verdict set: requirements, 24-case plan and human protocol

**Status (2026-12-04)** · Tooling, a blank 24-slot sheet and a labelling template are ready
(`scripts/golden_set.py`, tested in `tests/test_human_labels.py`). **No case has been written and no
human judgment exists.** Both developers are needed from step 1.

## Case selection and freeze (2026-12-05)

The 24 cases in [`eval/golden/cases.json`](../../eval/golden/cases.json) were **drafted by ChatGPT** and then
revised once by Claude Code (the `source` field of each case says which; the original draft is kept privately).
**They were selected with knowledge-base coverage in mind.** An idea whose topic the local knowledge base does not
cover retrieves nothing, and M11's evidence gate (3 independent sources on 2 platforms) runs before every other gate,
so a case meant to be a GO, PIVOT or NO-GO would end as INSUFFICIENT EVIDENCE. Ten cases were therefore replaced or
reworded, topics were tried once against the real retrieval, and the choice was made for relevance of the retrieved
items, not only for the count. Nothing was injected into the knowledge base, no threshold was changed and no
retrieval result was edited. This means the **set is biased towards topics the knowledge base covers**; the report
should say so. The intended verdicts are coverage targets, not labels, and the freeze hashes are in the private
`golden-freeze.json`.

## Approved reference verdicts (2026-12-05)

**Provisional human-reviewed reference verdicts, not independently established ground truth.** Both developers
approved all 24 final verdicts, which are in [`eval/golden/labels.json`](../../eval/golden/labels.json) (reasoning,
no evidence excerpts). The split and kinds are those of the frozen cases and were not changed.

- **What was labelled.** Each developer labelled all 24 cases on the frozen sheets (hashes verified: `cases.json`
  `c2295bd0ee70`, `evidence.json` `e0042c311569`, sheets `eece692c5a72`). Both sheets say `labelled_blind: no`, and
  Rafay's sheet carries notes that refer to Momin's labels. **The reviews were not independent or blind.**
- **Original judgments are kept** in `labels.json` next to the approved verdict. They disagree on 8 of 24 cases
  (g01, g05, g06, g12, g14, g17, g18, g24).
- **The reconciliation was AI-assisted.** Momin selected the verdicts with an AI assistant and reported Rafay's
  approval in chat. The approved file records `APPROVED` for all 24 rows with the comment *no separate signed
  approval supplied*. Every row carries the provenance *AI-assisted reconciliation; reviews not independent*.
  Treat Rafay's approval as reported, not as a signed record.
- **Agreement, recomputed from the two sheets** (`scripts.golden_set merge`, checked by hand): verdict agreement
  16 of 24 = 0.667, Cohen's kappa 0.534. Because the labels are non-blind these are **concordance, not inter-reviewer
  reliability**, and the tool prints `reliability: null`. Against the approved verdicts, Momin matches 18 of 24 and
  Rafay 22 of 24. Those two figures describe how the final choice leaned, and say nothing about accuracy.
- **Reference distribution:** 6 GO, 4 PIVOT, 10 NO-GO, 4 INSUFFICIENT EVIDENCE. Each split has 3 GO, 2 PIVOT,
  5 NO-GO and 2 INSUFFICIENT EVIDENCE. The plan intended 3 PIVOT and 4 NO-GO per split, so the approved set
  has fewer PIVOT cases than planned. The intended verdicts were coverage targets, not labels.
- **g02 and g14 are approved human judgment overrides** (retained by Momin's decision of 2026-12-05). Rafay's recorded scores give weighted scores of **69.0 (g02)** and **67.5 (g14)**, both
  startup cases and below the current GO threshold `T_go` of 70, with no floor breach, so M11 would call them
  PIVOT. The approved verdict is GO for both: g02 is a deliberate borderline slot, and g14 was chosen on the
  niche family-facing features. Both are flagged `human_override` in `labels.json`. The thresholds, the verdicts
  and the frozen cases were not changed.
- **Weighted-score check** (`python -m scripts.golden_set scores eval/golden/labels.json --reviewer rafay`): only
  Rafay recorded dimension scores (22 cases; g11 and g23 have none). The score-implied verdict matches the approved
  one on 18 of 22. The four others are g02 and g14 (the overrides above), and g09 and g21 (duplicate-gate NO-GOs, 51.5 and 50.0, which a hard
  gate settles whatever the score). g06 (49.5) and g18 (48.0) sit just below `T_no`, and their NO-GO matches.
  These are one reviewer's scores, not reconciled ones.
- **Use.** Do not tune the model or the thresholds on the holdout cases. Tuning cases may be used for threshold work
  ([verdict calibration](verdict-calibration.md)). The case `source` strings still say *review pending*, because
  `cases.json` is frozen; this section is the record of the review.
- **Training protection.** No training dataset exists yet. `python -m scripts.golden_set exclusion` produces the
  file for `m10t_dataset split --golden`, and a test builds examples from all 24 golden ideas and checks that none
  survives the split.

## What the requirements actually say

| Source | Requirement |
| --- | --- |
| Guide §10.1 | "Build your own labelled set: ideas with profiles and a human verdict for each, including clear GOs, clear NO-GOs, borderline cases and thin-evidence cases. Label carefully (ideally both members label independently, then resolve differences) and note who labelled what. Use it only for tuning and measuring, never for training the scoring model." |
| Guide §10.2-10.4 | Build a confusion matrix of system verdicts against human ones. Tune `T_go`, `T_no`, floors and weights. Report **false GO on human NO-GO** separately. Keep final values in the ConfigMap, show before and after matrices, and **do not fit so tightly that they fail on new ideas**. |
| Guide §6.1.3 | Never use ideas from the labelled set for training. |
| Guide §7 | The evaluation harness runs the system on labelled ideas (agreement, confusion matrix) as a Kubernetes Job and nightly from Jenkins. |
| Project §5, §6 | Starting values `T_go` 70, `T_no` 50, floor 1.5; confidence below 0.5 gives INSUFFICIENT EVIDENCE; the report needs tuning results with a before and after confusion matrix. |

## Does 24 cases satisfy the requirements?

**Yes, as far as the documents go.** I re-read both PDFs for this question. **Neither sets a
minimum number of labelled cases**, a number of tuning against holdout cases, or any per-dimension
score or confidence requirement. They require: a set with human verdicts; the four named situations
(clear GO, clear NO-GO, borderline, thin evidence); a note of who labelled what; independent labels
where possible; separation from training; a before and after confusion matrix; and false GO reported
separately. A 12 / 12 split with all four situations does all of that. Two things are **our additions,
not requirements**: a separate holdout (Guide §10.4 only warns against overfitting) and PIVOT cases
(§10.1 does not name PIVOT, but a four-class matrix needs them).

**Honest limits of 24:** with about 3 cases per verdict class in each split, one changed verdict
moves accuracy by about 8 points, and the false-GO rate rests on roughly 4 human NO-GO cases per
split. Report the matrices **as counts**, state that the sample is small, and do not claim
statistical significance. Tuning thresholds on 12 cases is easy to overfit, so keep the changes
small and show the holdout once. The set is designed to **grow** (see "Expanding later").

## The 24-case plan (12 tuning + 12 holdout, idea-disjoint)

The same 12-case plan is used for each split (defined in `SPLIT_PLAN`, committed as
[`eval/golden/case-slots.csv`](../../eval/golden/case-slots.csv)):

| # | Kind | Intended verdict | Must exercise |
| --- | --- | --- | --- |
| 1 | clear_go | GO | strong evidence (3+ sources, 2+ platforms), a build that fits the hours with margin |
| 2 | **borderline** | GO | weighted score near `T_go` 70, or a GO that flips under the sensitivity check |
| 3 | clear_go | GO | a different goal and team size than the other GO cases |
| 4 | clear_pivot | PIVOT | one clearly weakest dimension; all gates pass |
| 5 | clear_pivot | PIVOT | one dimension below the 1.5 floor, weighted score above `T_no` |
| 6 | **borderline** | PIVOT | weighted score near `T_no` 50 (PIVOT or NO-GO arguable) |
| 7 | clear_no_go | NO-GO | **feasibility gate**: more hours needed than the student has |
| 8 | clear_no_go | NO-GO | **risk gate**: a named legal, privacy or safety blocker |
| 9 | clear_no_go | NO-GO | **duplicate gate**: an existing product, same features, same users |
| 10 | clear_no_go | NO-GO | score below `T_no` with every hard gate passing |
| 11 | thin_evidence | INSUFFICIENT | **evidence gate**: fewer than 3 sources or 2 platforms |
| 12 | thin_evidence | INSUFFICIENT | gates pass but overall confidence below 0.5 |

Per split: 3 GO, 3 PIVOT, 4 NO-GO, 2 INSUFFICIENT EVIDENCE; each of the four hard gates once; two
borderline cases. Totals: 6 GO, 6 PIVOT, 8 NO-GO, 4 INSUFFICIENT, 4 borderline, 8 hard-gate cases.
NO-GO is the largest class on purpose: false GO on human NO-GO is the error the Guide ranks worst.
"Intended verdict" is **design intent for coverage, never a label**. The independent labels decide
the verdict, and a case that ends up elsewhere is fine and informative. Authors alternate by row
(Momin 12, Rafay 12, 6 each per split). Draw the idea and its profile so the situation is true
**for that profile**: the same idea can be GO for a team with 200 hours and NO-GO for a solo
student with 20 (Project §2).

## The labelling template: what is compulsory and what is optional

One CSV row per case (`golden_set sheet`). **Compulsory** is what the requirement asks for. **Optional**
columns are prefixed `opt_`: they help explain a wrong M11 verdict, but no requirement needs them
and you may leave them all blank.

| Column | Status | Fill with |
| --- | --- | --- |
| `reviewer` | **compulsory** | your own handle (`momin` or `rafay`) |
| `labelled_blind` | **compulsory** | `yes`, meaning you have seen neither the other person's label nor any M11 output |
| `expected_verdict` | **compulsory** | `GO`, `PIVOT`, `NO-GO` or `INSUFFICIENT_EVIDENCE` |
| `reasoning` | **compulsory** | a sentence or two; no quotes from the evidence |
| `opt_score_<dimension>` ×6 | optional | 0-5 in steps of 0.5 (partial is fine) |
| `opt_confidence` | optional | 0-1 (below 0.5 should give INSUFFICIENT EVIDENCE) |
| `opt_evidence_gate`, `opt_feasibility_gate` | optional | `pass` or `fail` |
| `opt_risk_blocker`, `opt_duplicate_product` | optional | the blocker or product name, or blank |
| `opt_borderline` | optional | `yes` if a small change would flip your verdict |
| `reconciliation_note` | only in the reconciliation sheet | why you two agreed on the final verdict |

The sheet shows the idea, the profile and real retrieved evidence. It never shows the case kind, the
intended verdict, or any M11 or model output. Cases come in a fixed pseudo-random order so that
position does not hint at the situation. Case ids still map to the plan in `case-slots.csv`: **do
not look them up while labelling.** Warnings (not errors) flag contradictions such as GO with a
failing gate.

## Workflow (simplest practical path)

1. **Write the cases** (about 1 h each). Open `eval/golden/case-slots.csv` in Excel or LibreOffice.
   Fill **your own 12 rows** (`author` = your handle): `idea_text`, `skills` (`;`-separated),
   `hours_per_week`, `weeks_available`, `team_size`, `compute` (`laptop`, `free_gpu` or `paid`),
   `goal` (`startup`, `portfolio` or `course_project`), `interests`, and **`source`** (who wrote
   it; if an AI drafted it, say so). Optionally list known paraphrases in `variants`, separated by
   `|`. Do **not** change the first six columns. Commit your rows on a branch; the two files
   merge cleanly because you edit different lines.
2. **Validate:** `python -m scripts.golden_set import-slots eval/golden/case-slots.csv --out
   eval/golden/cases.json`, then `python -m scripts.golden_set check eval/golden/cases.json
   --against eval/m10/dev-ideas.json --against eval/m10/probe-ideas.json`. This checks profiles,
   duplicates, holdout-versus-tuning variants and overlap with the dev and probe ideas.
3. **Evidence pack and worksheets (private):** `golden_set evidence eval/golden/cases.json --out
   E:/ideaxis-artifacts/golden/evidence.json`, then `golden_set sheet eval/golden/cases.json
   --evidence E:/ideaxis-artifacts/golden/evidence.json --out
   E:/ideaxis-artifacts/golden/golden-<handle>.csv` (one per developer).
4. **Label independently, in your own sheet, about 5-10 min per case** (2-4 h for 24). Do not
   compare with the other person. Judge from the evidence and the profile only. Save as CSV, not
   `.xlsx`.
5. **Merge:** `golden_set merge eval/golden/cases.json golden-momin.csv golden-rafay.csv --out
   eval/golden/labels.json`. It reports agreement and Cohen's kappa. Cases where the verdicts
   differ are `needs_reconciliation`.
6. **Reconcile together** (about 5 min per disagreement): one row per case in
   `golden-reconciled.csv`, `reviewer` = `momin+rafay`, with a `reconciliation_note`. Merge again
   with `--reconciled`. Original labels are kept; nothing is overwritten.
7. **Protect it from training:** `golden_set exclusion eval/golden/cases.json --out
   E:/ideaxis-artifacts/golden/golden.json`, then pass it as `--golden` to `m10t_dataset split`
   (with `--exclude eval/m10/dev-ideas.json`). Close variants (lexical similarity ≥ 0.5) are dropped
   automatically. Ideas between 0.2 and 0.5 are listed for you to judge. A paraphrase with no shared
   wording is caught **only** if you list it under `variants` (a documented limitation).
8. **Measure and tune** after the scoring stack runs end to end: capture the real M3→M11
   `VerdictRequest` per case, run `golden_set calibration` for each split, and follow
   [verdict calibration](verdict-calibration.md) with `scripts.evaluate_verdicts`. Tune on tuning
   only, show holdout once, and report false GO separately.

Cases and labels (`eval/golden/cases.json`, `labels.json`) hold idea text, scores, handles and
reasons, so they may be committed. Worksheets and evidence packs quote third-party text and stay in
`E:/ideaxis-artifacts/golden/`.

## Expanding later

Add rows to `case-slots.csv` with new case ids (`g25` onward), choose a split, and re-run
`import-slots` with a new `--dataset-id` (for example `golden-v2`). Old labels keep their
case ids, so earlier work is preserved. New cases must still be idea-disjoint from tuning and
holdout and from all training data. Good additions are more cases per class, additional goals and
more hard-gate and borderline cases.
