# Batch 9 evaluation and deployment handoff

## Integration

Local main fast-forwarded to `729c1f3`. The original Batch 8 tip is preserved at
`backup/compliance-completion-d1e0d84`. The merge onto Batch 8 had no conflicts and
changed no files relative to the previous tip. [PR #25](https://github.com/Abdul-Rafay-Jamil/IdeAxis/pull/25)
passed hosted CI and awaits an independent approval. Batch 9 initially targets
`feat/compliance-completion` and should be retargeted to main after PR #25 merges.
PR checks cover the stacked target without changing the gate policy.

## Runtime fixes

- Protected golden export derives model revision, prompt, rubric and Validate
  configuration from the recorded run. It rejects incomplete or inconsistent provenance.
  The calibration importer rejects mixed capture cohorts across tuning and holdout.
  Older operator-supplied M11 requests without this metadata remain usable for explicitly
  unsealed deterministic engine evaluation.
- The post-ingestion worker now sends authenticated search requests to the same KB
  service over loopback. It uses the existing running embedder, timeout, bounded benchmark
  and aggregate publication. The standalone evaluator and Kubernetes Job still have their
  own resources. Native KB running on a different port should set
  `IDEAXIS_KB_EVALUATION_SEARCH_URL` to its approved loopback origin.
- PostgreSQL reports still require a verified comparable corpus identity for a ranking
  drift comparison. The frozen historical baseline is from the in-memory snapshot backend.

## Artifact preflight

The configured private defaults were unavailable. The required files and settings are:

- `IDEAXIS_SNAPSHOT_DIR` with the approved `manifest.json` and `cards.jsonl.gz`.
- `IDEAXIS_KB_MODELS_DIR` with the BGE `model_optimized.onnx`, configuration and three
  tokenizer JSON files pinned by `services/kb/model_manifest.json`.
- One verified model artifact and runtime. The approved pretrained fallback is
  `qwen2.5-1.5b-instruct-q4_k_m.gguf` served by llama.cpp. Momin's converted,
  checksum-verified Qwen3 artifact and serving proof remain pending.
- `IDEAXIS_PROFILE_DATABASE_URL` for the actual M2 store migrated through `0008`,
  and a dedicated evaluation owner with `IDEAXIS_GOLDEN_TOKEN`. Keep private output and
  mapping files outside all Git worktrees.

Capture exited 2 because M2 was unconfigured. Calibration exited 1 with no valid
requests in either fold. Retrieval exited 2 with the snapshot/cache missing.
There is no new confusion matrix, threshold selection, current retrieval score or drift
verdict. The previously measured historical ranking values are unchanged.

## Authorized execution

Provision the pinned private inputs and verify them before starting the full profile.
The full Kubernetes preflight requires 7,904 MiB allocatable memory and 2,625m CPU.
This Windows host had 632 MiB available at preflight. No Docker, cluster or model runtime
was started.

On a suitable host follow the [full deployment handoff](final-platform-integration.md)
for image verification, both migration histories, private volumes, same-origin HTTPS
ingress and smoke checks. Apply the configuration in the [model handoff](batch-5b-training.md)
when the GGUF is available. For a pretrained development run keep the pinned model and
matching M9/M10 prompt configuration.

```powershell
python -m services.model.verify_weights --models-dir $weightsDir --model-id qwen2.5-1.5b-instruct-q4_k_m --artifact qwen2.5-1.5b-instruct-q4_k_m.gguf
python -m scripts.capture_golden_verdicts --record-gateway http://127.0.0.1:18000/api --cohort $approvedCohort --owner $ownerId --scoring-kind pretrained --mapping $protectedMap --output $protectedRequests
python -m scripts.calibrate_verdict --inputs $protectedRequests --output $calibrationReport
python -m services.kb.drift_eval --reports $privateReports --baselines $approvedBaselines --queries eval/retrieval/queries.human.yaml --development-reference eval/retrieval/baseline.json --measure-only
python -m scripts.evaluate_agenticops all --drift "$privateReports/retrieval.json" --calibration-report $calibrationReport --retrieval-reference eval/retrieval/baseline.json --output $summary --publish-dir $operatorReportMount
```

Run the historical comparison with the explicit snapshot and BGE cache, without a
PostgreSQL URL in that evaluator's process. Keep reports private until the existing
operator publication path validates them. Missing and provisional evidence cannot satisfy
the release gate.

## Checks

Six focused Batch 8 tests passed after synchronization. The broader Batch 9 run
passed 56 tests and exposed one incomplete trace fixture. After correcting the
fixture, three focused tests passed, covering loopback measurement, cohort identity
and mixed-cohort rejection. Ruff lint and format, strict mypy and Actionlint passed.