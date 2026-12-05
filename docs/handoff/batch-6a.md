# Batch 6A handoff: structured Validate traces

Branch `feat/agenticops-foundation` starts at approved main
`6aeda3ff79e31d819039459dd4b689b28efbd83f` (merged PR #14). Batch 4A PR #10 remains an
independent review dependency for Jenkins. Batch 4B.1 on `feat/platform-real-services` and
Momin's unmerged training work stayed separate.

## What changed

Validate already persisted one ordered M2 trace stream and separate user progress events.
The existing rows carried summaries, durations and model cost, with sparse provenance and
retry counts on errors. Batch 6A extends the existing v1 JSON payload in place. The run ID
also acts as the trace correlation ID. M2 assigns a numeric root step and returns it to M3;
children use that persisted step number. M2 verifies the parent belongs to the same run and
trace before committing the row or its cost. Historical v1 rows remain readable without a
migration. The authenticated internal append route retains the original acknowledgement
unless the caller sends `return_step=true`.

New records describe the Validate start and finish, input loading, scorer identification,
cache lookup, evidence retrieval, each scorer invocation, a clarification or approval pause,
and M11. They include wall-clock start and end, monotonic duration, outcome, stable error
category, observed retries and timeouts, and the available version and citation metadata.
M10 reports its prompt version through M9. The root fingerprints the effective M3 workflow
settings. M11 reports engine, rubric set and weights versions. No idea text, prompt text,
source excerpts, exception text, credentials or raw model output enter new structured traces.

`calls` is the count of logical M3 adapter attempts on an instrumented operation.
`model_calls` counts the attempts reported by M10 via M9, and `fallback_count` counts
dimension results that used fallback. `steps` counts instrumented logical workflow work,
while the existing budget guard accounts separately. `pages` counts page fetch requests
reported by scouts through M5, including attempted pages. A missing scout report leaves the
count unknown. Token and spend values reflect accounting from returned model responses.
Cache hits preserve citation IDs without recording a fresh retrieval or scoring charge.

## Verify and follow up

From the worktree with the existing Python 3.12 dev requirements installed:

```powershell
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m pytest -q -rs
```

Executed on Python 3.12.10: Ruff lint and format passed, strict mypy passed across 150
source files, and pytest passed 502 tests in 159.96 seconds. Two integration modules were
skipped because the PostgreSQL/Redis and pgvector test URLs were unset.

Review the M2/M3 and M9/M10 wire changes together. For later deployment, coordinate the
updated internal components or drain old consumers before enabling producers with the new
optional response fields. V1 readers in this branch accept older payloads. Prepare the
next integration against the reviewed Batch 4A/4B code once available.

The original Batch 6A handoff left individual remote tool or generation attempt traces, accounting
when a downstream response is lost, an owner-authorized trace read API, replay with protected
fixtures, full budget enforcement, registry/evaluation policy, drift, metrics and dashboard,
and the separate M13 runtime and nightly/evaluation Job integration open. See the current status below. Keep recorded fixtures
and human evaluation data private. No live service, model-provider or cluster validation ran.

## Batch 6A.2: API and usage handoff

M1 exposes these JSON routes. Send `Authorization: Bearer <access_token>`. M1
derives the user from the verified token and applies per-user rate limits. M2 uses the
existing internal token and owner query. Cross-owner and unknown run IDs both return
404. Missing or invalid bearer credentials return 401. No system-wide route or role
is registered. Public responses are typed projections that omit legacy input, output
and raw errors as well as ideas, profile snapshots, model text, URLs and credentials.

| Route | Response and pagination |
| --- | --- |
| `GET /runs?limit=20&offset=0` | Newest owned runs, stable tie-break by ID. Use `next_offset` for the next page (maximum 50 per page). |
| `GET /runs/{run_id}/trace?after=0&limit=100` | Run summary and sorted steps. Use `next_after` as the next page's `after` (maximum 200 per page). Child steps reference `parent_step`. |
| `GET /runs/{run_id}/metrics` | Run summary and metrics from its persisted traces. |
| `GET /metrics?limit=20` | Metrics for the latest owned runs, including in-progress runs (maximum 50). |

Example excerpts for frontend integration (illustrative IDs and values):

```json
{
  "schema_version": 1,
  "items": [
    {
      "run_id": "run_demo",
      "idea_id": "idea_demo",
      "idea_version": 1,
      "workflow": "validate",
      "status": "succeeded",
      "created_at": "2026-12-05T06:00:00Z",
      "updated_at": "2026-12-05T06:00:02Z",
      "elapsed_ms": 2000
    }
  ],
  "next_offset": null
}
```

```json
{
  "step_id": 8,
  "parent_step": 7,
  "module": "m10",
  "operation": "generate_score",
  "attempt": 1,
  "started_at": "2026-12-05T06:00:01Z",
  "finished_at": "2026-12-05T06:00:01.350Z",
  "latency_ms": 350,
  "outcome": "timed_out",
  "error_category": "timed_out",
  "fallback_used": false,
  "tokens_in": null,
  "tokens_out": null
}
```

```json
{
  "runs": {"succeeded": 1},
  "cache_hits": 0,
  "cache_misses": 1,
  "cache_hit_rate": 0.0,
  "usage": {
    "tokens_in": {"total": 138, "measured": 1, "unmeasured": 2, "partial": 1},
    "pages": {"total": 0, "measured": 1, "unmeasured": 0, "partial": 0}
  }
}
```

`elapsed_ms` measures time from submission to terminal transition, including queue
time. It is null for a non-terminal run. Individual steps report wall times and a
monotonic duration when observed. Legacy step timestamps remain readable. Metrics
count operation rows and attempt rows separately and add consumption from operation
rows once. This avoids double counting generation attempts and enclosing scorer
steps. Cache statistics describe the scoring cache. `calls` counts actual M3 adapter
dispatches on instrumented operations. `steps` counts traced logical work, and
`pages` counts scout fetch requests, including requests served from the tool cache.
Model calls count reported generation attempts, including reported failures and
fallbacks. Cost is USD. A measurement's `total` is null when unmeasured and zero when
observed as zero. `partial` is the subset of measured contributions with gaps. Treat
totals with nonzero `partial` or `unmeasured` as observed lower bounds. No verdict
result or model output is returned by these routes.

## Admission, tracing and deployment notes

- M3 persists child rows for attempted dependency calls after storing their parent
  operation. M6 search calls, M5 page/robots HTTP attempts and M10 generation attempts
  contribute sanitized child rows when their reports reach M3. Authenticated error
  responses carry only bounded typed telemetry alongside the existing error envelope.
  A transport failure that loses a downstream response cannot reconstruct remote
  attempts or usage. The M3 attempt and observed timeout/failure remain visible.
- The worker that wins M2's run-state compare-and-set owns the run's budget. M3 reserves
  steps, calls and page allowances before dispatch and holds one locked ledger across
  parallel scorers. A retry reserves again. Reservations stay consumed for uncertain
  attempts. Managed scouts cap pages and make at most one HTTP attempt per page and
  one for uncached robots. Model dispatch reserves up to two generations per dimension
  per adapter attempt, with a completion-token cap enforced at M10. Input tokens are
  measured where reported. A hard input-token limit awaits verified tokenizer/runtime
  accounting. The call budget includes conservative reservations for delegated work.
- M3 admits bounded local/fixture generation. A managed request refuses hosted
  primary/fallback before generation because an authoritative cost bound is unavailable.
  Existing standalone M10 fallback telemetry still reports the attempted fallback.
  Reported charges are recorded once. Production paid admission and restart-safe
  reservations across a future resume path remain pending.
- Existing approval policy hooks can pause before evidence retrieval or managed
  scoring. Exhaustion stops the run with `budget_exceeded`. Public approval/resume and
  durable approvals are pending. These reads need no deployment dependency, but the
  updated internal services must be deployed together before relying on the added fields.
  Jenkins and live rollout remain dependent on reviewed Batch 4A/4B integration.

Remaining M13 scope includes replay, drift, final evaluation and Kubernetes/Jenkins jobs,
frontend dashboard, authorization for any future system-wide view, and the accounting
and approval gaps above.

Verification on Python 3.12.10: Ruff lint and format passed, strict mypy passed across
154 source files, and pytest passed 509 tests in 179.98 seconds. PostgreSQL/Redis and
pgvector integration modules were skipped because connection URLs were unset. The
checks ran offline with in-process services and fixtures. Container, cluster, hosted
provider and Jenkins verification remain pending.
