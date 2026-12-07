# IdeAxis workspace

The workspace includes Login, Sign Up, Onboarding, Dashboard, Discover, Validate, Live Analysis, Results & Verdict, History, Compare Ideas, Profile & Settings, and AgenticOps.

## Local fixture startup

Use the original workspace directory as the starting point in each PowerShell terminal. Python 3.12 dependencies are already installed in this workspace's virtual environment.

Terminal 1

```powershell
.\.venv\Scripts\python.exe -m scripts.smoke_discover --serve --port 18640 --startup-timeout 90
```

Terminal 2

```powershell
Set-Location services/ui
npm.cmd ci
$env:IDEAXIS_UI_GATEWAY = 'http://127.0.0.1:18648'
npm.cmd run dev -- --port 18730
```

Open http://127.0.0.1:18730 and create a local fixture account. The native stack uses temporary persistence and deterministic fixtures. Run the UI checks from the second terminal's directory.

```powershell
npm.cmd run lint
npm.cmd run test
npm.cmd run build
npm.cmd run browser:check
```

The last command requires both servers and Microsoft Edge. Set `IDEAXIS_UI_SCREENSHOTS` to an output directory to save both captures.

## API and session behavior

- Dashboard reads `GET /runs?limit=50`, `GET /ideas` and the saved profile through M1. It displays three ideas by their recorded update time, and shows the latest active Discover or Validate run in the fetched history. Active-run messages come from the authorized events stream.
- History reads ten persisted runs per page and expands ranked Discover results into individual rows. Search and filters apply to the displayed page because the run API accepts only offset and limit. Idea details use `GET /ideas/{id}/versions`. Select up to two rows to carry those exact idea versions into Compare.
- Compare reads versioned verdicts and their evaluation evidence by run and idea ID. It supports two versions of the same idea, preserves abstentions, and displays missing measurements without substituting a score.
- Discover sends `max_ideas` (1–4) and an optional exact niche identifier to `POST /discover`. Interest buttons update profile interests, which M3 uses to rank opportunity gaps. Completed results expose the niche IDs returned by analysis.
- Validate sends `title` and `idea_text` to `POST /validate`. Optional audience, problem, and additional context are appended to the idea text. The backend evaluates its six fixed dimensions. Clarification before submission is optional. Material clarification pauses a Validate run before dispatch. Answer its saved question in Live Analysis to resume the same run.
- Run status is polled through `GET /runs/{id}`. Discover approval uses `POST /runs/{id}/approve`. Validate reads and decides through `/runs/{id}/approval` and `/runs/{id}/approval/{approval_id}`. The run view covers completion, insufficient evidence and failures.
- To exercise the Validate budget gate in Edge, pass `--validate-approval` alongside `--serve` when starting the native fixture gateway. Set `IDEAXIS_UI_VALIDATE_APPROVAL=1` before running `npm run browser:check`. The test can capture desktop and mobile pages using `IDEAXIS_UI_SCREENSHOTS`.
- The UI uses M1's same-origin browser session endpoints. M1 sets a Secure, HttpOnly, SameSite=Strict cookie containing the existing signed access token. JavaScript reads session metadata only. Reload restores valid sessions and logout revokes that token in M2. Command-line clients can continue using the bearer API.
- Guided onboarding saves completed interests and skills in M2 and resumes at Goals and resources. Finishing writes the versioned profile through `PUT /profile` and clears the draft. Profile & Settings uses the same API and warns before leaving a modified form. M2 snapshots saved preferences for subsequent Discover and Validate runs.

## Auth verification on PostgreSQL and Redis

Set `IDEAXIS_AUTH_SMOKE_DATABASE_URL` to an isolated loopback PostgreSQL database named `ideaxis_auth_*` and `IDEAXIS_AUTH_SMOKE_REDIS_URL` to a dedicated loopback Redis instance. From the worktree root run `python -m scripts.smoke_auth` to migrate and exercise M1/M2 login, draft recovery, profile persistence and revocation across service restarts. Add `--serve` to leave the M1/M2 auth stack running. This auth stack does not run evaluation workers.

With that stack running, start Vite with `IDEAXIS_UI_GATEWAY=http://127.0.0.1:18741` and `npm run dev -- --port 18732`, then run `npm run browser:auth` from `services/ui`. Optionally set `IDEAXIS_UI_SCREENSHOTS` for Login and onboarding captures. The integration suite uses `IDEAXIS_TEST_DATABASE_URL` and `IDEAXIS_TEST_REDIS_URL`. Use a separate disposable database because the suite resets its schema.

Serve the built UI and `/api` on the same HTTPS origin in deployment. Apply M2 migrations through `0008` before starting the new services, retain the signing secret across restarts, configure Redis and restrict forwarded-address trust to the ingress peers. The browser session expires at the configured access-token lifetime. Password recovery and SSO are outside this slice.

## Live Analysis and verdict verification

- Live Analysis uses `GET /runs/{id}/events` with a sequence cursor and `GET /runs/{id}/telemetry` for redacted traces, measured usage and held budget reservations. A grouped debate node represents M8 because individual role events are not streamed. The completed run stores the debate result.
- `GET /runs/{id}/evaluations/{idea_id}` returns the exact stored verdict, version and retained evidence to its owner. `GET /runs/{id}/evaluations/{idea_id}/what-if` forwards the saved inputs and adjusted scores through M3 to M11. An improvement is a separate Validate run submitted with the same idea ID. Claim challenge calls `POST /ideas/{id}/challenge` and keeps the original run and version.
- Apply the gateway, M2 and M3 changes together. No database migration is needed. M6 now supplies optional source titles in new evidence snapshots. Legacy snapshots keep their existing source metadata.

From the worktree root, start `python -m scripts.dev_stack --port 19060` for the four fixture verdict states and What-if. Set `IDEAXIS_ORCHESTRATOR_SCORER_TIMEOUT_SECONDS=5` to exercise the timeout fixture. Set the UI gateway to `http://127.0.0.1:19060` and start Vite on port 19070. Run `npm run browser:analysis` with `IDEAXIS_UI_URL=http://localhost:19070`.

For ranked Discover and M12, start `python -m scripts.smoke_discover --serve --challenge --validate-approval --port 19080`, use gateway port 19088 with Vite on 19090, and run the browser check with `IDEAXIS_UI_URL=http://localhost:19090`, `IDEAXIS_UI_ANALYSIS_MODE=discovery` and `IDEAXIS_UI_VALIDATE_APPROVAL=1`. Set `IDEAXIS_UI_SCREENSHOTS` to capture the runs and verdicts.

Set `IDEAXIS_UI_ANALYSIS_MODE=challenge` to run the Validate and claim-challenge sequence independently. `npm run browser:check` covers all four new pages and the main Discover and Validate flows. Set `IDEAXIS_UI_RECORDS_ONLY=1` to skip the extra niche Discover run. For a production-bundle check, run `npm run build` and start `npm exec -- vite preview --host 127.0.0.1 --port 19090` with the same gateway variable.

## AgenticOps

The dashboard reads M1's existing owner-scoped metrics, traces, replay availability and budget approvals. Select a recent run for execution details. A successful Validate run reports observed cost for one verdict. Multi-idea Discover cost remains run-level. Partial totals are observed measurements with gaps. Hosted-only fallback and prompt-injection counters are unavailable. Replay execution remains a protected offline operator workflow.

Evaluation and drift reports require the M2 server-side operator allowlist and a configured report directory. Development and synthetic suite results are labeled. Missing reports appear as unavailable. See the [AgenticOps handoff](../../docs/handoff/agenticops-foundation.md) for report publication, authorization and replay.

Deployment routing, hosted CI wiring and in-run clarification answers remain open.
