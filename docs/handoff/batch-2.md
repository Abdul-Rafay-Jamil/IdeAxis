# Batch 2 handoff

**Branch** · `feat/core-validate-workflow`, local only. Not pushed, no PR or issue yet. Find commits with `git log --oneline main..HEAD`. Authored by Momin using Claude Code. Base is `main` at `2b00b71`. The first eight commits are the original delivery. Later commits are the code review corrections.

**Where to start** · [ADR 005](../decisions/005-separate-profile-and-orchestrator-services.md) (supersedes ADR 004), [contracts](../architecture/contracts.md), [requirement matrix](../academic/traceability.md), [verification and gaps](../../evidence/batch-2.md).

## Architecture

M1 gateway (public) forwards to M2 profile (PostgreSQL, Redis) and M3 orchestrator. M3 uses M2 for all run state and calls M11 for verdicts. Internal calls carry `X-Internal-Token`, and NetworkPolicy limits who can connect. Each of M1, M2, M3 and M11 has its own Dockerfile, probes and manifest.

## Status

| Area | State |
| --- | --- |
| Completed and verified locally | Four-service Validate flow with mock evidence and scorers, real M11 calls, accounts, profiles, idea versions, SSE, rate limits, ownership checks, idempotency with body binding, version-aware cache keys, stale-run recovery, Alembic 0001 and 0002 (checked on SQLite against the models), native four-process smoke test. |
| Completed but verified only offline | PostgreSQL repositories (same SQLAlchemy code tested on SQLite), Redis adapter (stub only). |
| Written, unverified | The three Dockerfiles, Compose `app` profile, Kubernetes manifests for profile, orchestrator, PostgreSQL, Redis and the migration Job, NetworkPolicies, CI image matrix and integration job. |
| Mocked | All evidence and all four scorers. Labelled `evidence_mode: "mock"`. Scenario markers in idea text work only when `IDEAXIS_ORCHESTRATOR_MOCK_MARKERS_ENABLED=true`. |
| Pending | Discover, answer and approve endpoints, challenge, what-if, compare, M11 sensitivity and calibration, real M4/M5/M6/M9/M10, UI, logout and token revocation, internal token rotation, durable run queue, trusted proxy headers, Jenkins. |

## Decisions to review

1. ADR 005: M2 and M3 are separate services. Check the extra hop, the static internal token and the M2 dependency of every authenticated request.
2. Learning and portfolio value is produced by the Feasibility-for-this-student agent, because the brief describes it as skills the student wants and what shows well on a CV, which depends on the profile. Risk is its own agent. Confirm against Project Guide section 2.2 when real M9 agents are designed.
3. A scorer timeout or invalid output fails the run. Typed abstentions pass through to M11.
4. Registration reveals whether an email exists (409). Fixing that needs email verification.
5. The git config on this machine reads as Momin Shafique. Commits use it unchanged.

## For Rafay: verify infrastructure

1. Push, open the PR and let CI run. Check the four-image build and Trivy matrix, the manifest validation of the new files, and the `PostgreSQL and Redis integration` job. It must pass with no skipped tests. Add it to the branch ruleset if wanted.
2. Build all four images. Start `docker compose --profile app` using the README and platform runbook settings and run `scripts/smoke_validate.py` (needs markers enabled).
3. Follow the Batch 2 section of the [platform runbook](../architecture/platform.md): three Secrets, `apply -k k8s`, migration Job, rollout, smoke test, the Calico allow and deny checks and the 401 check on internal routes. Measure memory for each pod and adjust requests and limits.
4. Confirm the PostgreSQL and Redis digests pull on the cluster architecture, and decide storage class and backups.

## For Momin: before pushing

- Review the full diff and the decisions above. Try `scripts/dev_stack.py` and the smoke test, and watch an SSE stream with `curl -N`.
- Create the issue, push the branch, open the PR, and have Rafay review it. Record actual hours and the PR in [contributions](../academic/contributions.md).

## Reproduce locally

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install --only-binary=:all: --require-hashes -r requirements-dev.txt
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m ruff format --check .
.\.venv\Scripts\python -m mypy
.\.venv\Scripts\python -m pytest -q
```

Expected: 227 passed, 1 skipped (the integration module). See the README for the native stack.

## Next batch

- **Momin** · Replace the evidence port with real M5 connectors and M6 retrieval (cards, chunks, pgvector, full-text search). Add one or two approved public-source scouts. Add the answer and approve endpoints with the clarification and approval policies.
- **Rafay** · Verify and harden the deployment above, add the React/Vite shell against the documented API, extend M11 with sensitivity and what-if, and prepare Jenkins.
- Agree the issue split and any contract change before starting.
