# Progress

### 2026-12-07 - Batch 8 compliance and functional follow-up

- Published Batch 7 in PR #24 after PR #23 merged. Fixed the hosted decline test to verify the audit record and absence of dispatch.
- Made revision submissions atomic and tied What-if edits to their base version. Added protected M11 request capture and stricter retrieval baseline compatibility.
- Native measurement remained blocked by missing private inputs. See the [compliance handoff](handoff/batch-8-compliance.md).

### 2026-12-07 - Batch 7 functional completion

- Validate now saves and resumes a material clarification before dispatch. M2 migration `0008` preserves the answer, and the existing Live Analysis view submits it as the owner.
- AgenticOps shows measured guardrail exclusions, approval decisions, agent latency and scorer cost coverage. Approved operators can read published development summaries and drift reports.
- Golden inputs were unavailable in both folds. The historical retrieval reference, 11 passing synthetic scenarios and unavailable final evaluation are recorded in [the handoff](handoff/batch-7-functional.md).

### 2026-12-07 - Batch 6B upstream and UI integration

- Synchronized with `f44e48b` and added the same-origin UI to the full Compose and Kubernetes profile and image delivery inventory.
- Native Discover/Critic passed through migration `0007`. All 140 targeted Python and 19 UI component tests passed. Hosted CI and live ingress remain pending.

## Batch 8 · History, Compare, Settings and AgenticOps · 2026-12-06

- Added the last four workspace pages with owned, persisted evaluation history, versioned comparison, authenticated profile editing and operational data from the merged AgenticOps APIs.
- History filters apply to the current run page. Replay execution stays offline. Hosted-only fallback and injection counters have no supported projection. Operator reports remain gated by M2.
- Passed 19 Vitest tests, ESLint, strict TypeScript, production build, 60 focused Python fixture tests and local Edge checks for the workspace, auth, What-if and claim challenge. Hosted deployment remains unverified.
- See the [final frontend handoff](handoff/batch-8-final-ui.md) for verification and integration.

## Batch 8 · Live Analysis and Results & Verdict · 2026-12-06

- Added an animated, workflow-specific agent view backed by authorized progress events and trace outcomes. Reconnect resumes after the last received event. One bounded telemetry endpoint returns trace pages, measured usage and budget reservations.
- Added ranked Discover results and a versioned verdict view with the stored M11 scores, gates, evidence and M12 findings. Source titles are retained on new KB evidence.
- Exposed owner-checked What-if through M3 and M11. Projection remains read-only. Editing and evaluating an improved version uses the existing Validate endpoint. The Challenge form uses M12 and links the revised and original verdicts.
- Real-time verification uses native fixture services. Missing event, usage, historical source title or reservation data is shown as unavailable. In-run clarification answers still lack a backend route.
- Edge verified all four verdict states, sequence reconnection and refresh, an M11 projection saved as a separately evaluated version, and Discover and M12 approval/review paths. The PostgreSQL/Redis suite passed four tests. Native tests confirmed selective rescoring and retained history after an evidence withdrawal.

## Batch 8 · Discover and Validate workspaces · 2026-12-06

- Rebuilt Discover around saved preferences, selectable interest categories, an exact niche filter, and the supported idea count. Niche IDs from completed runs are available in the existing result view.
- Replaced the quick Validate dialog with a dedicated page. It submits title and idea text, shows the six fixed dimensions, and asks brief pre-submission questions for sparse descriptions.
- Connected the existing run view to the owner-scoped Validate budget approval and Discover approval contracts. It can approve, decline or resume persisted runs. Answering a paused run requires a future gateway contract.
- Verified 11 UI tests, 7 focused backend tests, lint, types, and the production build. Edge exercised general and niche Discover, Validate clarification and approval, persisted History, guest rejection, and responsive layouts through the native fixture gateway. Live models and hosted deployment remain unverified.

## Batch 8 · Orbital Dashboard · 2026-12-06

- Replaced Dashboard cards with a responsive orbital workspace. The three open sections use owned ideas, M1 progress events and saved profile data.
- Connected History, idea details and a read-only comparison of stored dimension scores. The browser uses the existing session and M1 ownership checks. The Dashboard displays workflow states and event messages without estimating progress.
- Added an optional idea update timestamp to the versioned list contract. Older responses can fall back to the recorded creation date. No database migration is needed.
- Verified 8 UI tests, 4 focused backend tests, lint and type checks, and an Edge run through the native fixture gateway. Edge exercised history, comparison, a Discover approval, fault recovery and responsive layouts. Hosted deployment remains unverified.

## Batch 8 · Browser authentication and guided onboarding · 2026-12-06

- Added dedicated Login and Sign-up screens and a profile setup flow. The existing M2 account and versioned profile are authoritative. A saved setup draft resumes after refresh.
- Added a same-origin browser session transport in M1 and durable token revocation in M2. The bearer API remains compatible. Apply migration `0007` before rolling out the updated services.
- Added browser, API and PostgreSQL/Redis tests and a process-restart smoke command. See the [UI guide](../services/ui/README.md).
- Verified 49 native API and migration tests, 4 PostgreSQL 16.9 / Redis 7.4 integration tests, and 6 UI tests. Edge verified sign-up, refresh recovery, login validation, profile edits and logout against the local PostgreSQL/Redis stack. The native smoke also verified persistence and revocation across two M1/M2 process restarts. Hosted HTTPS rollout remains unverified.

## Batch 8 · Dashboard and Discover · 2026-12-06

- Added the React workspace, responsive navigation and shared UI components. Dashboard reads owned evaluations. Discover uses saved profile preferences and connects to M1 submission, approval and run status.
- Added component tests, a native fixture serving mode and a real-browser check. See the [local startup and verification guide](../services/ui/README.md).
- Hosted UI integration and the remaining frontend pages are pending.

### 2026-12-06 - Batch 6B: Final platform integration

- Added the full Compose, Kubernetes and Jenkins inventory for M7, M8, M12 and shared M13
  workloads. Added scoped network routes, gateway TLS ingress and HPA, frozen KB build inputs,
  and deployment-time model filename verification.
- Offline verification passed with 768 tests, three skips, strict mypy and Ruff. The full
  overlay passed static validation and all 11 synthetic behavior scenarios passed. Final
  evaluation correctly blocked missing inputs.
- The full backend requires a higher-memory host. Image builds and scans, live rollout and
  rollback, HPA and Calico, private artifact evaluation and final baselines remain pending.
  See the [final platform handoff](handoff/final-platform-integration.md) for verification
  commands, resource floors and submission evidence.

## Batch 1 · Foundation · 2026-11-29

- Reviewed all 14 pages of the local briefs, including diagrams. Mapped all user capabilities, modules, evaluation minimums and submission items in the [traceability matrix](academic/traceability.md).
- Added versioned JSON contracts, a FastAPI gateway with health/readiness and safe JSON logs/errors, and a separate deterministic initial Verdict Engine with a worked-example fixture.
- Added Python 3.12 locked runtime/development dependencies and offline tests, digest-pinned non-root image builds, Compose, Kubernetes manifests, default-deny NetworkPolicy and a PR workflow for the implemented scope.
- Verified the native, Compose and isolated Calico deployment paths. The controlled NetworkPolicy test blocked the call by default, allowed it under an explicit rule and blocked it after rule removal. Patched both images for the Debian findings and repeated the image scans.
- Recorded architecture, decisions, deployment plan and real verification in the [evidence record](../evidence/batch-1.md). See the [handoff](handoff/batch-1.md) for review and publishing steps.

### Pending

- M1 UI and user APIs, M2 persistence/auth/cache, M3 workflows, M4–M10/M10t data and model work, M12 critic, M13 runtime telemetry and evaluation.
- M11 sensitivity, challenge adjustments, what-if and calibration. The starting rules are in use.
- M14 hosted CI runs, branch protection/PR evidence, Jenkins, full-system deployment and resource/load measurements.

Next milestone is an offline Validate flow with stored profiles and versioned ideas, explicit run states and mocked evidence/scorers feeding the actual M11 API.

## Batch 1 · Final review corrections · 2026-11-29

- Added fragment-independent evidence origin checks, threshold-consistent JSON numbers, a shared documented HTTP error envelope, and workflow-specific run result validation.
- Restored credential-file ignores, checked public-PR hygiene, and clarified that the gateway serves probes while the smoke test calls M11 directly.
- Recorded the correction-specific regressions and runtime verification in the [evidence record](../evidence/batch-1.md).

## Batch 2 · Core application and Validate workflow · 2026-11-30

- Added M2: SQLAlchemy models and repositories, Alembic revision 0001, Argon2id passwords, expiring HS256 tokens, a Redis cache and rate-limit adapter with version-aware, user-isolated keys and visible hits.
- Added M3: an explicit Validate state machine with compare-and-set transitions, parallel mock scorers, bounded retries and timeouts, idempotent execution, real HTTP calls to M11, and clarification, approval and budget extension points.
- Extended M1 with register, login, profile, Validate, run status, SSE events, ideas and versions, with ownership checks, rate limits, validation and the shared error envelope. Probes and Batch 1 behavior are unchanged.
- Added the initial AgenticOps foundation: run-scoped redacted progress events and trace records for transitions, evidence, scorers, M11, retries, timeouts and cache hits.
- Evidence and the four scorers are deterministic mocks, labelled as such in every run. No real retrieval, knowledge base or model inference was added.
- Added PostgreSQL, Redis, the migration Job, the Compose `app` profile, NetworkPolicy allows and real PostgreSQL/Redis CI coverage. The final Batch 2 PR later passed all seven hosted jobs.
- Verified locally: Ruff, format, mypy and 201 passing offline tests (86 original, 115 new) plus a native two-process smoke test. See the [evidence record](../evidence/batch-2.md) and [handoff](handoff/batch-2.md).

### Pending

- Discover, answer and approve endpoints, challenge, what-if, compare, metrics and the browser UI.
- Real M4/M5/M6 evidence, M9 agents, M10 model, M12 critic, M13 replay, drift and dashboards.
- M11 sensitivity, challenge adjustments, what-if and calibration.
- Durable run queue and crash recovery, token revocation, trusted proxy headers, container and cluster verification of the new deployment, resource measurements and Jenkins.

## Batch 2 · Code review corrections · 2026-11-30

- Split M2 and M3 out of the gateway into separate internal services with their own images, probes and token-guarded APIs ([ADR 005](decisions/005-separate-profile-and-orchestrator-services.md)). M1 now holds no data store and forwards to them. M11 is unchanged.
- Aligned the four mock scorers with Project section 4 and produced Learning and portfolio value from the Feasibility agent, keeping Risk separate.
- Gated `[mock:<scenario>]` markers behind an explicit development setting. Mock runs stay labelled, and a run whose mode differs from the evidence provider fails.
- Security fixes: idempotency-key body binding, per-account login limit, event-stream limit, internal token on service routes, restricted terminal transitions and verdict identity checks in M2, malformed-cache handling, per-run budget cleanup.
- Added stale-run recovery for lost hand-offs and abandoned runs.
- Pinned PostgreSQL and Redis by digest, added images for the new services to the CI build and scan matrix, and made the integration job fail on skipped tests.
- Verified locally: Ruff, format, mypy (68 files), 227 passing offline tests plus a native four-process smoke run. PR #4 merged at `32ea97c` after all seven jobs passed on its final head. [Batch 2 evidence](../evidence/batch-2.md) · [Hosted checks](https://github.com/Abdul-Rafay-Jamil/IdeAxis/actions/runs/46706486898)

## Batch 3A · Core application integration · 2026-12-02

- Corrected Compose startup, Redis non-root initialization, migration readiness, M3-to-M11 token authentication and integration test exit propagation.
- Verified the merged baseline and reran lint, format, strict mypy and the full offline suite after the fixes. The four-service Compose stack passed all four mock outcomes, SSE and history. The default mock-marker setting was restored before stopping Compose and preserving its volume.
- Rolled the full stack onto the isolated Calico profile. Verified migration, PostgreSQL and Redis, the default-mock public flow, two concurrent runs, idea versioning, internal auth, network denials and readiness recovery. Startup probes fixed cold-start liveness restarts. Local datastore tests and updated image scans passed. [Evidence](../evidence/batch-3a.md) · [Handoff](handoff/batch-3a.md)

## Batch 3B · Deterministic verdict analysis · 2026-12-02

- Extended M11 with deterministic 14-scenario sensitivity, stability, accepted critic adjustments and a minimum score-only GO proposal or blocker. Every scenario uses the base gates and verdict calculation. The default HTTP contract remains compatible with M3 and M2.
- Added protected internal analysis and an evaluation utility that compares explicit rulesets against reconciled human labels. The shipped weights and thresholds still use the starting configuration.
- Verified the worked example and enhanced endpoints natively. See exact checks and coverage in the [evidence](../evidence/batch-3b.md), plus the [demo](demo/verdict.md) and [handoff](handoff/batch-3b.md).
- Remaining work includes real retrieval and scorers, public challenge and apply-and-rerun workflows, the browser card, independent human labels and calibration.

## Batch 3C · Knowledge base, data collection and RAG · 2026-12-02

- Added M5 (`services/tools`), the only internet exit. It uses fixed connectors for three official keyless APIs and enforces robots.txt, private-address and redirect blocking, size caps, spacing, quotas, Retry-After, bounded retries, a cache, an honest User-Agent, redacted traces and an injection sanitiser.
- Added M4 (`services/scouts`): Show HN, GitHub and DEV.to adapters, budgeted incremental paging, rate-limit stops, CronJobs and an on-demand API.
- Added M6i/M6 (`services/kb`, `migrations_kb`): canonical-URL dedupe into cards with per-platform sources, stable `card#cN` ids, chunking, pinned BGE base embeddings (CPU ONNX), a `kb` schema with full-text + pgvector HNSW, RRF hybrid, a feature reranker with a relevance floor, source/date/niche filters, citations, coverage and a reproducible snapshot. [ADR 006](decisions/006-knowledge-base-implementation.md)
- Collected 4,973 genuine records and built 3,541 deduplicated cards. See the [manifest](data/dataset-manifest.json) and [sources](data/sources.md).
- M3 can now retrieve real evidence from M6. Scorers remain mocks, and those runs are labelled. M11's contract and rules are untouched by this batch (its 3B analysis work is separate).
- Publication checkpoint (2026-12-04, Momin approved): the retrieval baseline stays a development baseline; the 100 extra candidates stay ungraded; the five open M09 grades stay as they are (documented); no cross-encoder in this batch (plain hybrid beat hybrid + rerank, and that finding is kept). The repository is public, so card excerpts were removed from the committed grading sheets and a test keeps them out; the snapshot is not published. Hosted CI runs the offline fixture checks only. The real-snapshot gate is pending in Jenkins. Verified locally, **not** by hosted CI or a live deployment.
- Platform artifacts: three images, the Compose `kb` profile, the `k8s-knowledge` overlay and CI changes. They are not yet built or deployed. [Evidence](../evidence/batch-3c.md) · [Handoff](handoff/batch-3c.md) · [Demo](demo/demo-guide.md)

### Pending

- Retrieval benchmark measured on the judged pool (development evaluation): 20 frozen queries, AI-assisted first-pass grades reviewed and corrected by the developers (19 corrections), 10-row cross-review (8/10 exact, 9/10 relevant-or-not). Hybrid best (Recall@5 0.538, MRR 0.928, nDCG@5 0.660); the reranker did not improve on it (0.487, 0.888, 0.611). Development regression baseline recorded, not a final human-evaluated baseline. Pending: human judgments of 100 extra candidates, hosted CI, Rafay's platform checks. See `eval/retrieval/METHODOLOGY.md` and `RESULTS.md`.
- Hosted CI run (pgvector tests, image scans), Rafay's live Compose/Kubernetes/Calico verification and resource measurement.
- M7 niches (current niche tags are a provisional keyword taxonomy), M8, M9/M10 real scoring, M12, Discover and UI.
- Reconcile the 3B M11 analysis outputs with real evidence once real scorers exist.

## Batch 5A · Real scoring agents and model inference · 2026-12-04 (local, not pushed)

- Added M10 (`services/model`), the inference service. It serves a pinned, checksum-verified Qwen2.5-1.5B-Instruct GGUF on llama.cpp b12973 with schema-constrained output and runs the shared deterministic output checks. It retries once and then uses a labelled hosted fallback through a new M5 route; the fallback is disabled and the provider is undecided. It also has a bounded queue, cancellation, token/cost accounting and pretrained/fine-tuned/hosted/fixture labels. [ADR 007](decisions/007-scoring-agents-and-model-inference.md) · [M10](architecture/m10-inference.md)
- Added M9 (`services/scorers`): the four agents over six versioned rubrics (`rubrics@v2`, worked example per level), computed features, rechecks, withholding of injected evidence and abstention without evidence. [Agents, rubrics and prompt](architecture/scoring-agents.md)
- M3 can run the real agents (`scorer_provider=m9`). A model outage fails the run and is never replaced with mock scores. The scorer identity is in the cache key, and model spend counts against the run budget. M2 labels each run by the model that scored it. M11 is unchanged.
- **Genuine inference verified natively** on the laptop: 17/18 dimension outputs were valid on the first attempt, no fabricated ids, about 2.2 GiB, about 15 tokens/s, 20–65 s per dimension. Two real defects were found and fixed: abstention driven by field order (prompt v2) and citation of neutralised injected evidence (now withheld). The untuned model is overconfident, which is the baseline fine-tuning must beat. [Evidence](../evidence/batch-5a.md)
- M10t preparation: the training-example schema with label provenance, a split by idea with golden exclusion, chat export with the serving template, the human review sheet and import, a ≥300-example plan, and the Kaggle benchmark notebook with its private bundle builder. [Dataset plan](architecture/m10t-dataset.md) · [Kaggle](architecture/m10-kaggle.md) · [Model selection](architecture/model-selection.md)
- Platform: Dockerfiles, the `k8s-scoring` overlay (llama.cpp sidecar pinned by digest, non-root, read-only, weights PVC with an init-container check, no internet route), the Compose `scoring` profile and the CI matrix. All are **unverified**: nothing has been built, scanned or deployed. [Handoff](handoff/batch-5a.md)
- Checks: ruff, format, strict mypy, and pytest **473 passed, 2 skipped**.

### Pending

- Hosted provider decision (human); the Kaggle benchmark run (Momin, GPU quota); Qwen3-1.7B measurements; the golden verdict set; teacher drafts; ≥60 human-checked examples; fine-tuning; the base/tuned/hosted comparison.
- Image builds and scans, the cluster run and the memory decision for the 3.75 GiB integration machine (Rafay).
- M12 support checking (a valid citation is not proof of support), M7, M8, Discover and the UI.

## Batch 5A · Kaggle benchmark completion and Batch 5B preparation · 2026-12-04 (local, not pushed)

- **Kaggle benchmark ran** (Momin; Tesla T4, FP16, greedy, unconstrained, 62 probe requests). Both candidates completed. Checks passed: Qwen2.5-1.5B 16.1% and Qwen3-1.7B 35.5%. Real evidence-id share 31.3% and 99.1%. Median latency 7.2 s and 10.6 s. Peak GPU 3.26 and 3.83 GiB. There are no human labels, so MAE and within-1 are unavailable. **Qwen3-1.7B is the provisional preferred candidate** for grounding and format compliance, not for accuracy. [Model selection](architecture/model-selection.md)
- **Failure analysis from the private raw outputs:**
  - Every schema failure was citing more than 6 ids. Both models cite every supplied id, and 36 of the 62 requests carry 8.
  - All 11 Qwen2.5 JSON failures were code-fenced objects. 207 of its 217 unsupplied ids were real card ids with `#c0` dropped.
  - Qwen3 had 2 outputs cut off at 400 tokens.
  - Both models are overconfident.
  - The 12-request quick pass looked better because it held no 8-evidence request.
  - The notebook's `fabricated_id_rate` ignored schema-invalid outputs and undercounted (14.5% against 59.7% of parseable Qwen2.5 outputs).
  - The first attempt's kernel crash has no recorded cause. [Evidence §5](../evidence/batch-5a.md#5-kaggle-benchmark-2026-12-04)
- `scripts/m10_benchmark_report.py` is one metric definition for the notebook and the local re-analysis. It adds parseable-output citation metrics, real-id share, over-cap, fence and truncation counts, abstention agreement, and MAE and within-1 on human targets. The committed evidence is aggregates only (`evidence/m10/`).
- **Notebook v2:**
  - It finds the bundle as a zip or as Kaggle's extracted directory, with no username in any path.
  - It runs selected candidates one at a time and flushes every row.
  - It resumes after crashes and imports earlier partial outputs.
  - It releases model memory and records GPU and host memory per row.
  - Checked locally by replaying the real outputs with an injected crash (resume and identical metrics). Not yet run on a GPU. [Kaggle guide](architecture/m10-kaggle.md)
- **Dev comparison set** for model choice (not the golden set, not training): 12 AI-drafted, unlabelled ideas (`eval/m10/dev-ideas.json`). `scripts/m10_dev_set.py` makes blind labelling sheets and merges two independent labels with an agreement report and reconciliation. Targets attach to the bundle only for the exact request labelled.
- **Golden verdict set** prepared, not started. The requirements are read from Guide §10, §6.1 and §7 and Project §5–6. A case plan covers GO, PIVOT, NO-GO with hard gates, INSUFFICIENT and borderline cases (first drafted as 40 cases, then reduced to 24 on 2026-12-04; see below). `scripts/golden_set.py` provides case checks, a private evidence pack, blind worksheets, merge with kappa and reconciliation, exclusion export, and conversion to the M11 calibration format. [Golden set](academic/golden-set.md)
- Training-split leakage guard: protected ideas (golden, dev, listed variants) are dropped by id, exact text or close variant (lexical similarity ≥ 0.5). Possible paraphrases (0.2–0.5) are listed for a human. Paraphrases that share no wording need to be listed by hand (tested limitation).
- **Batch 5B pipeline** designed: ideas, profiles, real-evidence requests, teacher drafts, balance, split, review and export. Teacher approaches are compared. [Dataset plan](architecture/m10t-dataset.md). **Hosted fallback options** were researched (no account, key or call): [options](architecture/hosted-provider-options.md).
- Checks: ruff, format, strict mypy (150 files), pytest **493 passed, 2 skipped**. No validation, rubric or check was relaxed.

### Pending

- Human: write the golden cases and label them blind (both); label the dev set (both); choose the hosted provider and the teacher; decide where the dataset lives (dehydrated examples proposal).
- Kaggle (Momin present): the dev comparison with human targets once labels exist; the v2 notebook's first GPU run.
- Qwen3-1.7B GGUF Q8_0 on the laptop (serving form). The serving default in `models.json` stays Qwen2.5 until the choice is final.
- Unchanged from Batch 5A: image builds and scans, cluster run and memory decision (Rafay), teacher drafts, ≥60 human-checked examples, fine-tuning, base/tuned/hosted comparison.

## Batch 5A · Publication and human-evaluation preparation · 2026-12-04

- **Published for review:** issue #13 and PR #14, `feat/real-scoring-agents` (not merged, review requested from Rafay). Hosted CI passed 12 of 12 checks on the first push with no fix needed, including Trivy (0 HIGH/CRITICAL in the new `scorers` and `model` images) and kubeconform on `k8s-scoring` (63 objects, 0 invalid). Nothing was deployed. The PR states that the model is pretrained and untuned, calibration is poor, accuracy is unmeasured, and hosted inference and live Kubernetes deployment are unverified.
- **Golden set reduced to 24 cases** (12 tuning, 12 holdout) at the developers' proposal. The Guide and Project documents set **no minimum size**, so it satisfies the written requirements. The limits of so few cases are stated, and the set is designed to grow. Plan: 3 GO, 3 PIVOT, 4 NO-GO and 2 INSUFFICIENT per split, each hard gate once per split and two borderline cases per split. `eval/golden/case-slots.csv` is the blank template (authors fill it in a spreadsheet; `import-slots` validates it). The labelling sheet separates **four compulsory fields** (`reviewer`, `labelled_blind`, `expected_verdict`, `reasoning`) from optional `opt_` fields and lists cases in a fixed pseudo-random order. [Golden set](academic/golden-set.md)
- **Dev evaluation prepared, existing 12 ideas kept.** The dev bundle gives 47 requests (5 ideas retrieve no evidence, so only feasibility reaches the model). A read-only brief (rubrics once, evidence once) and a 12-row per-idea sheet per developer replace per-request sheets. No model output is shown. The Kaggle benchmark has **not** been re-run. [Model selection](architecture/model-selection.md)
- **Training plan raised to at least 360 usable examples** with guards against padding: near-duplicate idea detection, an optional `situations` field to count weak, conflicting, no-evidence and poisoned requests, and `coverage --targets`. About 75 ideas are needed for 360 usable rows. Teacher generation has **not** started. [Dataset plan](architecture/m10t-dataset.md)
- **Teacher and fallback research (no account, key or call):** Groq `gpt-oss-20b` and a private Kaggle teacher. Facts are marked docs, third party, code or unverified. Two code gaps were found in M5 (no `reasoning_effort`, no deployment wiring for the key). [Options](architecture/hosted-provider-options.md)
- **Human task handoff:** [human-tasks.md](handoff/human-tasks.md).
- Checks: ruff, format, strict mypy (150 files), pytest results in the PR.

### Pending

- Human: decisions (provider, teacher, data location); dev labels; golden cases and labels; later 60 checked examples.
- M5 change for a reasoning model, then one live compatibility call (needs approval); teacher pilot and generation (need approval).

## Batch 4B.1 · Real-service delivery · 2026-12-05

- Implemented three explicit profiles from PR #10: fixture base, real knowledge with labelled mock scoring, and local scoring. Added scanned image identities for all nine apps, the llama.cpp sidecar, migration and artifact jobs, and suspended scout schedules.
- Added the pgvector overlay and private snapshot and weight gates, static network checks, resource preflight and scoped rollback verification. The operator stages first activation and database recovery separately. See the [handoff](handoff/batch-4b.md).
- Offline verification passed with Python 3.12.10: Ruff lint and formatting, strict mypy (157 source files), and pytest (539 passed, 2 skipped because PostgreSQL, Redis and pgvector URLs were unset; 3 Pydantic schema warnings). The focused delivery suite passed all 39 cases, including 17 added for this batch.
- Local static Kubernetes verification passed (39 base, 70 knowledge, 86 scoring resources including generated candidates and RBAC). GitHub Actions syntax passed locally. No Jenkins execution, Docker build, scan, registry write, private data restore, real evaluation, Kubernetes deployment or live Calico check ran.
- Pending peer review and merge of PR #10, authorized higher-memory execution and provisioning of the approved artifacts. The published main and other developer branches were preserved.
## Batch 5A · Labelled development benchmark preparation · 2026-12-05

- **Dev labels merged, provisional.** Both developers reviewed all 12 dev ideas and accepted one shared AI-assisted draft unchanged (as reported by Momin). Both sheets were validated against the original bundle (idea text, profile, request keys, preserved `n/a` cells, no missing idea) and merged without changing a score: **47 judgments, 41 scores and 6 abstentions**. The sheets are identical in all 72 cells and both say `labelled_blind = no`, so the 100% agreement is **not** inter-reviewer reliability. The labels are `provisional_human_reviewed_development_reference`, not independently established ground truth. [Model selection](architecture/model-selection.md)
- **Tooling:** `m10_dev_set` accepts an honest `labelled_blind` yes or no, records `blind` on each label and target, still checks every other rule, and reports agreement between non-blind labels only as `concordance_not_reliability` with `reliability: null`. `--require-complete` insists on every idea. `m10_benchmark_report.human_reference` reports numeric-score and abstention performance apart with `n of d` for each metric (additive in `benchmark/2`). The notebook prints both blocks with denominators.
- **Labelled bundle rebuilt:** `E:\ideaxis-artifacts\m10\dev\ideaxis-m10-dev-labelled-bundle.zip`, 47 requests identical to those reviewed (same keys), a target on each. Both candidates run on identical requests and references. Instructions: [Kaggle guide](architecture/m10-kaggle.md).
- **Not done:** the labelled Kaggle run, any accuracy claim, teacher generation, training, the push.
- Checks: ruff, format, strict mypy (150 files), pytest **502 passed, 2 skipped**. The notebook's new summary cell was run on synthetic rows to check the printing only; no model was run.

### Pending

- Momin: upload the labelled bundle as a private dataset and run the labelled benchmark on Kaggle; return `results-<stamp>.json` and the raw files.
- A blind relabel of some dev rows by someone who has not seen the draft would firm up the reference. Golden cases and labels are still needed.

## Batch 5A · Final model selection and Batch 5B preparation · 2026-12-05

- **Labelled dev benchmark analysed** (47 requests per model, run by Momin on 2026-12-04, bundle `e0ba70ea4ce7`): every reported metric was re-derived from the raw outputs and matched. The report's MAE (1.250 against 1.438) compares 22 rows with 8, so `scripts/m10_benchmark_compare.py` compares like for like. Qwen3-1.7B is much better on format and grounding (schema-valid 68.1% against 27.7%, real evidence-id share 99.5% against 40.3%) and **tied on score error** (MAE 1.09 against 1.13 on the 32 requests both answered). **Neither beats a fixed guess of 3** (MAE 0.78), both over-score by 0.5 to 0.8, and neither abstained on the 6 human abstentions. The reference is provisional and not blind. [Model selection](architecture/model-selection.md), [evidence §6](../evidence/batch-5a.md)
- **Base model decided:** Qwen3-1.7B for fine-tuning, on format and grounding, **not accuracy** (ADR 007 §11). Serving default stays Qwen2.5-Q4 until the Qwen3 GGUF is served and measured. **Serving not demonstrated:** the GGUF is not downloaded; only the `chat_template_kwargs` request field was shown to be accepted by the local llama.cpp b12973 (with the Qwen2.5 model). The official Qwen3 template, rendered on a real M10 prompt, gives training text equal to the thinking-disabled inference prompt plus the answer and `<|im_end|>`, so the loss mask is the prompt length. No training run exists.
- **Notebook loader fixed:** it now lists every attached bundle, uses the single usable one, and **stops** when more than one is usable until `BUNDLE` is set. An outdated bundle is reported as not usable. Tested (`tests/test_notebook_bundle_loader.py`).
- **Prompt/protocol mismatch found:** the prompt tells the model to abstain with no evidence, so both models abstained on the 5 no-evidence feasibility requests that the humans scored from the profile. This is decision D1 in [Batch 5B decisions](handoff/batch-5b-decisions.md); the prompt was **not** changed.
- **Golden set (Task B):** slots assigned (Momin odd ids, Rafay even ids), a step-by-step plan, and two helpers (`evidence` prints per-case counts of items and platforms, `import-slots` prints filled and empty slots per author and says INCOMPLETE). No case or label exists. [Golden tasks](handoff/golden-tasks.md)
- **Teacher and training:** eleven open decisions with recommendations and a gated workflow. No account, key, external call or draft. [Batch 5B decisions](handoff/batch-5b-decisions.md)
- Checks: see the PR for the final results.

### Pending

- Both: the golden cases and labels; decisions D1 to D11; a blind relabel of some dev rows if you want a firmer reference.
- Momin: nothing more on Kaggle for the benchmark. Qwen3 GGUF download and serve test needs your go-ahead.
- Rafay: review of PR #14; fallback deployment wiring (D11).

## Batch 6A · Structured Validate traces · 2026-12-05

- Extended the existing trace records with parent linkage, timings, outcomes, accurate retry counts, configuration and scoring versions, citation IDs and observed usage. The existing internal write route retains its default acknowledgement. Historical v1 records remain readable.
- Offline checks passed: Ruff lint and formatting, strict mypy (150 source files), and pytest (502 passed, two datastore integration modules skipped because their URLs were unset).
- Replay, downstream attempt traces, comprehensive budgets, evaluation, drift and dashboards remain open. Batch 4A/4B deployment integration is separate. [Handoff and verification](handoff/agenticops-foundation.md).

## Batch 6A.2 - AgenticOps APIs, metrics and budgets - 2026-12-05

- Added owner-scoped run listing, paged traces and measured-only metrics through M1 and M2. Persisted dependency, model and tool attempts with failed/retried/timed-out outcomes.
- Added pre-dispatch reservations for supported calls, steps, scout pages and completion tokens. Managed paid inference stays blocked while its cost cannot be bounded before dispatch.
- Ruff lint and format, strict mypy (154 files) and offline pytest passed (509 passed, 2 datastore integration skips). [API examples, verification and remaining work](handoff/agenticops-foundation.md#batch-6a2-api-and-usage-handoff).

## Batch 6A.3 - Protected replay and evaluation - 2026-12-05

- Added expiring protected Validate recordings, an owner-authorized status endpoint and a read-only offline M11 comparison command. Migration `0005` preserves the existing run and trace contracts.
- Added a synthetic behavior runner for future nightly and Kubernetes jobs. It leaves human-labelled sets and development baselines separate. Ruff, formatting, strict mypy (164 files), offline pytest (527 passed, 2 datastore skips) and the standalone runner (9/9 passed, exit 0) passed. [Contracts and handoff](handoff/agenticops-foundation.md#batch-6a3-protected-replay-and-synthetic-evaluation).

## Batch 6A.4 - Drift and scheduled evaluation - 2026-12-05

- Added cohort-specific drift reports, bounded post-ingestion evaluation and an operator-only report API. The unified command covers synthetic behavior, retrieval, protected replay, workflow observation and drift. Final evaluation remains gated.
- Added optional Kubernetes retrieval measurement and daily replay cleanup manifests. Live PostgreSQL, Jenkins and cluster operation remain pending. [Operator and frontend handoff](handoff/agenticops-foundation.md#batch-6a4-drift-scheduled-evaluation-and-replay-retention).
- Offline verification: 538 tests passed, 2 datastore skips, one Pydantic warning, Ruff and strict mypy passed, 55 resources validated statically, and 9/9 synthetic behavior cases passed. Final mode rejected missing mandatory evidence (exit 1).

## PR #19 synchronization

- Preserved the Discover and Critic migrations already on main. Replay and durable run controls
  follow them as migrations `0005` and `0006`.
- Validate stores its protected replay and Critic evaluation together. Discover and Challenge
  use durable run admission and structured trace records. Discovery-count approval and
  Validate budget approval keep their existing API routes.

## Batch 6A.5 - Durable budgets and approvals - 2026-12-05

- Persisted budget limits and atomic reservations in M2. Added owner-only approval reads and decisions, bounded page extensions and single-use pre-dispatch resume. Managed local requests verify input tokens and cap completion; paid and unbounded managed inference remains blocked.
- Added behavior coverage for approval and decline, including cross-owner rejection. Mid-flight resume and live platform verification remain pending. [API and deployment handoff](handoff/agenticops-foundation.md#batch-6a5-durable-budgets-approval-and-resume).
- Verified offline: 549 passed, 2 datastore integration skips, SQLite migration checks, Ruff lint/format, strict mypy (175 files), and 11/11 synthetic behavior scenarios. Final evaluation blocked missing mandatory evidence (exit 1).

## Batch 5A · Golden dataset preparation · 2026-12-05 (local only, not pushed)

- 24 ChatGPT-drafted cases supplied (`E:\ideaxis-artifacts\golden\case-slots.csv`, copied from `golder\`): slot ids, authors, kinds, intended verdicts and splits match the template exactly. They import cleanly, are distinct, and overlap nothing in the dev, probe or other golden ideas (highest similarity 0.24; threshold 0.5).
- Real retrieval (limit 8) and M11's evidence gate (3 independent sources, 2 platforms): 18 cases pass, 6 fail. **g03, g09, g18 and g24 contradict their intended scenario** (they would end as INSUFFICIENT_EVIDENCE before any other gate), so they need revising before the set is frozen. g11 and g23 fail as intended.
- Draft review sheets are blank and carry no kind, intended verdict, provenance or model output. **Not frozen:** regenerate after revisions. No human label exists.

## Batch 5B · Golden reference verdicts imported · 2026-12-05 (local only, not pushed)

- Both developers approved 24 final reference verdicts (`E:\ideaxis-artifacts\golden\golden-reconciliation-approved.csv`). Verified: 24 ids, the original verdicts equal both sheets, case text equal, freeze hashes unchanged. Imported with `scripts.golden_set` into `eval/golden/labels.json` (both original labels, the approved verdict and the notes are kept; split unchanged).
- The tool now accepts `labelled_blind: no` and reports non-blind agreement as concordance (`reliability: null`). New: `reconcile-import` and `scores`. Agreement 16/24 = 0.667, kappa 0.534, **not reliability**. Reference: 6 GO, 4 PIVOT, 10 NO-GO, 4 INSUFFICIENT EVIDENCE.
- Documented: reviews not independent or blind; reconciliation AI-assisted; Rafay's approval reported by Momin, not signed; g14 is a human judgment override (weighted 67.5 < 70). **Update:** g02 (GO at 69.0, also below 70) is retained and flagged as an override too (Momin, 2026-12-05).
- Not done: M11 verdicts on the cases (needs the scoring stack), threshold tuning, any training or teacher call. Holdout cases must not be used for tuning.

## Batch 5B · Implementation (prompt v3, teacher pipeline, fine-tuning notebook) · 2026-12-05 (local only, not pushed)

- Rafay's approval of D1 to D11 and of the g02 and g14 overrides was reported by Momin (unsigned). Prompt v3 implemented with the profile-based feasibility representation; v2 remains the default and is hash-pinned; 13 scenarios tested; M5 reasoning-model settings (D6) added.
- Teacher pipeline built and tested with a scripted client: resumable, rate, token and cost limited, validated, refuses live runs without confirmations; idea checks against golden, dev and probe ideas; idea-disjoint train, dev and test splits; independent leakage check; two disjoint review sheets.
- 124 AI-drafted ideas pass the protected-idea check and give 544 real requests (about 460 usable at 15% rejection; plan estimate about USD 0.13, unverified prices). 50 ideas retrieve no evidence.
- Fine-tuning notebook (FP16 LoRA, QLoRA fallback, Qwen3 template with thinking off, answer-only loss, checkpoints) and an evaluation path for base, fine-tuned and hosted candidates written. **No provider call, teacher draft, training run or v3 benchmark has happened.**
- Open: account, terms and ZDR (a person), conflicting-evidence requests, D8, D11, Part D of the brief (the message was cut off).

## Batch 5B · Part D: offline verification, coverage, D8 and the runbook · 2026-12-05 (local only, not pushed)

- End-to-end offline tests on synthetic fixtures (resume, retries, quotas, rejection, pilot, review, splits, leakage, masking, dehydration). No claim of real GPU, model or provider behaviour.
- 132 ideas, **592 requests** (no-evidence share 16.9%); all request-side targets met except **conflicting evidence, 6 of 15**: this knowledge base rarely holds contradictory evidence, and none was manufactured.
- D8 implemented: dehydrated requests and ideas committed, exact rehydration verified on all 592, private artifacts gitignored and guarded by tests. Review corrections now keep `basis`; unknown review rows fail loudly.
- `compat` command and the runbook for provider verification, the pilot, the full run, resuming and Kaggle. Frozen golden and v2 benchmark artifacts pinned by hash tests.
- Not ready for live generation until a person completes the provider steps (terms, ZDR, key, quotas) and approves the compatibility call.
- Decision (Momin, 2026-12-05): the 6 of 15 conflicting-evidence shortfall is an **accepted, documented limitation**. The target is from our own plan, not the requirement matrix. Those six requests are mixed market evidence (discontinued versus active products), not necessarily direct contradictions. Nothing fabricated; 592 requests unchanged. Provider verification started step by step; no provider call made.

## Batch 5B · g02 override, D1 proposal and prompt v3 draft · 2026-12-05 (local only, not pushed)

- g02 retained as GO and flagged `human_override` beside g14 (weighted 69.0 and 67.5, both below `T_go` 70). No verdict, threshold, case or evidence changed.
- D1 recorded as Momin's **proposed** approval, pending Rafay. Prompt v3 exists only as a draft (`docs/architecture/m10-prompt-v3-draft.md`, 13 scenarios in `eval/m10/prompt-v3-scenarios.json`); v2 is unchanged and guarded by a test. Finding: the validator and `DimensionScore` contract reject a profile-based feasibility score, so the prompt alone is not enough.
- `m10_benchmark_compare` refuses cross-prompt comparisons unless labelled. Review handoff for Rafay: `docs/handoff/review-rafay-golden-and-d1.md`.
- Not done: prompt or validator change, v3 benchmark, teacher drafts, holdout evaluation. D2 to D11 open.

## Batch 5A · Golden dataset revision and freeze · 2026-12-05 (local only, not pushed)

- Ten cases revised in one pass (g01, g03, g06, g09, g18, g24 replaced; g05, g17, g21, g22 reworded neutrally), all 24 ids, authors, splits and kinds kept. Replacements were chosen against the real retrieval for **relevance**, not only counts; the original ChatGPT draft is kept privately. g12, g13, g14 and the rest were reviewed and kept.
- Final verification: 24 of 24 import, no overlap with the dev or probe ideas (max similarity 0.18) and highest golden pair 0.26 (threshold 0.5). Evidence gate: 22 pass, 2 fail as intended (g11 with 0 items, g23 with 1 item). Frozen: `cases.json`, `evidence.json`, both sheets, hashes in the private `golden-freeze.json`.
- Known limits: g03 has only 4 sources and g18's evidence is partly relevant (about 3 of 8). The set favours topics the knowledge base covers.

## Batch 5B · Groq compatibility check · 2026-12-05 (local only, not pushed)

- **Completed:** one live synthetic compatibility call through M5 to Groq `openai/gpt-oss-20b` (reasoning effort low, ZDR on for inference, batch and fine-tuning off) passed all checks: valid JSON, no empty reply, 997 tokens in, 71 out, no cost on the free tier. Only invented text was sent. The account-side record is private and untracked.
- **Fixes it needed (3 commits):** M5 now reports the provider's HTTP status and its `type`/`param`/`code` labels (never the message text); and in strict mode M5 sends Groq a schema limited to documented constructs (typed enums, `anyOf` null unions, no value-range keywords). The application schema and every post-reply check are unchanged. A 400 on `response_format` was fixed by the second change; which single construct Groq rejected is **unverified**.
- **Not done:** no real evidence has been sent. The third-party input-permission question (Q1) is **open**, so the 47-request pilot and the full run are blocked. Quotas on record: 30 requests/min, 1,000/day, 8,000 tokens/min, 200,000 tokens/day.

## Batch 5B · First teacher run and multi-teacher merge · 2026-12-05 (local only, not pushed)

- **Completed:** first live teacher run on the 100 requests that carry no third-party excerpt (50 feasibility, 50 risk): 96 accepted, 0 rejected (rule-based checks only; no human review yet), 119,865 tokens in and 9,994 out for 102 successful calls, no cost.
- **Partial:** 4 risk requests failed every attempt with the provider's `json_validate_failed` and have no draft; the cause is unverified because failed output is not stored. 35 calls failed in total, so tokens used today are not exactly known and the Groq console is the authority.
- **New:** `scripts/m10t_merge.py` merges several teachers' stores into one example file with one draft per request (tested). Not yet used with a second teacher.
- **Course check:** Project_Guide §6.1 requires the 300 examples to come from the knowledge base. The 96 cover two dimensions and carry no evidence. Reaching the requirement needs real excerpts (Q1 open) or a decision with Rafay. Invented evidence would be a labelled supplement at most; it has not been built.

### 2026-12-05 - Allam 2 7B prepared as a fourth teacher (no provider call made)

- **Completed:** M5 setting `IDEAXIS_TOOLS_INFERENCE_RESPONSE_FORMAT=json_object` for models without json_schema support (Groq documents only JSON Object Mode for `allam-2-7b`; not a reasoning model, 4,096-token context and output). The teacher client now stops a run cleanly on a daily (TPD/RPD) 429 instead of retrying; per-minute limits still wait. Tests added; full suite 636 passed, 2 skipped.
- **Unverified:** whether Allam follows the output fields from the prompt alone (the application still validates every reply); its acceptance rate; quality of English judgments from a 7B Arabic-focused model.
- **Gap:** tier-1 knowledge-base requests cannot reach 300 (117 accepted + 177 remaining = 294 at most). Reaching 300 needs the tier-2 (DEV) decision or more requests built from the knowledge base.


### 2026-12-06 - Batch 7: M12 and claim challenges

- Added deterministic M6-backed claim and objection checks, a local-only selective rerun path,
  and authenticated challenges with redacted progress and trace records.
- M2 keeps raw evaluation context, revision history and challenge dispositions. M11 recalculates
  from the baseline and the active objection ledger. [Batch 7 handoff](handoff/batch-7.md)

### 2026-12-05 - Batch 6B: Discover orchestration

- M1 handles Discover and approvals. M3 wires the live M6 catalog, M7 analysis, cited M8 debate
  and M9/M11 scoring. M2 stores requests, approvals, results and generated ideas.
- Nine-service native smoke returned three ranked fixture verdicts. M12 review, UI and platform
  verification remain open. [Batch 6B handoff](handoff/batch-6b.md)

### 2026-12-05 - Batch 6A: M7 analyst and M8 idea debate (offline; no provider call, nothing pushed)

- **Completed:** M7 (`services/analyst`) clusters the 3,541-card snapshot into 28 named niches, builds 12-month mention and launch series, applies a share-based rising/flat/saturated rule and cites 86 gaps. M8 (`services/ideation`) runs a bounded (at most 3 rounds) Ideator, Gap Analyst and Skeptic debate with citation checks, dropped ideas and a call budget. Contracts in `shared/schemas/analysis.py` and `ideation.py`; ADR 008; Dockerfiles and a compose `discovery` profile (`docker compose config` passes, images not built).
- **Verified:** 26 new tests; native demo `scripts/discover_demo.py` on the real snapshot.
- **Partial:** every niche is `insufficient_data` because most dated records fall in two collection months. Hosted-model roles are tested only with a scripted completer. M3 wiring, M12, k8s manifests and UI are not done.
- **Batch 5B:** paused, state and resume steps in `docs/handoff/batch-5b-pause.md`.

## Batch 5B · Dataset recovery · 2026-12-06

- **Kaggle training completed:** three FP16 LoRA epochs on a Tesla T4. Verified the downloaded adapter and training record. Dataset and review thresholds, independent comparison, GGUF conversion and deployment remain open. [Results and runbook](handoff/batch-5b-training.md).

- Screened 479 accepted teacher drafts and exported a private provisional 278/51/47 split.
  All 376 records passed pinned Qwen tokenizer and loss-mask checks. The dataset size
  and human-review requirements remain open. [Recovery handoff](handoff/batch-5b-recovery.md)

## Batch 9 · Fine-tuned model integration · 2026-12-09

- **Completed (verified by running it):** the verified adapter was merged and quantized, pinned as `qwen3-1.7b-ft-q4_k_m`, and served by M10 on llama.cpp. 18 of 18 real dimension calls were valid on the first attempt; a full journey (profile, Discover, selected idea, Validate, refined v2, challenge) and the website ran on real components with no mocks. [Handoff](handoff/batch-9-finetuned-integration.md).
- **Found and fixed:** the model over-fills optional gate fields, and the retry repeated the mistake. A decoding schema for field consistency, a sampled and corrective retry, and longer queue waits took a 3-user load test from 1 of 3 runs to 3 of 3. No validator changed.
- **Open:** accuracy is unmeasured; Discover idea generation and debate remain rule-based because the model is a scorer; cluster deployment, Compose with the new model and CI are unverified; evidence gate limits retrieval to one platform for some ideas.

