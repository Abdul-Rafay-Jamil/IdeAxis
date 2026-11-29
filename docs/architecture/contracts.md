# Service interfaces and JSON contracts

All modules exchange JSON. `shared/schemas/` is the canonical source. Top-level contracts emit `schema_version: 1` and accept its omission for guide-format examples. A different schema version is rejected. Fields use snake_case except the brief's threshold names `T_go` and `T_no`. Changes that existing strict consumers cannot read require a coordinated contract release or a new major version. Nested objects use their enclosing contract's version. Serialize with `model_dump(mode="json")` or `model_dump_json()`. Timestamps require offsets and producers should emit UTC. Dates use ISO 8601. Scores, confidences, cost and hours are numbers. Absent optional results serialize as null.

## Records

| Types | Wire conventions |
| --- | --- |
| StudentProfile, Idea, IdeaVersion | Opaque IDs, per-user profile version, monotonically increasing idea versions, goals `startup`, `portfolio`, `course_project`; compute `laptop`, `free_gpu`, `paid`. Idea source is own or generated. |
| IdeaCard, EvidenceItem | Cards hold public clean text, metadata and URL. Citation `card_8f21#c2` identifies a chunk and must match its parent card. `source` is the canonical platform. One independent-source ID represents the same origin across chunks and copies. M6 assigns IDs and will canonicalize syndicated items before returning evidence. |
| DimensionScore | One of the six dimensions, 0–5 score, 0–1 confidence, numeric features, reason, model and rubric version, plus at least one unique citation. Unknown citations and duplicate dimensions are rejected in the M11 request. A scorer abstains by omitting the dimension; M11 can still apply an earlier conclusive gate. |
| Verdict, Gates, Stability | Four decisions, six goal weights, thresholds, gate states, evidence-backed scores, reason, and versions. Later gates report `not_evaluated` after an earlier failure. Score and confidence are null until calculation is possible. Stability, sensitivity and what-if use their reserved nullable fields in this batch. |
| TraceRecord, RunStatus, ProgressEvent | Run-scoped IDs, trace parent/child linkage, model/tool/decision records, cache, spend, latency and retry counters. Successful Validate runs carry a verdict for the same run. Successful Discover runs carry a ranked list, which may be empty, with a matching verdict for each idea. Ranked entries may reference child runs. Other states have no result. Only failed runs carry an error, which is required. SSE event ordering uses the run's event sequence. Raw private material must be removed before tracing. |

## Current HTTP interfaces

| Service | Routes |
| --- | --- |
| M1 gateway | `GET /health`, `GET /ready`, OpenAPI at `/openapi.json`. |
| M11 verdict | Same probes and OpenAPI. Internal `POST /verdict` takes a `VerdictRequest` and returns a `Verdict`. [Synthetic example](../../tests/fixtures/portfolio-verdict.json). |

The probes are dependency-free in Batch 1. Invalid startup configuration prevents serving. Errors use `{"error":{"code":"..."}}` for validation (422), missing routes (404), wrong HTTP method (405), and unexpected server errors (500). OpenAPI declares the shared envelope for M11 request validation and for server errors on both services. Access logs record service, method, status and latency. Keep error details, supplied identifiers and payloads out of the request logs.

### Verdict semantics

The orchestrator will supply only relevant, provenance-checked evidence and derive a person-hour estimate, a named legal or safety blocker if present, and a named same-user/same-feature product if applicable. These are trusted internal inputs. The local fixture is synthetic. For origin consistency, M11 uses the validated URL with its fragment removed and its query retained. Each document URL must map to one independent-source ID across the request. The full citation URL retains its fragment. Each source ID counts once for both the gate and confidence. Broader cross-platform syndication remains the responsibility of M6 provenance.

Evaluate evidence (3+ independent sources, 2+ platforms), feasibility, risk, then duplicate. The duplicate exception accepts differentiation ≥3. Available person-hours are weekly hours per member × weeks × team size, assuming equal available hours in this profile contract. Evidence failure explains the observed counts. Effort, risk and duplicate failures give the hours gap, blocker or product.

| Goal | Demand | Competition | Differentiation | Feasibility | Risk | Learning |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Startup | 25 | 20 | 20 | 15 | 15 | 5 |
| Portfolio | 15 | 15 | 15 | 25 | 10 | 20 |
| Course project | 10 | 10 | 15 | 35 | 10 | 20 |

Weighted sum divided by five gives a 0–100 score. Confidence is 0.7 × mean dimension confidence + 0.3 × min(1, independent sources ÷ 5). Below 0.5 abstain. At 70 or above, GO requires the first five dimensions to meet a floor of 1.5. Otherwise scores of 50 or above PIVOT, naming the weakest dimension, and scores below 50 are NO-GO, following Project Figure 4. Ties choose the first dimension in table order.

Inputs and thresholds remain binary64 JSON numbers. The engine computes the exact rational result from the shortest decimal representation of each validated input. It emits the highest representable JSON number whose decimal value is at or below that result and uses the emitted number for inclusive threshold comparisons. This preserves the decision at representable thresholds, including exact equality, and prevents a computed value below a threshold from rounding up to it. An exact result just above a threshold may emit the threshold itself. The portfolio example returns 70.5 and 0.74. Sensitivity, challenge adjustments, what-if and human calibration are pending.

### Configuration

`IDEAXIS_GATEWAY_LOG_LEVEL` and `IDEAXIS_VERDICT_LOG_LEVEL` accept DEBUG, INFO, WARNING or ERROR. M11 uses `IDEAXIS_VERDICT_GO_THRESHOLD`, `IDEAXIS_VERDICT_NO_THRESHOLD`, `IDEAXIS_VERDICT_FLOOR`, `IDEAXIS_VERDICT_CONFIDENCE_THRESHOLD`, `IDEAXIS_VERDICT_WEIGHTS` (JSON mapping of all goals and six integer weights each), and `IDEAXIS_VERDICT_WEIGHTS_VERSION`. Each preset must sum to 100. Kubernetes sets these via the [ConfigMaps](../../k8s/config.yaml). Native runs inherit the shell environment. Compose forwards scalar thresholds and log levels. Start a new process after changing configuration.

## Planned boundaries

| Owner | Routes and behavior |
| --- | --- |
| M1 | `POST /auth/register`, `POST /auth/login`; `GET/PUT /profile`; `POST /discover`, `POST /validate` return run ID; `GET /runs/{id}` and `GET /runs/{id}/events` expose status and SSE; `POST /runs/{id}/answer` and `POST /runs/{id}/approve` resume through an authorized wait. |
| M1 | `POST /ideas/{id}/challenge`, `POST /ideas/{id}/whatif`; `GET /ideas`, `GET /ideas/{id}/versions`, `GET /compare`, and `GET /metrics`. All user-specific operations enforce ownership. |
| M5 | Internal `POST /fetch` accepts a connector request and budget context; returns sanitized data and fetch provenance. |
| M6 | Internal `POST /search` with date, source and niche filters returns ranked EvidenceItems. |
| M10 | Internal `POST /score` takes rubric, idea and evidence. Returns a validated DimensionScore or a typed abstention. |
| M11 | Internal `POST /whatif` finds candidate changes and reports projected verdicts. The orchestrator persists and reruns an explicitly applied change. |
| M12 | Internal `POST /check` takes claims with citations and returns supported/unsupported plus reasons per claim. |
| M13 | Internal `POST /trace`, `GET /runs/{id}/trace`; writes and reads trace records with authorization through M1 for display. |

Every eventual service provides health and readiness routes. Readiness will check essential dependencies when added.
