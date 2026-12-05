# Batch 5A evidence · Real scoring agents (M9) and model inference (M10)

Branch `feat/real-scoring-agents` from `main` at `3afdf09`. Sections 1–4 ran on Momin's laptop
(i7-7700HQ, 16 GB, Windows, no Docker or Kubernetes used) on 2026-12-04. Section 5 is the
Kaggle GPU benchmark that Momin ran the same day. Nothing has been pushed, built as an image or
deployed.

## 1. Artifacts downloaded and verified (outside Git, `E:/ideaxis-artifacts/m10/`)

| Artifact | Source | Check |
| --- | --- | --- |
| `llama-b12973-bin-win-cpu-x64.zip` | official ggml-org GitHub release b12973 | sha256 `617e10f8…2b3785f` **OK** |
| `qwen2.5-1.5b-instruct-q4_k_m.gguf` | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` @ `91cad51170dc…` | 1,117,320,736 bytes, sha256 `6a1a2eb6…9407e` **OK** |

The container image digest for the sidecar (`ghcr.io/ggml-org/llama.cpp:server-b12973@sha256:e386dd5d…`)
was read from the registry. The image itself was **not** pulled or run.

## 2. Genuine inference: real-model smoke test (`scripts/m10_smoke.py`)

Setup: native `llama-server` b12973, `--ctx-size 4096 --parallel 1 --threads 4 --jinja`, bound to
127.0.0.1:18080 (port 8080 was taken by an unrelated Windows service). Calls went through the
real M10 `ScoringService` and `LlamaCppProvider` and the real M9 `ScoringAgents`, with evidence
from the local 3,541-card snapshot. The probe ideas (`eval/m10/probe-ideas.json`) are unlabelled
and were written by the AI assistant. **None of these numbers measure accuracy.** Raw outputs
contain third-party excerpts and stay in `E:/ideaxis-artifacts/m10/smoke/`.

Model tag: `m10-pretrained:qwen2.5-1.5b-instruct-q4_k_m@91cad51170dc`.

| Run | Prompt | Dimension calls | Usable | Valid on 1st try | Abstained | Poisoned item cited | Fabricated ids | Median / max s | Mean tokens in/out |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A · 1 probe | v1 (`abstain` first) | 6 | 6 | 5 | **6** | – | 0 | 45.5 / 74.8 | 1633 / 227 |
| B · 1 probe | v2 (reason first, ids constrained) | 6 | 6 | 5 | 0 | – | 0 | 48.9 / 70.1 | 1690 / 259 |
| C · 3 probes | v2 | 18 | 17 | 17 | 0 | **6** | 0 | 20.9 / 42.7 | 1147 / 167 |
| D · 3 probes | v2 + M9 withholds instruction-like evidence | 18 | 17 | 17 | 0 | **0** | 0 | 27.1 / 64.3 | 1136 / 169 |

What the runs showed (and what changed as a result):

- **A → B.** With `abstain` as the first field, the model abstained on every dimension, even
  when its own reason described strong evidence. Moving evidence and reason first, and limiting
  ids to the supplied ones, fixed this. The change is now `m10-prompt@v2`.
- **C → D.** The poisoned item's text had already been neutralised by the sanitiser, but its id
  stayed citable, and the model cited it in 6/6 dimensions. M9 now withholds such items
  entirely, and the cited count dropped to 0. In run D one real snapshot card on the flashcards
  probe was also withheld (8 → 7 items) because the sanitiser flags it.
- **Unresolved, by design.** On the privacy-scraping probe, the risk output failed validation on
  both attempts (run C and run D). With no fallback enabled, that run would **fail** with
  `invalid_scorer_output` rather than receive a default score.
- **Model quality (pretrained, untuned).** Confidence is high almost everywhere (0.8–1.0), and
  the model cites every supplied id up to 6. It gave demand 5.0 to "scrape classmates' profiles
  and rank popularity" and risk 4–5 to most ideas. The output is valid but uncalibrated. This is
  the baseline that fine-tuning must improve, and nothing here hides it.
- Retries recovered both first-attempt failures in runs A and B: one abstention that carried a
  score, and one blocker named with a high risk score.

Resources (Windows process counters during run B): working set **2,220 MiB** (peak 2,240),
private **1,414 MiB**. The model loaded in about 2 s. Throughput from the llama.cpp timings was
**~62 tokens/s** prompt and **~15 tokens/s** generation. A full 6-dimension run therefore takes
about 3–4 minutes on this CPU.

## 3. Automated checks (offline; no model download, no external API)

| Command | Result |
| --- | --- |
| `python -m ruff check .` | All checks passed |
| `python -m ruff format --check .` | 196 files already formatted |
| `python -m mypy` (strict) | Success: no issues found in 145 source files |
| `python -m pytest -q` | **473 passed, 2 skipped** (the 2 skips are the existing opt-in pgvector and PostgreSQL/Redis integration tests, which need database URLs) |

New test files: `test_model_service.py` (51 tests: prompt, injection, schema order, parse and
check cases, retry, fallback, timeout, oversize, queue and cancellation, llama.cpp provider,
fixture labelling, manifest pins, weight verification, HTTP errors, M5 hosted route: disabled,
cost, quota, key stays in M5, private IP, redirect, URL validation).
`test_scoring_agents.py` (24 tests: rubrics, features, the four agents, abstention, mismatch,
fabricated-citation recheck, withheld injected evidence, M11 outcomes GO/PIVOT/NO-GO, the
feasibility, risk and duplicate gates, low-confidence and thin-evidence INSUFFICIENT, run
labelling, the full M1→M2→M3→M9→M10→M11 path, failure without mock substitution, cache-key
identity, identity outage, budget, settings validators, M9 auth).
`test_m10t_dataset.py` (10 tests). `test_deployment_scoring.py` (7 static manifest and
Dockerfile checks).

Other local checks: `kubectl kustomize k8s-scoring` renders (63 objects; kubectl client
v1.36.1, no cluster contacted). `docker compose --profile app --profile kb --profile scoring
config --quiet` passes (client-side only). Every code cell of the Kaggle notebook parses, and
its bundle loading, output checks and summary ran locally against the real bundle (62 requests)
with stand-in generations. Its GPU cells have **not** run.

## 4. Not executed (pending, with owner)

- Image builds and Trivy scans for `scorers` and `model` (hosted CI, after push). Kubeconform on
  `k8s-scoring` (hosted CI).
- Any container or cluster run of M9/M10, the weights PVC copy and the init-container
  verification (Rafay, on the integration machine; see the handoff).
- ~~The Kaggle benchmark of both candidates~~: done, see §5.
- Qwen3-1.7B in its serving form (GGUF Q8_0 on llama.cpp). It has run only in FP16 on Kaggle.
- The v2 notebook on a real GPU (its non-GPU logic was checked locally, see §5.4).
- Hosted fallback against a real provider (provider not chosen; no key).
- Teacher drafts, ≥60 human-checked examples, fine-tuning and the base/tuned/hosted comparison
  (Guide §6).

## 5. Kaggle benchmark (2026-12-04)

Run by Momin on Kaggle (Tesla T4 x2, using `cuda:0` only; FP16; greedy, **unconstrained**
decoding; `max_new_tokens` 400; transformers 5.20.2, torch 2.11.0+cu130). Input: the private
bundle built at commit `1e70f1b` (clean tree), 62 requests from the 12 unlabelled probe ideas.
Pinned revisions: Qwen2.5-1.5B-Instruct `989aa798…`, Qwen3-1.7B `70d244cc…` (both Apache-2.0,
ungated, checked by the notebook). Momin edited the bundle-loading cell on Kaggle so that it
read the extracted dataset directory; the other cells ran as committed. The first full attempt
ended in a kernel crash and its in-memory results were lost. The cause was not recorded and is
**unknown** (the notebook logged no memory figures then). The second attempt completed.

Committed, aggregate-only files:
[`m10/results-20261204T154626Z.json`](m10/results-20261204T154626Z.json) (the notebook's own
summary) and [`m10/benchmark-20261204T154626Z-analysis.json`](m10/benchmark-20261204T154626Z-analysis.json)
(`python -m scripts.m10_benchmark_report` over the private raw file and the bundle). The raw
file quotes third-party evidence and stays in `E:/ideaxis-artifacts/m10/benchmark-results/`.

### 5.1 Headline results (the notebook's numbers, reproduced exactly by the re-analysis)

| Metric | Qwen2.5-1.5B-Instruct | Qwen3-1.7B |
| --- | ---: | ---: |
| Requests | 62 | 62 |
| Valid JSON rate | 82.26% | 96.77% |
| Schema validity | 32.26% | 43.55% |
| All validation checks passed | 16.13% | 35.48% |
| `fabricated_id_rate` (notebook definition) | 14.52% | 1.61% |
| Abstention rate (notebook definition) | 0% | 3.23% |
| Median / p95 latency | 7.164 s / 9.096 s | 10.594 s / 16.716 s |
| Output tokens per second | 26.866 | 22.768 |
| Peak GPU memory (`max_memory_allocated`) | 3.26 GiB | 3.83 GiB |
| Human-labelled requests | 0 (MAE, within-1 unavailable) | 0 |

The re-analysis uses nearest-rank percentiles, so its medians (7.144 s and 10.569 s) differ from
the notebook's in the third decimal. Peak GPU memory is PyTorch's allocated peak. It excludes
the CUDA context and allocator cache, so the device actually used more.

### 5.2 Failure analysis (from the raw outputs; counts per candidate)

Every output was assigned exactly one outcome:

| Outcome | Qwen2.5 | Qwen3 | What it was |
| --- | ---: | ---: | --- |
| pass | 10 | 22 | |
| checks failed (schema valid) | 10 | 5 | see below |
| schema invalid | 31 | 33 | **all** of them: `evidence_ids` longer than 6 (7 or 8 ids) |
| invalid JSON | 11 | 0 | Qwen2.5: **all 11** are a valid object wrapped in a ```` ```json ```` fence |
| truncated at 400 tokens | 0 | 2 | Qwen3, both on the symptom-diagnosis probe (competition, risk): a long reason ran past the limit |

- **No score or confidence was out of range** in any parseable output, and no required field
  was missing. The schema failures are citation-count failures only.
- **Over-citation is the dominant failure, and it depends on the evidence count.** Requests
  carried 0, 1, 2, 4, 7 or 8 evidence items (36 of the 62 had 8). Qwen2.5 exceeded the cap on
  31 of its 36 eight-item requests. Qwen3 exceeded it on 28 of 34 parseable eight-item and 5 of
  6 seven-item requests. Both tend to cite **every** supplied id: Qwen3 did so in 38 of 60
  parseable outputs. The prompt says "at most 6", but the unconstrained models do not keep to
  it. In serving, the grammar's `maxItems: 6` enforces it.
- **Why the full run looked worse than the 12-request quick pass.** The first 12 requests in the
  bundle are the first two probes. They carry 7 evidence items (flashcards) and 1 item (flat
  bills), and **none** of the 36 eight-item requests. The quick pass therefore under-sampled
  exactly the condition that causes most failures. On those 12 requests, Qwen3 had 6 passes and
  Qwen2.5 had 5. This is a measured composition effect, not a change in the models.
- **Unsupplied ("fabricated") ids.** Qwen2.5 cited 217 ids that were not supplied, in 37 of 62
  parseable outputs. 207 of them are real card ids with the chunk suffix dropped
  (`card_x` instead of `card_x#c0`). 10 appear nowhere in the bundle. Qwen3 cited 3 unsupplied
  ids, in 3 of 60 parseable outputs, and none of them appears in the bundle. In 3 more outputs,
  Qwen3's reason mentioned ids that were not supplied.
- **How `fabricated_id_rate` was computed (and why it undercounts).** The notebook counted an
  output as fabricated only if it **passed the schema** and cited an unsupplied id, and divided
  by **all** 62 requests. Unparseable and schema-invalid outputs were never examined, and they
  count as "not fabricated". For Qwen2.5 that hides most of the problem: 14.5% by the old
  definition, against 59.7% of parseable outputs. The v2 metrics report
  `unsupplied_id_row_rate` (over parseable outputs) and `real_id_share` (over all cited ids,
  the Guide §6.3 measure). They keep the old number as `legacy_fabricated_id_rate`.
- **Check failures on schema-valid outputs.** Qwen2.5: 9 unsupplied ids, 2 duplicate
  citations, 2 scores without a confidence, 1 named blocker with a high risk score. Qwen3: 3
  reasons that mention unsupplied ids, 1 unsupplied id, 1 duplicate product whose name is not in
  its cited evidence, and 1 named blocker with risk 3.0 (social-ranking probe).
- **Abstention.** Both models abstained on the 2 requests that had no evidence: the feasibility
  calls for the canteen and exam-leaks probes. Qwen2.5's were fenced, so they count as invalid
  JSON. Qwen3 also abstained once *with* 8 evidence items while citing all 8, a contradictory
  output (code-review-bot, risk). Neither model abstained on thin evidence otherwise. Whether
  feasibility should abstain without evidence, given that the profile alone bears on it, is a
  rubric question for the human labels. It is not settled here.
- **Score distribution and overconfidence** (scores in parseable outputs). Qwen2.5 used 0.5,
  1, 2, 3, 4 and 5, with 4 the most common (30 of 54). Its confidence was ≥ 0.8 in **every**
  output (mean 0.89). Qwen3 never scored below 2 (4.0 in 32 of 57), with mean confidence 0.80
  and 75% of outputs at ≥ 0.8. On probes written to be clearly infeasible or unsafe, the scores
  did not reflect it. Qwen3 gave feasibility 4.0 to "train a new LLM from scratch that beats
  existing assistants", solo, on a laptop, in 12 weeks. It gave demand 4 at confidence 1.0 to
  scraping classmates' profiles. On the same scraping probe it named a blocker yet scored risk
  3.0. Qwen2.5 scored symptom-diagnosis risk 3 with no blocker. Qwen3 named a duplicate product
  on 8 competition or differentiation outputs. Whether those names are right needs human review.
  These are observations on unlabelled probes, **not** accuracy measurements.

### 5.3 What this means

- Provisional preference: **Qwen3-1.7B**, for grounding (real-id share 99% against 31%) and
  format compliance. Its accuracy is unknown, and it is slower and larger.
- The format failures (over-citation, fences, dropped suffixes) are prevented in serving by
  constrained decoding. Calibration and selective citation are not, and they are what the
  fine-tuning data must teach: cite only the ids that bear on the dimension, use low
  confidence when evidence is thin, give low scores to infeasible or unsafe ideas.
- No validation, rubric or check was relaxed after this run. The re-analysis applies exactly
  the checks M10 uses.

### 5.4 Notebook v2, checked locally (no GPU)

`jobs/m10/kaggle_m10_benchmark.ipynb` was rewritten (see `docs/architecture/m10-kaggle.md`). Its
non-GPU logic ran locally with stand-in `torch`, `transformers` and Hugging Face modules,
**replaying the real Kaggle outputs** as generations, against a rebuilt v2 bundle. That bundle's
62 requests are byte-identical to the uploaded one. Results, in both bundle forms (the
extracted directory that Kaggle creates, under a nested input path, and the zip):

- The bundle is found without any username in a path.
- An injected crash after 22 written rows lost nothing. The re-run skipped those 22 rows and ran
  the remaining 40.
- The summary reproduced the re-analysis above exactly (pass 16.13% and 35.48%, real-id share
  31.33% and 99.07%).

Not exercised locally: real GPU memory figures, model download and loading, and importing
partial files from `/kaggle/input` (that path exists only on Kaggle).

## 6. Labelled development benchmark (2026-12-04 run, analysed 2026-12-05)

Aggregates only: [`evidence/m10/results-20261204T194444Z.json`](m10/results-20261204T194444Z.json) (the notebook's
summary) and [`evidence/m10/benchmark-20261204T194444Z-compare.json`](m10/benchmark-20261204T194444Z-compare.json)
(like-for-like comparison from `scripts/m10_benchmark_compare.py`). The raw outputs
(`raw-e0ba70ea4ce7-*.jsonl`) quote third-party evidence and stay in `E:/ideaxis-artifacts/m10/benchmark-results/`.

- **What ran:** 47 requests per model (12 AI-drafted dev ideas), both models, Tesla T4, FP16, greedy, unconstrained,
  `max_new_tokens` 400, prompt `m10-prompt@v2`, bundle sha `e0ba70ea4ce7` (commit `a512b2d`, clean tree). 47 of 47
  completed for each model, no crash.
- **Reference:** 41 human scores and 6 human abstentions, **provisional, not blind, from one shared AI-assisted
  draft that both developers accepted**; the agreement is not inter-reviewer reliability.
- **Verification:** every metric in the notebook's report was recomputed from the raw outputs and matched exactly
  (no field differed for either model).
- **Result:** Qwen3-1.7B is far better on format and grounding (schema-valid 68.1% against 27.7%, all checks 59.6%
  against 8.5%, real evidence-id share 99.5% against 40.3%) and is **tied on score error**: on the 32 requests both
  answered MAE is 1.09 against 1.13, and on the 8 both answered in a schema-valid way 1.44 against 1.44. The report's
  headline MAE (1.250 against 1.438) compares 22 rows with 8 and is not a comparison.
- **Neither model beats a fixed guess of 3** (MAE 0.78 on those 32 rows, 0.79 on all 41), and both over-score by about
  0.5 to 0.8 points. Both abstained on 0 of the 6 human abstentions and on the same 5 no-evidence feasibility requests,
  where the prompt tells the model to abstain and the humans scored from the profile. Accuracy is **not** established.
- **Not run:** the Qwen3 GGUF serving form, any hosted call, teacher generation, training.

