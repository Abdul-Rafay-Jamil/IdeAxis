# Batch 7 functional handoff

## Clarification and metrics

M3 asks one audience/problem question for a generic idea description before dispatch.
An owner sees it in `GET /runs/{id}` and answers with
`POST /runs/{id}/clarification` and `{"answer":"Volunteer tutors need to match available sessions to school schedules."}`.
Use bearer authentication or the existing same-origin session with its browser request
header. The answer must be 10?512 characters after trimming. The same answer can be
retried. A changed answer or invalid state returns 409, and another owner receives 404.
The answer requeues the same run from a zero-reservation checkpoint, and budget approval
still applies before work. Private answer text stays out of public run status, traces
and progress. Older pauses without a saved question require a new run.

Apply M2 migration `0008` and deploy M1/M2/M3 and the UI together. The dashboard displays
recorded approvals and declines, scorer-side injection exclusions (deduplicated across
agents per evaluation), recorded agent latency, existing model fallbacks and cache usage.
Mean observed scoring cost per completed Validate verdict includes only verdicts with complete
scorer cost measurements. Missing measurements remain visibly unavailable.

## Calibration, development evidence and publication

```powershell
python -m scripts.calibrate_verdict --inputs $privateM11Requests --output $privateCalibrationReport
python -m scripts.evaluate_agenticops all --calibration-report $privateCalibrationReport --retrieval-reference eval/retrieval/baseline.json --output $localEvaluationReport --publish-dir $operatorReportMount
```

Set the private request path to protected JSONL records with `case_id` and a complete
validated M11 `request` for each of the 24 frozen cases. Use valid recorded evidence,
scores, hours and blocker signals. The rule search minimizes false GO on human NO-GO,
then maximizes agreement on the tuning fold, preferring baseline-nearer ties. Confidence,
weights, the engine and its hard gates remain unchanged. The untouched holdout is
evaluated after selection. The report includes confusion matrices, accuracy, Cohen's
kappa and per-class metrics. Review any selected configuration before changing runtime rules.

Without captured requests, omit `--inputs` to generate an unavailable report. This batch
found 0/12 valid requests in each split. It leaves the 70/50/1.5 baseline in effect.
Optional human dimension scores alone cannot reconstruct evidence or gate inputs.

The optional publication argument writes validated `evaluation.json` and supplied drift
reports into the operator-managed M2 report mount. The operator allowlist applies to dashboard access. Pass genuine current compatible
drift artifacts with `--drift` or supply approved retrieval inputs using
`--queries` and `--baselines`. No comparable current observation was available in this
batch. The dashboard displays the historical judged-pool retrieval reference
(Recall@5 0.4866, MRR 0.8876, nDCG@5 0.6106) as development evidence. Synthetic behavior
passed 11/11 and the mandatory final evaluation exited 1 with unavailable suites.
No live deployment or tuned-model inference was run.

## Verification

- The focused Python run passed 143 tests. After the last changes, 20 focused tests and the separate publication regression passed. Ruff lint and formatting and strict mypy (245 Python source files) passed.
- ESLint, 20 UI component tests and the production build passed.
- Batch 6B is tracked in PR #23. Its initial UI image scan failed on 13 fixable Alpine findings. The corrective image pins the verified patched packages and retains the existing scan policy.
