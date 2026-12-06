# Batch 6A handoff: structured Validate traces

Branch `feat/agenticops-foundation` starts at approved main
`6aeda3ff79e31d819039459dd4b689b28efbd83f` (merged PR #14). Batch 4A PR #10 remains an
independent review dependency for Jenkins. Batch 4B.1 on `feat/platform-real-services` and
Momin's unmerged training work stayed separate.

## Synchronization with main

Deployments on main's Discover/Critic schema can upgrade to `0006`. Feature-branch databases
created before synchronization used the same revision numbers for different tables and require
separate migration planning before reuse.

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

## Batch 6A.3: protected replay and synthetic evaluation

### Replay availability and authorization

`GET /runs/{run_id}/replay` uses the same Bearer authentication and owner check as
the trace API. Anonymous requests return 401. Unknown and foreign run IDs return
404. The response is availability metadata only:

```json
{"schema_version":1,"run_id":"run_example","state":"ready","expires_at":"2026-12-12T06:00:00Z"}
```

State is `incomplete` for unfinished runs, `unsupported` for terminal runs without
a usable recording (including failures and older successful runs), and `expired`
when retention elapsed. The ordinary trace route contains no replay inputs. There
is no browser or cross-account export route.

M2 migration `0005` adds protected storage to the existing database. For supported
successful Validate runs, M2 commits the replay bundle with the original verdict.
The bundle stores evidence IDs, platform/origin and document fingerprint, projected
validated scores, capacity, gate flags, effective weights, thresholds, observed
attempts and reported usage, and model/prompt/rubric/engine provenance where present.
It omits raw evidence URLs and excerpts, idea/profile text, scorer explanations,
tool responses, exception text and credentials. Model usage may be missing after
transport loss; a cache hit can omit prompt metadata. Failed executions retain
their ordinary redacted traces and have no replayable verdict bundle.

Bundles are capped at 64 KiB and 256 observed steps. They expire after seven days.
M2 denies expired exports. New captures and the operator purge command clear expired
payloads, preserving only the expiry metadata until the run is deleted. Schedule
a daily purge in a later deployment. PostgreSQL access, backups, and exported copies
remain subject to operator retention and access policy. The M2 service role needs
the new table; keep DB connections and exports in access-controlled storage.

### Protected export and offline comparison

An authorized M2 operator uses an appropriately scoped database role and verifies
the ownership and authorization to export. Supply `IDEAXIS_PROFILE_DATABASE_URL`
through the approved secret mechanism. Prepare a protected directory outside all
Git checkouts. On Windows the file inherits the directory ACL; on POSIX it is created
with mode 0600. Existing files are refused.

```powershell
python -m scripts.manage_replays export --owner <user-id> --run <run-id> --output C:/private/example.replay.json
python -m scripts.replay_validate C:/private/example.replay.json
python -m scripts.replay_validate C:/private/example.replay.json --candidate C:/private/candidate-rules.json
python -m scripts.manage_replays purge
```

The candidate file uses `ReplayRules` v1 with engine `m11@v1`, `weights_version`,
`thresholds` (`T_go`, `T_no`, `floor`, `confidence`), and all six integer
dimension weights summing to 100 for the recorded goal. The replay command checks
bundle size, checksum, expiry, schema and engine compatibility. It requires an
exact match on the original verdict, gates, score, confidence and stability before
evaluating a candidate. The checksum detects changed contents; it does not authenticate
a bundle from an unknown sender. Use only trusted exports or synthetic fixtures.

The result includes `kind: "offline_replay"`, original evidence mode, bundle checksum,
original/reproduced outcomes and optional candidate outcome. These values describe an
offline M11 comparison using fixed evidence and scores. Replay does not rerun retrieval
or models or recompute what-if proposals, and writes nothing to the original run.

Example offline replay result excerpt:

```json
{
  "schema_version": 1,
  "kind": "offline_replay",
  "source": "recorded",
  "original_evidence_mode": "mock",
  "run_id": "run_example",
  "engine": "m11@v1",
  "original": {"decision": "GO"},
  "reproduced": {"decision": "GO"},
  "candidate": {"decision": "PIVOT"}
}
```

### Synthetic behavior evaluation

```powershell
python -m scripts.eval_agenticops --output eval/results/agenticops-behavior.json
```

The v1 entry point runs nine reproducible fixture scenarios. It emits only the JSON
report, with `evidence_kind: "synthetic_behavior"`, case-level expected and actual
outcomes, `passed`, `failure_category`, versions, and aggregate pass/fail counts.
Exit 0 means all expected outcomes matched. Exit 1 means a behavior mismatch.
Exit 2 means the runner/report could not complete. Store the artifact with the source
revision in the future Jenkins nightly and Kubernetes evaluation Job. Use a reviewed
Python 3.12 checkout with the pinned dev requirements, test fixtures and a writable
artifact directory. Neither external credentials nor private replay bundles are
needed by this suite. This batch adds the entry point only. The Batch 4A/4B jobs
remain separate.

Example report excerpt:

```json
{
  "schema_version": 1,
  "suite": "agenticops-behavior@v1",
  "evidence_kind": "synthetic_behavior",
  "versions": {"replay_schema": 1, "verdict_engine": "m11@v1"},
  "cases": [{
    "case_id": "budget_exhaustion",
    "expected": {"adapter_attempts": 1, "error": "budget_exceeded"},
    "actual": {"adapter_attempts": 1, "error": "budget_exceeded"},
    "passed": true,
    "failure_category": null
  }],
  "metrics": {"total": 9, "passed": 9, "failed": 0},
  "runner_error": null
}
```

A fixture pass measures behavior under synthetic inputs. Use the existing retrieval
development baseline and separately reviewed human-labelled evaluation for quality
gates. The suite does not use golden or holdout labels. Remaining work includes a
dashboard, evaluation jobs and drift reports, input-token and paid-provider admission,
approval/resume, and verification on deployed services.

Offline verification on Python 3.12.10: Ruff lint and formatting passed, strict
mypy checked 164 files, and pytest passed 527 tests in 141.28 seconds. The two
datastore integration modules were skipped because their URLs were unset. The standalone
behavior command exited 0 with nine passing cases. SQLite migration upgrade, downgrade,
and readiness checks passed. Live PostgreSQL retention and the later Job integration
remain unverified.

## Batch 6A.4: drift, scheduled evaluation and replay retention

### Operator API

`GET /agenticops/reports` requires the normal M1 Bearer token. M2 explicitly allows
only user IDs in `IDEAXIS_PROFILE_EVALUATION_OPERATOR_IDS` (a JSON array). The default
allowlist is empty. M2's internal route additionally requires the existing internal token.
Absent or invalid user credentials yield 401. Authenticated users outside the allowlist
receive 403. Never base this role on request parameters or a browser-side restriction.
`IDEAXIS_PROFILE_EVALUATION_REPORTS_DIR` points to approved aggregate artifacts. M2 only
opens and validates known filenames. Configure a read-only report mount for M2. Missing
or malformed reports return `null`. No run IDs, idea text, queries, evidence excerpts,
model outputs, credentials or private replay bundles belong in this directory.

Example response excerpt:

```json
{
  "schema_version": 1,
  "retrieval": {
    "schema_version": 1,
    "kind": "drift",
    "state": "missing_baseline",
    "baseline_kind": null,
    "trigger": "ingestion",
    "findings": {
      "recall_at_5": {
        "state": "missing_baseline",
        "current": {"value": 0.49, "samples": 18},
        "baseline": null,
        "delta": null
      }
    }
  },
  "workflow": null,
  "model": null
}
```

Show the measurement time, cohort, sample counts, evidence class and individual
finding states next to each value. Use an unavailable badge for nulls. Treat
`shifted` as a distribution change and `degraded` as a threshold violation.
`missing_baseline`, `incompatible`, `insufficient_samples`, `unmeasured` and
`evaluation_failed` warrant distinct labels. Render the last ingestion error and
its timestamp separately from earlier successful measurements.

### Comparison policy and population

- Retrieval v1 measures Recall@5, MRR and nDCG@5 over the judged benchmark, query
  coverage (judged queries returning at least one hit), and distinct top-five
  citation IDs resolvable in the KB. Citation resolution checks index consistency.
  MRR uses the existing evaluator's retrieved list. This does not measure claim support.
  Compare only identical backends, grading and query fingerprints, embedding
  identity, and pinned snapshot bytes. A mutable live index has no snapshot
  digest, so its ranking measurements cannot pass a snapshot regression gate.
- Corpus observations report cards, chunks, distinct niche tags, freshness
  (share of cards fetched within the configured day window), and the distribution
  of card-to-source memberships. A syndicated card may occur in multiple bins.
  Corpus comparison allows snapshot changes while requiring matching embedding
  identity, backend, freshness window and evaluation version.
- Workflow observations use terminal live-evidence Validate runs over an operator
  selected 1 to 30 day window. The failure denominator is all supported terminal
  runs. The timeout denominator is runs with structured completion traces and
  the numerator is runs with at least one recorded timeout. The distribution
  uses actual persisted decisions. The operator supplies the digest of the
  reviewed workflow cohort/configuration and uses the same cohort and window for
  baseline comparison. Results can include live retrieval with fixture scorers.
- Citation and model-behavior findings can also use separately vetted model
  observations with pinned identity and sample counts. No provider telemetry,
  human accuracy scores or held-out model comparisons were generated here.
- Defaults are in `shared/drift.py`. Ranking drops over 0.02, coverage drops over
  0.05, freshness drops over 0.10, and failure or timeout rises over 0.05 are
  flagged. Minimum samples are 18 for ranking/coverage and 20 for rates or
  distributions unless configured otherwise. Distribution drift uses total
  variation distance (half the sum of absolute bin proportion differences), with
  default tolerance 0.15. Counts flag any decrease. Exact tolerance is allowed.
  Development overrides use a JSON map of metric name to `direction`,
  `tolerance` and `min_samples`. Direction is fixed per metric.

### Run and schedule

Use Python 3.12 and the locked requirements. Mount KB data and checksum-verified
embedding files privately when measuring retrieval. The existing
`scripts.eval_retrieval --gate` stays separate as the approved development gate,
with snapshot/backend compatibility checks. The unified command supports:

```powershell
python -m scripts.evaluate_agenticops behavior --output eval/results/agenticops-behavior.json
python -m scripts.evaluate_agenticops retrieval --queries eval/retrieval/queries.human.yaml --baselines C:/private/baselines --reports eval/results/kb
python -m scripts.evaluate_agenticops replay --bundle C:/private/example.replay.json --output eval/results/replay-counts.json
python -m scripts.evaluate_agenticops workflow --cohort-digest <reviewed-sha256> --days 7 --output eval/results/workflow.json
python -m scripts.evaluate_agenticops drift --current C:/private/current.json --baseline C:/private/baseline.json --output eval/results/drift.json
python -m scripts.evaluate_agenticops all --output eval/results/evaluation.json
```

The workflow command reads M2's database via `IDEAXIS_PROFILE_DATABASE_URL`.
Pass `--baseline` on subsequent runs with a matching workflow baseline. The
`drift` command takes versioned `Observations` and `Baseline` JSON. Per-cohort
files in the baseline directory are named `retrieval.json` and `corpus.json`.
An operator can construct a development baseline from reviewed current findings
by preserving their measurements, cohort identity, timestamp and distributions
inside `observations`. Final-labelled baselines require the digest of a separate
reviewed approval artifact and must be provisioned through a trusted release
process. The digest is a provenance field. The CLI does not grant that approval.

Exit 0 indicates successful execution. A development summary can still explicitly
say `unavailable` when optional inputs are missing. Exit 1 signals a regression,
behavior/replay failure or an unmet final gate. Exit 2 signals execution or
configuration failure. Standalone retrieval exits 3 when the shared evaluation
lock is held and 4 when the baseline is unavailable or incomparable. The full
`all --final` gate remains blocked until protected human evaluation and the
reviewed release adapter are integrated. It cannot be satisfied with fixtures
or by supplying a baseline labelled final. Batch 4A/4B release gates were left intact.

KB can queue a bounded background evaluator after committed ingestion when
`IDEAXIS_KB_EVALUATION_REPORTS_DIR` is set. Overlapping triggers are coalesced
per process. PostgreSQL advisory locking prevents concurrent evaluators across
KB replicas and the scheduled Job. The worker uses a subprocess deadline
(default 120 seconds), a capped benchmark and one mode. Ingestion commits
independently of evaluation. Failure status is written separately. Overlapping
or interrupted ingestions may require remeasurement by the scheduled job.
Live readings span an active index and are explicitly unsuitable for pinned
snapshot comparisons. The optional worker starts another local embedder process
and requires memory headroom.

`k8s-agenticops` is an optional knowledge overlay for a single-node target with
the shared report PVC. Apply the independent `evaluation-job.yaml` only under
operator authorization, with a verified image from the chosen revision. It runs
KB measurement with private DB credentials and no external provider. The Job is
not included in the Kustomize apply. The replay cleanup CronJob runs at 02:15
Asia/Karachi, forbids concurrency, uses a 120-second deadline and clears at
most 1,000 payloads per run. Expiry timestamps and unrelated rows survive.
Use dedicated, operator-provided PostgreSQL secrets. The cleanup role needs
schema usage, SELECT on the replay identifiers, expiry and payload columns
and UPDATE on payload. The evaluation role needs SELECT on KB relations.
Neither Job mounts a Kubernetes API token. Only PostgreSQL egress and existing
DNS rules apply. An optional `agenticops-baselines` ConfigMap may hold reviewed
aggregate baselines without private inputs. Rendered images still need digest
substitution and live policy, permissions and resource verification.

For Batch 4B nightly integration, use the unified command from a reviewed
checkout with verified local artifacts, archive only approved aggregate JSON
with its source SHA and preserve failure exit codes. Sync aggregate reports
into the approved read mount if operators need them in M1. Supply workflow
observations separately through M2, and keep replay inputs outside the archive.
A final human-labelled gate, dedicated workflow/report scheduling, dashboard
and statistical validation of thresholds remain open.

Offline verification passed with 538 pytest tests, two datastore integration
skips for unset connection URLs and one Pydantic warning. Ruff lint/format and
strict mypy (172 files) passed. Kustomize and strict kubeconform validated 55
resources including the standalone Job. The unified behavior run reported 9/9
synthetic passes. A fixture drift check returned 0 at the exact tolerance and
1 immediately beyond it. The final command returned 1 with mandatory inputs
unavailable. The historical retrieval baseline remains development evidence.
The private snapshot, embedding files and live database were unavailable for a
fresh retrieval measurement.

## Batch 6A.5: durable budgets, approval and resume

### API for the dashboard

Send the usual M1 `Authorization: Bearer <access_token>`. Both endpoints use the
per-user AgenticOps rate limit. M1 derives the user from the verified session.
M2 rechecks ownership through the run record and requires the internal service
token on its private routes.

| M1 route | Use |
| --- | --- |
| `GET /runs/{run_id}/approval` | Returns `{"schema_version":1,"approval":null}` if the caller owns the run and no request exists, otherwise returns the request including its status. |
| `POST /runs/{run_id}/approval/{approval_id}` | Accepts exactly `{"decision":"approve"}` or `{"decision":"decline"}`. Returns the persisted approval. Approving schedules a resume. Repeating the same choice is safe. |

Anonymous calls return 401. Unknown and foreign IDs return 404. Expired,
invalidated and contradictory decisions return 409 in the shared error envelope.
Read the run status after a decision. A 200 approval response confirms the
decision, while budget admission and the final verdict still run normally.

Example GET excerpt (values illustrate a bounded two-page increase):

```json
{
  "schema_version": 1,
  "approval": {
    "schema_version": 1,
    "id": "approval_run_example",
    "run_id": "run_example",
    "status": "pending",
    "plan": {
      "schema_version": 1,
      "operation": "evidence_retrieval",
      "reason": "page_budget_increase",
      "current": {"pages": 2},
      "increase": {"pages": 2},
      "estimate": {"pages": 4, "cost_microusd": 0},
      "config_version": "validate@v1-example"
    },
    "created_at": "2026-12-05T08:00:00Z",
    "expires_at": "2026-12-05T08:30:00Z",
    "decided_at": null,
    "consumed_at": null
  }
}
```

The real response includes every budget field. Treat the estimate as an
upper bound on the admitted envelope. Display the requested increase separately
from the current budget and measured usage. Status progresses from
`pending` to `approved` to `consumed`, or to `declined`, `expired` or
`invalidated` when the checkpoint configuration changes. The run can remain
`waiting_for_approval` briefly after approval. The existing SSE stream reports
`kind: "approval"` with the approval ID as `action_id`. Use the status endpoint
to refresh decisions after reconnect. Trace records contain fixed lifecycle
codes. They omit idea text, model input, evidence, and authorization data.

### Admission and recovery

M2 migration `0006` adds one control row per run. It persists limits, reserved
units and the approval decision, and serializes updates on the owning run.
The run claim and allowance are transactional. Each parallel operation or retry
must reserve its worst-case dispatch allowance before invoking an adapter.
M2 stores reserves in integer slots and micro-USD. Failed attempts and ambiguous
transport outcomes keep their reserves. Reservations and measured trace usage
have separate meanings.

The default envelope is 40 workflow steps, 40 calls, 4 scout pages, 24 model
generation attempts, 96,000 input tokens, 9,600 completion tokens and USD 1.00
of reported-cost capacity. Managed Validate dispatch only allows zero-provider-
cost local or fixture inference. M3 reserves up to two provider attempts per
dimension on each managed scorer dispatch. M5 continues to enforce one attempt
per bounded scout page and one for uncached robots. M3 also charges planned
delegated work to its call budget. Local template and tokenizer preparation
is bounded by the generation attempt count and its timeout.

M10 uses the pinned llama.cpp template and tokenizer for managed local
requests. It checks the returned token count before generation and passes
those exact token IDs into native completion, capped by the requested output
limit. Defaults are 3,072 input and 400 completion tokens per attempt. Invalid
or missing tokenizer data fails closed. Unbounded hosted primary or fallback
remains blocked for managed runs. Approval cannot increase money, model calls
or token limits and cannot authorize any unknown provider charge.
[llama.cpp server contract](https://raw.githubusercontent.com/ggml-org/llama.cpp/b12973/tools/server/README.md)

Use `IDEAXIS_ORCHESTRATOR_APPROVAL_ACTIONS` as a JSON array of
`"evidence_retrieval"` and/or `"model_scoring"` to require explicit consent
within the configured budget. The default is empty. A bounded scout page
shortfall can request up to `IDEAXIS_ORCHESTRATOR_APPROVAL_MAX_EXTRA_PAGES`
extra pages (default 4). Requests default to a 1,800-second lifetime
(`IDEAXIS_ORCHESTRATOR_APPROVAL_TTL_SECONDS`). One request authorizes the
pre-dispatch execution envelope, including any configured consent checks.
Only the server proposes the bounds.

The checkpoint is before evidence, provider lookup and scoring. It can
be resumed by a new M3 worker after approval without redoing expensive work.
M2 grants one transition to running and marks the approval consumed.
M3 recovery rediscovers approved requests after missed notifications and expires
requests independently of an HTTP read. Declined, expired, invalidated and
interrupted runs fail closed. A run already claimed for execution is never
replayed automatically. Mid-flight and clarification resume need durable
operation-level checkpoints and idempotency support in downstream services.
Existing legacy waits without a durable approval record have no resume path.

Apply migration `0006` before rolling out M2. Coordinate M1/M2/M3 and the
M9/M10 contract change together. Native llama.cpp, live PostgreSQL concurrency,
container rollout and Batch 4A/4B Jenkins delivery remain unverified.

Offline verification on Python 3.12: 549 tests passed in 213.88 seconds.
The two datastore integration modules were skipped because their URLs were
unset. SQLite migration upgrade, downgrade and schema checks passed. Ruff lint,
formatting and strict mypy (175 files) passed. Synthetic behavior v2 passed
11 of 11 scenarios. The final evaluation command returned exit 1 with
mandatory inputs unavailable.
