# Batch 5B human review (M10t)

Local, offline workflow for the mandatory hand check of at least 60 knowledge-base examples.
All data lives in `E:\ideaxis-artifacts\m10t\review\` (never in Git). Nothing here calls a model
or fills in a judgment: the reviewer columns come only from a person using the browser page.

| Step | Command (from the repo root) |
|---|---|
| Snapshot, merge, split, sample 60, assign 30 + 30 | `python -m scripts.m10t_review prepare --out-dir E:\ideaxis-artifacts\m10t\review --requests ... --store LABEL=DIR ... --protect golden.json eval\m10\dev-ideas.json eval\m10\probe-ideas.json --snapshot E:\ideaxis-artifacts\data\snapshot` |
| Review (one terminal each) | `python -m scripts.m10t_review serve --dir E:\ideaxis-artifacts\m10t\review --reviewer momin` (or `rafay`, add `--port 8766`) |
| Import decisions | `python -m scripts.m10t_review import --dir E:\ideaxis-artifacts\m10t\review --out E:\ideaxis-artifacts\m10t\review\checked.jsonl` |

`prepare` copies each store's `results.jsonl` up to its last complete line (the stores are only
read), merges with `m10t_merge` (priority is the order of `--store`), re-checks cited evidence ids,
splits by idea with `assign_splits` (protected golden, dev and probe ideas are excluded), then picks
10 examples per dimension that cite evidence, spread over score band, teacher, evidence level and
held-out side, preferring one example per idea. Each reviewer gets five per dimension, no overlap.

The page shows the idea, profile, rubric, evidence with ids, sources and links, and asks for the
reviewer's own score first. The teacher judgment is sent only after that is saved. Then accept,
reject or correct (a correction is validated; `import` re-validates it with the M10 output checks).
Progress is appended to `review-<name>.jsonl` and survives a restart. `import` reuses
`m10t_dataset.apply_review`, so the output is a normal split file (`origin=human_checked`, reviewer,
time, note). Examples whose idea is in dev or test are the human-checked held-out set.

Re-running `prepare` replaces the assignment files, so run it once and keep the review logs.
After import: `m10t_dataset verify-clean`, `coverage --targets`, `export` (see the runbook).

## AI-assisted suggestions (not human reviews)

`ai-independent.jsonl` and `ai-suggestions.json` in the review folder hold an AI reviewer's
suggestions for the 60 examples (Claude, 2026-12-06). The AI wrote its own score and confidence from
the idea, profile, rubric and evidence before it opened any teacher judgment, then compared them.
Every proposed correction passes `ModelJudgment` and `teacher_problems`. They are suggestions only:
they never enter `review-<name>.jsonl`, `import` ignores them, and they do not count toward the
60 human checks. To show them next to your own review, add `--ai` to `serve`; a suggestion appears
only after you save your own judgment, and your decision rows record `ai_shown`.
