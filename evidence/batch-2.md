# Batch 2 verification · 2026-11-30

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
| New CI `integration` job and the existing jobs | Branch not pushed. No GitHub Actions run exists. | Rafay on PR |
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
