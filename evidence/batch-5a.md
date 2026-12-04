# Batch 5A evidence · Real scoring agents (M9) and model inference (M10)

Branch `feat/real-scoring-agents` from `main` at `3afdf09`. Everything here ran on Momin's laptop
(i7-7700HQ, 16 GB, Windows, no Docker or Kubernetes used) on 2026-12-04. Nothing has been
pushed, built as an image, deployed or run on Kaggle.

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
- The Kaggle benchmark of both candidates (Momin present, GPU quota).
- Qwen3-1.7B inference of any kind.
- Hosted fallback against a real provider (provider not chosen; no key).
- Teacher drafts, ≥60 human-checked examples, fine-tuning and the base/tuned/hosted comparison
  (Guide §6).
