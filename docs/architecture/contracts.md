# Service interfaces and JSON contracts

All modules exchange JSON. `shared/schemas/` is the canonical source. Top-level contracts emit `schema_version: 1` and accept its omission for guide-format examples. A different schema version is rejected. Fields use snake_case except the brief's threshold names `T_go` and `T_no`. Changes that existing strict consumers cannot read require a coordinated contract release or a new major version. Nested objects use their enclosing contract's version. Serialize with `model_dump(mode="json")` or `model_dump_json()`. Timestamps require offsets and producers should emit UTC. Dates use ISO 8601. Scores, confidences, cost and hours are numbers. Absent optional results serialize as null.

## Records

| Types | Wire conventions |
| --- | --- |
| StudentProfile, Idea, IdeaVersion | Opaque IDs, per-user profile version, monotonically increasing idea versions, goals `startup`, `portfolio`, `course_project`; compute `laptop`, `free_gpu`, `paid`. Idea source is own or generated. |
| IdeaCard, EvidenceItem | Cards hold public clean text, metadata and URL. Citation `card_8f21#c2` identifies a chunk and must match its parent card. `source` is the canonical platform. One independent-source ID represents the same origin across chunks and copies. M6 assigns IDs and will canonicalize syndicated items before returning evidence. |
| DimensionScore | One of the six dimensions, 0–5 score, 0–1 confidence, numeric features, reason, model and rubric version, plus at least one unique citation. Unknown citations and duplicate dimensions are rejected in the M11 request. A scorer abstains by omitting the dimension; M11 can still apply an earlier conclusive gate. |
| Verdict, Gates, Stability | Four decisions, six goal weights, thresholds, gate states, evidence-backed scores, reason, and versions. Later gates report `not_evaluated` after an earlier failure. Score and confidence are null until calculation is possible. The existing nullable fields report stability, a sensitivity summary and hypothetical GO suggestions when applicable. |
| TraceRecord, RunStatus, ProgressEvent | Run-scoped IDs, trace parent/child linkage, model/tool/decision records, cache, spend, latency and retry counters. Successful Validate runs carry a verdict for the same run. Successful Discover runs carry a ranked list, which may be empty, with a matching verdict for each idea. Ranked entries may reference child runs. Other states have no result. Only failed runs carry an error, which is required. SSE event ordering uses the run's event sequence. Raw private material must be removed before tracing. |

## Claim challenges (Batch 7)

M12's authenticated `POST /check` maps bounded claims and objection citations to findings
and the live M6 evidence used. M1 accepts a dimension challenge through
`POST /ideas/{id}/challenge`. The response contains a run ID for status, SSE and trace reads.
M2 retains the original verdict and publishes a new idea version on acceptance. The result
in `GET /runs/{id}` carries dispositions and any M11 adjustment details.

M3 passes pre-penalty inputs and deduplicated accepted objections to the existing M11
`POST /challenge`. Selective M9 scoring adds an opt-in field to its internal request.
The M10 JSON contract stays at v1. Migration 0004 adds nullable review context for M2
with coordinated rollout of strict v1 consumers.

## Discover (Batch 6B)

`POST /discover` accepts `DiscoverRequest` and returns a run ID and state. The authenticated
owner can approve or decline via `POST /runs/{id}/approve`, read the result alongside run status,
follow SSE progress and fetch redacted traces from `GET /runs/{id}/traces`. The result maps
ranked generated ideas to M8 debate IDs and M11 score citations to M6 evidence.

M6 serves M7 through `GET /internal/analysis-cards` and M3 through
`POST /internal/evidence-batch`. The first endpoint returns a bounded catalog and rejects
overflow. The second takes up to 60 citation IDs and omits missing items. M3 requests
deterministic M8 roles and local-only M9 inference. The M10 JSON contract stays at v1.
M2 records the final result through `POST /internal/runs/{id}/discover-result`.

## Current HTTP interfaces

| Service | Routes |
| --- | --- |
| M1 gateway (probe-only unless `IDEAXIS_GATEWAY_PROFILE_URL` is set) | `GET /health`, `GET /ready`, OpenAPI at `/openapi.json`. |
| M1 gateway (application mode) | `POST /auth/register` (201), `POST /auth/login`, `GET/PUT /profile`, `POST /validate` (202), `GET /runs/{id}`, `GET /runs/{id}/events` (SSE), `GET /ideas`, `GET /ideas/{id}/versions`. Contracts are in `shared/schemas/api.py`. The only public entrance. |
| M2 profile (internal) | Probes plus `/internal/*`: auth (register, login, authenticate), per-user profile, submissions, run views, events, ideas and versions, the run store used by M3, `/internal/cache/{key}` and `/internal/ratelimit`. Contracts in `shared/schemas/internal.py`. |
| M3 orchestrator (internal) | Probes plus `POST /internal/runs/{id}/execute` (202, idempotent). |
| M5 tools (internal) | Probes plus `POST /internal/fetch` (`FetchRequest`: source, named endpoint, validated params; never a URL) returning sanitized `FetchResponse`; `GET /internal/sources` (connectors and quota use). Errors: `unknown_endpoint`, `invalid_params`, `robots_disallowed`, `destination_blocked`, `redirect_blocked`, `rate_limited` (with `Retry-After`), `quota_exhausted`, `response_too_large`, `malformed_response`, `upstream_*`. Contracts in `shared/schemas/kb.py`. |
| M4 scouts (internal) | Probes plus `POST /internal/scout/run` (`ScoutRunRequest` → `ScoutRunReport`), on demand with a capped budget. Scheduled runs are CronJobs (`python -m services.scouts.collect`). |
| M6 kb (internal) | Probes (readiness waits for the model and the `kb` schema) plus `POST /internal/search` (`SearchRequest`: query, `filters` {sources, published_after/before, niches}, `limit`, `mode` keyword/semantic/hybrid/hybrid_rerank → `SearchResponse` with `card#cN` evidence ids, URLs, freshness, per-stage `signals` and `empty_reason`), `POST /internal/ingest` (`IngestRequest` → `IngestionReport`), `GET /internal/coverage`, `GET /internal/sources/{source}/latest`, `GET /internal/evidence/{evidence_id}` (percent-encode `#`). Errors: `model_not_loaded` (503), `embedding_model_mismatch` (409). |
| M7 analyst (internal) | Probes plus `POST /internal/analyze` (`AnalysisRequest`: optional `niche`, `max_niches`, `max_gaps_per_niche` → `AnalysisResponse`: niches with monthly series, trend, rank, and `Gap`s citing evidence ids; `notes` states data limits). Contracts in `shared/schemas/analysis.py`. |
| M8 ideation (internal) | Probes plus `POST /internal/ideate` (`IdeationRequest`: profile, M7 gaps, M6 evidence items, trends, `max_rounds` ≤ 3 → `IdeationResponse`: survivors and dropped ideas with notes, objections, rebuttals, open objection ids, turns, `mode`). Contracts in `shared/schemas/ideation.py`. |
| M11 verdict (internal) | Probes and OpenAPI. `POST /verdict` takes a `VerdictRequest` and returns the existing `Verdict` shape. The authenticated `?analysis=true` form adds scenario details. Token-protected `POST /whatif` accepts the same request and returns a score proposal or blocker. Token-protected `POST /challenge` accepts a baseline and critic-reviewed objections. [Examples and algorithms](verdict.md). |

Pending public endpoints include `/runs/{id}/answer`, `/ideas/{id}/whatif`, `/compare`, and `/metrics`. `GET /ideas/{id}/versions` returns each version's latest verdict and available review findings.

### Application API

- **Auth** · Register with `{email, password}` (password 12–128 characters). Login returns `{access_token, token_type: "bearer", expires_in}`. Send `Authorization: Bearer <token>` on every other route. Failed login returns one `invalid_credentials` error whether or not the account exists.
- **Profile** · `PUT /profile` takes the editable fields only. Identity and version are server-assigned. The version increases only when content changes. Validation requires a profile (`409 profile_required`).
- **Validate** · `POST /validate {idea_text, title?, idea_id?}` returns `{run_id, idea_id, idea_version, status, evidence_mode}`. Omit `idea_id` for a new idea. With `idea_id`, a changed text creates the next version and identical text reuses the latest version. Optional `Idempotency-Key` (per user) returns the original run instead of creating another. Reusing a key with a different body returns `409 idempotency_conflict`.
- **Run** · `GET /runs/{id}` returns the `RunStatus` fields plus `idea_id`, `idea_version`, `profile_version`, `evidence_mode` and `notice`. A run is `queued`, `running`, `succeeded` or `failed` in this batch (waiting states exist but no endpoint resumes them). `error` is a stable code: `scorer_timeout`, `scorer_invalid_output`, `scorer_unavailable`, `evidence_unavailable`, `verdict_unavailable`, `verdict_rejected`, `verdict_mismatch`, `invalid_verdict_request`, `budget_exceeded`, `evidence_mode_mismatch`, `interrupted` or `internal_error`.
- **Events** · `GET /runs/{id}/events` is `text/event-stream`. Each frame has `id: <sequence>`, `event: progress` and a `ProgressEvent` JSON body. Resume with `Last-Event-ID` or `?after=<sequence>`. The stream replays stored events, follows the run and closes after the terminal event. Idle streams send `: keepalive` comments.
- **Mock labelling** · `evidence_mode: "mock"` and a `notice` mark runs whose evidence and scores come from deterministic fixtures. The scenario comes from `IDEAXIS_ORCHESTRATOR_MOCK_DEFAULT_SCENARIO` (`go`, `pivot`, `no_go`, `infeasible`, `insufficient`, `empty_evidence`, `duplicate_evidence`, `duplicate_product`, `invalid_scorer`, `scorer_timeout`). Only when `IDEAXIS_ORCHESTRATOR_MOCK_MARKERS_ENABLED=true` (development and tests, off by default) may `[mock:<scenario>]` in the idea text choose one. Markers are ignored otherwise.
- **Rate limits** · Per client address on `/auth/*`, per account on login, per user on `/validate` and on event streams. Exceeding returns `429 rate_limited` with `Retry-After`. Counters live in M2 (Redis, with an in-memory fallback if Redis fails). The client address is the socket peer, so behind a proxy this needs trusted forwarded headers (pending).

Access to another user's run, idea or version is reported as `404 not_found`, identical to a missing resource.

### Error codes

All errors use `{"error":{"code":"..."}}`. Codes: `invalid_request` (422), `unauthenticated` and `invalid_credentials` (401, with `WWW-Authenticate: Bearer`), `not_found` (404), `method_not_allowed` (405), `email_taken`, `profile_required` and `idempotency_conflict` (409), `rate_limited` (429), `internal_error` (500), `not_ready` (503 from `/ready` when a required dependency is unavailable) and `upstream_unavailable` (503 when M1 cannot reach M2 or M3). Internal routes answer `401 unauthenticated` without the correct `X-Internal-Token`.

### Persistence, cache and versions

PostgreSQL tables are defined in `services/profile/models.py` and created by Alembic revisions through `0006` (`python -m alembic upgrade head`, URL from `IDEAXIS_PROFILE_DATABASE_URL`). M2 owns the schema. Each run stores the profile snapshot and versions it used. Cached evidence and scores are keyed by a hash of user, idea, idea version, profile version, rubrics version and evidence provider version, so a change to any of them misses, and users never share entries. Cache hits are recorded in run events and trace records (`cache_hit`) and counted by the gateway. Redis failures degrade to misses.

### Verdict semantics

The orchestrator will supply only relevant, provenance-checked evidence and derive a person-hour estimate, a named legal or safety blocker if present, and a named same-user/same-feature product if applicable. These are trusted internal inputs. The local fixture is synthetic. For origin consistency, M11 uses the validated URL with its fragment removed and its query retained. Each document URL must map to one independent-source ID across the request. The full citation URL retains its fragment. Each source ID counts once for both the gate and confidence. Broader cross-platform syndication remains the responsibility of M6 provenance.

Evaluate evidence (3+ independent sources, 2+ platforms), feasibility, risk, then duplicate. The duplicate exception accepts differentiation ≥3. Available person-hours are weekly hours per member × weeks × team size, assuming equal available hours in this profile contract. Evidence failure explains the observed counts. Effort, risk and duplicate failures give the hours gap, blocker or product.

| Goal | Demand | Competition | Differentiation | Feasibility | Risk | Learning |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Startup | 25 | 20 | 20 | 15 | 15 | 5 |
| Portfolio | 15 | 15 | 15 | 25 | 10 | 20 |
| Course project | 10 | 10 | 15 | 35 | 10 | 20 |

Weighted sum divided by five gives a 0–100 score. Confidence is 0.7 × mean dimension confidence + 0.3 × min(1, independent sources ÷ 5). Below 0.5 abstain. At 70 or above, GO requires the first five dimensions to meet a floor of 1.5. Otherwise scores of 50 or above PIVOT, naming the weakest dimension, and scores below 50 are NO-GO, following Project Figure 4. Ties choose the first dimension in table order.

#### Verdict numeric precision

Inputs and thresholds remain binary64 JSON numbers. The engine computes the exact rational result from the shortest decimal representation of each validated input. It emits the highest representable JSON number whose decimal value is at or below that result and uses the emitted number for inclusive threshold comparisons. This preserves the decision at representable thresholds, including exact equality, and prevents a computed value below a threshold from rounding up to it. An exact result just above a threshold may emit the threshold itself. The portfolio example returns 70.5 and 0.74.

### Configuration

`IDEAXIS_GATEWAY_LOG_LEVEL` and `IDEAXIS_VERDICT_LOG_LEVEL` accept DEBUG, INFO, WARNING or ERROR. M11 uses `IDEAXIS_VERDICT_GO_THRESHOLD`, `IDEAXIS_VERDICT_NO_THRESHOLD`, `IDEAXIS_VERDICT_FLOOR`, `IDEAXIS_VERDICT_CONFIDENCE_THRESHOLD`, `IDEAXIS_VERDICT_WEIGHTS` (JSON mapping of all goals and six integer weights each), and `IDEAXIS_VERDICT_WEIGHTS_VERSION`. Each preset must sum to 100. Kubernetes sets these via the [ConfigMaps](../../k8s/config.yaml). Full-stack deployment provides `IDEAXIS_VERDICT_INTERNAL_TOKEN` from the same secret used by M3. Isolated Verdict tests may omit it. Health and readiness remain unauthenticated. M2 readiness checks that the run schema required by migration 0002 is queryable. Redis remains optional for M2 readiness because the cache adapter falls back in memory.

Application settings. Empty values count as unset. Secrets belong in the environment, Compose `.env` or Kubernetes Secrets, never in Git. Defaults are in each service's `settings.py`.

| Service | Prefix and settings |
| --- | --- |
| M1 | `IDEAXIS_GATEWAY_`: `PROFILE_URL` (setting it enables application mode), `ORCHESTRATOR_URL`, `INTERNAL_TOKEN` (secret, 32+ characters), `UPSTREAM_TIMEOUT_SECONDS`, `AUTH_`, `LOGIN_`, `VALIDATE_` and `EVENTS_RATE_LIMIT_PER_MINUTE`, `SSE_POLL_SECONDS`, `SSE_MAX_SECONDS`. |
| M2 | `IDEAXIS_PROFILE_`: `DATABASE_URL`, `AUTH_SECRET`, `INTERNAL_TOKEN` (secrets), `REDIS_URL`, `TOKEN_TTL_SECONDS`, `PASSWORD_TIME_COST`, `PASSWORD_MEMORY_KIB`, `EVIDENCE_MODE`. |
| M3 | `IDEAXIS_ORCHESTRATOR_`: `INTERNAL_TOKEN` (secret), `PROFILE_URL`, `VERDICT_URL`, timeouts, `RETRY_ATTEMPTS`, `RETRY_BACKOFF_SECONDS`, `CACHE_TTL_SECONDS`, `RUBRICS_VERSION`, `MAX_CONCURRENT_RUNS`, `EVIDENCE_PROVIDER` (`mock` or `m6` for real retrieval with mock scorers), `KB_URL`, `SCOUTS_URL` (optional), `KB_TIMEOUT_SECONDS`, `EVIDENCE_MIN_ITEMS`, `MOCK_DEFAULT_SCENARIO`, `MOCK_MARKERS_ENABLED` (default false), `RECOVERY_INTERVAL_SECONDS`, `STALE_QUEUED_SECONDS`, `STALE_RUNNING_SECONDS`. |
| M5 | `IDEAXIS_TOOLS_`: `INTERNAL_TOKEN` (secret), `TIMEOUT_SECONDS`, `MAX_RESPONSE_BYTES`, `ATTEMPTS`. Optional `IDEAXIS_TOOLS_GITHUB_TOKEN` (secret, no scopes). |
| M4 | `IDEAXIS_SCOUTS_`: `INTERNAL_TOKEN` (secret), `TOOLS_URL`, `KB_URL`, `ON_DEMAND_MAX_RECORDS`, `TIMEOUT_SECONDS`. |
| M6 | `IDEAXIS_KB_`: `DATABASE_URL`, `INTERNAL_TOKEN` (secrets), `MODELS_DIR`, `EMBED_THREADS`, `EMBED_BATCH`, `MIN_SIMILARITY`, `STALE_AFTER_DAYS`. |

## Planned boundaries

| Owner | Routes and behavior |
| --- | --- |
| M1 | `POST /auth/register`, `POST /auth/login`; `GET/PUT /profile`; `POST /discover`, `POST /validate` return run ID; `GET /runs/{id}` and `GET /runs/{id}/events` expose status and SSE; `POST /runs/{id}/answer` and `POST /runs/{id}/approve` resume through an authorized wait. |
| M1 | `POST /ideas/{id}/challenge`, `POST /ideas/{id}/whatif`; `GET /ideas`, `GET /ideas/{id}/versions`, `GET /compare`, and `GET /metrics`. All user-specific operations enforce ownership. |
| M5, M6 | Implemented in Batch 3C under `/internal/*` (see above). The guide's `POST /fetch` and `POST /search` are `POST /internal/fetch` and `POST /internal/search`, following the existing internal-route convention. |
| M10 | **2026-12-05 additive changes (schema version 1):** `ModelJudgment.basis`, `DimensionScore.basis` (evidence-free only for a profile-based feasibility score), `ModelScoreResponse.prompt_version`, `HostedInferenceRequest.max_tokens` up to 8192, `TrainingExample.prompt_version` and split `test`; older payloads stay valid. Internal `POST /internal/score` takes a `ModelScoreRequest` (rubric, idea, profile, features, evidence, requested gate fields) and returns a validated `ModelScoreResponse` (judgment or abstention, model identity, usage, attempts, fallback label); `shared/schemas/inference.py`. M9 turns judgments into `DimensionScore`s and abstentions; `ScoringResponse.usage` is an optional additive field (schema version 1). |
| M3 and M11 | When a user applies a what-if proposal, M3 will create a version, rerun affected scorers and call M11 with the fresh inputs. |
| M12 | Internal `POST /check` takes claims with citations and returns supported/unsupported plus reasons per claim. |
| M13 | Structured v1 writes use authenticated M2 `POST /internal/runs/{id}/traces`. M3 opts in to the stored step number using `return_step=true`. Existing acknowledgements and historical JSON payloads remain readable. M1 serves owner-authorized `GET /runs`, `GET /runs/{id}/trace`, `GET /runs/{id}/metrics` and `GET /metrics`. Owner-only `GET /runs/{id}/replay` returns availability metadata. `GET /agenticops/reports` exposes aggregate drift and evaluation status to explicitly allowlisted operators. M1 also provides owner-only approval reads and decisions. M2 persists the budget ledger and owns the single-use claim. [Trace contract and accounting](../handoff/agenticops-foundation.md). |

Every eventual service provides health and readiness routes. Readiness will check essential dependencies when added.
