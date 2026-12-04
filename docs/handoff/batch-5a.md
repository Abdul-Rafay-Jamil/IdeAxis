# Handoff · Batch 5A · Real scoring agents (M9) and model inference (M10)

Branch `feat/real-scoring-agents` (from `main` at `3afdf09`). It is local only: not pushed, no
PR. PR #10 (Jenkins) is untouched and unmerged.

## Delivered (status)

| Item | Status |
| --- | --- |
| M10 service `services/model`: providers (llama.cpp, hosted via M5, labelled fixture), validation, retry, labelled fallback, bounded queue, accounting, weight verification | **Completed**, offline-tested. llama.cpp path **verified with genuine inference** natively. |
| M9 service `services/scorers`: four agents, six rubrics, features, rechecks, injected-evidence withholding | **Completed**, offline-tested and run against the real model. |
| M5 `/internal/inference` hosted route | **Completed** offline. **Unverified** against any real provider (none chosen). |
| M3 `scorer_provider=m9`, scorer identity in the cache key, spend and fallback trace; M2 `scoring_mode=model` labels | **Completed**, tested in-process. |
| M10t schema and dataset tooling, review sheet, plan | **Completed** (tooling). **No data, labels or training yet.** |
| Kaggle notebook and private bundle builder | v1 **ran on Kaggle** for both candidates (Momin, 2026-12-04; [results](../architecture/model-selection.md)). v2 (bundle discovery, crash-safe rows, resume, memory logging) **verified locally only**, not yet on a GPU. |
| Benchmark analysis, shared metrics module | **Completed** ([evidence §5](../../evidence/batch-5a.md#5-kaggle-benchmark-2026-12-04)). Qwen3-1.7B provisionally preferred; no accuracy measured. |
| Dev-set labelling tool, golden-set tooling, leakage guard | **Completed** (tooling). **No case, label or human judgment exists.** |
| Batch 5B pipeline, hosted provider options | **Designed / researched only.** Nothing generated, no account or call. |
| Dockerfiles, `k8s-scoring` overlay, Compose `scoring` profile, CI matrix | **Written, unverified.** Not built, scanned or deployed. |

## Touched shared contracts (please review)

- `shared/schemas/scoring.py`: `ScoringResponse.usage` (optional, additive; `schema_version`
  stays 1).
- New `shared/schemas/inference.py`, `shared/schemas/training.py`, `shared/inference_checks.py`,
  `shared/scoring_kind.py`.
- `shared/cache_keys.py`: `scorer` argument (default `mock-scorer@v1`). Existing keys for mock
  runs change, because the scorer identity is now hashed. Cached entries simply miss once.
- M11 contract and rules: **unchanged**. The new tests feed genuine-shaped agent output through
  the existing engine for every outcome.

## Exact verification run here

`ruff check .`, `ruff format --check .`, `mypy` (strict, 150 files) and `pytest -q`: **493 passed,
2 skipped** (after the benchmark-completion commits). Real-model smoke: `python -m scripts.m10_smoke --runtime-url
http://127.0.0.1:18080 --probes 3 --out E:/ideaxis-artifacts/m10/smoke`. Results are in
[evidence](../../evidence/batch-5a.md).

## What Rafay needs to do (integration machine; context `ideaxis` only)

1. **CI.** The matrix now builds and scans `scorers` and `model`, and kubeconform renders
   `k8s-scoring`. Check the first hosted run and fix only genuine findings.
2. **Jenkins (PR #10).** Add `scorers` and `model` to the image inventory and `k8s-scoring` to
   the manifest validation, in the same way.
3. **Memory decision (blocker).** Measured M10 needs about 2.2 GiB (llama.cpp) plus about
   0.2 GiB (API). The integration machine has about 3.75 GiB for Docker. The base stack, the
   knowledge stack (KB alone requests 768 Mi) and M10 together will **not** fit. Options: (a)
   run the scoring overlay without the knowledge services, using a pre-built snapshot (not
   supported yet); (b) run M10 on Momin's 16 GB laptop for demos; (c) use a smaller quantised
   model or context. Please choose and record it.
4. **Weights.** Create the `model-weights` PVC from the overlay and copy the verified GGUF into
   it (see [M10 architecture](../architecture/m10-inference.md#provisioning-weights-private-nothing-goes-in-git-or-an-image)).
   Check that `verify-weights` passes and that `/ready` turns green. Do not commit the file.
5. **Network policy.** Confirm that scorers and model have no internet route, and that model
   can reach only tools on 8000.
6. Run one real Validate through `k8s-scoring` and record the time, memory and outcome.

## Publication status

PR [#14](https://github.com/Abdul-Rafay-Jamil/IdeAxis/pull/14) (closes issue #13), review requested
from Rafay, **not merged**. Hosted CI on the first push (run 47383749840) passed **12 of 12**
checks, with no fix needed: Python quality; PostgreSQL and Redis integration (7 passed, none
skipped); Trivy `HIGH,CRITICAL` with exit code 1 on all nine images, and **0 vulnerabilities** in
the new `scorers` and `model` images (OS and Python packages); kubeconform rendered and validated
all three overlays (29, 50 and **63** objects for `k8s-scoring`, 0 invalid). Not covered by CI:
the official llama.cpp sidecar image is pinned by digest but not built or scanned by us, and
nothing was deployed.

## Human tasks that need you now (Momin and Rafay)

All are in **[human-tasks.md](human-tasks.md)**: the exact file paths, which items are compulsory
and which are optional, and the simplest order of work. In short: decide the provider, teacher and
data location; label the 12 dev ideas independently; write and label the 24 golden cases
independently; later, check 60 training examples. The AI wrote **no** label.
## Next concrete task

The dev labels exist (provisional, not blind; 2026-12-05) and the labelled bundle is built:
run the labelled dev comparison on Kaggle and record MAE and within-1 for both candidates,
with the denominators the notebook prints. Then confirm or overturn the Qwen3-1.7B preference, and run its
GGUF Q8_0 serving form on the laptop. In parallel, after the golden cases, the exclusion file
and the teacher are approved: write the 60 training ideas and generate the first teacher
drafts (Batch 5B stages 1–4).

## Update 2026-12-05: model selected, Task B and Batch 5B prepared

- **Issue/branch:** #13, `feat/real-scoring-agents`, PR #14 (open, not merged).
- **Touched contracts:** `ideaxis.m10.benchmark/2` gained additive fields (`human_reference`, `latency_rows`, `grounding_denominators`); `ideaxis.m10.dev-labels/3` adds `blind` and `grade` (the dev tooling is the only consumer); new `ideaxis.m10.benchmark-compare/1` (aggregates only). No application schema changed.
- **Done:** labelled dev benchmark verified; Qwen3-1.7B chosen as the fine-tuning base (ADR 007 §11); notebook loader fixed and tested; golden-set assignments and helpers; Batch 5B decisions.
- **Partial:** serving compatibility (request field accepted by the local build with Qwen2.5 only).
- **Unverified / not done:** Qwen3 GGUF served through llama.cpp, its CPU latency and Q8_0 memory; the notebook's new loader on Kaggle; hosted CI for the newest commits (see the PR); any provider call; teacher drafts; training; Rafay's review.
- **Next concrete task:** with your go-ahead, download and checksum the Qwen3 GGUF and run the serving test; meanwhile both developers write the golden cases ([golden tasks](golden-tasks.md)) and settle D1 to D11 ([decisions](batch-5b-decisions.md)).

