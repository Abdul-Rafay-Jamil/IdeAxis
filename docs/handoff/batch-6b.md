# Batch 6B handoff

Branch `feat/real-scoring-agents` continues from `270d852`. The local handoff listed no Batch 6B
issue or PR. Link a focused issue and peer-reviewed PR when publication is authorized.
[Decision record](../decisions/009-native-discover.md)

- Authenticate, save a profile and send `POST /discover` with `{}` or a niche ID and
  `max_ideas` from 1 to 4. Supply an `Idempotency-Key` for safe resubmission.
- Requests for 3–4 ideas enter `waiting_for_approval`. Send `{"approve": true}` or
  `{"approve": false}` to `POST /runs/{id}/approve`.
- Use `GET /runs/{id}` for ranked verdicts, trends, debate and evidence, `GET /runs/{id}/events`
  for progress and `GET /runs/{id}/traces` for redacted execution details. Generated ideas and
  their verdicts are available through the existing idea history API.

Run `python -m scripts.smoke_discover`. It verifies the public approval path, three ranked
fixture verdicts, generated history, SSE, and traces over nine loopback services. It uses a
temporary migrated SQLite database, synthetic KB, fixture embeddings and fixture M10.

Local checks use Python 3.12.10. Ruff lint and format checks and strict mypy passed. The native
smoke exited successfully with three fixture verdicts. Pytest used a fresh directory under
`$env:TEMP` as `--basetemp` and ran with `-p no:cacheprovider`. Full run: 674 passed, 2 skipped.
The final discovery, scoring-agent and model-service rerun passed all 86 tests after the
Discover deadline compatibility adjustment.

For real KB use, migrate M2 to head and set `IDEAXIS_ANALYST_KB_URL`. Configure the M3
`ANALYST_URL`, `IDEATION_URL`, `KB_URL`, `SCORERS_URL`, `EVIDENCE_PROVIDER=m6`,
`SCORER_PROVIDER=m9` and matching rubric version under the `IDEAXIS_ORCHESTRATOR_` prefix.
Use a local M10 model. Size the Discover deadline and stale-run threshold for its runtime.
M3 caps the effective Discover deadline below the stale-run threshold.

PostgreSQL/pgvector, Docker, Kubernetes and real-model Discover remain unverified. The
fixture's one month of data returns `insufficient_data`. Batch 6A separately measured the same
label for the private snapshot. M12 review, quality evaluation, UI and M13 replay/dashboard
remain pending. Discover enforces candidate and scoring-step limits, zero spend and a deadline.
Aggregate configurable token quotas and paid-action policy remain follow-on work. Batch 5B
remains paused.
