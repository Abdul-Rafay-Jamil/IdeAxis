# IdeAxis

**Which software project should you build, and why?**

IdeAxis is a multi-agent system that helps students find software projects that fit their skills, time and team. Bring your own idea or pick one from **Discover**. You can trace a verdict back to its sources, challenge a claim and compare two versions of the same idea.

[Run the demo](#quickstart) · [How decisions work](#how-decisions-work) · [Architecture](#architecture) · [Developer checks](#developer-checks)

![IdeAxis Compare Ideas view showing two saved evaluations, their scores and supporting evidence](evidence/ui-final/ideaxis-compare-ideas.png)

*Compare Ideas in a local demo with synthetic data. [See the full UI walkthrough](docs/handoff/batch-8-final-ui.md).*

## How decisions work

**Discover** ranks opportunities using your profile and gaps in the available evidence. **Validate** takes a selected idea or your own proposal, retrieves relevant sources and evaluates six dimensions. You can follow the run in **Live Analysis** and inspect citations in the result.

The [scorers](services/scorers/) return a score with supporting citations or abstain when they lack evidence. The [Verdict Engine](services/verdict/) applies explicit rules, including minimum evidence requirements, before returning **GO**, **PIVOT**, **NO-GO** or **INSUFFICIENT EVIDENCE**.

| Version in a [recorded local run](docs/handoff/batch-9-finetuned-integration.md) | Verdict | What the student learned |
| --- | --- | --- |
| Original submission | **INSUFFICIENT EVIDENCE** | All three sources came from one platform. The evidence failed the diversity check. |
| Revised submission | **GO** · 71.0 | The idea passed, but the engine flagged the decision as **BORDERLINE**. |

Use **What-if** to see whether a small change in priorities would flip a close decision. Use **Challenge** to question a specific claim, then compare the saved versions in **History**. In a [worked example](docs/demo/verdict.md), lowering the feasibility weight from 25 to 20 changes the score from 70.5 to 69.87 and flips GO to PIVOT.

## Quickstart

The browser demo runs locally with **Python 3.12**, **Node.js** and **npm**. It uses temporary storage and fixed sample evidence and scores. You can run it without Docker, model downloads or API keys.

### 1. Start the backend

In PowerShell, clone the repository and start the services. If you already have a checkout, start at the virtual environment step from the repository root.

```powershell
git clone https://github.com/Abdul-Rafay-Jamil/IdeAxis.git
cd IdeAxis
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --require-hashes -r requirements-dev.txt
.\.venv\Scripts\python.exe -m scripts.smoke_discover --serve --port 18640 --startup-timeout 90
```

### 2. Start the web app

Leave the first terminal running. Open a second PowerShell terminal in the repository root. The backend reserves several ports starting at `18640`. Point the UI at the gateway on `18648`.

```powershell
Set-Location services/ui
npm.cmd ci
$env:IDEAXIS_UI_GATEWAY = 'http://127.0.0.1:18648'
npm.cmd run dev -- --port 18730
```

Open [http://localhost:18730](http://localhost:18730), create a local test account and complete onboarding. Try **Validate** with a project idea, review the evidence, then refine the idea and compare both versions. Stop each server with `Ctrl+C` when you're done.

<details>
<summary>Run the Validate API without the web app</summary>

After installing the Python dependencies, run the following command from the repository root.

```powershell
.\.venv\Scripts\python.exe scripts/dev_stack.py
```

In a second terminal at the repository root, run the smoke test against the local gateway.

```powershell
.\.venv\Scripts\python.exe scripts/smoke_validate.py --gateway http://127.0.0.1:8000
```

Explore the [interactive API docs](http://127.0.0.1:8000/docs). This development stack uses disposable SQLite storage and mock evidence.

</details>

## Architecture

| Layer | Responsibility |
| --- | --- |
| [React, TypeScript and Vite](services/ui/) | Show live progress, approvals, evidence, version comparisons and run traces. |
| [FastAPI gateway](services/gateway/) and [orchestrator](services/orchestrator/) | Route browser requests, coordinate the agents and track each run. |
| [Profile and persistence](services/profile/) | Save profiles, ideas, versions and verdicts in PostgreSQL. Redis caches results using versioned keys. |
| [Scouts](services/scouts/) and [knowledge base](services/kb/) | Collect public Show HN, GitHub and DEV.to records. Combine keyword search with BGE embeddings and return citations. |
| [Model service](services/model/) and [verdict engine](services/verdict/) | Serve the local scorer through llama.cpp. Apply deterministic decision rules and report how sensitive the verdict is to changes. |

### Using the fine-tuned scorer

The [local inference guide](docs/handoff/batch-9-finetuned-integration.md) describes the separate setup for a knowledge-base snapshot, BGE embeddings, llama.cpp and a fine-tuned **Qwen3-1.7B** GGUF. The snapshot and model files are outside Git. The model scores individual dimensions. Idea generation and debate follow deterministic rules.

In the documented CPU smoke test, three ideas across six dimensions produced **17 scores and one abstention**. All 18 responses passed format validation. This check measures whether the service returns usable responses. It does not measure scoring accuracy. A CPU verdict can take several minutes.

## Developer checks

Run backend checks from the repository root. On Linux or macOS, use `python3.12` to create the virtual environment and `.venv/bin/python` to run the commands.

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy
.\.venv\Scripts\python.exe -m pytest -q
```

Run the UI checks from `services/ui` after `npm.cmd ci`.

```powershell
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run test
npm.cmd run build
```

> [!WARNING]
> The integration tests reset the PostgreSQL schema. Point `IDEAXIS_TEST_DATABASE_URL` at a disposable test database and `IDEAXIS_TEST_REDIS_URL` at a separate Redis logical database before running `pytest tests/integration`. See [test configuration](docs/architecture/contracts.md#configuration).

## Project documentation

- **Demo** · [UI and browser checks](services/ui/README.md) · [Demo commands](docs/demo/commands.md)
- **Design** · [System architecture](docs/architecture/system.md) · [Decision records](docs/decisions/) · [Shared contracts](shared/schemas/)
- **Operations** · [Compose and Minikube](docs/architecture/platform.md) · [Delivery runbook](docs/architecture/delivery.md) · [Platform integration](docs/handoff/final-platform-integration.md)
- **Project records** · [Progress](docs/progress.md) · [Requirements and traceability](docs/academic/traceability.md) · [Platform evidence](evidence/batch-3a.md) · [Delivery evidence](evidence/batch-4a.md)

## Contributors

- **Abdul Rafay Jamil** · Architecture, core engineering, platform, integration and deployment.
- **Momin Khawaja** · Application development and AI services.

Both developers contribute code and review each other's pull requests.
