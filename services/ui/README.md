# IdeAxis workspace

This Batch 8 slice includes Dashboard, Discover, a shared design system, and the account and profile controls needed to use both pages. Dashboard reads the account's actual run history. Validate opens a quick submission dialog, History jumps to recent evaluations, and Settings opens profile preferences.

## Local fixture startup

Use the original workspace directory as the starting point in each PowerShell terminal. Python 3.12 dependencies are already installed in this workspace's virtual environment.

Terminal 1

```powershell
Set-Location '.venv/batch8-ui'
..\Scripts\python.exe -m scripts.smoke_discover --serve --port 18640
```

Terminal 2

```powershell
Set-Location '.venv/batch8-ui/services/ui'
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

- Dashboard reads `GET /runs?limit=5` and `GET /ideas` through M1. Recent evaluations link to their owner-scoped run status.
- Discover sends `max_ideas` (1–4) and an optional backend niche identifier to `POST /discover`. Interests, objective, skills, available hours, team size and compute capacity are saved through `PUT /profile`.
- Run status is polled through `GET /runs/{id}`. Discover approval and decline use `POST /runs/{id}/approve`. Status covers completion, insufficient evidence and failures.
- The UI uses M1's same-origin browser session endpoints. M1 sets a Secure, HttpOnly, SameSite=Strict cookie containing the existing signed access token. JavaScript reads session metadata only. Reload restores valid sessions and logout revokes that token in M2. Command-line clients can continue using the bearer API.
- Guided onboarding saves completed interests and skills in M2 and resumes at Goals and resources. Finishing writes the versioned profile through `PUT /profile` and clears the draft. Settings uses the same profile.

## Auth verification on PostgreSQL and Redis

Set `IDEAXIS_AUTH_SMOKE_DATABASE_URL` to an isolated loopback PostgreSQL database named `ideaxis_auth_*` and `IDEAXIS_AUTH_SMOKE_REDIS_URL` to a dedicated loopback Redis instance. From the worktree root run `python -m scripts.smoke_auth` to migrate and exercise M1/M2 login, draft recovery, profile persistence and revocation across service restarts. Add `--serve` to leave the M1/M2 auth stack running. This auth stack does not run evaluation workers.

With that stack running, start Vite with `IDEAXIS_UI_GATEWAY=http://127.0.0.1:18741` and `npm run dev -- --port 18732`, then run `npm run browser:auth` from `services/ui`. Optionally set `IDEAXIS_UI_SCREENSHOTS` for Login and onboarding captures. The integration suite uses `IDEAXIS_TEST_DATABASE_URL` and `IDEAXIS_TEST_REDIS_URL`. Use a separate disposable database because the suite resets its schema.

Serve the built UI and `/api` on the same HTTPS origin in deployment. Apply M2 migration `0007` before starting the new services, retain the signing secret across restarts, configure Redis and restrict forwarded-address trust to the ingress peers. The browser session expires at the configured access-token lifetime. Password recovery and SSO are outside this slice.

Deployment routing and hosted CI wiring, full Validate, History and Settings pages, live agent visualization and the verdict workspace are future work.
