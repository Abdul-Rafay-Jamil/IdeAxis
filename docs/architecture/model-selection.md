# M10 model selection (Batch 5A)

The brief asks for a 1B–3B model fine-tuned with LoRA/QLoRA and served from its own container
(Project §4, Guide §6.2). This page records the candidates, the licence checks and what has
**actually been measured**.

**Status (2026-12-04): Qwen3-1.7B is the provisional preferred candidate** for output
compliance and evidence grounding (see the Kaggle benchmark below). This is **not** a claim of
better scoring accuracy: no human-labelled request exists yet, so MAE and within-1 are
unavailable. The final choice waits for the blind-labelled dev comparison described at the end.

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
2. **Dev comparison with human expected scores** (separate from the golden verdict set and from
   training). Ideas: [`eval/m10/dev-ideas.json`](../../eval/m10/dev-ideas.json), 12 AI-drafted,
   unlabelled ideas written to cover strong, weak, conflicting and insufficient evidence,
   feasibility constraints and risk cases across all six dimensions. Procedure:
   1. `python -m scripts.m10_kaggle_bundle --ideas eval/m10/dev-ideas.json --name
      ideaxis-m10-dev-bundle --out E:/ideaxis-artifacts/m10/dev` (real M9 requests, real KB
      evidence, `request_key` per row).
   2. `python -m scripts.m10_dev_set sheet <dev bundle> --out E:/.../dev-<handle>.csv`, once per
      developer. The sheet shows the idea, profile, features, rubric anchors and evidence. It
      shows **no model output** (blind labelling), and every reviewer column is blank.
   3. Each developer fills their own sheet independently: `expected_abstain`, `expected_score`
      (0–5, steps of 0.5), optional `expected_confidence`, `relevant_evidence_ids`, gate fields
      when asked, `evidence_situation` (strong, weak, conflicting, insufficient or none) and a
      short reason with **no quotes from the evidence**.
   4. `python -m scripts.m10_dev_set apply <dev bundle> dev-momin.csv dev-rafay.csv --out
      eval/m10/dev-labels.json`. Two labels that agree on abstention and lie within 0.5 become
      `agreed` (mean score). Anything else is `needs_reconciliation` and has no target until a
      reconciliation row signed `momin+rafay` is applied with `--reconciled`. The output
      reports inter-reviewer agreement.
   5. Rebuild the dev bundle with `--labels eval/m10/dev-labels.json` (targets attach only to
      the exact request each person saw) and run the notebook for both candidates. It then
      reports MAE, within-1, abstention agreement, valid JSON, real-id share, latency and GPU
      seconds per request.
3. Laptop CPU check of the GGUF serving form of the winner (`--runtime-url` smoke test).
4. Record the decision here with the measurements, the date and both names. The dev ideas
   never enter training (`m10t_dataset split --exclude eval/m10/dev-ideas.json`) and never enter
   the golden set (`golden_set check --against eval/m10/dev-ideas.json`). The golden set is
   **not** used to choose the model.

Guide §6.3 (base against fine-tuned against hosted on hand-checked examples) is a later, separate
evaluation on the human-checked M10t holdout.
