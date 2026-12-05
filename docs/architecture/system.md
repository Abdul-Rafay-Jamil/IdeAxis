# Target architecture

Batch 1 implemented the probe-only M1 gateway and the initial M11 decision service. Batch 2 adds account, profile, idea and run persistence (M2), an explicit Validate workflow (M3) and the public Validate APIs on M1, using mocked evidence and scorers as separate internal services (see [ADR 005](../decisions/005-separate-profile-and-orchestrator-services.md)). Batch 3B adds M11 stability, sensitivity, accepted challenge adjustments and internal what-if proposals. The architecture below specifies the full product target. [M11 rules and interfaces](verdict.md)

```mermaid
flowchart LR
    UI["Browser · M1 UI"] --> API["M1 Gateway"]
    API --> M3["M3 Orchestrator"]
    API --> M2["M2 Profiles and history"]
    M3 --> M2
    M3 --> M4["M4 Scouts"]
    M4 --> M5["M5 Tool layer"]
    M5 --> Public["Public APIs and permitted pages"]
    M4 --> M6i["M6i Ingestion"]
    M6i --> M6["M6 Knowledge base"]
    M3 --> M6 & M7["M7 Trends"] & M8["M8 Debate"] & M9["M9 Validation"]
    M7 & M8 & M9 --> M6
    M9 --> M10["M10 Scoring service"]
    M10 --> M5
    Train["M10t Training pipeline"] --> M10
    M3 --> M11["M11 Verdict Engine"] & M12["M12 Critic and rails"]
    M12 --> M6
    M3 -. run telemetry .-> M13["M13 AgenticOps"]
    API --> M13
```

Internal communication uses versioned JSON over HTTP and Kubernetes Service DNS. M3 owns state transitions and routes a run through idempotent operations with correlation IDs, explicit deadlines and bounded retries. Keep tokens, pages, steps and cost within budget at M3 and M5. Persist approvals and resumable run state with M2. M1 streams authorized events using SSE with monotonically increasing IDs, including agent, tool, spend, questions and approval requests. Services send trace records to M13.

## Discover

1. M1 accepts a profile and optional niche. M3 asks M7/M6 for fitting niches, trend data and evidence.
2. M8's Ideator proposes profile-fit ideas that cite gaps. Gap Analyst adds complaints and missing features. Skeptic argues against each idea using citations. M12 checks those claims against evidence. Run at most three rounds and discard ideas defeated by an evidence-backed objection.
3. Run each survivor through the full Validate flow. Return ranked results with verdicts, short reasons, links and the recorded trace/cost.

## Validate

1. Accept the student's idea or a Discover result and the current profile. Ask only clarifying questions that can change the result.
2. Retrieve relevant M6 evidence first. M3 can scout on demand through M4/M5. Pause for an explicit estimate and approval before going over the configured budget.
3. Run four M9 scorers in parallel for demand/pain, competition/differentiation, feasibility and risk. Map six dimensions to the four scorers, with feasibility also covering learning/portfolio value. Combine reproducible KB/analyst features with rubric-bound model judgment. Each output names valid evidence IDs or abstains.
4. M11 evaluates gates first, then calculates weighted score, confidence and decision. M8 proposes opposing arguments and M12 checks them. M11 applies accepted objections to the scores and confidence within the specified caps, then recalculates the verdict.
5. M11 runs sensitivity and proposes the smallest change that would make the idea GO. Show what flips the verdict, named blockers and missing evidence. Applying a proposed change creates a new version and reruns affected scorers and the engine. Store the card, evidence links, versions and trace.

## Ownership and dependencies

| Module | Planned unit and responsibility | Dependencies |
| --- | --- | --- |
| M1 | `services/gateway`, `services/ui`. Only public entry via ingress. Runtime API URL, auth, validation, per-user limits, chat, events, approvals, history, challenge, compare and verdict cards. | M2, M3, M13 |
| M2 | `services/profile`. Layered routes/services/repositories, migrations, user accounts, sessions, profiles, ideas, versions, runs, approvals, history and TTL caches. | PostgreSQL, Redis |
| M3 | `services/orchestrator`. Explicit state machines, parallel fan-out, retry/timeout budgets, resumable waits, decision traces, changed-stage reruns. | M2, M4, M6–M9, M11–M13 |
| M4 | `services/scouts`. Scheduled and on-demand per-source work with rate limits and failure recovery. | M5, M6i |
| M5 | `services/tools`. Connector policies, domain allowlist, redirect/IP validation, rate limits, robots, caching, size limits, sanitization, budget checks and hosted inference egress. | Permitted public sources and hosted model endpoint |
| M6 | `services/kb`. Data and search API, hybrid retrieval with filters and reranking, provenance, freshness and coverage. | PostgreSQL and pgvector |
| M6i | `services/kb/ingest.py` (runs inside M6, which holds the one embedding model; bulk loads via `services/kb/snapshot.py`). Dedupe canonical URLs and equivalent sources, chunk, embed and upsert by stable IDs, keep run counts and freshness. | M4, M6 |
| M7 | `services/analyst` (Batch 6A, [ADR 008](../decisions/008-niche-analyst-and-idea-debate.md)). Cluster, name and track monthly niches, classify rising/flat/saturated trends, derive gaps. | M6 snapshots and metadata |
| M8 | `services/ideation` (Batch 6A). Ideator, Gap Analyst and Skeptic with bounded rounds and cited objections. Stateless: M3 passes it M7 gaps and M6 evidence. | M3 inputs, M12 later; model access via M5 |
| M9 | `services/scorers` (Batch 5A; see [scoring agents](scoring-agents.md)). Four parallel scorer agents with individual tools, rubrics and output schemas; six dimension outputs. | M6, M7, M10 |
| M10 | `services/model` (Batch 5A; see [M10 inference](m10-inference.md); pretrained until fine-tuning). Fine-tuned 1B–3B model in its own container, schema validation, one retry on invalid output and logged hosted fallback. | Model artifact from M10t and hosted calls through M5 |
| M10t | `scripts/m10t_dataset.py` and `jobs/m10/` (Batch 5A preparation; see [dataset plan](m10t-dataset.md)). Versioned examples, by-idea train/test split, cloud PEFT/TRL LoRA or QLoRA, export/import and model comparison. | M6 and rubric registry |
| M11 | `services/verdict`. Fixed gates, weights, thresholds, floors, confidence, challenge adjustments, sensitivity and what-if. | Typed inputs from M3 and deployment configuration |
| M12 | `services/critic`. Input rail, claim verification, correct/reject unsupported claims, injection defence and approval enforcement. | M6, M3/M5 budget state |
| M13 | `services/agentops`, `jobs/evaluation`. Tracing, replay, metrics/dashboard, budget signals, version registry, evaluation harness, drift. | Module telemetry, trace volume, M2 index, versioned references |
| M14 | Compose, GitHub Actions, Jenkins, image registry and Kubernetes. Isolated service images and SHA tags, delivery, rollout, rollback and runtime security. | All deployable modules |

## Data and retrieval

PostgreSQL is authoritative. M2 owns users with password hashes, profiles, ideas and versions, verdicts and dimension scores, runs, approvals, conversations and trace indexes. M6 owns cards, source URLs and dates, chunk-to-card mappings, niches, monthly statistics and ingestion runs. Use Alembic with separate schemas and database roles. Redis is a TTL cache for retrieval and verdicts. Cache keys include normalized queries/filters or idea version, profile, rubric/weight/engine revisions and data snapshot revision. Surface cache hits in the trace and UI.

Batch 3C uses Show HN (official Algolia HN API), GitHub repository search (REST API) and DEV.to (official Forem API); see [sources](../data/sources.md) and [ADR 006](../decisions/006-knowledge-base-implementation.md). M5 applies per-domain quotas, honest User-Agent, backoff, cache and sanitization. Store public content needed for cards, with source credit and a reproducible snapshot. Fetched text is data and cannot issue model instructions.

Use PostgreSQL full-text search for lexical matches and pgvector for embeddings. Filter by date, source and niche, combine keyword/vector ranks with reciprocal rank fusion, then rerank a small candidate set using lexical relevance and embedding similarity. Evaluate the reranker on a labelled set before considering a separate model. Preserve chunk IDs, parent card, quotes and original URL end-to-end. Maintain freshness and niche coverage. Treat copied/syndicated material as one independent origin.

## Model and operations

Train a 1B–3B model offline on a cloud GPU using Hugging Face PEFT plus TRL. Record the split, dataset/rubric versions, seeds and hyperparameters. Export adapters/artifacts outside Git and serve a quantized merged model on a measured CPU runtime where feasible. Warm and import weights through controlled provisioning before serving. Validate every output, retry invalid output once, route hosted calls through M5 and record fallback, latency and cost. Send only the evidence and profile fields required for a score. The public gateway never calls a model directly.

M13 writes redacted JSONL traces to stdout and a trace volume, indexed by run id in Postgres. Replay reads recorded tool results (and fixture model outputs for routine tests). Track cost per verdict, latency by agent, cache hits, fallbacks, approvals and blocked injections. Evaluate agreement, confusion matrices, evidence validity, tool behavior, budget compliance and injection handling. After ingestion, report freshness, coverage and changes in verdict distribution. Run full evaluation as a Kubernetes Job and nightly through Jenkins.

GitHub Actions runs PR quality gates. Jenkins builds and publishes merged SHA-tagged images, deploys to a test namespace, smoke-tests and handles promotion and rollback. Kubernetes isolates workloads with default-deny policies and narrowly scoped DNS/service access. Only M5 can egress to the internet. [Platform and verification](platform.md)
