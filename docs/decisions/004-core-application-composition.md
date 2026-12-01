# ADR 004 · Host M2 and M3 in the gateway process for Batch 2

**Status** · Superseded by [ADR 005](005-separate-profile-and-orchestrator-services.md) after the Batch 2 review. Kept for history: hosting M2 and M3 in the gateway contradicted the one-container-per-module requirement.

**Context** · AGENTS.md asks for one eventual deployable unit per module. Batch 2 must deliver a working Validate flow on a laptop without containers. M2 (profiles, sessions, persistence) and M3 (orchestration) both need the same database and run state, and neither has an independent consumer yet.

**Decision**

- M2 and M3 are separate Python packages (`services/profile/`, `services/orchestrator/`) with typed ports. The gateway composes them in one process through `services/gateway/container.py`. M11 stays a separate service and is called only over its documented HTTP API.
- Persistence uses SQLAlchemy 2 with the PostgreSQL `psycopg` driver and Alembic. One repository implementation serves production (PostgreSQL) and offline tests (SQLite) so tests exercise real SQL. Migration and models are compared by a test.
- Passwords use Argon2id. Access tokens are HS256 JWTs with a configured secret and lifetime. The secret has a 32-character minimum and no default.
- Progress is stored as an ordered per-run event log. SSE polls the log, so any gateway replica can serve any stream and clients can resume with `Last-Event-ID`.
- Terminal transitions are compare-and-set updates guarded by the legal transition table. The verdict, terminal state and final event commit in one transaction.
- Evidence and the four validation agents are replaceable ports. This batch ships deterministic **mock** adapters. Every run records `evidence_mode` and the API labels mock runs. Retrieval (M5/M6) and models (M9/M10) replace them later.
- Infrastructure failures (scorer timeout, invalid scorer output after retries, M11 outage) fail the run with a stable code. Typed scorer abstentions pass through to M11, which decides. M3 never computes or alters a verdict.

**Alternatives** · Separate M2 and M3 services now (extra network hops, deployments and failure modes before a second consumer exists). An agent framework (conflicts with ADR 003). Redis pub/sub for progress (adds a delivery guarantee problem that a database log avoids).

**Consequences**

- The gateway image grows and needs more memory (Argon2 plus SQLAlchemy). Splitting M2/M3 later means moving the packages behind HTTP clients that implement the existing ports. Interfaces already isolate that cut.
- Runs execute in the gateway process. A crash can strand a `queued` or `running` run. A durable queue and recovery sweep are pending.
- Tokens are stateless. Logout and revocation are pending.
- Rate-limit client identity is the socket peer address. Behind an ingress or proxy this needs trusted forwarded-header handling, which is pending.

**AI use** · Claude Code drafted the record. Human review pending.
