# M10 prompt v3, the teacher pipeline and fine-tuning (Batch 5B implementation)

**Status 2026-12-05.** Implemented and tested **without any provider call, key, GPU or training run**. Nothing in
this document has produced a teacher draft, a trained adapter or a v3 benchmark number. Decisions D1 to D11 were
approved by both developers (reported by Momin; see [batch 5B decisions](../handoff/batch-5b-decisions.md)).

## 1. Prompt v3 and the shared contracts

| Item | What changed (all additive; v2 is the default and unchanged) |
| --- | --- |
| Prompt | `m10-prompt@v3` in `services/model/prompt.py`: rules 6 and 7 replaced, 7a (feasibility from the profile) and 7b (legal or safety risk) added; a `basis` output field. `render(request, version)` and `json_schema(request, version)` default to v2. A test pins the v2 rules by hash. |
| `ModelJudgment.basis` | `"evidence"` (default) or `"profile"`. A profile basis is allowed only for feasibility, only when the prompt version is v3, with no evidence id, `confidence <= 0.6` and `estimated_build_hours` present. |
| `DimensionScore` | New `basis` and `evidence_ids` may be empty **only** for a profile-based feasibility score. An evidence-based score still needs at least one id. `schema_version` stays 1 (additive). |
| `check_judgment(..., allow_profile_basis)` | False by default. M10 and M9 pass true only under v3. Abstaining with a named blocker stays valid. |
| Selection | `IDEAXIS_MODEL_PROMPT_VERSION` and `IDEAXIS_SCORERS_PROMPT_VERSION`, both default v2. They must match: M9 refuses a response that names another version. `ModelScoreResponse.prompt_version` is additive. |
| M9 | Under v3 the risk agent also reaches the model without evidence, so a plain blocker is not lost. Evidence-dependent dimensions still abstain without evidence and never call the model. |
| M11 | Unchanged. The evidence gate counts the independent sources of `VerdictRequest.evidence`, so a profile score cannot count (tested). |
| M5 (D6) | `IDEAXIS_TOOLS_INFERENCE_REASONING_EFFORT`, `..._TOKEN_PARAM` (`max_tokens` or `max_completion_tokens`), `..._STRICT_SCHEMA`, and a cap up to 8192 tokens (`HostedInferenceRequest.max_tokens` widened from 2048). All default to the old behaviour. |

The 13 scenarios of `eval/m10/prompt-v3-scenarios.json` are implemented in `tests/test_prompt_v3.py`. They fix the
prompt text, the constrained-decoding schema, the validators and M9/M11 with scripted judgments. **Whether a real
model follows the rules is measured by a v3 benchmark that has not been run.** The served default stays v2.

## 2. Teacher dataset pipeline (`scripts/m10t_*.py`; every file lives outside Git)

1. **Ideas.** Ideas are written by developers or AI-drafted and labelled (`drafted_by`). Current seed:
   124 AI-drafted ideas (`E:/ideaxis-artifacts/m10t/ideas.json`), 11 categories, easy, stretch and impossible.
2. **Check.** `python -m scripts.m10t_requests check ideas.json --protect <golden.json> --protect eval/m10/dev-ideas.json --protect eval/m10/probe-ideas.json`
   blocks any idea that is, or closely resembles, a golden, dev or probe idea, and any training idea that is a reworded
   copy of another. Result for the seed: 0 blocked, 0 near-duplicates, 3 listed for a human paraphrase look.
3. **Requests.** `... build ideas.json --protect ... --out requests.jsonl` builds the exact M10 request for every
   dimension with the real M9 agents (v3) and the local knowledge base. It makes no model call. Profiles and evidence
   situations (strong, weak, none, poisoned) are deterministic from a seed; the situations are re-measured from the
   result. `probe` prints per-idea evidence counts for authors.
4. **Plan.** `python -m scripts.m10t_teacher plan requests.jsonl --price-in .. --price-out .. --daily-tokens ..`
   estimates tokens, cost and days. No call is made.
5. **Pilot, then full run.** `run` calls M5 (`/internal/inference`) only. It is refused unless `--live`,
   `--provider-terms-reviewed` and `--zdr-confirmed` are all given. Every attempt (raw text, tokens, cost) is appended and
   fsynced; a finished request is never repeated; a torn line is redone; budgets stop the run (`--max-cost-usd`,
   `--daily-tokens`, `--max-requests`, `--rpm`); transport errors retry with backoff and `Retry-After`; a refusal or
   repeated failures stop it. An invalid draft gets exactly one corrective retry, then is recorded as rejected.
6. **Validation** of each draft: bare JSON, schema, the M10 deterministic checks (fabricated or uncited ids, score
   without evidence, gate fields), plus teacher-only rules (no citation of the injected item, confidence reduced on thin
   evidence, a profile score must say so, the reason mentions a cited id).
7. **Assemble** (`assemble`) turns accepted drafts into `TrainingExample`s with origin `teacher_draft`; **benchmark-raw**
   writes the same answers in the benchmark format, so the teacher can be scored against the dev reference like any
   candidate (the compare tool refuses to mix it with v2 results).
8. **Splits and gates.** `m10t_dataset split --golden golden.json --exclude eval/m10/dev-ideas.json --exclude eval/m10/probe-ideas.json --dev-share 0.1 --test-share 0.1`
   gives idea-disjoint train, validation (`dev`) and `test`. `verify-clean` re-checks every output file independently.
   `coverage --targets` states which quality targets are met.
9. **Human review.** `review-sheet --count 60 --between momin rafay` writes two disjoint sheets with blank reviewer
   columns; `apply-review a.csv b.csv` records only rows a person filled in. The human-checked examples of the `test`
   split are the evaluation set (`m10t_train_bundle eval`).

**Measured so far (local, no provider):** 124 ideas give **544 requests** (74 ideas with evidence, 50 without), 100 of
them with no evidence; the plan estimates about 0.9M input tokens and 0.2M output tokens, roughly USD 0.13 at the
Groq prices assumed in the command (USD 0.075 and 0.30 per million, **unverified**) and about 5.6 days at a 200K
tokens/day free limit (also unverified). At about 15% rejection that is about 460 usable examples, above the 360
target. The retrieval coverage limits the mix: 50 of 124 ideas retrieve nothing, so many requests are no-evidence ones.
The conflicting-evidence target (15) has **no automatic producer**; it needs hand-built requests.

## 3. Fine-tuning (`jobs/m10/kaggle_m10_finetune.ipynb`, `scripts/m10t_sft.py`)

Qwen3-1.7B at the pinned revision, **FP16 LoRA** (rank 16, alpha 32, all attention and MLP projections, 3 epochs,
learning rate 2e-4, effective batch 16, 2,048 tokens), automatic **4-bit QLoRA** fallback when a probe step runs out of
memory, no BF16 (T4). Before training it asserts the real tokenizer: EOS `<|im_end|>`, pad `<|endoftext|>`, the training
turn equals the serving prompt with thinking disabled plus the answer and `<|im_end|>`, and that loss falls on the answer
and the end token only. Records longer than the limit are dropped, never truncated. Checkpoints every 50 steps resume
automatically. It writes `training_record.json` (configuration, loss curves, GPU memory, runtime, versions, dataset
hashes; aggregates only) and a private adapter zip. `m10t_train_bundle train` refuses to build without a passing
protected-idea report. Unit tests cover the masking and template logic with a stand-in tokenizer; **the notebook itself
has not run.**

## 4. Equivalent evaluation of base, fine-tuned and hosted

Build one evaluation bundle from the human-checked `test` examples (`m10t_train_bundle eval ... --prompt-version m10-prompt@v3`).
Run it in `kaggle_m10_benchmark.ipynb` for `qwen3-1.7b` and `qwen3-1.7b-ft` (the adapter is merged; its hash is recorded
in every row), and add the hosted teacher through `m10t_teacher benchmark-raw`. All three use the same requests, prompt
version, greedy decoding and references; `m10_benchmark_compare` reports coverage, common-row MAE and the constant-guess
floor, and refuses mixed prompt versions. The reference is human-checked **teacher drafts**, a weaker standard than the
independent golden set, which stays untouched.

## 5. Not done

No provider account, key or call; no teacher draft; no training or v3 benchmark; no human review; D8 (dehydrated data in
Git) and D11 (deployment wiring) are not implemented; the notebooks have not run on a GPU.
