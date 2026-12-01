# Batch 2 verification · 2026-11-30

The sections below record the original delivery, in which M2 and M3 ran inside the gateway. Counts and architecture statements in them are superseded by the final section, which records the review corrections.

Core application backend and the first Validate workflow, developed with Claude Code on a Windows laptop with no Docker, Kubernetes or local LLM. This record separates what ran from what did not.

## Environment and baseline

- Branch `feat/core-validate-workflow` from `main` at `2b00b71` (merge of PR #2). Working tree was clean at the start. Git identity was left as configured.
- Python 3.12.10 in a fresh `.venv` installed from the hash-locked `requirements-dev.txt`. The lock was regenerated with `uv pip compile --universal --generate-hashes` after adding `httpx2` (runtime), `sqlalchemy`, `alembic`, `psycopg[binary]`, `redis`, `argon2-cffi` and `pyjwt`.
- Baseline before any change: `pytest` reported 86 passed.

## Executed locally (Windows, native Python)

| Check | Result |
| --- | --- |
| Ruff lint | All checks passed. |
| Ruff format check | 68 files already formatted. |
| mypy (strict) | No issues in 52 source files. |
| Pytest, full offline suite | **201 passed, 1 skipped** in about 39 s. The 86 original tests all still pass. The skip is the PostgreSQL/Redis integration module, which needs real services. |
| New tests by file | `test_api.py` 45, `test_components.py` 30, `test_validate_flow.py` 19, `test_workflow.py` 19, `test_migrations.py` 2 (115 new). |
| Alembic | Revision 0001 upgraded an empty SQLite database, `compare_metadata` against the ORM models returned no differences, and downgrade to base left only `alembic_version`. |
| Native two-process run | M11 and the gateway ran under `uvicorn` against a SQLite file created by `alembic upgrade head`. `scripts/smoke_validate.py` passed: register, login, anonymous 401, profile, three Validate runs (GO, PIVOT, NO-GO) with SSE streams ending in `succeeded`, run reads, idea list and versions. `scripts/smoke.py` (Batch 1 probes and worked example) still passed. Gateway logs contained no password or token text. |
| YAML syntax | `k8s/*.yaml`, `docker-compose.yml` and the workflow parse as YAML. This checks syntax only. |

What the end-to-end tests exercise: HTTP API through `TestClient`, SQLAlchemy repositories on a SQLite file, the workflow, the real `services.verdict` FastAPI application called over an in-process ASGI transport with `httpx2`, and the real M11 engine.

Covered behaviors: registration and login, Argon2id hashes (nothing plaintext stored or logged), expired, forged and wrong-scheme tokens, profile create, no-op update and version bump, cross-user denial for runs, events, ideas, versions and idea resubmission, idempotency keys scoped per user, per-IP and per-user rate limits, shared error envelope, legal and illegal run transitions, compare-and-set terminal states, duplicate and concurrent executions producing one result, scorer timeout, invalid scorer output, transient retries, M11 outage, rejection and mismatched verdicts, budget exhaustion, clarification and approval pauses, evidence de-duplication, version-aware and user-isolated cache keys with observable hits, Redis adapter behavior through a stub, gapless concurrent event and trace sequences, and concurrent idea versioning.

One defect was found by a test and fixed during the batch: concurrent `add_version` calls could both read the same latest version because `SELECT ... FOR UPDATE` does not serialize on SQLite. Version numbers now come from an atomic `UPDATE ... RETURNING`, which behaves the same on PostgreSQL.

## Not executed

| Item | Why | Owner |
| --- | --- | --- |
| PostgreSQL repository, Alembic-on-PostgreSQL and full-flow tests | No PostgreSQL available. `tests/integration/` is written, skips locally and is set to fail if services are missing in CI (`IDEAXIS_REQUIRE_INTEGRATION=1`). | CI, then Rafay |
| Redis adapter against a real server | Same. The adapter is only tested with a stub offline. | CI, then Rafay |
| New CI `integration` job and the existing jobs | All seven jobs passed on the final PR #4 head. | Verified in [hosted run 46706486898](https://github.com/Abdul-Rafay-Jamil/IdeAxis/actions/runs/46706486898) |
| `docker build` of the gateway image with the added packages, Compose `app` profile | No Docker on this laptop. | Rafay |
| Kustomize render, kubeconform, server dry run, pod startup and NetworkPolicy tests for PostgreSQL, Redis, the migration Job and the new allow rules | No Kubernetes. Manifests unverified beyond YAML syntax. PostgreSQL and Redis images are tagged, not digest-pinned. | Rafay |
| Trivy scan of the new gateway image and dependency set | No Docker. | Rafay |
| Resource sizing | Gateway limit raised to 384 MiB as an estimate for Argon2id plus SQLAlchemy. No measurement. | Rafay |
| actionlint on the workflow | Not available locally. | Rafay |

## Mocked versus real

| Real | Mocked |
| --- | --- |
| Accounts, hashing, tokens, ownership | Evidence items (reserved `.invalid` URLs, `mock_*` sources) |
| Profile and idea versioning, runs, events, traces, verdict storage | The four scoring agents' scores and estimated build hours |
| State machine, retries, timeouts, parallel scorers, idempotency | Cost (always 0) |
| Calls to the real M11 and its decisions | Clarification, approval and spend policies are inactive defaults |
| SSE progress, rate limits, cache keys and hit counters | |

## Review corrections (final state)

Code review of the eight original commits found the issues listed here. All were corrected on the same branch.

| Finding | Correction |
| --- | --- |
| M2 and M3 ran inside the gateway, against the one-container-per-module requirement. | Separate internal services with their own images, probes, manifests and token-guarded APIs (ADR 005). M1 has no data store. A test asserts the packages do not import each other. |
| Scorer split (market, competitive, technical, learning) did not match Project section 4. | Four agents: Demand and Pain; Competition and Differentiation; Feasibility for this student; Risk. Learning is produced by the Feasibility agent. Tests assert coverage of all six dimensions and an isolated Risk agent. |
| `[mock:...]` markers were always honored. | Honored only with `MOCK_MARKERS_ENABLED=true`. The setting and default scenario are part of the cache identity. A run whose mode differs from the provider fails with `evidence_mode_mismatch`. |
| A reused `Idempotency-Key` with a different body silently returned the first run. | Request fingerprint stored (migration 0002). Mismatch returns 409. |
| Login limited per address only. Event streams unlimited. | Added a per-account login limit and a per-user stream limit. |
| M2 run-store endpoints would let a caller mark a run succeeded without a result or attach a verdict to another run. | Terminal states are reachable only through succeed or fail. Verdict identity is checked against the run. Both covered by tests. |
| A crash or lost hand-off left runs `queued` or `running` forever. | M3 recovery sweep re-dispatches stale queued runs and closes abandoned running runs as `interrupted`. Paused and finished runs are untouched. |
| Budget counters were never released. | Released when a run ends. |
| PostgreSQL and Redis images were tagged, not pinned. | Pinned by index digest in Compose, Kubernetes and CI. The digests were read from the registry API, not verified by pulling. |
| Integration job could pass with skipped tests. New services were not built or scanned. | The job fails on any skip. The image matrix now covers gateway, profile, orchestrator and verdict. |

Reviewed and found sound, with no change: Argon2id hashing and no plaintext in storage or logs, JWT algorithm pinning with required claims and expiry, ownership filtering in every repository query (foreign resources return 404), parameterized SQL through SQLAlchemy, user and version scoped cache keys, atomic version numbering, compare-and-set terminal states and the single transaction for verdict, state and final event.

### Executed locally

| Check | Result |
| --- | --- |
| Ruff lint, format check | All checks passed, 86 files formatted. |
| mypy (strict) | No issues in 68 source files. |
| Pytest, full offline suite | **227 passed, 1 skipped** in about 86 s. The 86 original Batch 1 tests all still pass. The skip is the PostgreSQL and Redis integration module. |
| Tests by file | `test_api.py` 45, `test_validate_flow.py` 19, `test_workflow.py` 19, `test_components.py` 30, `test_services.py` 26 (new), `test_migrations.py` 2, plus Batch 1 `test_http.py` 9, `test_schemas.py` 32, `test_verdict.py` 45. |
| Migrations | 0001 and 0002 upgrade an empty SQLite database, match the ORM models with no differences, and downgrade to base. Single head `0002`. |
| Native four-process run | `scripts/dev_stack.py` started M11, M2, M3 and M1 as separate uvicorn processes against a SQLite file. `scripts/smoke_validate.py` passed (register, login, profile, GO, PIVOT and NO-GO runs with SSE streams, ideas and versions). A direct call to an internal M2 route without the token returned 401. |
| YAML syntax | All `k8s/*.yaml`, `docker-compose.yml` and the workflow parse. Syntax only. |

### Not executed (Rafay)

- PostgreSQL repositories, Alembic on PostgreSQL, the Redis adapter against a server, and the full flow on both: `tests/integration/` skips locally and runs in the CI integration job.
- `docker build` of the four images, Compose `app` profile, Trivy scans, actionlint.
- Kustomize render, kubeconform, server dry run, pod startup, resource measurement and the NetworkPolicy allow and deny tests for the new paths.
- Pulling the pinned PostgreSQL and Redis digests.

### Remaining limitations

- Run execution is in-process asyncio in M3 with a recovery sweep, not a durable queue.
- Tokens are stateless, with no logout or revocation. The internal token is static.
- The rate-limit client address is the socket peer and needs trusted forwarded headers behind a proxy.
- Every authenticated request calls M2. The extra hop is untested under load.
- The CI database password is a non-secret throwaway for an ephemeral service container.
- Registration reveals whether an email is already registered.

## CI image scan fix (run 46705449208)

- **Failure (confirmed from the job logs):** the first hosted run passed Python quality, PostgreSQL and Redis integration and Kubernetes manifests. All four `Image build and scan` jobs built their images but failed the Trivy gate on the same fixable HIGH finding: `zlib1g` 1:1.2.13.dfsg-1, CVE-2026-85091 (heap buffer overflow in `gz_vacate()`), fixed in 1:1.2.13.dfsg-1+deb12u1.
- **Correction:** added `zlib1g=1:1.2.13.dfsg-1+deb12u1` to the existing pinned `apt-get --only-upgrade` list in the gateway, profile, orchestrator and verdict Dockerfiles. The base image digest, the earlier libpam and libzstd pins, non-root `USER 10001:10001` and the hash-locked dependencies are unchanged. Trivy settings were not touched.
- **Verified locally:** static inspection only. Each Dockerfile contains the zlib pin once, the digest-pinned base in both stages, the non-root user and the earlier pins. No image was built here.
- **Final PR result:** all four image jobs and the other three checks passed at `835038e`. PR #4 merged at `32ea97c`. Local runtime verification is recorded in [Batch 3A evidence](batch-3a.md). [Hosted run](https://github.com/Abdul-Rafay-Jamil/IdeAxis/actions/runs/46706486898)
