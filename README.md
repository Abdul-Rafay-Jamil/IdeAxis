# IdeAxis

**Discover. Evaluate. Decide.**

IdeAxis helps students pick a software project that fits their goals and capacity. It is designed to discover underserved niches, validate a submitted idea against public evidence, and explain a GO, PIVOT, NO-GO or INSUFFICIENT EVIDENCE decision with links and reasons.

## Current release

**Validate works end to end on mocked evidence.** A student can register, log in, keep a versioned profile, submit an idea, watch a live progress stream and receive a GO, PIVOT, NO-GO or INSUFFICIENT EVIDENCE verdict computed by the deterministic Verdict Engine (M11). Ideas, versions, runs and verdicts are stored in PostgreSQL, results are cached in Redis with version-aware keys, and every run is traced.

**Batch 3C (branch `feat/knowledge-base-rag`) adds real evidence.** Scouts (M4) collect public Show HN, GitHub and DEV.to records through the controlled tool layer (M5). Ingestion (M6i) deduplicates them into idea cards with BGE embeddings, and the knowledge base (M6) serves hybrid keyword and semantic search with reranking, filters and citations. With `evidence_provider=m6`, Validate cites real cards. **Scoring is still mocked**, and such runs are labelled "real evidence, mock scorers". Default runs remain fully mocked (`evidence_mode: "mock"`). Try retrieval without a database: `python -m scripts.kb_search "habit tracker"` (see [demo commands](docs/demo/commands.md)). The fine-tuned scoring model, Discover and the browser UI are still to come. See the [requirement matrix](docs/academic/traceability.md).

**Verdict Engine (Batch 3B).** By default evidence and scoring remain deterministic fixtures, and runs are labelled `evidence_mode: "mock"`. M11 reports stability and supports internal what-if proposals and accepted-objection adjustments. Real scoring, Discover, the browser UI, public challenge and apply-and-rerun workflows, and human calibration are pending. [M11 demo](docs/demo/verdict.md) · [Requirement matrix](docs/academic/traceability.md)

## How the product will work

- **Discover** ranks ideas that fit a student's skills, time, team, compute and goal. A bounded agent debate tests each idea against gap evidence before it enters validation.
- **Validate** collects relevant evidence, runs four scorers, and uses code to decide the verdict. Students will be able to inspect citations, see the agents' progress and spending, authorize expensive searches, challenge claims, apply what-if changes and compare saved versions.

The browser will reach internal services through M1. M3 will orchestrate workflows, M5 will control external calls, M6 will provide citations, M9/M10 will produce evidence-backed scores, and M11 will decide. M13 will record runs and evaluate the system. [System architecture](docs/architecture/system.md)

## Run on Windows

Requires Python 3.12. Tests run without containers, an LLM or API keys.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install --only-binary=:all: --require-hashes -r requirements-dev.txt
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m ruff format --check .
.\.venv\Scripts\python -m mypy
.\.venv\Scripts\python -m pytest -q
```

### Run the Validate workflow natively (no Docker)

Four processes cooperate: M1 gateway, M2 profile, M3 orchestrator and M11 verdict. One command starts all of them with a throwaway SQLite file, fresh secrets, mock evidence and scenario markers enabled (development only).

```powershell
.\.venv\Scripts\python scripts/dev_stack.py
.\.venv\Scripts\python scripts/smoke_validate.py --gateway http://127.0.0.1:8000
```

Interactive API docs are at `http://127.0.0.1:8000/docs`. PostgreSQL and Redis integration tests run in CI or locally with `IDEAXIS_TEST_DATABASE_URL` and `IDEAXIS_TEST_REDIS_URL` set and `pytest tests/integration`. Use a disposable PostgreSQL test database because the fixture resets its schema, and a separate Redis logical database. [Configuration](docs/architecture/contracts.md#configuration)

For Linux/macOS, use `python3.12` and `.venv/bin/python`.

### Run on Compose or Minikube

The full Compose `app` profile starts PostgreSQL, Redis, the Alembic migration, and all four app services. Only the gateway publishes a loopback port. The Minikube procedure uses the isolated `ideaxis` context, a PostgreSQL PVC, and Calico. Use the default-only smoke option when scenario markers are disabled. [Platform runbook](docs/architecture/platform.md) · [Batch 3A evidence](evidence/batch-3a.md)

## Stack and repository

| Layer | Foundation | Target |
| --- | --- | --- |
| Application | Python 3.12, FastAPI, Pydantic, SQLAlchemy, Alembic, Python state machines | React, TypeScript, Vite |
| Data and AI | PostgreSQL, Redis, validated JSON contracts, deterministic scoring and mock evidence/scorers | PostgreSQL/Alembic, Redis, pgvector and full-text search, Hugging Face LoRA/QLoRA with hosted fallback |
| Quality and delivery | Ruff, mypy, Pytest, Docker Compose, Kubernetes/Calico, PR checks and Jenkins delivery automation | UI and retrieval gates, full cluster evaluation and delivery verification |

- `services/` contains the gateway (M1), profile and persistence (M2), orchestrator (M3) and Verdict Engine (M11), each with its own Dockerfile. `migrations/` holds the Alembic schema. `shared/schemas/` defines the wire contracts.
- `tests/` contains offline unit and HTTP contract tests. `scripts/` contains the live smoke test.
- `k8s/` and `.github/workflows/` contain manifests and PR checks. `Jenkinsfile` specifies delivery and nightly evaluation. [Delivery runbook](docs/architecture/delivery.md) · [Verification evidence](evidence/batch-4a.md)
- `docs/` contains architecture, decisions, progress, academic traceability and handoffs. Runtime rules ship in the Kubernetes ConfigMap and service settings. `eval/` records the mandatory delivery evaluation policy.

## Roadmap

1. Connect the API, profile persistence and workflow state using mocked scorer and evidence ports.
2. Add controlled collection, searchable evidence, niche analytics, agent debate and evidence-backed scoring.
3. Connect the browser verdict card, critic and what-if version workflow to M11. Train and compare the scorer, then calibrate M11 with human-reviewed examples.
4. Finish the UI, AgenticOps and evaluation gates, then verify delivery and rollback for the full system.

[Progress](docs/progress.md) · [Decision records](docs/decisions) · [Requirements](docs/academic/traceability.md) · [Final platform handoff](docs/handoff/final-platform-integration.md)

## Contributors

- **Abdul Rafay Jamil** · Architecture, core engineering, platform, integration and deployment.
- **Momin Khawaja** · Application development and AI services.

Both developers contribute code and review each other's pull requests.
