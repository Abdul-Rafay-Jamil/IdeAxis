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
- M1 issues the bearer session through its public account endpoints. The UI keeps it in memory and requires sign-in after reload or expiry. Vite proxies same-origin `/api` requests to M1 for local development.

Deployment routing and hosted CI wiring, full Validate, History and Settings pages, live agent visualization and the verdict workspace are future work.
