# IdeAxis

**Discover. Evaluate. Decide.**

IdeAxis helps students pick a software project that fits their goals and capacity. It is designed to discover underserved niches, validate a submitted idea against public evidence, and explain a GO, PIVOT, NO-GO or INSUFFICIENT EVIDENCE decision with links and reasons.

## Current release

The foundation ships a FastAPI gateway with health, readiness, structured request logs and JSON errors. A separate internal Verdict Engine accepts synthetic or upstream evidence and dimension scores and computes decisions with fixed rules. Shared Pydantic 2 models define version 1 of the wire contracts for profiles, ideas, evidence, verdicts and run telemetry. This release has no browser UI, account storage, agent workflow, retrieval or model inference.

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

Launch the gateway and internal Verdict Engine in separate terminals.

```powershell
.\.venv\Scripts\python -m uvicorn services.gateway.main:create_app --factory --port 8000 --no-access-log
.\.venv\Scripts\python -m uvicorn services.verdict.main:create_app --factory --port 8001 --no-access-log
```

In a third terminal, run the worked example and probe both services.

```powershell
.\.venv\Scripts\python scripts/smoke.py --gateway http://127.0.0.1:8000 --verdict http://127.0.0.1:8001
```

Both apps read environment variables. See [configuration and API details](docs/architecture/contracts.md). For Linux/macOS, use `python3.12` and `.venv/bin/python`. For Compose, Kubernetes and image checks, see the [platform runbook](docs/architecture/platform.md).

## Stack and repository

| Layer | Foundation | Target |
| --- | --- | --- |
| Application | Python 3.12, FastAPI, Pydantic | React, TypeScript, Vite, Python state machines |
| Data and AI | Validated JSON contracts and deterministic scoring | PostgreSQL/Alembic, Redis, pgvector and full-text search, Hugging Face LoRA/QLoRA with hosted fallback |
| Quality and delivery | Ruff, mypy, Pytest, Docker Compose, Kubernetes/Calico, PR workflow | Vitest, retrieval and evaluation gates, Jenkins delivery and nightly evaluation |

- `services/` contains the gateway and Verdict Engine. `shared/schemas/` defines the wire contracts.
- `tests/` contains offline unit and HTTP contract tests. `scripts/` contains the live smoke test.
- `k8s/` and `.github/workflows/` contain manifests and PR checks. `evidence/` records verification.
- `docs/` contains architecture, decisions, progress, academic traceability and handoffs. Runtime rules ship in the Kubernetes ConfigMap and service settings. Planned `jobs/`, `rubrics/`, `prompts/`, `config/` and `eval/` directories will be added when they gain working content.

## Roadmap

1. Connect the API, profile persistence and workflow state using mocked scorer and evidence ports.
2. Add controlled collection, searchable evidence, niche analytics, agent debate and evidence-backed scoring.
3. Complete verdict stability, challenge and what-if, then train, compare and calibrate the scorer.
4. Finish the UI, AgenticOps and evaluation gates, then verify delivery and rollback for the full system.

[Progress](docs/progress.md) · [Decision records](docs/decisions) · [Requirements](docs/academic/traceability.md) · [Handoff](docs/handoff/batch-1.md)

## Contributors

- **Abdul Rafay Jamil** · Architecture, core engineering, platform, integration and deployment.
- **Momin Khawaja** · Application development and AI services.

Both developers contribute code and review each other's pull requests.
