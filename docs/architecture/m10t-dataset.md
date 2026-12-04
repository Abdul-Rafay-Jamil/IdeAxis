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
| `split --golden golden.json --exclude eval/m10/dev-ideas.json` | Deterministic split by **normalised idea text** (case, accents and spacing ignored), about 80/20. It first drops every protected idea (golden set, dev set, listed variants), whether by id, exact text or **close variant** (lexical similarity ≥ 0.5). It lists ideas between 0.2 and 0.5 for a human to decide. Without `--golden`, the user must pass `--no-golden-set-yet`, and the output records that. |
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
- **Golden set.** The labelled verdict set (Guide §10) does not exist yet. The protocol and
  tooling are in [golden set](../academic/golden-set.md). Its exclusion file, together with the
  dev set, feeds `split`. This is still an **open requirement** that needs both developers.

## Batch 5B generation pipeline (designed; not run)

Nothing below has run. **Three approvals gate the full generation:** (1) the golden cases exist
and their exclusion file is in place; (2) the teacher is chosen ([options](hosted-provider-options.md));
(3) you decide where the dataset lives (see "Data in the public repository" below).

| Stage | What happens | Tool / status |
| --- | --- | --- |
| 0. Protected ideas | Golden cases, the dev set (`eval/m10/dev-ideas.json`) and the probes are fixed **before** any training idea is written. | `golden_set check`, `exclusion` · ready |
| 1. Ideas (≥ 60, for ≥ 300 usable rows after rejections) | Each idea is a student-scale project with `id`, `text`, `category`, `source` and `drafted_by`. Sources: developer-written; AI-drafted across the category × difficulty grid below; or **seeded by a KB card** (a card's problem inspires a new student idea; the card itself is evidence, never the example). Ideas are checked against protected ideas before evidence is fetched. | ideas file in the same format as `eval/m10/dev-ideas.json`; `similarity` · ready |
| 2. Profiles | Profiles vary per idea: beginner to strong skills, solo to team of 4, 2–20 h/week, 4–20 weeks, laptop, free GPU or paid, and all three goals. Some ideas get two contrasting profiles (the same idea feasible for one student and not another), kept in one split. | hand or seeded sampler · to build |
| 3. Requests with real evidence | The real M9 agents build the exact M10 request for each dimension from the 3,541-card KB, with `request_key` per row. Difficult cases are made by varying the evidence limit (1–2 items: thin; 0: none), by pairing supporting and contradicting cards (conflicting), and by the poison item (injection). | `m10_kaggle_bundle --ideas` · ready (difficulty variants: to build) |
| 4. Teacher drafts | The teacher answers with prompt `m10-prompt@v2` under the same JSON schema (constrained). Every draft passes `check_judgment`; an invalid draft is retried once, then dropped. Stored as `teacher_draft` with provider, model, prompt version and time. | teacher runner · **to build after approval** |
| 5. Balance | `coverage` against the targets below. Missing bands are filled with new ideas, never by editing scores. | `coverage` · ready |
| 6. Split | By idea, 80/20, after protected-idea and variant exclusion; review list resolved by a human. | `split` · ready |
| 7. Human review (≥ 60) | Stratified sheet, about 30 rows each. Corrections are re-validated. Only filled rows become `human_checked`. | `review-sheet`, `apply-review` · ready |
| 8. Export | Chat JSONL using the serving template and schema field order. | `export` · ready |

**Category × difficulty grid (at least one idea per cell where it makes sense):** education,
productivity, finance, health, developer tools, accessibility, social, marketplaces, AI/ML,
hardware/IoT, and unsafe or illegal ideas, each crossed with easy, stretch and impossible scope
for the given profile.

**Teacher approaches compared:**

| Approach | Quality | Cost | Privacy | Verdict |
| --- | --- | --- | --- | --- |
| Hosted API model (e.g. Groq `gpt-oss-20b`, paid Gemini) | Strong instruction following; strict schema on some models | Free tier likely enough for about 0.6M tokens (unverified) | Ideas are ours (not user data); evidence is public third-party text sent to the provider. **Needs approval.** | Recommended if you approve sending public excerpts |
| Open-weight 14B on Kaggle (Qwen3-14B or Qwen2.5-14B-Instruct, 4-bit) | Weaker than frontier APIs, much stronger than the 1.7B student | GPU quota only; estimated 2–4 h (unmeasured) | Nothing goes to a new party | Recommended fallback; Guide §6.1 says "hosted model", so record this as a deviation if chosen |
| Humans write all 300+ labels | Best | ~30+ hours each | None | Infeasible; humans check ≥ 60 instead |
| The M10 candidate labels its own data | Circular | Free | None | Rejected |

Teacher labels are AI judgments, not ground truth. They may share the teacher's biases, and the
tools never report them as human-checked.

**Data in the public repository.** Project §6 asks for "fine-tuning data and scripts" in the
repository, but examples contain third-party excerpts. Proposed (needs your decision): commit
*dehydrated* examples (idea, profile, request key, evidence **ids**, target, provenance), and
rebuild the quotes from the KB snapshot at export time. This is not implemented.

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
