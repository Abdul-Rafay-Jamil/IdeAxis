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
| Kaggle notebook and private bundle builder | **Partial.** Non-GPU logic verified locally; GPU cells **not run**. |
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

`ruff check .`, `ruff format --check .`, `mypy` (strict, 145 files) and `pytest -q`: **473 passed,
2 skipped**. Real-model smoke: `python -m scripts.m10_smoke --runtime-url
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

## Human tasks that need you now (Momin and Rafay)

- **Choose the hosted provider** (or decide on none). That sets the fallback, the teacher model
  and the "hosted" column of the comparison. It decides whether idea text and profile may leave
  the cluster. Update ADR 007 §6.
- **Kaggle run.** Momin uploads the private bundle and runs the notebook
  ([instructions](../architecture/m10-kaggle.md)).
- **Golden verdict set.** Guide §10 labelled cases are needed before any training split can
  exclude them.
- **≥60 human-checked examples.** Each developer reviews about 30 rows once teacher drafts exist
  ([protocol](../architecture/m10t-dataset.md#human-review-60-guide-61)).

## Next concrete task

Run the Kaggle benchmark for both shortlisted models. Record the results in
[model selection](../architecture/model-selection.md). Then generate the first teacher drafts
for about 50 ideas once the provider is chosen.
