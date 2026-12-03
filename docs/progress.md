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

## Batch 2 · Core application and Validate workflow · 2026-11-30

- Added M2: SQLAlchemy models and repositories, Alembic revision 0001, Argon2id passwords, expiring HS256 tokens, a Redis cache and rate-limit adapter with version-aware, user-isolated keys and visible hits.
- Added M3: an explicit Validate state machine with compare-and-set transitions, parallel mock scorers, bounded retries and timeouts, idempotent execution, real HTTP calls to M11, and clarification, approval and budget extension points.
- Extended M1 with register, login, profile, Validate, run status, SSE events, ideas and versions, with ownership checks, rate limits, validation and the shared error envelope. Probes and Batch 1 behavior are unchanged.
- Added the initial AgenticOps foundation: run-scoped redacted progress events and trace records for transitions, evidence, scorers, M11, retries, timeouts and cache hits.
- Evidence and the four scorers are deterministic mocks, labelled as such in every run. No real retrieval, knowledge base or model inference was added.
- Added PostgreSQL, Redis, the migration Job, the Compose `app` profile, NetworkPolicy allows and real PostgreSQL/Redis CI coverage. The final Batch 2 PR later passed all seven hosted jobs.
- Verified locally: Ruff, format, mypy and 201 passing offline tests (86 original, 115 new) plus a native two-process smoke test. See the [evidence record](../evidence/batch-2.md) and [handoff](handoff/batch-2.md).

### Pending

- Discover, answer and approve endpoints, challenge, what-if, compare, metrics and the browser UI.
- Real M4/M5/M6 evidence, M9 agents, M10 model, M12 critic, M13 replay, drift and dashboards.
- M11 sensitivity, challenge adjustments, what-if and calibration.
- Durable run queue and crash recovery, token revocation, trusted proxy headers, container and cluster verification of the new deployment, resource measurements and Jenkins.

## Batch 2 · Code review corrections · 2026-11-30

- Split M2 and M3 out of the gateway into separate internal services with their own images, probes and token-guarded APIs ([ADR 005](decisions/005-separate-profile-and-orchestrator-services.md)). M1 now holds no data store and forwards to them. M11 is unchanged.
- Aligned the four mock scorers with Project section 4 and produced Learning and portfolio value from the Feasibility agent, keeping Risk separate.
- Gated `[mock:<scenario>]` markers behind an explicit development setting. Mock runs stay labelled, and a run whose mode differs from the evidence provider fails.
- Security fixes: idempotency-key body binding, per-account login limit, event-stream limit, internal token on service routes, restricted terminal transitions and verdict identity checks in M2, malformed-cache handling, per-run budget cleanup.
- Added stale-run recovery for lost hand-offs and abandoned runs.
- Pinned PostgreSQL and Redis by digest, added images for the new services to the CI build and scan matrix, and made the integration job fail on skipped tests.
- Verified locally: Ruff, format, mypy (68 files), 227 passing offline tests plus a native four-process smoke run. PR #4 merged at `32ea97c` after all seven jobs passed on its final head. [Batch 2 evidence](../evidence/batch-2.md) · [Hosted checks](https://github.com/Abdul-Rafay-Jamil/IdeAxis/actions/runs/46706486898)

## Batch 3A · Core application integration · 2026-12-02

- Corrected Compose startup, Redis non-root initialization, migration readiness, M3-to-M11 token authentication and integration test exit propagation.
- Verified the merged baseline and reran lint, format, strict mypy and the full offline suite after the fixes. The four-service Compose stack passed all four mock outcomes, SSE and history. The default mock-marker setting was restored before stopping Compose and preserving its volume.
- Rolled the full stack onto the isolated Calico profile. Verified migration, PostgreSQL and Redis, the default-mock public flow, two concurrent runs, idea versioning, internal auth, network denials and readiness recovery. Startup probes fixed cold-start liveness restarts. Local datastore tests and updated image scans passed. [Evidence](../evidence/batch-3a.md) · [Handoff](handoff/batch-3a.md)

## Batch 3B · Deterministic verdict analysis · 2026-12-02

- Extended M11 with deterministic 14-scenario sensitivity, stability, accepted critic adjustments and a minimum score-only GO proposal or blocker. Every scenario uses the base gates and verdict calculation. The default HTTP contract remains compatible with M3 and M2.
- Added protected internal analysis and an evaluation utility that compares explicit rulesets against reconciled human labels. The shipped weights and thresholds still use the starting configuration.
- Verified the worked example and enhanced endpoints natively. See exact checks and coverage in the [evidence](../evidence/batch-3b.md), plus the [demo](demo/verdict.md) and [handoff](handoff/batch-3b.md).
- Remaining work includes real retrieval and scorers, public challenge and apply-and-rerun workflows, the browser card, independent human labels and calibration.

## Batch 4A · Jenkins delivery · 2026-12-03

- Added a Windows Declarative Jenkins pipeline for trusted revision checkout, locked quality checks, sequential image builds and scans, registry digests, migration, rollout, smoke and a separated nightly evaluation path.
- Added an `ideaxis`-scoped deployment role and release automation that preserves the existing storage, verifies a candidate, and restores prior stateless templates on rollout or smoke failure.
- Added deterministic nightly fixtures and a mandatory baseline gate. Human labels, live retrieval and model evaluation remain pending, along with the full cluster evaluation Job.
- See [observed verification](../evidence/batch-4a.md), [runbook](architecture/delivery.md) and [handoff](handoff/batch-4a.md) for live results, prerequisites and pending demonstrations.
