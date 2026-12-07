# Batch 8 compliance handoff

## Corrections and evidence

- Reviewed U1–U10 and M1–M14, including M6i and M10t, against the project briefs
  and [traceability matrix](../academic/traceability.md). Existing Discover/Validate,
  evidence controls, scorer abstention, hard gates, claim review, budgets and protected
  replay were retained. Live runtime and final evaluation evidence remain separate.
- M2 saves an idea/version and queues Validate in one transaction. A losing idempotency
  request leaves no version behind. The What-if form supplies the base version and a
  stale edit returns 409. Same-key retries return the original run.
- Retrieval comparisons now bind the frozen query wording, judgments, retrieval mode
  and configuration, backend, snapshot and full embedding identity. The historical
  development baseline was enriched from the exact unchanged judged query file.
  Existing measured values and 18 ranking samples are unchanged. Older typed drift
  records missing the retrieval configuration require regeneration. PostgreSQL-backed
  rankings still need a verifiable snapshot identity before comparison.
- The evaluator rejects a gate tolerance above the baseline policy and separates
  baseline writing from gate execution. The PR #24 CI fix verifies the intentional
  Discover decline audit record and confirms that there was no dispatch.

## Golden capture and calibration

Use a dedicated evaluation account on an authorized local stack with genuine KB
evidence and one verified local model. Set `IDEAXIS_PROFILE_DATABASE_URL` for the
matching M2 database and `IDEAXIS_GOLDEN_TOKEN` from the account's bearer token.
Use private paths outside Git for request and mapping exports.

```powershell
python -m scripts.capture_golden_verdicts --record-gateway http://127.0.0.1:18000/api --cohort $approvedCohort --owner $ownerId --scoring-kind pretrained --mapping $protectedMap --output $protectedRequests
python -m scripts.calibrate_verdict --inputs $protectedRequests --output $calibrationReport
```

The recorder submits the frozen text and profile through M1 without reading expected
verdicts or approving paused operations. To recover, reuse the cohort with a fresh
mapping path, or export existing owned run IDs with `--mapping` and omit
`--record-gateway`. Export verifies exact content, live evidence and a single
observed model revision, and preserves M11 adjustments. Request files need operator ACLs.

The laptop had no M2 database configuration, local llama runtime, private KB snapshot
or embedding cache. Capture exited 2. Calibration exited 1 with 0/12 tuning and
0/12 holdout requests. No new confusion matrices or selected rules exist.
The 70/50/1.5 rules remain active.

## Retrieval drift and publication

```powershell
python -m services.kb.drift_eval --reports $privateReports --baselines $approvedBaselines --queries eval/retrieval/queries.human.yaml --development-reference eval/retrieval/baseline.json --measure-only
python -m scripts.evaluate_agenticops all --drift "$privateReports/retrieval.json" --retrieval-reference eval/retrieval/baseline.json --output $summary --publish-dir $operatorReportMount
```

The retained historical baseline is Recall@5 **0.4866**, MRR **0.8876**, and nDCG@5
**0.6106**. Its absent coverage and citation measurements remain unmeasured. The
native evaluator exited 2 because the private snapshot and embedding cache were absent.
A genuinely compatible current observation is still required for a new drift result.
The operator dashboard can read development references alongside unavailable current
evidence. Final release gates are unchanged.

Coordinate the protected snapshot/cache and verified model artifact with Momin.
The converted fine-tuned artifact, live Kubernetes rollout and final human evaluation
remain pending.

## Verification

Nine focused Python regressions, 21 UI tests, the production UI build, ESLint, Ruff
and strict mypy passed. The gate rejected excess tolerance and simultaneous baseline
writing. The hosted PR #24 rerun at fd0e29b passed. The standalone multiprocess smoke
was deferred with about 313 MiB of free RAM. Native in-process API tests exercised
the updated Validate and version-history paths.
