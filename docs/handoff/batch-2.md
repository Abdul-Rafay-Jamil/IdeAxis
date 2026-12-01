# Batch 2 handoff

**Delivery** · Momin's `feat/core-validate-workflow` merged in PR #4 at `32ea97c`. All seven jobs passed on the final PR head. [Merged PR](https://github.com/Abdul-Rafay-Jamil/IdeAxis/pull/4) · [Hosted checks](https://github.com/Abdul-Rafay-Jamil/IdeAxis/actions/runs/46706486898)

**Where to start** · [ADR 005](../decisions/005-separate-profile-and-orchestrator-services.md) (supersedes ADR 004), [contracts](../architecture/contracts.md), [requirement matrix](../academic/traceability.md), [verification and gaps](../../evidence/batch-2.md).

## Architecture

M1 gateway (public) forwards to M2 profile (PostgreSQL, Redis) and M3 orchestrator. M3 uses M2 for all run state and calls M11 for verdicts. Internal calls carry `X-Internal-Token`, and NetworkPolicy limits who can connect. Each of M1, M2, M3 and M11 has its own Dockerfile, probes and manifest.

## Status

| Area | State |
| --- | --- |
| Completed and verified locally | Four-service Validate flow with mock evidence and scorers, real M11 calls, accounts, profiles, idea versions, SSE, rate limits, ownership checks, idempotency with body binding, version-aware cache keys, stale-run recovery, Alembic 0001 and 0002 (checked on SQLite against the models), native four-process smoke test. |
| Verified in hosted CI | PostgreSQL and Redis integration, Python quality, the four image build and scan jobs, and Kubernetes manifest validation. |
| Local deployment follow-up | See [Batch 3A](batch-3a.md) for Compose, Minikube, and Calico integration. |
| Mocked | All evidence and all four scorers. Labelled `evidence_mode: "mock"`. Scenario markers in idea text work only when `IDEAXIS_ORCHESTRATOR_MOCK_MARKERS_ENABLED=true`. |
| Pending | Discover, answer and approve endpoints, challenge, what-if, compare, M11 sensitivity and calibration, real M4/M5/M6/M9/M10, UI, logout and token revocation, internal token rotation, durable run queue, trusted proxy headers, Jenkins. |

## Decisions to review

1. ADR 005: M2 and M3 are separate services. Check the extra hop, the static internal token and the M2 dependency of every authenticated request.
2. Learning and portfolio value is produced by the Feasibility-for-this-student agent, because the brief describes it as skills the student wants and what shows well on a CV, which depends on the profile. Risk is its own agent. Confirm against Project Guide section 2.2 when real M9 agents are designed.
3. A scorer timeout or invalid output fails the run. Typed abstentions pass through to M11.
4. Registration reveals whether an email exists (409). Fixing that needs email verification.
5. The git config on this machine reads as Momin Shafique. Commits use it unchanged.

## Integration follow-up

Use the [platform runbook](../architecture/platform.md) for the current startup, migration, smoke, and Calico procedures. Record actual hours in the [contribution tracker](../academic/contributions.md).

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
- **Rafay** · See [Batch 3A](batch-3a.md) for deployment verification. Then add the React/Vite shell against the documented API, extend M11 with sensitivity and what-if, and prepare Jenkins.
- Agree the issue split and any contract change before starting.
