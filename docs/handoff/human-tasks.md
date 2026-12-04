# Human tasks for Momin and Rafay (after Batch 5A)

> **Update 2026-12-05:** the golden-set steps are now in **[golden-tasks.md](golden-tasks.md)** (slots per developer, commands,
> what counts as done) and the teacher and training decisions in **[batch-5b-decisions.md](batch-5b-decisions.md)**.

**Your judgments are needed now.** No label, score, verdict or approval below was written by the AI
assistant, and none is pre-filled. Time figures are **estimates**, not measurements.

## 1. Compulsory academic requirements against optional enhancements

| Item | Status | Why |
| --- | --- | --- |
| **Golden verdict set**: human verdicts for your own labelled ideas, independent labels where possible, a note of who labelled what, kept out of training (Guide §10) | **Compulsory** (the report needs before and after confusion matrices) | Plan: 24 cases. The documents set **no minimum size**. |
| **≥ 60 human-checked training examples** (Guide §6.1, Project §4) and ≥ 300 examples in total | **Compulsory** | Later: needs teacher drafts first. |
| **Hosted fallback** to a hosted model, with a logged fallback (Project §4 M10) | **Compulsory** | The provider is not chosen. This is a **decision now**, the build comes later. |
| **Base, fine-tuned and hosted comparison** on hand-checked examples (Guide §6.3) | **Compulsory** | Later. |
| Fine-tuning **data and scripts in the repository** (Project §6) | **Compulsory** | Needs the data-location decision below. |
| **Dev-set labels** (12 ideas) to choose between Qwen2.5 and Qwen3 | *Optional enhancement*: no document asks for it | It is the only way to choose the model on accuracy instead of format. Without it, the choice rests on format and grounding only. |
| Pilot of the teacher on the dev set | *Optional enhancement* | Tells you whether the teacher's drafts are worth checking. |
| `opt_` columns in the golden sheet | *Optional enhancement* | Explain wrong verdicts; may stay blank. |
| 24 golden cases instead of a larger set | Our choice, not a requirement | Expand later. |

## 2. The files, with exact paths

**Ready now (private, outside Git, blank, no model output):**

| Path | For |
| --- | --- |
| `E:\ideaxis-artifacts\m10\dev\dev-brief.md` | Both: rubrics once, then 12 ideas with profile and evidence |
| `E:\ideaxis-artifacts\m10\dev\dev-sheet-momin.csv` | Momin: 12 rows, one per idea |
| `E:\ideaxis-artifacts\m10\dev\dev-sheet-rafay.csv` | Rafay: the same blank sheet |
| `E:\ideaxis-artifacts\m10\dev\ideaxis-m10-dev-bundle.zip` | The merge step (47 requests) |
| `E:\ideaxis-artifacts\m10\dev\dev-sheet-{momin,rafay}-reviewed.csv` | **Done 2026-12-05:** both reviewed sheets (accepted from one AI-assisted draft, not blind) |
| `E:\ideaxis-artifacts\m10\dev\ideaxis-m10-dev-labelled-bundle.zip` | **Upload this to Kaggle** (47 requests, each with its provisional reference) |

**Ready now (in the repository, blank):**

| Path | For |
| --- | --- |
| `eval/golden/case-slots.csv` | 24 slots with the coverage plan; authors fill the right-hand columns |
| `eval/m10/dev-ideas.json` | The 12 dev ideas (AI-drafted, unlabelled; replace any before labelling) |
| `docs/academic/golden-set.md` | Requirements, the plan, the column guide and the workflow |
| `docs/architecture/model-selection.md` | The dev-set workflow and why |
| `docs/architecture/hosted-provider-options.md` | Groq and Kaggle teacher research and the decisions needed |
| `docs/architecture/m10t-dataset.md` | The 360-example plan, quality gates and teacher options |

**Cannot exist yet (and why):** the golden worksheets (they need your cases and a retrieval run
over them), and the training review sheets (they need teacher drafts, which need the approvals).

## 3. The simplest order of work

1. **Decisions** (both, 15-30 min, can be a call). Write the answers in ADR 007 §6.
   1. Hosted fallback and teacher: Groq `gpt-oss-20b` (recommended) or none?
   2. May **public** knowledge-base excerpts be sent to that provider for teacher drafts? If not, the teacher runs privately on Kaggle (a recorded deviation from "hosted model").
   3. May the dehydrated training examples (idea, profile, evidence ids, target, provenance, **no quotes**) be committed? Project §6 asks for the data in the repository.
2. **Dev-set labels. Done 2026-12-05, provisionally:** both of you accepted one AI-assisted draft
   (not blind, not independent; see [model selection](../architecture/model-selection.md)). The next step is the labelled Kaggle run
   ([guide](../architecture/m10-kaggle.md#running-the-labelled-dev-benchmark-one-candidate-per-session-is-fine)).
   The original instructions for independent labelling follow, for any blind relabel (each, about 1.5-2.5 h, **independently**). Read the rubric section of
   `dev-brief.md` once. Then per idea fill your own row in your own sheet: `reviewer`,
   `labelled_blind` = `yes`, and one cell per dimension (0-5 in steps of 0.5, or `abstain`). Cells
   marked `n/a` are not asked: leave them. Optional: `opt_evidence_situation`, `opt_note`. Save as
   **CSV**. Then run the merge from [model selection](../architecture/model-selection.md), reconcile
   the disagreements together, and **tell the assistant**, so that the dev bundle can be rebuilt
   with the labels and the Kaggle run done with Momin present.
3. **Golden cases** (each, about 1 h). Fill **your own 12 rows** (`author` = you) of
   `eval/golden/case-slots.csv`. The `source` column is required. Commit your rows, then
   `golden_set import-slots` and `check` ([steps 1-2](../academic/golden-set.md#workflow-simplest-practical-path)).
4. **Golden labels** (each, about 2-4 h for 24, **independently**; then about 1 h together to reconcile).
   Fill the four compulsory columns (`reviewer`, `labelled_blind`, `expected_verdict`,
   `reasoning`). Ignore the `opt_` columns unless useful. Do not look up case ids in the plan.
   **Tell the assistant when the merge is done.**
5. **After the decisions in step 1:** the pilot of the teacher on the dev set, then the full
   drafts, then **60 checked examples (about 30 each, about 1-2 h each)**. The assistant builds
   the review sheet, and you fill in `reviewer`, `decision` and, if needed, the corrections.

Steps 2 and 3 can run in parallel. Step 4 needs step 3. Nothing here needs the cluster.

## 4. Rules that protect the evaluation (please keep them)

- Label **before** you see the other person's sheet, any model output or any M11 output.
- A label is yours alone: never paste in a score from an AI assistant, and do not ask one to "improve" a case.
  If an AI drafted an idea text, say so in `source`.
- Golden worksheets and the dev brief contain third-party excerpts. Keep them out of Git and public places. The dev
  **sheets** hold no excerpts (the brief does), and the labels files hold only keys, scores, handles and short notes.
- Golden and dev ideas never enter training, including paraphrases. List any you know of in `variants`.
