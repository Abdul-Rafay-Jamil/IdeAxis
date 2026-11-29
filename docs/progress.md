# Progress

## Batch 1 · Foundation · 2026-11-29

- Reviewed all 14 pages of the local briefs, including diagrams. Mapped all user capabilities, modules, evaluation minimums and submission items in the [traceability matrix](academic/traceability.md).
- Added versioned JSON contracts, a FastAPI gateway with health/readiness and safe JSON logs/errors, and a separate deterministic initial Verdict Engine with a worked-example fixture.
- Added Python 3.12 locked runtime/development dependencies and offline tests, digest-pinned non-root image builds, Compose, Kubernetes manifests, default-deny NetworkPolicy and a PR workflow for the implemented scope.
- Verified the native, Compose and isolated Calico deployment paths. The controlled NetworkPolicy test blocked the call by default, allowed it under an explicit rule and blocked it after rule removal. Patched both images for the Debian findings and repeated the image scans.
- Recorded architecture, decisions, deployment plan and real verification in the [evidence record](../evidence/batch-1.md). See the [handoff](handoff/batch-1.md) for review and publishing steps.

### Pending

- M1 UI and user APIs, M2 persistence/auth/cache, M3 workflows, M4–M10/M10t data and model work, M12 critic, M13 runtime telemetry and evaluation.
- M11 sensitivity, challenge adjustments, what-if and calibration. The starting rules are in use.
- M14 hosted CI runs, branch protection/PR evidence, Jenkins, full-system deployment and resource/load measurements.

Next milestone is an offline Validate flow with stored profiles and versioned ideas, explicit run states and mocked evidence/scorers feeding the actual M11 API.

## Batch 1 · Final review corrections · 2026-11-29

- Added fragment-independent evidence origin checks, threshold-consistent JSON numbers, a shared documented HTTP error envelope, and workflow-specific run result validation.
- Restored credential-file ignores, checked public-PR hygiene, and clarified that the gateway serves probes while the smoke test calls M11 directly.
- Recorded the correction-specific regressions and runtime verification in the [evidence record](../evidence/batch-1.md).
