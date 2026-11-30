# Batch 2 handoff

**Branch** · `feat/core-validate-workflow`, local only. Not pushed, no PR or issue yet. Find commits with `git log --oneline main..HEAD`. Authored by Momin using Claude Code. Base is `main` at `2b00b71`.

**Where to start** · [ADR 004](../decisions/004-core-application-composition.md), [contracts](../architecture/contracts.md), [requirement matrix](../academic/traceability.md), [verification and gaps](../../evidence/batch-2.md).

## Status

| Area | State |
| --- | --- |
| Completed and verified locally | Accounts, tokens, profile versioning, idea versioning, run persistence, explicit Validate state machine, parallel mock scorers, real M11 integration over HTTP, SSE progress, rate limits, ownership checks, version-aware cache keys with visible hits, run-scoped traces, Alembic migration 0001 (checked against SQLite and the models), native two-process smoke test. |
| Completed but verified only offline | PostgreSQL repositories (tested on SQLite with the same SQLAlchemy code), Redis adapter (stub only). |
| Written, unverified | Gateway Dockerfile changes, Compose `app` profile, PostgreSQL, Redis and migration Job manifests, NetworkPolicy allows, CI `integration` job. |
| Mocked | All evidence and all four scorers. Labelled `evidence_mode: "mock"` in the API. |
| Pending | Discover, answer and approve endpoints, challenge, what-if, compare, M11 sensitivity and calibration, real M4/M5/M6/M9/M10, UI, logout and token revocation, durable run queue and crash recovery, trusted proxy headers for rate limits, Jenkins. |

## Contracts touched

- Added `shared/schemas/api.py` (public requests and responses), `shared/schemas/scoring.py` (evidence and scoring ports) and `shared/run_states.py` (legal transitions). No existing schema changed. M11 and its contracts are unchanged.
- `shared/http.py` gained `ApiError`, optional readiness, startup and shutdown hooks. Probe and error behavior for existing routes is unchanged.
- Dependencies were added to `requirements.in` and both locks were regenerated.

## Decisions to review

1. M2 and M3 live in the gateway process for now (ADR 004). Confirm or request a split.
2. Mock scenario selection uses `[mock:<name>]` in the idea text so tests and demos are deterministic. The marker is visible, documented and only read by the mock adapters.
3. A scorer timeout or invalid output fails the run instead of sending a partial score set to M11. Typed abstentions do pass through.
4. The agent split (market, competitive, technical, learning) over six dimensions is provisional. Check it against Project Guide section 2.2 when real M9 agents are designed.
5. Registration reveals whether an email exists (409). The alternative needs email verification, which is out of scope.
6. The git config on this machine reads as Momin Shafique. Commits use it unchanged.

## For Rafay: verify infrastructure

1. Push the branch, open the PR and let CI run. Confirm the new `PostgreSQL and Redis integration` job passes with real services, and that `Python quality`, image builds and manifests are green. Add the `integration` check to the branch ruleset if wanted.
2. Build the gateway and verdict images. Confirm the gateway image starts, runs `python -m alembic upgrade head` and passes the Trivy gate. Try `docker compose --profile app up` with a local `.env` (see `.env.example`). Run `scripts/smoke_validate.py` against it.
3. Follow the Batch 2 section of the [platform runbook](../architecture/platform.md): create the two Secrets, apply `k8s`, check the migration Job and rollout, run the smoke test through a port-forward, then repeat the Calico allow and deny checks for the new paths. Measure gateway memory during logins and 2 parallel runs, then adjust requests and limits.
4. Pin the PostgreSQL and Redis image digests and decide on persistent storage class and backup expectations.

## For Momin: before pushing

- Review the full diff and the decisions above. Try the native steps in the README, including the SSE stream from a browser or `curl -N`.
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

Expected: 201 passed, 1 skipped. See the README for the native Validate run.

## Next batch

- **Momin** · Replace the evidence port with real M5 connectors and M6 retrieval (cards, chunks, pgvector and full-text search). Wire M4 scouts for one or two approved public sources. Add the answer and approve endpoints with the clarification and approval policies.
- **Rafay** · Verify and harden the deployment above, add the React/Vite client shell against the documented API, and extend M11 with sensitivity and what-if. Prepare the Jenkins pipeline.
- Agree the issue split and any contract change before starting. Keep real data collection, training and the UI in their assigned batches.
