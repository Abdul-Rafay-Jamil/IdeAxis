# Requirement traceability

**Sources** · Local Project.pdf (P, 6 pages) and Project_Guide.pdf (G, 8 pages). The source PDFs are kept locally. Status is for Batch 1, with platform results tracked in [verification](../../evidence/batch-1.md). Pending rows remain in scope for later batches.

## User capabilities

| ID and source | Acceptance evidence | Batch 1 |
| --- | --- | --- |
| U1 · P §2, G §2–3 | Register/login, persistent editable profile and demonstrably profile-sensitive recommendations. | Partial · profile contract and goal/capacity inputs; account flows, storage and recommendations pending. |
| U2 · P §2, §3.1 | Discover in a niche or generally; ranked results with verdicts and short reasons. | Pending. |
| U3 · P §2, G §3, §7 | Live authorized stream shows active agent, tool calls and spend. | Partial · trace and progress contracts; stream/UI pending. |
| U4 · P §2, §4, G §3, §7 | Estimate cost, pause before spending over budget, accept approval or decline. | Partial · approval progress shape; enforcement and UI pending. |
| U5 · P §2, §3.2 | Submit or select an idea, ask only material clarifications, show the verdict card. | Partial · idea/version and internal verdict interface; intake, clarify and UI pending. |
| U6 · P §2, §5, G §2.3 | Card shows verdict, gates, six scores and evidence links, weights, confidence and stability. | Partial · core verdict contract and calculation; citation-rendering UI and stability pending. |
| U7 · P §2, §5.3, G §3 | Find a minimal change to GO; apply it, rerun scorers and produce version 2. | Pending · version and response types available. |
| U8 · P §2, §5.3 | Challenge a claim; critic defends supported claims and removes unsupported ones; engine recalculates. | Pending. |
| U9 · P §2, G §2–3 | List history and versions; compare two ideas on the six dimensions. | Pending · record types available. |
| U10 · P §2, §5.2–3 | Explain which evidence is missing or why confidence is insufficient; abstain. | Partial · engine reasons and tests; card/workflow pending. |

## Modules

| ID and source | Required capability and verification | Batch 1 |
| --- | --- | --- |
| M1 · P §4, G §3, §8 | Only entrance; web chat, progress, approvals, cards, history, auth, input validation, rate limits, runtime API location, metrics, component tests and service probes. | Partial · probe-only gateway with JSON errors and logs. The smoke test calls M11 directly for verdict validation. Public user APIs, workflow integration and UI are pending. |
| M2 · P §4, G §2–3, §9 | Layered routes/services/repos; migrations; Postgres users, profile, ideas/versions, verdicts/scores, approvals, trace index, conversations, runs; Redis TTL retrieval/verdict cache, profile/rubric-aware keys and visible hits. | Pending · selected stores and profile/idea/run contracts. |
| M3 · P §3–4, G §7 | Two testable state machines; explicit routing, parallel scorers, timeouts/retries, bounded spend and approval gates, selective reruns and trace every decision. | Pending · workflows and boundary design. |
| M4 · P §4, G §5, §9 | ≥3 sources, CronJob and on-demand scouts, per-source limits and failure handling, M5 as only exit. | Pending. |
| M5 · P §4, G §3, §5, §9.3 | Fetch connectors, allowlisted domains, allowed official APIs/pages, terms/robots, honest User-Agent, quotas, cache, backoff and injection sanitization; only M5 gets internet egress. | Pending · trust and policy design; namespace default deny available. |
| M6 · P §4, G §2–3 | Postgres metadata and vector index; hybrid search and reranking; date/source/niche filters, card/chunk IDs, citations, freshness and coverage; labelled retrieval benchmark. | Pending · card/evidence contracts and storage decision. |
| M6i · P §4, G §2, §5, §9 | Repeatable dedupe/chunk/embed/index, stable IDs, freshness, documented snapshot and ≥1,500 cards across ≥3 public sources. | Pending. |
| M7 · P §4, G §2 | Cluster/name niches; monthly mentions/launches; rising/flat/saturated, gaps consumed by ideation and validators. | Pending. |
| M8 · P §3–4 | Ideator, Gap Analyst, Skeptic; ≤3 rounds; evidence-backed gaps and objections; drop defeated ideas. | Pending. |
| M9 · P §3–4, §5.1, G §2.2 | Four parallel agents, distinct rubrics/tools/schemas, six dimensions; computed plus rubric model judgment; valid evidence IDs or abstention. | Partial · common cited dimension contract and tests; agents and per-scorer rubrics/tools/schemas pending. |
| M10 · P §4, G §3, §6 | 1B–3B LoRA/QLoRA scoring model, independent container, output validation, retry once on invalid output, logged hosted fallback, base/tuned/hosted comparison. | Pending. |
| M10t · P §4, G §6 | Offline data/training/eval/export pipeline; reproducible scripts, data and commands; hosted draft labels, human review, by-idea split; artifact import. | Pending. |
| M11 · P §5, G §2.3, §3, §9–10 | All six dimensions, three weight presets, four hard gates in order, score/confidence, thresholds/floors and deterministic code under ConfigMap. Then accepted challenges (score −0.5 per objection capped at −1.0, confidence −0.1), sensitivity and what-if plus tests and human tuning. | Partial · base scoring, gates, confidence, thresholds, floors and their edge cases implemented. Challenge rules, sensitivity (±20% each weight with proportional redistribution and ±1 on least-confident score), what-if/version flow and calibration pending. |
| M12 · P §3–4, G §3, §5, §7 | Validate claims against evidence, guard input/injection, discard unsupported claims, enforce expensive action approval. | Pending. |
| M13 · P §4, G §2.3, §7–9 | Per-step redacted traces, replay, token/page/step/cost budgets, versioned prompts/rubrics, evaluation Job/nightly, post-ingestion drift, dashboard, metrics and behavior fixtures. | Partial · trace and progress contracts; runtime and harness pending. |
| M14 · P §1, §4, G §4, §8–9 | Protected main, PR/issues/reviews, conventional commits, intentional conflict resolved in PR, Actions, Jenkins, registry, one module per container, minimum six distinct images, probes/resources/security, rollout/rollback and full cluster. | Partial · two non-root images, Compose, PR workflow, isolated Calico target and Kubernetes base. Full delivery, branch/PR evidence, Jenkins and system deployment pending. |

## Evaluation, data and delivery minimums

| Source | Required metric or artifact | Batch 1 |
| --- | --- | --- |
| P §1, G §5 | Use permitted official sources, retain minimum public data with source and URL, respect terms/robots/limits, retain a reproducible snapshot, keep private data and keys out of repository. | Hygiene and plan in place; source qualification and snapshot pending. |
| P §4, G §2, §5 | ≥1,500 deduplicated cards across ≥3 sources. | Pending. |
| P §4, G §8.1 | ≥20 hand-written queries, measure relevance and block retrieval regressions against a real baseline. | Pending. |
| P §4, G §6.1 | ≥300 idea/evidence/dimension examples spanning all six dimensions/score levels; ≥60 marked human-checked and fixed when needed; JSONL messages; split by idea (80/20 is an example); keep verdict-tuning ideas out. | Pending. |
| G §6.2 | 1B–3B model and cloud PEFT/TRL or equivalent; record rank, learning rate, epochs, batch and loss, merged/optionally quantized artifact outside Git, standalone scorer, measured resources. | Pending. |
| G §6.3 | Base, fine-tuned and hosted on human-checked holdout; MAE, within-one rate, valid JSON rate, real evidence ID rate, latency, cost and one failed benefit example. | Pending. |
| P §5, G §10 | One versioned rubric per dimension with anchors and ≥1 worked example per score level; record features and output contract. | Pending. |
| P §5, G §10 | Independently labelled human verdicts where possible, reconcile labels and record authors; include GO, NO-GO, borderline and thin evidence; separate from training. Measure before/after confusion matrices and false GO on human NO-GO. Calibrate thresholds, floors and weights without overfitting; store final values in ConfigMap. | Partial · baseline defaults and worked example implemented; calibration/evaluation pending. |
| G §7 | Record/replay model outputs and cover invalid JSON, timeout, empty source, poisoned page. Harness checks tools, evidence, budget and injection, reports agreement/confusion, runs as K8s Job and nightly; drift after each ingestion and dashboard metrics. | Pending · offline contract and engine tests use synthetic fixtures. |
| G §4.2, P §1.3 | Two developers commit code, review each other and can explain system. One issue per task and linked PR, required checks, other-member review and intentional merge conflict resolution. | Partial · local branch and workflow procedure; collaboration evidence pending. |
| G §8.1 | Every PR runs lint/types, unit, UI component and retrieval gate plus Docker build/scan and Kubernetes validation. Required on main. | Partial · current-scope quality, images and manifests; hosted runs, required checks, UI and retrieval gates pending. |
| G §8.2, §9 | Jenkins checkout/build/tag/push/deploy/smoke and nightly baseline eval, failures block promotion. Namespace, ingress, HPA, deployments/services, Postgres/vector PVC and Redis, CronJobs, eval/import Jobs, ConfigMaps/Secrets, probes, non-root, measured resources, traces/dashboard, rollout undo, allow M5-only egress with DNS/service rules. | Partial · namespace, deployments/services, ConfigMaps, probes, non-root, starter resources, default deny and RollingUpdate; see platform evidence for actual verification. Remaining objects and full rollout evidence pending. |

## Submission through GCR

| P §6 item | Required evidence | Batch 1 |
| --- | --- | --- |
| 1 · Repository URL | Graders can open code, Dockerfiles, workflows, Jenkinsfile, Kubernetes manifests, fine-tuning data/scripts, rubrics, eval sets and runnable README. | Partial · local foundation; release, final artifacts and grader access pending. |
| 2 · Report | PDF up to 10 pages excluding screenshots. Summary/deviations; modules/architecture figure; verdict rules/rubrics/tuning and before/after matrices plus worked example; KB sources/counts/retrieval; model data/settings/comparison and failure example; AgenticOps; CI/Kubernetes/resources; known limits and next steps. | Partial · design, worked example, known limits and target plan; report and final measurements pending. |
| 3 · Screenshots and one-line captions | Protected main and PR checks, merge-conflict PR, passing/failing Actions and Jenkins, all pods, rollout and rollback, NetworkPolicy, profile/Discover/verdict/challenge/what-if v2/insufficient-evidence UI, trace/dashboard/drift, retrieval and fine-tuning comparison. | Partial · Batch 1 textual evidence; final screenshots and captions pending. |
| 4 · AI log and at least 3 ADRs | Track prompts, generated material, human edits and reasoning; short context/options/decision/trade-off records. | Initial [AI log](../ai-usage-log.md) and three [ADRs](../decisions) available; keep updating. |
| 5 · Signed contribution table | List module ownership, actual PRs authored/reviewed and approximate hours consistent with Git. Both members sign private submission. | [Public tracker](contributions.md) initialized; hours, PR evidence and private signed copy pending. |
