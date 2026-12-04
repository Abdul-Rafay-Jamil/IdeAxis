# M10 model selection (Batch 5A)

The brief asks for a 1B–3B model fine-tuned with LoRA/QLoRA and served from its own container
(Project §4, Guide §6.2). This page records the candidates, the licence checks and what has
**actually been measured**.

**Status (2026-12-04): Qwen3-1.7B is the provisional preferred candidate** for output
compliance and evidence grounding (see the Kaggle benchmark below). This is **not** a claim of
better scoring accuracy: no labelled run exists yet, so MAE and within-1 are unavailable.
Provisional human-reviewed references now exist (not blind; see the status near the end), and
the final choice waits for the labelled dev comparison described there.

## Candidates (facts from the official Hugging Face model cards, read 2026-12-04)

| Model | Params | Licence | Access | Context | Notes | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen/Qwen2.5-1.5B-Instruct | 1.54B (1.31B non-embedding) | Apache-2.0 | open | 32,768 (8,192 generation) | Card claims structured/JSON output. Official GGUF repo. | **Shortlisted** |
| Qwen/Qwen3-1.7B | 1.7B (1.4B non-embedding) | Apache-2.0 | open | 32,768 | Thinking mode on by default; IdeAxis disables it (`enable_thinking=False`). Official GGUF is Q8_0 only. | **Shortlisted** |
| Qwen/Qwen2.5-3B-Instruct | 3.09B | Qwen Research Licence (non-commercial) | open | 32,768 | Licence is incompatible with a possible startup use. | Rejected |
| meta-llama/Llama-3.2-3B-Instruct | 3.21B | Llama 3.2 Community Licence | gated | 128k | Gated access and a custom licence add friction for both developers and CI. | Rejected |
| HuggingFaceTB/SmolLM3-3B | 3B | Apache-2.0 | open | 64k | No official GGUF, so we would have to self-quantise and verify. | Not shortlisted now |

All candidates ship BF16 tensors. The T4 has no fast BF16, so Kaggle runs use **FP16**.

## Pinned artifacts (`services/model/models.json`)

| Id | Base revision | GGUF repository revision | Artifact | Bytes | SHA-256 |
| --- | --- | --- | --- | --- | --- |
| `qwen2.5-1.5b-instruct-q4_k_m` | `989aa7980e4c…` | `91cad51170dc…` | `qwen2.5-1.5b-instruct-q4_k_m.gguf` | 1,117,320,736 | `6a1a2eb6…9407e` |
| `qwen3-1.7b-q8_0` | `70d244cc86cc…` | `90862c4b9d27…` | `Qwen3-1.7B-Q8_0.gguf` | 1,834,426,016 | `061b54da…0cb1a` |

## Measured so far (laptop CPU, genuine inference)

Only Qwen2.5-1.5B q4_k_m has been run (llama.cpp b12973, i7-7700HQ, 4 threads, 4k context). The
numbers are in the [Batch 5A evidence](../../evidence/batch-5a.md). In short: the output is
valid JSON, and the M10 checks pass on almost every call. Real ids are cited, and no fabricated
id has appeared. Generation runs at about 15 tokens/s, roughly 20–70 s per dimension call, with
about 2.2 GiB resident. The scores are poorly calibrated: high confidence and the same number of
citations every time. This is the expected weakness of an untuned model and the motivation for
fine-tuning. Qwen3-1.7B has not been run on the laptop yet (it has been run on Kaggle; below).

## Kaggle benchmark, 2026-12-04 (run by Momin; Tesla T4, FP16, greedy, unconstrained)

Both candidates ran the same 62 probe requests (12 unlabelled, AI-written probe ideas; bundle
built at commit `1e70f1b`, clean tree; prompt `m10-prompt@v2`; `max_new_tokens` 400). Sources:
[`results-20261204T154626Z.json`](../../evidence/m10/results-20261204T154626Z.json) (the
notebook's own summary) and
[`benchmark-20261204T154626Z-analysis.json`](../../evidence/m10/benchmark-20261204T154626Z-analysis.json)
(the private raw outputs re-assessed locally with `scripts/m10_benchmark_report.py`; aggregates
only). Analysis: [Batch 5A evidence §5](../../evidence/batch-5a.md#5-kaggle-benchmark-2026-12-04).

| Metric (denominator) | Qwen2.5-1.5B-Instruct | Qwen3-1.7B |
| --- | ---: | ---: |
| Bare valid JSON (all 62) | 82.3% | 96.8% |
| Schema valid (all 62) | 32.3% | 43.5% |
| All M10 checks pass (all 62) | 16.1% | 35.5% |
| Outputs citing more than 6 ids (schema limit) | 31 | 33 |
| Outputs cut off at 400 tokens | 0 | 2 |
| Outputs wrapped in a code fence | 11 | 0 |
| Outputs citing ≥1 unsupplied id (parseable outputs) | 59.7% (37/62) | 5.0% (3/60) |
| Real evidence-id share (all cited ids, Guide §6.3) | 31.3% | 99.1% |
| Notebook `fabricated_id_rate` (old definition, see below) | 14.5% | 1.6% |
| Median / p95 latency per request | 7.16 s / 9.10 s | 10.57 s / 16.72 s |
| Output tokens/s | 26.9 | 22.8 |
| Peak GPU memory (PyTorch allocated) | 3.26 GiB | 3.83 GiB |
| Human-labelled rows; MAE; within-1 | 0; n/a; n/a | 0; n/a; n/a |

Why Qwen3-1.7B is preferred provisionally: it almost never cites an id that was not supplied
(1 of 3 unsupplied ids in 60 parseable outputs, against 217 for Qwen2.5, 207 of which are real
card ids with the `#c0` chunk suffix dropped), it never fences its JSON, and it passes all checks
twice as often. Its costs: about 48% slower per request and about 0.6 GiB more GPU memory in
FP16. Both models share the dominant failure (citing every supplied id, beyond the limit of 6),
and both are badly calibrated (see the evidence file). **Neither has been shown to score
accurately.**

Serving caveat: production M10 decodes with a JSON-schema grammar (id enum, `maxItems: 6`), which
makes the over-cap, fence and unsupplied-id failures impossible by construction. The benchmark
is deliberately unconstrained, so it measures how much the model itself complies (what
fine-tuning must teach), not what serving would emit. Qwen3-1.7B in its serving form (GGUF
Q8_0, llama.cpp, CPU) has **not** been run yet.

## How the choice will be made

1. Done: the unconstrained Kaggle comparison above (validity and grounding, no accuracy).
2. **Dev comparison with human expected scores.** It is separate from the golden verdict set and
   from training, and **the golden set is never used to choose the model.** The ideas are the
   existing [`eval/m10/dev-ideas.json`](../../eval/m10/dev-ideas.json) (12, AI-drafted and
   unlabelled; you may replace any before labelling). The real M9 agents turn them into **47**
   M10 requests: 7 ideas retrieve evidence and give 6 dimension requests each (5 with 8 evidence
   items, 2 with 2), and **5 ideas retrieve none** (`dev_beekeeping`, `dev_campus_rideshare`,
   `dev_voice_clone`, `dev_local_llm_tutor`, `dev_expense_splitter_crypto`), so the scorers abstain
   without calling the model and only **feasibility** reaches it. Those five test feasibility
   from the profile alone and the no-evidence behaviour. Risk and the competition and
   differentiation dimensions are therefore judged on 7 ideas only. If you want more coverage of
   those, replace some ideas before labelling, or add a second dev file later.

   **Files for the two developers (private, outside Git):**

   | File | What it is |
   | --- | --- |
   | `E:\ideaxis-artifacts\m10\dev\dev-brief.md` | Read-only, the same for both: the six rubrics once, then each idea with its profile, its evidence **once**, and the dimensions to judge. About 290 lines. |
   | `E:\ideaxis-artifacts\m10\dev\dev-sheet-momin.csv` | Momin's entry sheet: **12 rows (one per idea)** with one cell per dimension. |
   | `E:\ideaxis-artifacts\m10\dev\dev-sheet-rafay.csv` | Rafay's identical blank entry sheet. |
   | `E:\ideaxis-artifacts\m10\dev\ideaxis-m10-dev-bundle.zip` | The 47 exact requests (built at commit `7ddf773`); the labels were merged against it. |
   | `E:\ideaxis-artifacts\m10\dev\dev-sheet-{momin,rafay}-reviewed.csv` | The completed sheets (see the status below). |
   | `E:\ideaxis-artifacts\m10\dev\ideaxis-m10-dev-labelled-bundle.zip` | **The Kaggle upload:** the same 47 requests with the reference on each. |

   **How to complete it, efficiently (about 1.5-2.5 h each, 12 ideas).** Read the rubric section
   of the brief once. Then, per idea, read the idea, profile and evidence once and fill that
   row: `reviewer` (your handle), `labelled_blind` (`yes` only if you saw no draft or model
   score before scoring, otherwise `no`; the tool accepts both and records which), and one cell per dimension with a
   score 0-5 in steps of 0.5, or `abstain` if no supplied evidence bears on it. The cell is
   pre-marked `n/a` where the scorers never ask (no evidence retrieved): leave it. Optional:
   `opt_evidence_situation` (strong, weak, conflicting, insufficient or none) and `opt_note` (no
   quotes from the evidence). Do the work **independently**: neither of you sees the other's
   sheet, and neither sheet or brief shows any model output. Save as **CSV**.

   **Then merge:** `python -m scripts.m10_dev_set apply E:\ideaxis-artifacts\m10\dev\ideaxis-m10-dev-bundle.zip
   dev-sheet-momin.csv dev-sheet-rafay.csv --out eval/m10/dev-labels.json`. Two labels that agree
   on abstention and lie within 0.5 become `agreed` (the mean). Anything else is
   `needs_reconciliation` and has no target until you reconcile together: copy the rows, set
   `reviewer` to `momin+rafay`, fill the agreed scores and pass the file with `--reconciled`. The
   output reports agreement between you.

   **Compulsory against optional.** Nothing in the project documents asks for this dev set: it is
   our own protocol for choosing a model on evidence. It is **needed** before the model choice is
   called final. The ≥60 human-checked training examples (Guide §6.1) and the golden verdict set
   (Guide §10) are separate.
   **Status (2026-12-05): labelled, provisional, not blind.** Both developers reviewed all 12
   ideas and accepted one shared **AI-assisted draft** unchanged, as reported by Momin; the
   sheets are `dev-sheet-momin-reviewed.csv` and `dev-sheet-rafay-reviewed.csv` in the same
   private folder. The merge checked both against the bundle (idea text, profile, request keys,
   n/a cells) and gave **47 judgments: 41 scores and 6 abstentions**, and 25 preserved `n/a`
   cells per sheet. No score was changed. The two sheets are identical in all 72 cells, so the
   **100% agreement is not inter-reviewer reliability**: both reviewers started from the same
   draft and said `labelled_blind = no`. The merged file is `eval/m10/dev-labels.json`, graded
   `provisional_human_reviewed_development_reference`; its agreement block reports
   `independent: false`, `reliability: null` and the figures only under
   `concordance_not_reliability`. Treat the labels as **provisional development references, not
   independently established ground truth**. A model that scores close to them has matched an
   AI-assisted draft that two people accepted, not been shown accurate. A blind relabel of a
   subset by someone who has not seen the draft would be the way to firm this up.
3. Labelled comparison on Kaggle: the bundle `ideaxis-m10-dev-labelled-bundle.zip` holds the same
   47 requests the reviewers saw (verified request for request against the first dev bundle, same keys) with the
   target on each. Both candidates run on identical requests and references. The report keeps
   **numeric scores and abstention apart** and prints the denominator of every metric (see
   [Kaggle instructions](m10-kaggle.md)). The comparison is **not** run yet.
4. Laptop CPU check of the GGUF serving form of the winner (`--runtime-url` smoke test).
5. Record the decision here with the measurements, the date and both names. The dev ideas never
   enter training (`m10t_dataset split --exclude eval/m10/dev-ideas.json`) and never enter the
   golden set (`golden_set check --against eval/m10/dev-ideas.json`).

Guide §6.3 (base against fine-tuned against hosted on hand-checked examples) is a later, separate
evaluation on the human-checked M10t holdout.
