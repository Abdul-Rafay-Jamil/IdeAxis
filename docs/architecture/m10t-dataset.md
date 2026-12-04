# M10t: training dataset, human review and fine-tuning plan (Batch 5A preparation)

**Status** · The schema, tooling and plan exist. **No training example, teacher label, human
review or training run exists yet.** Guide §6.1–6.3 and Project §4 are the requirements.

## Training example (`shared/schemas/training.py`)

Each example is one dimension call. It holds the exact `ModelScoreRequest` M10 receives and the
target `ModelJudgment`, so nothing new has to be invented.

| Field | Meaning |
| --- | --- |
| `example_id` | Unique id. |
| `idea_id` | Stable idea id. Splits and golden-set exclusion use the idea, never the example. |
| `request` | Agent, dimension, rubric (versioned), idea text, profile, computed features, evidence with ids, requested gate fields. |
| `target` | Expected score, confidence, abstention, cited ids, reason and gate fields. It must pass the same checks as live M10 output. |
| `origin` | `teacher_draft`, `human_checked` or `human_written`. |
| `teacher` | Provider, model, prompt version, time. Required for drafts. |
| `human_check` | Reviewer handle, time, `accepted`/`corrected`/`rejected`, note. Only a filled review sheet sets it. |
| `split` | `train` or `dev`, set by the tool. |

The validators make it impossible to mark a draft as checked without a recorded human check.
They also refuse targets that cite ids the request did not supply.

## Tooling (`scripts/m10t_dataset.py`; every file it writes must be outside Git)

| Command | Purpose |
| --- | --- |
| `coverage` | Counts by dimension, origin, split, score band, gate positives and no-evidence requests. |
| `split --golden golden.json` | Deterministic split by **normalised idea text** (case, accents and spacing ignored), about 80/20. It first drops every idea whose id or text is in the golden verdict set. Without `--golden`, the user must pass `--no-golden-set-yet`, and the output records that. |
| `export --split train` | Chat JSONL (`messages`: system, user, assistant), rendered with M10's serving template. The assistant turn uses the serving field order. |
| `review-sheet --count 60` | Stratified sample of drafts by dimension. Shows the idea, profile, rubric and anchors, evidence quotes, the draft score, confidence, citations, reason and gate fields. Reviewer columns are **always blank**. |
| `apply-review` | Records filled rows only. Corrections are re-validated. Rows without a reviewer or decision stay drafts. |

## Plan for ≥300 examples (at least 50 ideas × 6 dimensions)

- **Ideas.** At least 50 distinct ideas, not superficial variants. Each idea has a real,
  retrieved evidence context. Categories: education, productivity, finance, health,
  developer tools, accessibility, social, marketplaces, AI/ML, hardware/IoT and unsafe or
  illegal ideas. Profiles vary from beginner to strong, solo to team of 4, laptop to paid GPU,
  and 2 to 20 weeks.
- **Coverage targets** (checked with `coverage`). Every dimension appears at least 50 times. The
  score bands 0–1.5, 2–3 and 3.5–5 each make up at least 20% per dimension. At least 10% are
  abstentions or thin-evidence cases. At least 15 examples are contradictory-evidence cases.
  Competition and differentiation include at least 10 duplicate-product positives. Feasibility
  includes impossible scopes. Risk includes at least 10 blocker positives (privacy scraping,
  medical advice, academic dishonesty, illegal goods) and harmless ideas.
- **Evidence.** It comes from the 3,541-card knowledge base through M6 and M9, exactly as in
  production. The cards are evidence sources, **not** labels.
- **Split.** By idea text, about 80/20, after golden-set exclusion. All dimensions of one idea
  stay in one split.
- **Golden set.** The labelled verdict set (Guide §10; `scripts/evaluate_verdicts.py`) does not
  exist yet. When it does, its idea ids and texts go into `golden.json`, and no example uses
  them. This is still an **open requirement**.

## Teacher model (preliminary labels, Guide §6.1)

There is no teacher yet. The hosted provider decision ([ADR 007](../decisions/007-scoring-agents-and-model-inference.md)
§6) also chooses the teacher. Drafts will be generated with the M10 prompt (`m10-prompt@v2`),
validated by `check_judgment`, and stored as `teacher_draft` with the teacher's provider, model
and time. Known limitations: teacher labels are AI judgments, not ground truth. They may share
the teacher's biases, and they are never reported as human-checked.

## Human review (≥60, Guide §6.1)

1. Run `review-sheet --count 60` (or more) and open the CSV outside Git. Each developer reviews
   about 30, spread across dimensions.
2. For each row, read the evidence and the rubric anchors. Then write your handle in `reviewer`
   and one of `accepted`, `corrected` or `rejected` in `decision`. Fill `errors_found` (for
   example "fabricated competitor", "score too high", "cites irrelevant id"). If you corrected
   the row, fill the `corrected_*` columns.
3. Run `apply-review`. The output counts accepted, corrected, rejected and unreviewed rows.
   Record the counts and reviewers in the progress log. The human-checked examples are the
   evaluation set (Guide §6.1: "use checked for evaluation").

## Fine-tuning (not started; for the next batch)

The environment is Kaggle (T4, FP16) with PEFT/TRL LoRA. Training dependencies are installed in
the notebook only, **never** in the application requirements. A first run will record rank,
alpha, learning rate, epochs, batch size, loss curves and seeds. Next comes a merged model,
converted to GGUF and quantised, with its SHA-256 added to `models.json` as kind `finetuned`.
The weights stay outside Git. Then follows the Guide §6.3 table (MAE, within-1, valid JSON
rate, real-id share, latency, cost), base against fine-tuned against hosted, including one case
where fine-tuning did not help.
