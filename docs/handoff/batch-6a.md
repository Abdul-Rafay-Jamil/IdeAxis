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

Pending M13 work includes individual remote tool or generation attempt traces, accounting
when a downstream response is lost, an owner-authorized trace read API, replay with protected
fixtures, full budget enforcement, registry/evaluation policy, drift, metrics and dashboard,
and the separate M13 runtime and nightly/evaluation Job integration. Keep recorded fixtures
and human evaluation data private. No live service, model-provider or cluster validation ran.
