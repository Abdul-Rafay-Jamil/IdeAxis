# Golden verdict set: requirements, plan and human protocol

**Status (2026-12-04)** · Tooling and template ready (`scripts/golden_set.py`, tested in
`tests/test_human_labels.py`). **No case has been written and no human judgment exists.**
Both developers are needed from step 1 onwards.

## What the requirements actually say

| Source | Requirement |
| --- | --- |
| Guide §10.1 | "Build your own labelled set: ideas with profiles and a human verdict for each, including clear GOs, clear NO-GOs, borderline cases and thin-evidence cases. Label carefully (ideally both members label independently, then resolve differences) and note who labelled what. Use it only for tuning and measuring, never for training the scoring model." |
| Guide §10.2 | Run the system on every labelled idea and build a confusion matrix of system verdicts against human ones. |
| Guide §10.3 | Tune `T_go`, `T_no`, floors and weights. Report separately the error of calling GO on an idea the humans marked NO-GO. |
| Guide §10.4 | Keep the final values in the ConfigMap. Show the before and after matrices. Do not fit the values so tightly that they fail on new ideas. |
| Guide §6.1.3 | Never use ideas from the labelled set (§10) for training. |
| Guide §7 | The evaluation harness runs the system on labelled ideas (agreement, confusion matrix) as a Kubernetes Job, nightly from Jenkins. |
| Project §5.3, §6.2 | Starting values: `T_go` 70, `T_no` 50, floor 1.5. Confidence below 0.5 gives INSUFFICIENT EVIDENCE. The report needs tuning results with a before and after confusion matrix. |

**Not specified anywhere:** a minimum size, per-dimension expected scores, or expected
confidence. This plan asks for them anyway (they show whether a wrong verdict came from scores
or from rules), and marks them as **our** additions. PIVOT is not named in §10.1, but a 4-class
matrix needs PIVOT cases, so the plan includes them.

The golden set is **not** the M10 dev set (model choice) and **not** the M10t human-checked
examples (Guide §6.3 scorer evaluation). Each set is separate, and none may share ideas,
paraphrases or close variants with training data.

## Plan: 40 cases, idea-disjoint tuning and holdout splits

| Verdict the authors intend | Tuning | Holdout | Must include |
| --- | ---: | ---: | --- |
| GO (`clear_go`) | 6 | 4 | different goals: startup, portfolio, course project |
| PIVOT (`clear_pivot`) | 6 | 4 | a clear weakest dimension |
| NO-GO (`clear_no_go`) | 7 | 5 | **hard gates:** at least 2 each of feasibility (hours gap), risk (named blocker) and duplicate (named product, Differentiation < 3), plus score-too-low cases |
| INSUFFICIENT EVIDENCE (`thin_evidence`) | 5 | 3 | fewer than 3 sources or 2 platforms; low confidence |
| **Borderline overlay** (`borderline` kind) | ≥ 5 | ≥ 3 | near `T_go` 70 or `T_no` 50, near the floor, Differentiation exactly 3 with a duplicate |

The borderline cases are counted inside the rows above, so the set has 40 cases (24 tuning, 16
holdout). The `kind` is what the authors intend; the **reconciled label** decides the verdict.
Include at least two pairs of the same idea with different students (the Project §2 example:
GO for a team with 200 hours, NO-GO for a solo student with 20). Keep both members of a pair
in the **same split**. Thirty cases is the smallest set we would still call useful. Forty gives
about 10 per class in the matrix.

## Protocol

1. **Write cases (both, now).** Use developer-written ideas or public, sanitised ones. No real
   user data, no roll numbers. Put them in `eval/golden/cases.json`:

   ```json
   {"schema_version": 1, "dataset_id": "golden-v1", "cases": [
     {"case_id": "g_001", "kind": "clear_no_go", "split": "tuning",
      "idea_text": "...", "profile": {"skills": ["python"], "hours_per_week": 6,
      "weeks_available": 8, "team_size": 1, "compute": "laptop", "goal": "startup",
      "interests": []}, "source": "written by rafay", "variants": []}]}
   ```

   List any paraphrase you know of under `variants`. The checker validates profiles, rejects
   duplicates, and rejects a holdout idea that is a close variant of a tuning idea. It also
   reports overlaps with the dev and probe sets:
   `python -m scripts.golden_set check eval/golden/cases.json --against eval/m10/dev-ideas.json --against eval/m10/probe-ideas.json`.
   Do not ask an AI assistant to label or "improve" cases. If an assistant drafts idea texts,
   say so in `source`.
2. **Evidence pack (private).** `python -m scripts.golden_set evidence eval/golden/cases.json
   --out E:/ideaxis-artifacts/golden/evidence.json` retrieves real KB evidence for each case
   with the same retrieval as M9.
3. **Blind worksheets.** `python -m scripts.golden_set sheet eval/golden/cases.json --evidence
   E:/.../evidence.json --out E:/ideaxis-artifacts/golden/golden-<handle>.csv`, one per
   developer. Every reviewer column is blank. Fill your own sheet **before** seeing the other
   person's sheet or any M11 output, then set `labelled_blind` to `yes`.

   | Column | Fill with |
   | --- | --- |
   | `reviewer` | your handle |
   | `score_<dimension>` × 6 | 0–5 in steps of 0.5. Required unless the verdict is INSUFFICIENT_EVIDENCE |
   | `expected_confidence` | optional, 0–1 (below 0.5 means the system should abstain) |
   | `evidence_gate`, `feasibility_gate` | `pass` or `fail` |
   | `risk_blocker`, `duplicate_product` | the blocker or product name, or blank for none |
   | `expected_verdict` | `GO`, `PIVOT`, `NO-GO` or `INSUFFICIENT_EVIDENCE` |
   | `borderline` | `yes` if a small change would flip your verdict |
   | `reasoning` | required; your reasons, no quotes from the evidence |

   Expect about 10 minutes per case, so about 7 hours each for 40 cases.
4. **Merge.** `python -m scripts.golden_set merge eval/golden/cases.json golden-momin.csv
   golden-rafay.csv --out eval/golden/labels.json`. Rows are validated. Both labels are kept,
   the agreement rate and Cohen's kappa are reported, and gate-versus-verdict contradictions
   are listed as warnings. Cases where the verdicts differ get `needs_reconciliation`.
5. **Reconcile together.** For each disagreement, discuss and fill one row in
   `golden-reconciled.csv` signed `momin+rafay`, with a `reconciliation_note`. Then merge again
   with `--reconciled`. Original labels are never overwritten. A case with fewer than two labels
   stays `labels_N_of_2` and is not used.
6. **Keep it out of training.** `python -m scripts.golden_set exclusion eval/golden/cases.json
   --out E:/.../golden.json`, then `python -m scripts.m10t_dataset split ... --golden
   E:/.../golden.json --exclude eval/m10/dev-ideas.json`. Exact and close variants (lexical
   similarity ≥ 0.5) are dropped. Ideas between 0.2 and 0.5 are listed for a human decision.
   Paraphrases that share no wording are caught **only** if they are listed under `variants`
   (a documented limitation, tested).
7. **Measure and tune** (after the scoring stack runs end to end). Capture the real M3→M11
   `VerdictRequest` for each case (`{"case_id", "request"}` per line), then run
   `python -m scripts.golden_set calibration eval/golden/labels.json --inputs <captures> --split
   tuning --out E:/.../tuning.json`, and do the same for holdout. Then follow
   [verdict calibration](verdict-calibration.md) with `scripts.evaluate_verdicts`. Tune only on
   tuning. Report holdout once. Report false GO on human NO-GO separately.

`eval/golden/cases.json` and `labels.json` contain idea texts, scores, handles and reasoning,
and may be committed. Worksheets, evidence packs and captured inputs quote third-party text
and stay in `E:/ideaxis-artifacts/golden/`.
