# Review request for Rafay: golden reference tooling and D1

Branch `feat/real-scoring-agents` (PR #16), local commits not yet pushed. Please review; you are the second reviewer.
Nothing here changes a verdict, a threshold, a frozen case or a benchmark result.

## 1. Golden-set tooling (`scripts/golden_set.py`)

| Change | Why | Check it with |
| --- | --- | --- |
| `labelled_blind` accepts `no` and is stored as `blind` on each label. Blank or other values still fail. | Both reviewers' sheets are non-blind; the old tool refused them. | `tests/test_human_labels.py` |
| Merged agreement for non-blind labels is printed as `concordance_not_reliability`, with `reliability: null`. | 16/24 agreement and kappa 0.534 must not be quoted as inter-reviewer reliability. | `labels.json` `agreement` |
| `reconcile-import` turns the approved CSV into merge input, refuses anything not `APPROVED` or whose final differs from the proposal, and flags `--override` cases. | Keeps the approved verdicts byte-for-byte and records provenance. | `golden-reconciled.csv` (private) |
| `scores` recomputes the weighted score from one reviewer's six dimension scores with the M11 weights, the floors and the confidence threshold. | Independent check of the notes in the approval file. | `tests/test_golden_reference.py` |

Facts to verify: 24 reconciled cases; your verdict matches the approved one on 22 and Momin's on 18; **g02 (69.0) and
g14 (67.5) are GO below `T_go` 70 and are flagged `human_override`**; g09 and g21 differ from their score-implied
verdict because a duplicate gate settles them. The approval file says your approval was reported by Momin in chat and
has no separate signed record. **If you agree with all 24 verdicts including g02 and g14, say so in the PR so the record
is yours and not reported.** If you do not, tell Momin before any calibration.

## 2. D1 (prompt behaviour), draft only

Proposed by Momin, pending your agreement: see [batch 5B decisions §0](batch-5b-decisions.md) and the
[prompt v3 draft](../architecture/m10-prompt-v3-draft.md). Please decide:

1. Do you agree with the eight rules? Anything you would add or drop?
2. The prompt alone cannot allow a profile-based feasibility score: `check_judgment` and `DimensionScore.evidence_ids`
   (at least one id) reject it today. Which representation do you prefer for such a score, an optional id list for
   feasibility, or a profile pseudo-source id?
3. Do the 13 scenarios in `eval/m10/prompt-v3-scenarios.json` match what you expect the model to do?

## 3. Benchmark comparability

`m10_benchmark_compare` now reports `prompt_versions` per candidate, refuses to compare different versions (or a named
and an unrecorded one) unless `--allow-mixed-prompts`, and marks such output `prompt_versions_differ`. The committed v2
results are untouched.

## 4. Still open

D2 to D11, the unsigned approval, M11 inputs and calibration on the tuning cases, and the holdout, which stays untouched.
