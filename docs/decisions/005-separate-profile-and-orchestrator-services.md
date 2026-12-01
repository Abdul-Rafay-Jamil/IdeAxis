# ADR 005 · Run M2 and M3 as separate internal services

**Status** · Accepted after the Batch 2 code review and merged in PR #4. Supersedes [ADR 004](004-core-application-composition.md). [Merged PR](https://github.com/Abdul-Rafay-Jamil/IdeAxis/pull/4)

**Context** · Project section 4 says each module runs in its own container and is reachable from the rest of the system. ADR 004 hosted M2 and M3 inside the gateway to save time. That departed from the requirement and AGENTS.md without a blocker that justified it.

**Decision**

- Four deployable units on this path: M1 gateway, M2 profile, M3 orchestrator and M11 verdict. Each has its own package, Dockerfile, probes, ConfigMap and Deployment.
- **M1** is the only public entrance and holds no database or Redis access. It validates input, authenticates bearer tokens by asking M2, applies rate limits through M2, forwards requests, and streams SSE by polling M2.
- **M2** owns PostgreSQL, Redis, accounts, profiles, ideas, versions, runs, events, traces and verdicts. It exposes `/internal/*` only. It stores the run store, the scoring cache and the shared rate-limit counters.
- **M3** owns the Validate workflow. It reads and writes runs only through M2's internal API and calls M11 over HTTP. It has no database driver. `POST /internal/runs/{id}/execute` starts a stored run.
- Internal calls carry a shared `X-Internal-Token` (32+ characters, from a Secret). This is defence in depth. The primary control is NetworkPolicy: M1 reaches M2 and M3, M3 reaches M2 and M11, only M2 reaches PostgreSQL and Redis.
- Shared contracts for these calls live in `shared/schemas/internal.py`. Domain errors travel as the existing error envelope and map back to the same exception types in the caller. Tests assert that the packages do not import each other.
- Native development and offline tests are unchanged in kind. The test harness runs all four apps in one process and connects them with real HTTP client objects, so every internal boundary is exercised. `scripts/dev_stack.py` starts four native processes without Docker.
- Hand-off failure: if M1 cannot reach M3 after storing a run, the run stays `queued`. M3 sweeps for stale runs every minute, re-dispatches queued ones and closes `running` ones that stopped progressing for five minutes as `interrupted`. Paused and terminal runs are never touched.

**Consequences**

- One more network hop per request. M1 readiness now depends on M2 and M3 readiness, and M3 readiness depends on M2 and M11.
- Rate limiting and token checks become calls to M2. M2 is on the critical path of every authenticated request. Caching token verification in M1 is a possible later optimisation and would complicate revocation.
- The recovery sweep uses `updated_at`, which changes only on state transitions. The five-minute threshold must stay above the bounded workflow time (currently under two minutes).
- Remaining limits: the internal token is static, with no rotation. Tokens remain stateless with no logout. M3 execution is still in-process asyncio, so a durable queue is the next step if load or restarts require it.

**AI use** · Claude Code drafted the record. Human review pending.
